"""Corrida en vivo para el panel: avanza las estaciones a la velocidad pedida."""
from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Iterator

import numpy as np

import composicion as c
from contracts import ORIGEN, UNIDADES, VERSION, iso, rng
from services.calidad import control
from services.enlace import red

VELOCIDADES = (1, 3, 12, 60)  # ciclos de 5 minutos por segundo real
DIAS = 30
FALLAS = ("corte", "congelar", "pico", "sin_sol")
DIRECCIONES = (0, 0x76, 0x5A, 0x23)
VERDAD_DE = {"temperatura": "temperatura", "humedad": "humedad", "presion": "presion",
             "iluminancia": "iluminancia", "eco2": "co2"}  # TVOC y lluvia no tienen patrón
SEMILLA_MAX = 2 ** 31 - 1


def _entero(d: dict, clave: str, validos=None) -> int:
    v = d.get(clave)
    if isinstance(v, bool) or not isinstance(v, int) or (validos is not None and v not in validos):
        raise ValueError(f"valor no válido para {clave}")
    return v


class Motor:
    def __init__(self, escenario: str = "base", semilla: int = 2026, dias: int = DIAS):
        self._cerrojo = threading.RLock()
        self._fin = threading.Event()
        self._hilo: threading.Thread | None = None
        self._dias = dias
        self.velocidad = 3
        self.corriendo = False
        self.error = ""
        self._preparar(escenario, "", semilla)

    # ------------------------------------------------------------- control

    def _preparar(self, escenario: str, variante: str, semilla: int) -> None:
        opciones = dict(c.variantes(c.cargar_escenario(escenario)))
        variante = variante or next(iter(opciones))
        if variante not in opciones:
            raise ValueError(f"variante desconocida: {variante}")
        esc = opciones[variante]
        cfg = c.cargar_config(esc.get("cambios"))
        n = int(self._dias * 86400 / c.PASO_S)
        receptor = red.Receptor()
        nodos = c.crear_nodos(cfg, esc, semilla, n, receptor)
        with self._cerrojo:
            if hasattr(self, "nodos"):
                for x in self.nodos.values():
                    x.cola.cerrar()
                self.receptor.cerrar()
            self.cfg, self.esc, self.receptor = cfg, esc, receptor
            self.escenario, self.variante, self.semilla, self.n = escenario, variante, semilla, n
            self.nodos = {x.nombre: x for x in nodos}
            self.crudas = {e: {v: np.full(n, np.nan) for v in UNIDADES} for e in self.nodos}
            self.ultimas: dict[str, list] = {e: [] for e in self.nodos}
            self.eventos: deque = deque(maxlen=60)
            self._vistos = {e: 0 for e in self.nodos}
            self._rectas: dict[tuple[str, str], tuple[float, float]] = {}
            self.i = 0
            self.error = ""

    def orden(self, nombre: str, datos: dict) -> None:
        """Atiende una orden del panel. ValueError si los datos no son válidos."""
        with self._cerrojo:
            if nombre == "iniciar":
                semilla = _entero(datos, "semilla")
                if not 0 <= semilla <= SEMILLA_MAX:
                    raise ValueError(f"la semilla va de 0 a {SEMILLA_MAX}")
                esc, var = datos.get("escenario"), datos.get("variante", "")
                if not isinstance(esc, str) or not isinstance(var, str):
                    raise ValueError("escenario no válido")
                self._preparar(esc, var, semilla)
                self.corriendo = True
            elif nombre == "pausar":
                self.corriendo = False
            elif nombre == "reanudar":
                self.corriendo = self.i < self.n and not self.error
            elif nombre == "velocidad":
                self.velocidad = _entero(datos, "valor", VELOCIDADES)
            elif nombre == "falla":
                self._falla(datos)
            else:
                raise ValueError("orden desconocida")

    def _falla(self, d: dict) -> None:
        nodo = self.nodos.get(d.get("estacion")) if isinstance(d.get("estacion"), str) else None
        if nodo is None:
            raise ValueError("estación desconocida")
        tipo = d.get("tipo")
        if tipo == "colgado":
            nodo.vivo["colgado"] = _entero(d, "valor", DIRECCIONES)
        elif tipo in FALLAS and isinstance(d.get("activa"), bool):
            nodo.vivo[tipo] = d["activa"]
        else:
            raise ValueError("falla no válida")

    def paso(self) -> None:
        """Avanza un ciclo en todas las estaciones."""
        with self._cerrojo:
            if self.i >= self.n:
                self.corriendo = False
                return
            i = self.i
            for e, nodo in self.nodos.items():
                r = nodo.avanzar()
                if r and r.lecturas:
                    self.ultimas[e] = r.lecturas
                    for x in r.lecturas:
                        self.crudas[e][x.variable][i] = x.valor
                self.eventos.extend(nodo.eventos[self._vistos[e]:])
                self._vistos[e] = len(nodo.eventos)
            self.i += 1

    def arrancar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._fin.set()
        if self._hilo:
            self._hilo.join(5)

    def _bucle(self) -> None:
        antes, deuda = time.monotonic(), 0.0
        while not self._fin.wait(0.05):
            ahora = time.monotonic()
            deuda = min(deuda + (ahora - antes) * self.velocidad, 30) if self.corriendo else 0.0
            antes = ahora
            while deuda >= 1 and self.corriendo:
                try:
                    self.paso()
                except Exception as e:  # se muestra en el panel en vez de morir en silencio
                    self.error, self.corriendo = f"{type(e).__name__}: {e}", False
                deuda -= 1

    # ------------------------------------------------------------- lectura

    def opciones(self) -> dict:
        esc = [c.cargar_escenario(n) for n in c.lista_escenarios()]
        return {"v": VERSION, "origen": ORIGEN, "aviso": "Datos simulados",
                "velocidades": VELOCIDADES, "unidades": UNIDADES,
                "escenarios": [{"nombre": e["nombre"], "descripcion": e["descripcion"],
                                "demuestra": e["demuestra"],
                                "variantes": [v for v, _ in c.variantes(e) if v]} for e in esc]}

    def _calibrada(self, e: str, var: str, cruda: np.ndarray, desde: int) -> np.ndarray | None:
        """Recta ajustada con las primeras horas frente a un patrón virtual."""
        p = self.cfg["calidad"]["panel"]
        m = int(p["calibracion_h"] * 3600 / c.PASO_S)
        if var not in VERDAD_DE or self.i < m:
            return None
        if (e, var) not in self._rectas:
            nodo, x = self.nodos[e], self.crudas[e][var][:m]
            patron = nodo.verdad[VERDAD_DE[var]][:m] + rng(
                self.semilla, nodo.idx, f"patron_panel_{var}").normal(0, p["patron_sd"][var], m)
            ok = ~np.isnan(x)
            ok[ok] = control.evaluar(x[ok], self.cfg["calidad"]["limites"][var]) == 0
            try:
                self._rectas[e, var] = control.ajustar(x[ok], patron[ok])
            except ValueError:
                return None
        a, b = self._rectas[e, var]
        return a + b * cruda[desde:]

    def _serie(self, e: str, var: str, horas: int) -> dict:
        desde = max(0, self.i - int(horas * 3600 / c.PASO_S))
        nodo, cruda = self.nodos[e], self.crudas[e][var][:self.i]
        verdad = nodo.verdad[VERDAD_DE[var]][desde:self.i] if var in VERDAD_DE else None
        cal = self._calibrada(e, var, cruda, desde)
        # Un margen previo evita que el borde de la ventana cambie las banderas.
        margen = max(0, desde - 100)
        x, b = cruda[margen:], np.zeros(self.i - margen, int)
        ok = ~np.isnan(x)
        b[ok] = control.evaluar(x[ok], self.cfg["calidad"]["limites"][var])

        def lista(v: np.ndarray | None) -> list | None:
            return None if v is None else [None if np.isnan(y) else round(float(y), 3) for y in v]
        return {"estacion": e, "variable": var, "unidad": UNIDADES[var],
                "t": [int(t) for t in nodo.verdad["t"][desde:self.i]],
                "verdad": lista(verdad), "cruda": lista(cruda[desde:]), "calibrada": lista(cal),
                "bandera": b[desde - margen:].tolist(),
                "calibracion_h": self.cfg["calidad"]["panel"]["calibracion_h"]}

    def estado(self, estacion: str, variable: str, horas: int) -> dict:
        with self._cerrojo:
            if variable not in UNIDADES or not 1 <= horas <= 24 * 7:
                raise ValueError("variable o ventana no válida")
            if estacion not in self.nodos:
                estacion = next(iter(self.nodos))
            i = max(0, self.i - 1)
            return {
                "v": VERSION, "origen": ORIGEN, "aviso": "Datos simulados",
                "escenario": self.escenario, "variante": self.variante, "semilla": self.semilla,
                "corriendo": self.corriendo, "terminado": self.i >= self.n, "error": self.error,
                "velocidad": self.velocidad, "ciclo": self.i, "ciclos": self.n,
                "ts": iso(next(iter(self.nodos.values())).verdad["t"][i]),
                "estaciones": [{
                    "id": e, "tipo": x.sitio["tipo"], "carga": round(x.bateria.carga, 4),
                    "tension": round(x.bateria.tension, 2), "encendida": x.bateria.encendida,
                    "enlace": bool(x.canal.arriba), "pendientes": x.cola.pendientes(),
                    "ultima": {y.variable: y.valor for y in self.ultimas[e]},
                    "ultima_ts": self.ultimas[e][0].ts if self.ultimas[e] else None,
                    "fallas": x.vivo, "aviso": x.aviso_pines} for e, x in self.nodos.items()],
                "serie": self._serie(estacion, variable, horas),
                "eventos": [y.a_dict() for y in list(self.eventos)[-12:]][::-1],
                "trafico": [t | {"t": iso(t["t"])[11:19]}
                            for t in list(self.nodos[estacion].bus.trafico)[-40:]][::-1]}

    def csv(self) -> Iterator[str]:
        """Lo que recibió el servidor, con el control de calidad de la serie completa."""
        with self._cerrojo:
            for e in self.nodos:
                c.cerrar_calidad(self.receptor, self.cfg, e)
            return red.filas_csv(list(self.receptor.todas()))

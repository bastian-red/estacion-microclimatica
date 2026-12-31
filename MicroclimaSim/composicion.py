"""Raíz de composición: construye los servicios, los conecta y resume cada corrida.

Es el único módulo que conoce a todos los servicios.
"""
from __future__ import annotations

import json
import math
import os
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import numpy as np

from contracts import ORIGEN, UNIDADES, VERSION, Evento, Lectura, Reloj, iso, rng
from services.ambiente import modelo
from services.calidad import control
from services.energia import bateria
from services.enlace import red
from services.estacion.ciclo import Estacion, Hardware, Resultado
from services.sensores import errores
from services.sensores.dispositivos import ADC, BH1750, BME280, CCS811, YL83, BusI2C
from services.sensores.drivers import DriverBH1750, DriverBME280, DriverCCS811, ErrorSensor
from services.sensores.pines import PINES, ErrorPines, validar_pines

RAIZ = Path(__file__).resolve().parent
CONFIG = RAIZ / "config"
ESCENARIOS = CONFIG / "escenarios"
PASO_S = 300.0

# --------------------------------------------------------------- configuración


def cargar_config(cambios: dict[str, object] | None = None) -> dict:
    """Lee config/ y aplica cambios con ruta de puntos, p. ej. 'sensores.mtreg'."""
    cfg = {n: json.loads((CONFIG / f"{n}.json").read_text("utf-8"))
           for n in ("clima", "sitios", "sensores", "energia", "enlace", "calidad")}
    for ruta, valor in (cambios or {}).items():
        *padres, ultimo = ruta.split(".")
        nodo = cfg
        for p in padres:
            nodo = nodo[p]
        if ultimo not in nodo:
            raise KeyError(f"parámetro desconocido: {ruta}")
        nodo[ultimo] = valor
    return cfg


def lista_escenarios() -> list[str]:
    return sorted(p.stem for p in ESCENARIOS.glob("*.json"))


def cargar_escenario(nombre: str) -> dict:
    if nombre not in lista_escenarios():
        raise ValueError(f"escenario desconocido: {nombre}. Hay: {', '.join(lista_escenarios())}")
    return json.loads((ESCENARIOS / f"{nombre}.json").read_text("utf-8"))


def variantes(esc: dict) -> list[tuple[str, dict]]:
    """Expande un escenario en sus variantes, con los cambios combinados."""
    salida = []
    for v in esc.get("variantes") or [{"nombre": ""}]:
        e = deepcopy({k: x for k, x in esc.items() if k != "variantes"})
        e["cambios"] = e.get("cambios", {}) | v.get("cambios", {})
        e["montaje"] = e.get("montaje", {}) | v.get("montaje", {})
        salida.append((v["nombre"], e))
    return salida


# ------------------------------------------------------------------ una estación


class Nodo:
    """Una estación completa: ambiente, sensores en el bus, ciclo, enlace y batería."""

    def __init__(self, cfg: dict, esc: dict, semilla: int, idx: int, n: int,
                 receptor: red.Receptor, ruta_sd: Path | str = ":memory:",
                 publicar=None):
        self.cfg, self.idx, self.n, self.semilla = cfg, idx, n, semilla
        self.sitio = cfg["sitios"]["sitios"][idx]
        self.nombre = self.sitio["id"]
        self.montaje = m = esc.get("montaje", {})
        self.inicio = datetime.fromisoformat(cfg["clima"]["meses"][esc["mes"]]["inicio"]).timestamp()
        self.receptor = receptor
        self._publicar = publicar

        self.verdad = modelo.generar(cfg["clima"], self.sitio, esc["mes"], semilla, idx,
                                     self.inicio, n, PASO_S)
        self.medible = errores.aplicar_error(self.verdad, cfg["sensores"], semilla, idx,
                                             self.verdad["t"])
        self.medible["temperatura"], self.pico, self.congelado = errores.inyectar(
            self.medible["temperatura"], cfg["calidad"]["fallas"], semilla, idx, PASO_S)
        self.arriba = red.disponibilidad(cfg["enlace"], semilla, idx, n, PASO_S,
                                         m.get("cortes", ()))

        self.reloj = Reloj(self.inicio)
        self.bme, self.ccs, self.bh = BME280(self.reloj), CCS811(self.reloj), BH1750(self.reloj)
        self.yl = YL83(cfg["sensores"]["yl83"])
        self.bus = BusI2C([self.bme, self.ccs, self.bh], self.reloj)
        pines = PINES | m.get("pines", {})
        self.aviso_pines = ""
        try:
            validar_pines(pines)
        except ErrorPines as e:
            if not m.get("omitir_validacion_pines"):
                raise
            self.aviso_pines = str(e)
        self.adc = ADC({pines["YL83_AO"]: self.yl.ao})

        s = cfg["sensores"]
        self.drv_ccs = DriverCCS811(self.bus, self.reloj)
        hw = Hardware(DriverBME280(self.bus, self.reloj), self.drv_ccs,
                      DriverBH1750(self.bus, self.reloj, s["mtreg"]),
                      lambda v: setattr(self.ccs, "wak", v),
                      lambda v: setattr(self.yl, "vcc", v),
                      lambda: self.adc.leer(pines["YL83_AO"]),
                      lambda v: setattr(self.adc, "wifi_activo", v))
        self.canal = red.Canal(cfg["enlace"], semilla, idx)
        self.cola = red.ColaSD(ruta_sd)
        self.estacion = Estacion(
            self.nombre, hw, self.cola, self._enviar, self.reloj, semilla,
            control.ControlEnLinea(cfg["calidad"]["limites"]), s["modo_ccs811"],
            m.get("wifi_durante_lectura", False), cfg["enlace"]["lote_reenvio"], (ErrorSensor,))

        self.bateria = bateria.Bateria(cfg["energia"], m.get("carga_inicial", 1.0))
        self.consumo = bateria.consumo_medio_ma(cfg["energia"], PASO_S, s["modo_ccs811"])
        self.i = 0
        self.t_cruda = np.full(n, np.nan)
        self.carga = np.full(n, np.nan)
        self.eventos: list[Evento] = []
        self.directas = self.omitidas = self.gas_confiable = self.gas_total = 0
        # Fallas que el panel activa en vivo.
        self.vivo = {"corte": False, "congelar": False, "pico": False, "sin_sol": False,
                     "colgado": 0}
        self._ultimo_t: float | None = None

    def _enviar(self, lecturas: list[Lectura]) -> bool:
        def entregar() -> None:
            self.receptor.recibir(lecturas)
            if self._publicar:
                self._publicar(lecturas)
        return self.canal.enviar(entregar)

    def fijar_ambiente(self, i: int) -> None:
        """Pone en los dispositivos lo que hay en el instante `i`."""
        m = self.medible
        t = float(m["temperatura"][i])
        if self.vivo["congelar"] and self._ultimo_t is not None:
            t = self._ultimo_t
            self.congelado[i] = True
        elif self.vivo["pico"]:
            t += 6.0
            self.pico[i] = True
            self.vivo["pico"] = False
        self._ultimo_t = t
        self.bme.fijar(t, float(m["humedad"][i]), float(m["presion"][i]))
        self.ccs.fijar(float(m["eco2"][i]), float(m["tvoc"][i]))
        self.bh.fijar(float(m["iluminancia"][i]))
        self.yl.fijar(float(m["humedo"][i]))

    def _fijar_colgados(self, i: int) -> None:
        self.bus.colgados = {self.vivo["colgado"]} - {0}
        c = self.montaje.get("i2c_colgado")
        if c and c["inicio_h"] <= i * PASO_S / 3600 < c["inicio_h"] + c["horas"]:
            self.bus.colgados.add(int(c["direccion"], 16))

    def despertar(self) -> bool:
        """Avanza un periodo y prepara sensores y enlace. Falso si no hay energía."""
        i = self.i
        self.i += 1
        t = float(self.verdad["t"][i])
        self.reloj.fijar(t)
        sol = 0.0 if self.vivo["sin_sol"] or self.montaje.get("sin_sol") else float(
            self.verdad["radiacion"][i])
        estaba = self.bateria.encendida
        viva = self.bateria.paso(sol, self.consumo, PASO_S)
        self.carga[i] = self.bateria.carga
        if viva != estaba:
            self.eventos.append(Evento(self.nombre, "encendido" if viva else "sin_energia",
                                       f"batería al {100 * self.bateria.carga:.0f} %", iso(t)))
        if not viva:
            self.omitidas += 1
            return False
        if not estaba or self.montaje.get("ccs811_alimentacion") == "ciclada":
            self.ccs.encender()
            self.drv_ccs.t_activacion = None
        self._fijar_colgados(i)
        self.fijar_ambiente(i)
        self.canal.arriba = bool(self.arriba[i]) and not self.vivo["corte"]
        self.arriba[i] = self.canal.arriba
        return True

    def avanzar(self) -> Resultado | None:
        """Un periodo de muestreo. None si la estación está sin energía."""
        i = self.i
        if not self.despertar():
            return None
        r = self.estacion.ciclo()
        self.eventos += r.eventos
        self.directas += r.entrega_directa
        for x in r.lecturas:
            if x.variable == "temperatura":
                self.t_cruda[i] = x.valor
            elif x.variable == "eco2":
                self.gas_total += 1
                self.gas_confiable += x.confiable
        return r


# --------------------------------------------------------------------- métricas


def _media(partes: list[np.ndarray]) -> float | None:
    """Porcentaje de verdaderos, o None si no hay casos."""
    v = np.concatenate(partes) if partes else np.array([])
    return round(100 * float(v.mean()), 9) if len(v) else None


class Metricas:
    """Acumula las métricas de la sección 8 sobre varias estaciones."""

    def __init__(self, cfg: dict):
        self._c = cfg["calidad"]
        self._p: dict[str, list[np.ndarray]] = {k: [] for k in (
            "sin", "cal", "picos", "c3", "c4", "falsos", "s69", "s31")}

    def agregar(self, verdad: dict, medible: dict, cruda: np.ndarray, pico: np.ndarray,
                congelado: np.ndarray, semilla: int, idx: int) -> tuple[float, float] | None:
        c, p = self._c, self._p
        n = len(cruda)
        ok = ~np.isnan(cruda)
        x, real = cruda[ok], verdad["temperatura"][:n][ok]
        pico, congelado = pico[:n][ok], congelado[:n][ok]
        lim = c["limites"]["temperatura"]
        m3 = control.evaluar(x, lim, persistencia=False) > 0
        m4 = control.evaluar(x, lim) > 0
        p["picos"].append(m4[pico])
        p["c3"].append(m3[congelado])
        p["c4"].append(m4[congelado])
        p["falsos"].append(m4[~pico & ~congelado])

        dia = verdad["iluminancia"][:n] > 0
        for clave, mt in (("s69", 69), ("s31", 31)):
            p[clave].append(errores.saturada(medible["iluminancia"][:n], mt)[dia])

        # Se calibra con los primeros días y se evalúa con el resto.
        n_cal = int(min(c["dias_calibracion"] * 86400 / PASO_S, n / 3))
        ventana = (np.arange(n) < n_cal)[ok]
        patron = (verdad["temperatura"][:n] + rng(semilla, idx, "patron").normal(
            0, c["patron_ruido_sd"], n))[ok]
        try:
            a, b = control.ajustar(x[ventana & ~m4], patron[ventana & ~m4])
        except ValueError:
            return None
        fuera = ~ventana & ~m4
        p["sin"].append((x - real)[fuera] ** 2)
        p["cal"].append((a + b * x - real)[fuera] ** 2)
        return a, b

    def unir(self, otra: Metricas) -> None:
        for k, v in otra._p.items():
            self._p[k] += v

    def resumen(self) -> dict[str, float | None]:
        def raiz(k: str) -> float | None:
            v = np.concatenate(self._p[k]) if self._p[k] else np.array([])
            return round(math.sqrt(float(v.mean())), 9) if len(v) else None
        return {"rmse_sin_calibrar": raiz("sin"), "rmse_calibrada": raiz("cal"),
                "picos_detectados": _media(self._p["picos"]),
                "congelado_3": _media(self._p["c3"]), "congelado_4": _media(self._p["c4"]),
                "falsos": _media(self._p["falsos"]), "saturadas_69": _media(self._p["s69"]),
                "saturadas_31": _media(self._p["s31"])}


def replica(semilla: int, dias: int = 30, cfg: dict | None = None) -> dict:
    """Réplica por cálculo directo, sin pasar por registros. La usan las evaluaciones."""
    cfg = cfg or cargar_config()
    n = int(dias * 86400 / PASO_S)
    inicio = datetime.fromisoformat(cfg["clima"]["meses"]["febrero"]["inicio"]).timestamp()
    m, directa = Metricas(cfg), []
    for idx, sitio in enumerate(cfg["sitios"]["sitios"]):
        v = modelo.generar(cfg["clima"], sitio, "febrero", semilla, idx, inicio, n, PASO_S)
        x = errores.aplicar_error(v, cfg["sensores"], semilla, idx, v["t"])
        t, pico, cong = errores.inyectar(x["temperatura"], cfg["calidad"]["fallas"], semilla,
                                         idx, PASO_S)
        m.agregar(v, x, np.round(t, 2), pico, cong, semilla, idx)
        arriba = red.disponibilidad(cfg["enlace"], semilla, idx, n, PASO_S)
        directa.append(arriba & (rng(semilla, idx, "canal").random(n) >= cfg["enlace"]["perdida"]))
    e = cfg["energia"]
    return m.resumen() | {
        "entrega_directa": _media(directa),
        "autonomia_h": bateria.autonomia_h(e, bateria.consumo_medio_ma(e, PASO_S), PASO_S)}


# ---------------------------------------------------------------------- corridas


def crear_nodos(cfg: dict, esc: dict, semilla: int, n: int, receptor: red.Receptor,
                carpeta_sd: Path | None = None, publicar=None) -> list[Nodo]:
    ids = [s["id"] for s in cfg["sitios"]["sitios"]]
    return [Nodo(cfg, esc, semilla, ids.index(e), n, receptor,
                 carpeta_sd / f"{e}.sqlite" if carpeta_sd else ":memory:", publicar)
            for e in esc.get("estaciones", ids)]


def cerrar_calidad(receptor: red.Receptor, cfg: dict, nombre: str) -> Counter:
    """El servidor repite el control con la serie completa y actualiza las banderas."""
    conteo: Counter = Counter()
    for var in UNIDADES:
        serie = receptor.serie(nombre, var)
        b = control.evaluar(np.array([x.valor for x in serie]), cfg["calidad"]["limites"][var])
        receptor.marcar(nombre, var, {x.ts: int(k) for x, k in zip(serie, b)
                                      if int(k) != x.bandera})
        conteo.update(int(k) for k in b)
    return conteo


def _correr_estacion(cfg: dict, esc: dict, semilla: int, n: int, sd: Path | None,
                     publicar=None) -> dict:
    """Corrida completa de una estación. La clave incluye la estación: se puede repartir."""
    receptor = red.Receptor()
    [nodo] = crear_nodos(cfg, esc, semilla, n, receptor, sd, publicar)
    for _ in range(n):
        nodo.avanzar()
    pendientes = nodo.cola.pendientes()
    nodo.canal.arriba = True  # al cerrar se restablece el enlace
    nodo.estacion.vaciar()
    m = Metricas(cfg)
    cal = m.agregar(nodo.verdad, nodo.medible, nodo.t_cruda, nodo.pico, nodo.congelado,
                    semilla, nodo.idx)
    resumen = {
        "muestras": nodo.cola.total(), "recibidas": receptor.muestras(nodo.nombre),
        "omitidas_sin_energia": nodo.omitidas, "directas": nodo.directas,
        "pendientes_al_cierre": pendientes,
        "carga_minima": round(float(np.nanmin(nodo.carga)), 6),
        "carga_final": round(float(nodo.carga[-1]), 6),
        "gas_confiable": nodo.gas_confiable, "gas_total": nodo.gas_total,
        "calibracion": None if cal is None else {"a": round(cal[0], 9), "b": round(cal[1], 9)},
        "eventos": dict(sorted(Counter(e.tipo for e in nodo.eventos).items())),
        "aviso_pines": nodo.aviso_pines}
    nodo.cola.cerrar()
    banderas = cerrar_calidad(receptor, cfg, nodo.nombre)
    lecturas = list(receptor.todas())
    receptor.cerrar()
    return {"nombre": nodo.nombre, "resumen": resumen, "metricas": m, "banderas": banderas,
            "lecturas": lecturas, "eventos": nodo.eventos, "repetidas": receptor.repetidas}


def correr_variante(esc: dict, semilla: int, dias: float, salida: Path | None = None,
                    publicar=None, paralelo: bool = True) -> dict:
    cfg = cargar_config(esc.get("cambios"))
    n = max(1, int(dias * 86400 / PASO_S))
    sd = None
    if salida:
        salida.mkdir(parents=True, exist_ok=True)
        sd = salida / "microsd"
        if sd.exists():
            shutil.rmtree(sd)  # colas de una corrida anterior de esta misma carpeta
        sd.mkdir()
    ids = esc.get("estaciones") or [s["id"] for s in cfg["sitios"]["sitios"]]
    tareas = [(cfg, esc | {"estaciones": [e]}, semilla, n, sd) for e in ids]
    if paralelo and publicar is None and n * len(ids) > 3000 and len(ids) > 1:
        with ProcessPoolExecutor(min(len(ids), os.cpu_count() or 1)) as p:
            partes = list(p.map(_correr_estacion, *zip(*tareas)))
    else:
        partes = [_correr_estacion(*t, publicar) for t in tareas]

    m = Metricas(cfg)
    for x in partes:
        m.unir(x["metricas"])
    por_estacion = {x["nombre"]: x["resumen"] for x in partes}

    def suma(k: str) -> int:
        return sum(e[k] for e in por_estacion.values())
    guardadas, e = suma("muestras"), cfg["energia"]
    consumo = bateria.consumo_medio_ma(e, PASO_S, cfg["sensores"]["modo_ccs811"])
    eventos = [x for p in partes for x in p["eventos"]]
    banderas = sum((x["banderas"] for x in partes), Counter())
    variables = Counter(x.variable for p in partes for x in p["lecturas"])
    resumen = {
        "v": VERSION, "origen": ORIGEN, "aviso": "Datos simulados",
        "escenario": esc["nombre"], "mes": esc["mes"], "semilla": semilla, "dias": dias,
        "metricas": m.resumen() | {
            "entrega_directa": round(100 * suma("directas") / guardadas, 6) if guardadas else None,
            "entrega_tras_reenvio": (round(100 * suma("recibidas") / guardadas, 6)
                                     if guardadas else None),
            "autonomia_h": bateria.autonomia_h(e, consumo, PASO_S)},
        "consumo_medio_ma": round(consumo, 6),
        "omitidas_sin_energia": suma("omitidas_sin_energia"),
        "carga_minima": min(x["carga_minima"] for x in por_estacion.values()),
        "gas_confiable_pct": (round(100 * suma("gas_confiable") / suma("gas_total"), 6)
                              if suma("gas_total") else None),
        "repetidas_descartadas": sum(x["repetidas"] for x in partes),
        "lecturas_por_variable": {v: variables[v] for v in UNIDADES},
        "eventos": dict(sorted(Counter(x.tipo for x in eventos).items())),
        "banderas": {str(k): banderas[k] for k in range(5)},
        "estaciones": por_estacion}
    if salida:
        with open(salida / "lecturas.csv", "w", encoding="utf-8") as f:
            f.writelines(red.filas_csv(x for p in partes for x in p["lecturas"]))
        with open(salida / "eventos.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x.a_dict(), ensure_ascii=False) + "\n" for x in eventos)
        escribir_json(salida / "resumen.json", resumen)
    return resumen


def escribir_json(ruta: Path, datos: dict) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", "utf-8")


def correr(nombre: str, semilla: int, dias: float | None = None, salida: Path | None = None,
           publicar=None) -> dict[str, dict]:
    """Corre un escenario con todas sus variantes."""
    esc = cargar_escenario(nombre)
    return {v: correr_variante(e, semilla, dias or esc["dias"],
                               salida / v if salida and v else salida, publicar)
            for v, e in variantes(esc)}


def comprobar(esc: dict, resultados: dict[str, dict]) -> list[tuple[str, bool]]:
    """Evalúa lo que el escenario declara que debe demostrar."""
    ops = {"==": lambda a, b: a == b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}
    salida = []
    for c in esc.get("esperado", []):
        v = resultados[c.get("variante", "")]
        for k in c["dato"].split("."):
            v = v.get(k, 0) if isinstance(v, dict) else v
        ok = v is not None and ops[c["op"]](v, c["valor"])
        donde = f"[{c['variante']}] " if c.get("variante") else ""
        salida.append((f"{donde}{c['dato']} = {v} (se espera {c['op']} {c['valor']})", ok))
    return salida


def correr_e_informar(nombre: str, semilla: int, dias: float | None, salida: Path,
                      mqtt: str | None = None) -> int:
    """Corre, guarda e imprime el resumen. 1 si el escenario no demuestra lo que declara."""
    esc = cargar_escenario(nombre)
    pub = None
    if mqtt:
        host, _, puerto = mqtt.partition(":")
        pub = red.PublicadorMQTT(host, int(puerto or 1883))
    try:
        res = correr(nombre, semilla, dias, salida, pub.publicar if pub else None)
    finally:
        if pub:
            pub.cerrar()
    print(f"Datos simulados. {nombre}, semilla {semilla}\n{esc['descripcion']}\n")
    for v, r in res.items():
        print(f"{v or nombre} ({r['dias']:g} días)")
        for k, x in r["metricas"].items():
            print(f"  {k:24s} {'sin casos' if x is None else f'{x:.4g}'}")
    fallas = 0
    if not dias or dias == esc["dias"]:
        print()
        for texto, ok in comprobar(esc, res):
            print(f"  {'CUMPLE' if ok else 'FALLA '} {texto}")
            fallas += not ok
    print(f"\nArchivos en {salida}/")
    return int(fallas > 0)

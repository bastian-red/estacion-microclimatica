"""Ejecuta el firmware nativo de ../PlataformIO contra el bus virtual y lo compara
con los drivers de Python, muestra por muestra."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import composicion as c
from contracts import ORIGEN, VERSION, ErrorContrato, Evento, iso, tema_mqtt
from services.enlace import red
from services.estacion import puente
from services.sensores.pines import PINES

BINARIO = c.RAIZ.parent / "PlataformIO" / ".pio" / "build" / "native" / "program"
ESPERA_S = 60


class MundoNodo:
    """Expone un Nodo como el hardware que ve el firmware."""

    def __init__(self, nodo: c.Nodo):
        self.n = nodo
        self.paquetes: list[dict] = []
        self.publicados = 0
        self._wifi = False
        self._despierto = self.dormir()

    def hola(self) -> str:
        return f"{self.n.nombre} {self.n.idx + 1} {self.n.semilla}"

    def escribir(self, direccion: int, datos: bytes) -> None:
        self.n.bus.escribir(direccion, datos)

    def leer(self, direccion: int, n: int) -> bytes:
        if not 0 < n <= 256:
            raise ValueError("longitud de lectura fuera de rango")
        return self.n.bus.leer(direccion, n)

    def gpio(self, pin: int, nivel: bool) -> None:
        if pin == PINES["CCS811_WAK"]:
            self.n.ccs.wak = nivel
        elif pin == PINES["YL83_VCC"]:
            self.n.yl.vcc = nivel

    def analogico(self, pin: int) -> int:
        return self.n.adc.leer(pin)

    def esperar(self, segundos: float) -> None:
        self.n.reloj.esperar(segundos)

    def epoca(self) -> int:
        return int(self.n.reloj.ahora())

    def conectar(self, activo: bool) -> bool:
        self._wifi = activo and self.n.canal.arriba
        self.n.adc.wifi_activo = activo
        return self._wifi or not activo

    def publicar(self, tema: str, mensaje: str) -> bool:
        if not self._wifi:
            return False

        def entregar() -> None:
            try:
                x = self.n.receptor.recibir_json(mensaje)
                if tema != tema_mqtt(x.estacion, x.variable) or x.estacion != self.n.nombre:
                    raise ErrorContrato("el tema no corresponde a la lectura")
                self.publicados += 1
            except (ErrorContrato, json.JSONDecodeError) as e:
                self.evento("mensaje_rechazado", str(e))
        return self.n.canal.enviar(entregar)

    def lora(self, datos: bytes) -> None:
        self.paquetes.append(red.decodificar_lora(datos))

    def evento(self, tipo: str, detalle: str) -> None:
        self.n.eventos.append(Evento(self.n.nombre, tipo, detalle, iso(self.n.reloj.ahora())))

    def dormir(self) -> bool:
        while self.n.i < self.n.n:
            if self.n.despertar():
                return True
        return False


def correr_nodo(nodo: c.Nodo, binario: Path) -> MundoNodo:
    mundo = MundoNodo(nodo)
    with socket.create_server(("127.0.0.1", 0)) as s, tempfile.TemporaryDirectory() as sd:
        s.settimeout(5)
        p = subprocess.Popen([str(binario), str(s.getsockname()[1]), sd],
                             stderr=subprocess.PIPE, text=True)
        try:
            try:
                conexion, _ = s.accept()
            except TimeoutError:
                raise RuntimeError(f"{binario} no se conecta al simulador. Vuelve a compilarlo "
                                   "con: pio run -e native (en PlataformIO/)") from None
            conexion.settimeout(ESPERA_S)
            puente.atender(conexion, mundo)
            _, err = p.communicate(timeout=ESPERA_S)
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate()
    if p.returncode:
        raise RuntimeError(f"el firmware terminó con código {p.returncode}: {err.strip()}")
    return mundo


def _comparar_estacion(cfg: dict, esc: dict, semilla: int, n: int, binario: Path) -> dict:
    ra, rb = red.Receptor(), red.Receptor()
    [a], [b] = (c.crear_nodos(cfg, esc, semilla, n, r) for r in (ra, rb))
    mundo = correr_nodo(a, binario)
    for _ in range(n):
        b.avanzar()
    b.canal.arriba = True
    b.estacion.vaciar()
    fw, py = ({x.clave: x for x in r.todas()} for r in (ra, rb))
    return {"lecturas_firmware": len(fw), "lecturas_python": len(py),
            "diferentes": sum(fw[k] != py.get(k) for k in fw),
            "sin_entregar_al_cierre": len(py.keys() - fw.keys()),
            "repetidas_descartadas": mundo.publicados - len(fw),
            "paquetes_lora": len(mundo.paquetes),
            "rechazados": sum(e.tipo == "mensaje_rechazado" for e in a.eventos),
            "eventos_firmware": len(a.eventos), "eventos_python": len(b.eventos)}


def comparar(escenario: str, semilla: int, dias: float, binario: Path = BINARIO) -> dict:
    """Mismo ambiente para el firmware y para Python; cuenta las diferencias."""
    if not binario.is_file():
        raise FileNotFoundError(
            f"no existe {binario}. Compílalo con: pio run -e native (en PlataformIO/)")
    _, esc = c.variantes(c.cargar_escenario(escenario))[0]
    n = max(1, int(dias * 86400 / c.PASO_S))
    cfg = c.cargar_config(esc.get("cambios"))
    ids = esc.get("estaciones") or [s["id"] for s in cfg["sitios"]["sitios"]]
    k = len(ids)
    with ProcessPoolExecutor(min(k, os.cpu_count() or 1)) as p:
        partes = p.map(_comparar_estacion, [cfg] * k,
                       [esc | {"estaciones": [e]} for e in ids], [semilla] * k, [n] * k,
                       [binario] * k)
        return {"v": VERSION, "origen": ORIGEN, "aviso": "Datos simulados",
                "escenario": escenario, "semilla": semilla, "dias": dias,
                "estaciones": dict(zip(ids, partes))}


def informar(r: dict, salida: Path) -> int:
    salida.mkdir(parents=True, exist_ok=True)
    c.escribir_json(salida / "firmware.json", r)
    print(f"Datos simulados. Firmware nativo frente a Python: {r['escenario']}, "
          f"semilla {r['semilla']}, {r['dias']:g} días\n")
    print(f"{'Estación':9s} {'Firmware':>9s} {'Python':>9s} {'Diferentes':>11s} {'Rechazados':>11s}")
    for e, x in r["estaciones"].items():
        print(f"{e:9s} {x['lecturas_firmware']:9d} {x['lecturas_python']:9d} "
              f"{x['diferentes']:11d} {x['rechazados']:11d}")
    mal = any(x["diferentes"] or x["rechazados"] for x in r["estaciones"].values())
    print("\nHay diferencias." if mal else "\nSin diferencias.")
    return int(mal)

"""Enlace, cola persistente en microSD, receptor y tiempo en aire de LoRa."""
from __future__ import annotations

import json
import math
import sqlite3
import struct
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import numpy as np

from contracts import (ORIGEN, SENSOR_DE, UNIDADES, VERSION, Lectura, rng, tema_mqtt,
                       validar_lectura)

# ------------------------------------------------------------------ enlace


def disponibilidad(cfg: dict, semilla: int, idx: int, n: int, paso_s: float,
                   cortes: Iterable[tuple[float, float]] = ()) -> np.ndarray:
    """True donde hay enlace. `cortes` añade tramos (hora de inicio, horas)."""
    g = rng(semilla, idx, "cortes")
    arriba = np.ones(n, bool)
    por_paso = cfg["cortes_por_dia"] * paso_s / 86400
    for ini in np.flatnonzero(g.random(n) < por_paso):
        dur = g.exponential(cfg["corte_medio_h"]) * 3600
        arriba[ini:ini + max(1, math.ceil(dur / paso_s))] = False
    for ini_h, dur_h in cortes:
        a = int(ini_h * 3600 / paso_s)
        arriba[a:a + int(dur_h * 3600 / paso_s)] = False
    return arriba


class Canal:
    """Un intento de entrega puede perder el mensaje o perder su confirmación."""

    def __init__(self, cfg: dict, semilla: int, idx: int):
        self._cfg = cfg
        self._g = rng(semilla, idx, "canal")
        self.arriba = True

    def enviar(self, entregar: Callable[[], None]) -> bool:
        if not self.arriba:
            return False
        u = self._g.random()
        if u < self._cfg["perdida"]:
            return False
        entregar()
        return u >= self._cfg["perdida"] + self._cfg["perdida_confirmacion"]


# ----------------------------------------------------------- cola y receptor

_CAMPOS = "estacion, variable, ts, valor, bandera, confiable, semilla"
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS {tabla} (
    id INTEGER PRIMARY KEY,
    estacion TEXT NOT NULL, variable TEXT NOT NULL, ts TEXT NOT NULL,
    valor DOUBLE PRECISION NOT NULL, bandera INTEGER NOT NULL,
    confiable INTEGER NOT NULL, semilla INTEGER NOT NULL,
    origen TEXT NOT NULL DEFAULT 'sintetico' CHECK (origen = 'sintetico'),
    {extra}
    UNIQUE (estacion, ts, variable))
"""


def _fila(x: Lectura) -> tuple:
    return (x.estacion, x.variable, x.ts, x.valor, int(x.bandera), int(x.confiable), x.semilla)


def _lectura(f: tuple) -> Lectura:
    return Lectura(f[0], f[1], f[3], f[2], f[6], f[4], bool(f[5]))


class ColaSD:
    """Cola en microSD: se guarda antes de transmitir y se marca al confirmar."""

    def __init__(self, ruta: str | Path = ":memory:"):
        self._db = sqlite3.connect(str(ruta), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute(_ESQUEMA.format(
            tabla="cola", extra="entregada INTEGER NOT NULL DEFAULT 0,"))
        self._db.execute("CREATE INDEX IF NOT EXISTS pendientes ON cola (entregada, id)")

    def guardar(self, lecturas: list[Lectura]) -> None:
        with self._db:
            self._db.executemany(
                f"INSERT INTO cola ({_CAMPOS}) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT DO NOTHING", map(_fila, lecturas))

    def muestras_pendientes(self, limite: int) -> list[list[Lectura]]:
        """Lecturas sin confirmar, agrupadas por marca de tiempo y en orden."""
        filas = self._db.execute(
            f"SELECT {_CAMPOS} FROM cola WHERE entregada = 0 ORDER BY id LIMIT ?",
            (limite * len(UNIDADES),)).fetchall()
        grupos: dict[str, list[Lectura]] = {}
        for f in filas:
            grupos.setdefault(f[2], []).append(_lectura(f))
        return list(grupos.values())[:limite]

    def confirmar(self, estacion: str, marcas: list[str]) -> None:
        with self._db:
            self._db.executemany(
                "UPDATE cola SET entregada = 1 WHERE estacion = ? AND ts = ?",
                [(estacion, ts) for ts in marcas])

    def pendientes(self) -> int:
        return self._db.execute(
            "SELECT COUNT(DISTINCT ts) FROM cola WHERE entregada = 0").fetchone()[0]

    def total(self) -> int:
        return self._db.execute("SELECT COUNT(DISTINCT ts) FROM cola").fetchone()[0]

    def cerrar(self) -> None:
        self._db.close()


class Receptor:
    """Servidor central. La clave única descarta los reenvíos repetidos."""

    def __init__(self, ruta: str | Path = ":memory:"):
        self._db = sqlite3.connect(str(ruta), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=OFF")
        self._db.execute(_ESQUEMA.format(tabla="lecturas", extra=""))
        self.repetidas = 0

    def recibir(self, lecturas: list[Lectura]) -> None:
        with self._db:
            for x in lecturas:
                c = self._db.execute(
                    f"INSERT INTO lecturas ({_CAMPOS}) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT DO NOTHING", _fila(x))
                self.repetidas += c.rowcount == 0

    def recibir_json(self, texto: str | bytes) -> Lectura:
        """Entrada desde fuera del proceso: se valida contra el contrato."""
        x = validar_lectura(json.loads(texto))
        self.recibir([x])
        return x

    def marcar(self, estacion: str, variable: str, banderas: dict[str, int]) -> None:
        with self._db:
            self._db.executemany(
                "UPDATE lecturas SET bandera = ? WHERE estacion = ? AND variable = ? AND ts = ?",
                [(int(b), estacion, variable, ts) for ts, b in banderas.items()])

    def serie(self, estacion: str, variable: str) -> list[Lectura]:
        return [_lectura(f) for f in self._db.execute(
            f"SELECT {_CAMPOS} FROM lecturas WHERE estacion = ? AND variable = ? ORDER BY ts",
            (estacion, variable))]

    def todas(self) -> Iterator[Lectura]:
        for f in self._db.execute(
                f"SELECT {_CAMPOS} FROM lecturas ORDER BY estacion, ts, variable"):
            yield _lectura(f)

    def muestras(self, estacion: str) -> int:
        return self._db.execute("SELECT COUNT(DISTINCT ts) FROM lecturas WHERE estacion = ?",
                                (estacion,)).fetchone()[0]

    def cerrar(self) -> None:
        self._db.close()


COLUMNAS_CSV = ["v", "origen", "estacion", "sensor", "variable", "unidad", "valor", "ts",
                "bandera", "semilla", "confiable"]


def filas_csv(lecturas: Iterable[Lectura]) -> Iterator[str]:
    yield ",".join(COLUMNAS_CSV) + "\n"
    for x in lecturas:
        yield (f"{VERSION},{ORIGEN},{x.estacion},{SENSOR_DE[x.variable]},{x.variable},"
               f"{UNIDADES[x.variable]},{x.valor:.10g},{x.ts},{int(x.bandera)},{x.semilla},"
               f"{str(x.confiable).lower()}\n")


# -------------------------------------------------------------------- MQTT


class PublicadorMQTT:
    """Copia a un broker local. Opcional: exige paho-mqtt y Mosquitto."""

    def __init__(self, host: str = "127.0.0.1", puerto: int = 1883):
        import paho.mqtt.client as mqtt
        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._c.connect(host, puerto, keepalive=30)
        self._c.loop_start()

    def publicar(self, lecturas: list[Lectura]) -> None:
        for x in lecturas:
            self._c.publish(tema_mqtt(x.estacion, x.variable), json.dumps(x.a_dict()), qos=1)

    def cerrar(self) -> None:
        self._c.loop_stop()
        self._c.disconnect()


# -------------------------------------------------------------------- LoRa

# Marca 0x53 ('S', sintético), estación, época, y siete magnitudes a escala entera.
_LORA = struct.Struct(">BBIhHHHHHHB")


def codificar_lora(estacion: int, epoca: int, valores: dict[str, float], bandera: int = 0) -> bytes:
    def u16(v: float) -> int:
        return min(0xFFFF, max(0, round(v)))
    return _LORA.pack(0x53, estacion, epoca,
                      min(32767, max(-32768, round(valores["temperatura"] * 100))),
                      u16(valores["humedad"] * 100), u16(valores["presion"] * 10),
                      u16(valores["eco2"]), u16(valores["tvoc"]),
                      u16(valores["iluminancia"] / 2), u16(valores["lluvia"]), bandera)


def decodificar_lora(datos: bytes) -> dict:
    if len(datos) != _LORA.size or datos[0] != 0x53:
        raise ValueError("paquete LoRa no válido")
    _, est, epoca, t, h, p, co2, tvoc, lux, ao, b = _LORA.unpack(datos)
    return {"origen": ORIGEN, "estacion": est, "epoca": epoca, "temperatura": t / 100,
            "humedad": h / 100, "presion": p / 10, "eco2": co2, "tvoc": tvoc,
            "iluminancia": lux * 2, "lluvia": ao, "bandera": b}


def tiempo_en_aire_ms(n_bytes: int, sf: int, bw_hz: int = 125_000, cr: int = 1,
                      preambulo: int = 8, crc: bool = True, cabecera: bool = True) -> float:
    """Fórmula de Semtech (SX1276, sección 4.1.1.7)."""
    if not 7 <= sf <= 12:
        raise ValueError("SF debe estar entre 7 y 12")
    ts = 2 ** sf / bw_hz * 1000
    de = 1 if ts > 16 else 0
    num = 8 * n_bytes - 4 * sf + 28 + 16 * crc - 20 * (not cabecera)
    simbolos = 8 + max(math.ceil(num / (4 * (sf - 2 * de))) * (cr + 4), 0)
    return (preambulo + 4.25 + simbolos) * ts


BYTES_LORA = _LORA.size

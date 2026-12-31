"""Contratos compartidos. Es lo único que un servicio puede importar de fuera."""
from __future__ import annotations

import re
import zlib
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from typing import Protocol

import numpy as np

VERSION = 1
ORIGEN = "sintetico"
ZONA = timezone(timedelta(hours=-5))  # Perú, sin horario de verano

UNIDADES = {
    "temperatura": "C", "humedad": "%", "presion": "hPa", "eco2": "ppm",
    "tvoc": "ppb", "iluminancia": "lx", "lluvia": "adc",
}
SENSOR_DE = {
    "temperatura": "bme280", "humedad": "bme280", "presion": "bme280",
    "eco2": "ccs811", "tvoc": "ccs811", "iluminancia": "bh1750", "lluvia": "yl83",
}


class Bandera(IntEnum):
    VALIDO = 0
    RANGO = 1
    TASA = 2
    ATIPICO = 3
    PERSISTENCIA = 4


class ErrorContrato(ValueError):
    """El dato no cumple el contrato."""


class Nack(Exception):
    """El dispositivo I2C no reconoció la transacción."""


class ErrorADC(Exception):
    """El convertidor no pudo entregar una lectura válida."""


@dataclass(frozen=True, slots=True)
class Lectura:
    estacion: str
    variable: str
    valor: float
    ts: str
    semilla: int
    bandera: int = 0
    confiable: bool = True  # campo aditivo a v1, ver docs/DECISIONES.md

    @property
    def clave(self) -> tuple[str, str, str]:
        return (self.estacion, self.variable, self.ts)

    def a_dict(self) -> dict:
        return {"v": VERSION, "origen": ORIGEN, "estacion": self.estacion,
                "sensor": SENSOR_DE[self.variable], "variable": self.variable,
                "unidad": UNIDADES[self.variable], "valor": self.valor, "ts": self.ts,
                "bandera": int(self.bandera), "semilla": self.semilla,
                "confiable": self.confiable}


@dataclass(frozen=True, slots=True)
class Evento:
    estacion: str
    tipo: str
    detalle: str
    ts: str

    def a_dict(self) -> dict:
        return {"v": VERSION, "origen": ORIGEN, **asdict(self)}


_ESTACION = re.compile(r"[A-Za-z0-9_-]{1,16}")


def validar_lectura(d: object) -> Lectura:
    """Valida un mensaje que llega de fuera (MQTT, firmware) y lo convierte."""
    if not isinstance(d, dict):
        raise ErrorContrato("la lectura debe ser un objeto")
    obligatorios = {"v", "origen", "estacion", "sensor", "variable", "unidad",
                    "valor", "ts", "bandera", "semilla"}
    if faltan := obligatorios - d.keys():
        raise ErrorContrato(f"faltan campos: {sorted(faltan)}")
    if sobran := d.keys() - obligatorios - {"confiable"}:
        raise ErrorContrato(f"campos desconocidos: {sorted(sobran)}")
    if d["v"] != VERSION:
        raise ErrorContrato("versión no admitida")
    if d["origen"] != ORIGEN:
        raise ErrorContrato("el simulador solo admite origen sintético")
    var = d["variable"]
    if not isinstance(var, str) or var not in UNIDADES:
        raise ErrorContrato("variable desconocida")
    if d["unidad"] != UNIDADES[var] or d["sensor"] != SENSOR_DE[var]:
        raise ErrorContrato("unidad o sensor no corresponden a la variable")
    if not isinstance(d["estacion"], str) or not _ESTACION.fullmatch(d["estacion"]):
        raise ErrorContrato("estación no válida")
    valor = d["valor"]
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not np.isfinite(valor):
        raise ErrorContrato("valor no numérico")
    for campo in ("bandera", "semilla"):
        if isinstance(d[campo], bool) or not isinstance(d[campo], int):
            raise ErrorContrato(f"{campo} debe ser entero")
    if d["bandera"] not in range(5):
        raise ErrorContrato("bandera fuera de 0 a 4")
    if not isinstance(d.get("confiable", True), bool):
        raise ErrorContrato("confiable debe ser booleano")
    try:
        if datetime.fromisoformat(d["ts"]).tzinfo is None:
            raise ValueError
    except (TypeError, ValueError):
        raise ErrorContrato("ts debe ser ISO 8601 con zona horaria") from None
    return Lectura(d["estacion"], var, float(valor), d["ts"], d["semilla"],
                   d["bandera"], d.get("confiable", True))


def tema_mqtt(estacion: str, variable: str) -> str:
    return f"pic/sim/{estacion}/{variable}"


def iso(epoca: float) -> str:
    return datetime.fromtimestamp(epoca, ZONA).isoformat(timespec="seconds")


def rng(semilla: int, indice: int, flujo: str) -> np.random.Generator:
    """Un generador por estación y magnitud: añadir uno no altera a los demás."""
    return np.random.default_rng([semilla, indice, zlib.crc32(flujo.encode())])


class Reloj:
    """Tiempo virtual en segundos. Nada en el simulador consulta la hora real."""

    def __init__(self, t: float = 0.0):
        self.t = float(t)

    def ahora(self) -> float:
        return self.t

    def esperar(self, segundos: float) -> None:
        self.t += segundos

    def fijar(self, t: float) -> None:
        self.t = float(t)


class Dispositivo(Protocol):
    direccion: int

    def escribir(self, datos: bytes) -> None: ...
    def leer(self, n: int) -> bytes: ...


class Bus(Protocol):
    def escribir(self, direccion: int, datos: bytes) -> None: ...
    def leer(self, direccion: int, n: int) -> bytes: ...

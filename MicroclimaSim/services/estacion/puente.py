"""Puente TCP: sirve el hardware virtual al firmware compilado para PC.

Protocolo de texto, una orden y una respuesta por línea. `W 76 d0` escribe en el bus,
`R 76 1` lee. Ver ../PlataformIO/src/native/main.cpp para el otro extremo.
"""
from __future__ import annotations

import socket
from typing import Protocol

from contracts import ErrorADC, Nack

MAX_LINEA = 4096


class Mundo(Protocol):
    def hola(self) -> str: ...
    def escribir(self, direccion: int, datos: bytes) -> None: ...
    def leer(self, direccion: int, n: int) -> bytes: ...
    def gpio(self, pin: int, nivel: bool) -> None: ...
    def analogico(self, pin: int) -> int: ...
    def esperar(self, segundos: float) -> None: ...
    def epoca(self) -> int: ...
    def conectar(self, activo: bool) -> bool: ...
    def publicar(self, tema: str, mensaje: str) -> bool: ...
    def lora(self, datos: bytes) -> None: ...
    def evento(self, tipo: str, detalle: str) -> None: ...
    def dormir(self) -> bool: ...


def ejecutar(mundo: Mundo, linea: str) -> str:
    """Atiende una orden. Una orden mal formada es un error del firmware, no se tapa."""
    op, _, resto = linea.partition(" ")
    match op:
        case "HOLA":
            if resto != "1":
                raise ValueError("versión de protocolo no admitida")
            return f"OK {mundo.hola()}"
        case "W":
            d, _, h = resto.partition(" ")
            try:
                mundo.escribir(int(d, 16), bytes.fromhex(h))
            except Nack:
                return "NACK"
            return "OK"
        case "R":
            d, n = resto.split()
            try:
                return f"OK {mundo.leer(int(d, 16), int(n)).hex()}"
            except Nack:
                return "NACK"
        case "G":
            pin, v = resto.split()
            mundo.gpio(int(pin), v == "1")
            return "OK"
        case "A":
            try:
                return f"OK {mundo.analogico(int(resto))}"
            except ErrorADC:
                return "ERR"
        case "T":
            mundo.esperar(int(resto) / 1e6)
            return "OK"
        case "E":
            return f"OK {mundo.epoca()}"
        case "C":
            return "OK" if mundo.conectar(resto == "1") else "ERR"
        case "P":
            tema, _, mensaje = resto.partition(" ")
            return "OK" if mundo.publicar(tema, mensaje) else "ERR"
        case "L":
            mundo.lora(bytes.fromhex(resto))
            return "OK"
        case "V":
            tipo, _, detalle = resto.partition(" ")
            mundo.evento(tipo, detalle)
            return "OK"
        case "S":
            return "OK" if mundo.dormir() else "FIN"
    raise ValueError(f"orden desconocida: {linea[:40]!r}")


def atender(conexion: socket.socket, mundo: Mundo) -> None:
    """Atiende a un firmware hasta que cierre la conexión."""
    conexion.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    with conexion, conexion.makefile("rb") as entrada:
        while linea := entrada.readline(MAX_LINEA):
            if not linea.endswith(b"\n"):
                raise ValueError("línea incompleta o demasiado larga")
            conexion.sendall((ejecutar(mundo, linea.decode("utf-8").rstrip("\r\n"))
                              + "\n").encode())

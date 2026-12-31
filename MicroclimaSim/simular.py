"""Punto de entrada. Todo lo que produce es sintético."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import composicion


def _semilla(texto: str) -> int:
    v = int(texto)
    if not 0 <= v < 2 ** 31:
        raise argparse.ArgumentTypeError("la semilla va de 0 a 2147483647")
    return v


def _dias(texto: str) -> float:
    v = float(texto)
    if not 0 < v <= 366:
        raise argparse.ArgumentTypeError("los días van de más de 0 a 366")
    return v


def argumentos() -> argparse.Namespace:
    a = argparse.ArgumentParser(description="Simulador de la estación microclimática. Datos simulados.")
    a.add_argument("--escenario", default="base", choices=composicion.lista_escenarios())
    a.add_argument("--semilla", type=_semilla, default=2026)
    a.add_argument("--dias", type=_dias, help="por defecto, los del escenario")
    a.add_argument("--salida", type=Path, default=Path("resultados"))
    a.add_argument("--panel", action="store_true", help="abre el panel web local")
    a.add_argument("--puerto", type=int, default=8000)
    a.add_argument("--mqtt", metavar="HOST[:PUERTO]", help="copia los datos a un broker local")
    a.add_argument("--firmware", action="store_true",
                   help="corre el firmware nativo y lo compara con los drivers de Python")
    return a.parse_args()


def main() -> int:
    a = argumentos()
    if a.panel:
        from services.panel.servidor import servir
        from vivo import Motor
        servir(Motor(a.escenario, a.semilla), a.puerto)
        return 0
    if a.firmware:
        import firmware
        r = firmware.comparar(a.escenario, a.semilla, a.dias or 2)
        return firmware.informar(r, a.salida)
    return composicion.correr_e_informar(a.escenario, a.semilla, a.dias, a.salida, a.mqtt)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as e:
        sys.exit(f"error: {e}")

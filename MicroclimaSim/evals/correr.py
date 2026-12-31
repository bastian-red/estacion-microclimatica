"""Evaluaciones de la sección 8 con réplicas. Los umbrales viven en cada servicio.

    python -m evals.correr --replicas 30
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import composicion

RAIZ = Path(__file__).resolve().parent.parent
SEMILLA_INICIAL = 2026


def umbrales() -> list[dict]:
    """Une los umbrales de services/*/evals/umbrales.json."""
    salida = []
    for ruta in sorted(RAIZ.glob("services/*/evals/umbrales.json")):
        salida += json.loads(ruta.read_text("utf-8"))
    return salida


def _registros(semilla: int) -> dict:
    """Corrida corta por registros, bus, cola y reenvío, con un corte forzado."""
    esc = composicion.cargar_escenario("base")
    esc["montaje"] = {"cortes": [[12, 10]]}
    r = composicion.correr_variante(esc, semilla, dias=2, paralelo=False)
    return {"entrega_tras_reenvio": r["metricas"]["entrega_tras_reenvio"]}


def _una(semilla: int) -> dict:
    return composicion.replica(semilla) | _registros(semilla)


def evaluar(replicas: int) -> tuple[list[dict], bool]:
    semillas = range(SEMILLA_INICIAL, SEMILLA_INICIAL + replicas)
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 2)) as p:
        filas = list(p.map(_una, semillas))
    tabla = []
    for u in umbrales():
        v = [f[u["metrica"]] for f in filas]
        media = sum(v) / len(v)
        tabla.append(u | {"media": media, "min_obs": min(v), "max_obs": max(v),
                          "ok": u["min"] <= media <= u["max"]})
    return tabla, all(t["ok"] for t in tabla)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--replicas", type=int, default=30)
    a.add_argument("--salida", type=Path, help="guarda la tabla en JSON")
    args = a.parse_args()
    if args.replicas < 1:
        a.error("--replicas debe ser al menos 1")
    tabla, ok = evaluar(args.replicas)
    print(f"Datos simulados. {args.replicas} réplicas, semillas {SEMILLA_INICIAL} a "
          f"{SEMILLA_INICIAL + args.replicas - 1}. Se acepta según la media.\n")
    print(f"{'Métrica':44s} {'Media':>9s} {'Mín.':>9s} {'Máx.':>9s}  {'Se acepta':>16s}  ")
    for t in tabla:
        rango = f"{t['min']:g} a {t['max']:g}"
        print(f"{t['nombre']:44s} {t['media']:9.4f} {t['min_obs']:9.4f} {t['max_obs']:9.4f}  "
              f"{rango:>16s}  {'CUMPLE' if t['ok'] else 'FALLA'}")
    if args.salida:
        composicion.escribir_json(args.salida, {"origen": "sintetico", "replicas": args.replicas,
                                                "tabla": tabla, "cumple": ok})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

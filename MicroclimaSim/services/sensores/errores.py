"""Error instrumental y fallas inyectadas, sobre series completas."""
from __future__ import annotations

import numpy as np

from contracts import rng


def aplicar_error(verdad: dict[str, np.ndarray], cfg: dict, semilla: int, idx: int,
                  t: np.ndarray) -> dict[str, np.ndarray]:
    """Convierte la verdad en lo que mediría cada sensor sin calibrar."""
    n = len(t)
    salida = {}
    for var in ("temperatura", "humedad", "presion"):
        e = cfg["error"][var]
        g = rng(semilla, idx, f"error_{var}")
        sesgo = g.choice([-1.0, 1.0]) * g.uniform(e["sesgo_min"], e["sesgo_max"])
        ganancia = g.normal(0, e["ganancia_sd"])
        x = verdad[var]
        salida[var] = x + sesgo + ganancia * (x - e["centro"]) + g.normal(0, e["ruido_sd"], n)
    salida["humedad"] = np.clip(salida["humedad"], 0, 100)

    g = rng(semilla, idx, "error_iluminancia")
    e = cfg["error"]["iluminancia"]
    salida["iluminancia"] = np.maximum(
        0, verdad["iluminancia"] * (1 + g.normal(0, e["ganancia_sd"])))

    g = rng(semilla, idx, "error_eco2")
    e = cfg["error"]["eco2"]
    dias = (t - t[0]) / 86400
    co2 = verdad["co2"] + e["deriva_ppm_dia"] * dias + g.normal(0, e["ruido_sd"], n)
    salida["eco2"] = np.clip(co2, 400, 29206)
    salida["tvoc"] = np.clip((co2 - 400) * e["tvoc_por_ppm"], 0, 32768)
    salida["humedo"] = verdad["humedo"].copy()
    return salida


def inyectar(serie: np.ndarray, cfg: dict, semilla: int, idx: int,
             paso_s: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Añade picos y tramos congelados. Devuelve la serie y las dos máscaras de verdad."""
    g = rng(semilla, idx, "fallas")
    x = serie.copy()
    n = len(x)
    pico = g.random(n) < cfg["pico_prob"]
    pico[:3] = pico[-3:] = False
    m = int(pico.sum())
    x[pico] += g.choice([-1.0, 1.0], m) * g.uniform(cfg["pico_min"], cfg["pico_max"], m)

    congelado = np.zeros(n, bool)
    largo = int(cfg["congelado_h"] * 3600 / paso_s)
    for _ in range(cfg["congelado_n"]):
        if n <= largo + 2:
            break
        a = int(g.integers(1, n - largo))
        # La primera lectura del tramo es buena; el sensor la repite después.
        x[a:a + largo] = serie[a]
        congelado[a:a + largo] = True
        pico[a:a + largo] = False
    return x, pico, congelado


def saturada(lux: np.ndarray, mtreg: int) -> np.ndarray:
    return np.round(lux * 1.2 * mtreg / 69) >= 65535

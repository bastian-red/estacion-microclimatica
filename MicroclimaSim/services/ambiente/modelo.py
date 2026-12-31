"""Verdad ambiental sintética: lo que un instrumento perfecto mediría en cada sitio."""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from contracts import ZONA, rng


def ar1(g: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    """Ruido autocorrelacionado de desviación estacionaria `sd`."""
    e = g.normal(0, sd * math.sqrt(1 - phi * phi), n)
    x = float(g.normal(0, sd))
    salida = []
    for v in e.tolist():
        x = phi * x + v
        salida.append(x)
    return np.array(salida)


def coseno_cenital(t: np.ndarray, lat: float, lon: float) -> np.ndarray:
    """Altura solar por declinación, ecuación del tiempo y longitud."""
    local = t + ZONA.utcoffset(None).total_seconds()
    dia_anio = np.array([datetime.fromtimestamp(x, ZONA).timetuple().tm_yday
                         for x in t[[0]]])[0] + (local - local[0] + local[0] % 86400) // 86400
    hora = local % 86400 / 3600
    b = 2 * np.pi * (dia_anio - 81) / 364
    eot = 9.87 * np.sin(2 * b) - 7.53 * np.cos(b) - 1.5 * np.sin(b)
    solar = hora + (4 * (lon + 75) + eot) / 60
    dec = np.radians(23.45) * np.sin(2 * np.pi * (284 + dia_anio) / 365)
    f = math.radians(lat)
    return (math.sin(f) * np.sin(dec)
            + math.cos(f) * np.cos(dec) * np.cos(np.radians(15 * (solar - 12))))


def haurwitz(cosz: np.ndarray) -> np.ndarray:
    c = np.maximum(cosz, 1e-6)
    return np.where(cosz > 0, 1098 * c * np.exp(-0.057 / c), 0.0)


def generar(clima: dict, sitio: dict, mes: str, semilla: int, idx: int,
            inicio: float, n: int, paso_s: float) -> dict[str, np.ndarray]:
    m = clima["meses"][mes]
    t = inicio + np.arange(n) * paso_s
    segundos = (t + ZONA.utcoffset(None).total_seconds()) % 86400
    h = segundos / 3600
    dias = (t - inicio) / 86400

    # Temperatura: máximo a las 14:00. La anomalía se interpola para no saltar a medianoche.
    media = (m["t_min"] + m["t_max"]) / 2 + sitio["delta_t"]
    amplitud = (m["t_max"] - m["t_min"]) / 2
    g = rng(semilla, idx, "temperatura")
    anomalias = g.normal(0, clima["anomalia_sd"], int(dias[-1]) + 2)
    temp = (media + amplitud * np.cos(2 * np.pi * (h - 14) / 24)
            + np.interp(dias, np.arange(len(anomalias)), anomalias)
            + ar1(g, n, clima["t_phi"], clima["t_sd"]))

    hum = np.clip(m["hr"] - clima["hr_por_grado"] * (temp - media)
                  + ar1(rng(semilla, idx, "humedad"), n, clima["hr_phi"], clima["hr_sd"]), 20, 100)
    pres = (1013.25 * (1 - 2.25577e-5 * sitio["altitud_m"]) ** 5.25588
            + clima["p_marea_hpa"] * np.cos(2 * np.pi * (h - 10) / 12)
            + ar1(rng(semilla, idx, "presion"), n, clima["p_phi"], clima["p_sd"]))

    nubes = np.clip(m["nubosidad"] + ar1(rng(semilla, idx, "nubes"), n, clima["nubes_phi"],
                                         clima["nubes_sd"]), 0, 1)
    if m["nubosidad"] == 0:
        nubes = np.zeros(n)
    despejado = haurwitz(coseno_cenital(t, clima["latitud"], clima["longitud"]))
    rad = despejado * (1 - 0.75 * nubes ** 3.4) * (1 - sitio["sombra"])

    trafico = sum(np.exp(-0.5 * ((h - c) / clima["trafico_ancho_h"]) ** 2)
                  for c in (7.5, 18.5))
    co2 = np.maximum(400, clima["co2_base"] + sitio["trafico_ppm"] * trafico
                     + ar1(rng(semilla, idx, "co2"), n, clima["co2_phi"], clima["co2_sd"]))

    # Lluvia: la placa queda mojada y se seca con constante tau.
    g = rng(semilla, idx, "lluvia")
    llueve = np.zeros(n, bool)
    for ini in np.flatnonzero(g.random(n) < m["lluvia_por_dia"] * paso_s / 86400):
        dur = g.exponential(clima["lluvia_dur_h"]) * 3600
        llueve[ini:ini + max(1, int(dur / paso_s))] = True
    humedo = np.zeros(n)
    baja = math.exp(-paso_s / (clima["secado_min"] * 60))
    w = 0.0
    for i in range(n):
        w = 1.0 if llueve[i] else w * baja
        humedo[i] = w

    return {"t": t, "temperatura": temp, "humedad": hum, "presion": pres,
            "radiacion": rad, "iluminancia": rad * clima["lux_por_wm2"], "co2": co2,
            "llueve": llueve, "humedo": humedo}

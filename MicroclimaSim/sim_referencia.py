"""Modelo de referencia RECONSTRUIDO de la estación microclimática. Datos sintéticos.

El `sim_referencia.py` original no estaba disponible. Este archivo se escribió desde
la sección 6 de la especificación y sus parámetros libres se ajustaron a la tabla de la
sección 8. Por eso sirve para comprobar que los servicios calculan lo mismo, pero que
cumpla la tabla NO es una verificación independiente de las cifras del informe.

No importa nada del proyecto: lleva sus propias constantes a propósito.

    python sim_referencia.py [réplicas]
"""
from __future__ import annotations

import math
import sys
import zlib

import numpy as np

PASO = 300.0
DIAS = 30
N = int(DIAS * 86400 / PASO)
DIA_ANIO_INICIAL = 32  # 1 de febrero
T_MIN, T_MAX, HR = 19.7, 26.2, 84.0
# delta_t, altitud, sombra
SITIOS = [(0.8, 34, 0.10), (0.3, 40, 0.05), (-0.6, 5, 0.0), (-0.2, 60, 0.45)]
METRICAS = ["rmse_sin_calibrar", "rmse_calibrada", "picos_detectados", "congelado_3",
            "congelado_4", "falsos", "saturadas_69", "saturadas_31", "entrega_directa",
            "autonomia_h"]


def gen(semilla, i, flujo):
    return np.random.default_rng([semilla, i, zlib.crc32(flujo.encode())])


def autocorrelado(g, phi, sd):
    e = g.normal(0, sd * math.sqrt(1 - phi ** 2), N)
    x = g.normal(0, sd)
    y = np.empty(N)
    for k in range(N):
        x = phi * x + e[k]
        y[k] = x
    return y


def temperatura(semilla, i):
    h = np.arange(N) * PASO / 3600
    g = gen(semilla, i, "temperatura")
    anom = g.normal(0, 0.7, int((N - 1) * PASO / 86400) + 2)
    return ((T_MIN + T_MAX) / 2 + SITIOS[i][0]
            + (T_MAX - T_MIN) / 2 * np.cos(2 * np.pi * (h % 24 - 14) / 24)
            + np.interp(h / 24, np.arange(len(anom)), anom)
            + autocorrelado(g, 0.98, 0.2))


def iluminancia(semilla, i):
    s = np.arange(N) * PASO
    d = DIA_ANIO_INICIAL + s // 86400
    b = 2 * np.pi * (d - 81) / 364
    solar = (s % 86400) / 3600 + (4 * (-79.03 + 75) + 9.87 * np.sin(2 * b)
                                 - 7.53 * np.cos(b) - 1.5 * np.sin(b)) / 60
    dec = np.radians(23.45) * np.sin(2 * np.pi * (284 + d) / 365)
    lat = np.radians(-8.11)
    cz = (np.sin(lat) * np.sin(dec)
          + np.cos(lat) * np.cos(dec) * np.cos(np.radians(15 * (solar - 12))))
    dia = cz > 0
    ghi = np.zeros(N)
    ghi[dia] = 1098 * cz[dia] * np.exp(-0.057 / cz[dia])
    nubes = np.clip(0.83 + autocorrelado(gen(semilla, i, "nubes"), 0.98, 0.30), 0, 1)
    return 110 * ghi * (1 - 0.75 * nubes ** 3.4) * (1 - SITIOS[i][2])


def medir_temperatura(semilla, i, verdad):
    g = gen(semilla, i, "error_temperatura")
    sesgo = g.choice([-1.0, 1.0]) * g.uniform(0.45, 1.0)
    ganancia = g.normal(0, 0.02)
    x = verdad + sesgo + ganancia * (verdad - 22.0) + g.normal(0, 0.105, N)
    limpia = x.copy()
    g = gen(semilla, i, "fallas")
    pico = g.random(N) < 0.002
    pico[:3] = pico[-3:] = False
    m = pico.sum()
    x[pico] += g.choice([-1.0, 1.0], m) * g.uniform(3.0, 8.0, m)
    largo = int(6 * 3600 / PASO)
    a = int(g.integers(1, N - largo))
    congelado = np.zeros(N, bool)
    congelado[a:a + largo] = True
    x[congelado] = limpia[a]
    pico[congelado] = False
    return np.round(x, 2), pico, congelado


def control(x, cuatro):
    """Rango, tasa, atípico y, con `cuatro`, persistencia. True si se marca."""
    malo = (x < 0) | (x > 45)
    tasa = np.zeros(N, bool)
    ultimo, rechazos = x[0], 0
    for k in range(1, N):
        if abs(x[k] - ultimo) > 2.0 and rechazos < 3:
            tasa[k] = True
            rechazos += 1
        else:
            ultimo, rechazos = x[k], 0
    p = np.pad(x, 3, mode="edge")
    v = np.stack([p[j:j + N] for j in range(7)])
    med = np.median(v, axis=0)
    mad = np.median(np.abs(v - med), axis=0)
    malo |= tasa | (np.abs(x - med) > np.maximum(5 * 1.4826 * mad, 1.5))
    if cuatro:
        k = 0
        while k < N:
            j = k
            while j + 1 < N and x[j + 1] == x[k]:
                j += 1
            if j - k + 1 >= 12:
                malo[k:j + 1] = True
            k = j + 1
    return malo


def entrega_directa(semilla, i):
    g = gen(semilla, i, "cortes")
    arriba = np.ones(N, bool)
    for a in np.flatnonzero(g.random(N) < 0.2 * PASO / 86400):
        arriba[a:a + max(1, math.ceil(g.exponential(7.5) * 3600 / PASO))] = False
    return arriba & (gen(semilla, i, "canal").random(N) >= 0.012)


def autonomia():
    ma = 26.0 + 0.2 + (80 * 3.5 + 120 * 1.5) / PASO
    carga, pasos = 1.0, 0
    while True:
        carga -= ma * PASO / 3600 / 3400
        if carga <= 0.2 + 1e-12:
            return pasos * PASO / 3600
        pasos += 1


def replica(semilla):
    """Métricas de una réplica con las cuatro estaciones juntas."""
    e2_sin, e2_cal, picos, c3, c4, falsos, s69, s31, ent = ([] for _ in range(9))
    for i in range(4):
        verdad = temperatura(semilla, i)
        x, pico, cong = medir_temperatura(semilla, i, verdad)
        m3, m4 = control(x, False), control(x, True)
        buenos = ~pico & ~cong
        cal = np.arange(N) < int(7 * 86400 / PASO)
        ajuste = cal & ~m4
        patron = verdad + gen(semilla, i, "patron").normal(0, 0.05, N)
        b, a = np.polyfit(x[ajuste], patron[ajuste], 1)
        fuera = ~cal & ~m4
        e2_sin.append((x - verdad)[fuera] ** 2)
        e2_cal.append((a + b * x - verdad)[fuera] ** 2)
        picos.append(m4[pico])
        c3.append(m3[cong])
        c4.append(m4[cong])
        falsos.append(m4[buenos])
        lux = iluminancia(semilla, i)
        medida = lux * (1 + gen(semilla, i, "error_iluminancia").normal(0, 0.09))
        dia = lux > 0
        s69.append(np.round(medida * 1.2 * 69 / 69)[dia] >= 65535)
        s31.append(np.round(medida * 1.2 * 31 / 69)[dia] >= 65535)
        ent.append(entrega_directa(semilla, i))
    pct = [100 * float(np.concatenate(v).mean()) for v in (picos, c3, c4, falsos, s69, s31, ent)]
    return dict(zip(METRICAS, [math.sqrt(np.concatenate(e2_sin).mean()),
                               math.sqrt(np.concatenate(e2_cal).mean()), *pct, autonomia()]))


if __name__ == "__main__":
    total = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    filas = [replica(2026 + k) for k in range(total)]
    print(f"Datos simulados. Modelo reconstruido, {total} réplicas.")
    for clave in METRICAS:
        v = [f[clave] for f in filas]
        print(f"{clave:20s} {np.mean(v):9.4f}  (min {min(v):.4f}, max {max(v):.4f})")

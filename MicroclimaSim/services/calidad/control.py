"""Control de calidad en cuatro pruebas y calibración lineal.

Las pruebas marcan, nunca borran. Si un dato falla varias, queda la primera.
"""
from __future__ import annotations

import numpy as np

from contracts import Bandera


def _tasa(x: np.ndarray, limite: float) -> np.ndarray:
    """Compara con el último dato aceptado, para no culpar al que sigue a un pico."""
    malo = np.zeros(len(x), bool)
    seguidos_max = 3  # tras tres saltos seguidos se acepta el nivel nuevo
    for i in np.flatnonzero(np.abs(np.diff(x)) > limite) + 1:
        i = int(i)
        while i < len(x) and not malo[i]:
            j = i - 1
            while j >= 0 and malo[j]:
                j -= 1
            if j < 0 or i - j > seguidos_max or abs(x[i] - x[j]) <= limite:
                break
            malo[i] = True
            i += 1
    return malo


def _atipico(x: np.ndarray, ventana: int, k: float, piso: float) -> np.ndarray:
    """Filtro de Hampel con mediana móvil centrada."""
    m = ventana // 2
    v = np.lib.stride_tricks.sliding_window_view(np.pad(x, m, mode="edge"), ventana)
    med = np.median(v, axis=1)
    mad = np.median(np.abs(v - med[:, None]), axis=1)
    return np.abs(x - med) > np.maximum(k * 1.4826 * mad, piso)


def _persistencia(x: np.ndarray, minimo: int) -> np.ndarray:
    """Marca todo el tramo cuando un valor se repite `minimo` veces o más."""
    cortes = np.flatnonzero(np.diff(x) != 0) + 1
    ini = np.r_[0, cortes]
    largo = np.diff(np.r_[ini, len(x)])
    return np.repeat(largo >= minimo, largo)


def evaluar(x: np.ndarray, cfg: dict, persistencia: bool = True) -> np.ndarray:
    b = np.zeros(len(x), np.int8)
    if len(x) == 0:
        return b
    pruebas = [(Bandera.RANGO, (x < cfg["min"]) | (x > cfg["max"]))]
    if cfg.get("tasa") is not None:
        pruebas.append((Bandera.TASA, _tasa(x, cfg["tasa"])))
    if cfg.get("atipico_piso") is not None:
        pruebas.append((Bandera.ATIPICO, _atipico(x, cfg["ventana"], cfg["k"],
                                                  cfg["atipico_piso"])))
    if persistencia and cfg.get("repetidos") is not None:
        pruebas.append((Bandera.PERSISTENCIA, _persistencia(x, cfg["repetidos"])))
    for codigo, malo in pruebas:
        b[malo & (b == 0)] = codigo
    return b


class ControlEnLinea:
    """Versión causal que corre en la estación: rango, tasa y persistencia.

    No ve el futuro, así que el servidor repite el control con la serie completa.
    """

    def __init__(self, cfg: dict[str, dict]):
        self._cfg = cfg
        self._bueno: dict[str, float] = {}
        self._saltos: dict[str, int] = {}
        self._previo: dict[str, float] = {}
        self._iguales: dict[str, int] = {}

    def __call__(self, variable: str, valor: float) -> int:
        c = self._cfg.get(variable)
        if c is None:
            return Bandera.VALIDO
        self._iguales[variable] = (self._iguales.get(variable, 0) + 1
                                   if self._previo.get(variable) == valor else 1)
        self._previo[variable] = valor
        if not c["min"] <= valor <= c["max"]:
            return Bandera.RANGO
        bueno = self._bueno.get(variable)
        if (c.get("tasa") is not None and bueno is not None
                and abs(valor - bueno) > c["tasa"] and self._saltos.get(variable, 0) < 3):
            self._saltos[variable] = self._saltos.get(variable, 0) + 1
            return Bandera.TASA
        self._saltos[variable] = 0
        self._bueno[variable] = valor
        if c.get("repetidos") is not None and self._iguales[variable] >= c["repetidos"]:
            return Bandera.PERSISTENCIA
        return Bandera.VALIDO


def ajustar(cruda: np.ndarray, patron: np.ndarray) -> tuple[float, float]:
    """Recta patrón = a + b * cruda, por mínimos cuadrados."""
    if len(cruda) < 10 or np.ptp(cruda) == 0:
        raise ValueError("datos insuficientes para calibrar")
    mx, my = cruda.mean(), patron.mean()
    b = float(((cruda - mx) * (patron - my)).sum() / ((cruda - mx) ** 2).sum())
    return float(my - b * mx), b

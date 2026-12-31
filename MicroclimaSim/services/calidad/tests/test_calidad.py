"""Control de calidad y calibración."""
import json
from pathlib import Path

import numpy as np
import pytest

from contracts import Bandera
from services.calidad.control import ControlEnLinea, ajustar, evaluar

LIMITES = json.loads((Path(__file__).resolve().parents[3] / "config" / "calidad.json")
                     .read_text("utf-8"))["limites"]
T = LIMITES["temperatura"]
pytestmark = pytest.mark.compuerta


def suave(n=200):
    return np.round(22 + 2 * np.sin(np.arange(n) / 30)
                    + np.random.default_rng(1).normal(0, 0.1, n), 2)


def test_serie_buena_no_se_marca():
    assert not evaluar(suave(), T).any()


def test_rango_y_pico_no_culpan_al_vecino():
    x = suave()
    x[50], x[100] = 80, x[100] + 5
    b = evaluar(x, T)
    assert b[50] == Bandera.RANGO and b[100] == Bandera.TASA
    assert np.flatnonzero(b).tolist() == [50, 100]


def test_atipico_por_debajo_de_la_tasa():
    x = suave()
    x[100] += 1.8
    b = evaluar(x, T | {"tasa": 5})
    assert np.flatnonzero(b).tolist() == [100] and b[100] == Bandera.ATIPICO


def test_congelado_solo_se_ve_con_la_cuarta_prueba():
    x = suave()
    x[60:132] = x[60]
    assert not evaluar(x, T, persistencia=False)[60:132].any()
    assert (evaluar(x, T)[60:132] == Bandera.PERSISTENCIA).all()


def test_un_cambio_de_nivel_real_se_acepta():
    x = suave()
    x[100:] += 5
    assert np.count_nonzero(evaluar(x, T)) <= 4


def test_serie_vacia_o_corta():
    assert len(evaluar(np.array([]), T)) == 0
    assert evaluar(np.array([22.0]), T).tolist() == [0]


def test_control_en_linea():
    c = ControlEnLinea(LIMITES)
    assert [c("temperatura", v) for v in (22, 28, 22.1, 60)] == [0, 2, 0, 1]
    assert [c("temperatura", 22.2) for _ in range(12)] == [0] * 11 + [4]
    assert c("presion", 1008.0) == 0  # cada variable lleva su propia historia


def test_ajuste_recupera_la_recta():
    x = np.linspace(15, 30, 50)
    a, b = ajustar(x, 1.5 + 0.9 * x)
    assert (a, b) == pytest.approx((1.5, 0.9))


@pytest.mark.parametrize("x", [np.ones(50), np.arange(5.0)])
def test_ajuste_rechaza_datos_insuficientes(x):
    with pytest.raises(ValueError):
        ajustar(x, x)

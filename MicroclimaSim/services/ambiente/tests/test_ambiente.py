"""Verdad ambiental."""
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from services.ambiente import modelo

CONFIG = Path(__file__).resolve().parents[3] / "config"
CLIMA = json.loads((CONFIG / "clima.json").read_text("utf-8"))
SITIOS = json.loads((CONFIG / "sitios.json").read_text("utf-8"))["sitios"]
pytestmark = pytest.mark.compuerta


def generar(mes="febrero", semilla=2026, idx=2, dias=30):
    inicio = datetime.fromisoformat(CLIMA["meses"][mes]["inicio"]).timestamp()
    return modelo.generar(CLIMA, SITIOS[idx], mes, semilla, idx, inicio, dias * 288, 300.0)


@pytest.mark.parametrize("mes", ["febrero", "agosto"])
def test_ciclo_diario_de_temperatura(mes):
    v, m = generar(mes), CLIMA["meses"][mes]
    perfil = v["temperatura"].reshape(-1, 288).mean(axis=0)
    assert abs(perfil.argmax() * 300 / 3600 - 14) < 1.5
    delta = SITIOS[2]["delta_t"]
    assert perfil.max() == pytest.approx(m["t_max"] + delta, abs=0.6)
    assert perfil.min() == pytest.approx(m["t_min"] + delta, abs=0.6)


def test_la_temperatura_no_salta_a_medianoche():
    assert np.abs(np.diff(generar()["temperatura"])).max() < 0.5


def test_humedad_baja_cuando_sube_la_temperatura():
    v = generar()
    assert np.corrcoef(v["temperatura"], v["humedad"])[0, 1] < -0.8
    assert v["humedad"].min() >= 20 and v["humedad"].max() <= 100


def test_radiacion_de_dia_y_nula_de_noche():
    v = generar()
    h = np.arange(len(v["t"])) % 288 / 12
    assert (v["radiacion"][(h < 5) | (h > 20)] == 0).all()
    assert v["radiacion"][(h > 11) & (h < 13)].min() > 0
    assert v["radiacion"].max() < 1100


def test_co2_con_picos_de_trafico():
    perfil = generar(idx=0)["co2"].reshape(-1, 288).mean(axis=0)
    assert abs(perfil[:144].argmax() / 12 - 7.5) < 1
    assert abs(perfil[144:].argmax() / 12 + 12 - 18.5) < 1


def test_misma_semilla_mismo_ambiente_y_otra_distinto():
    a, b, c = generar(), generar(), generar(semilla=2027)
    assert all(np.array_equal(a[k], b[k]) for k in a)
    assert not np.array_equal(a["temperatura"], c["temperatura"])

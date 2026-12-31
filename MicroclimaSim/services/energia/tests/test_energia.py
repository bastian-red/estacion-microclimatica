"""Balance de energía."""
import json
from pathlib import Path

import pytest

from services.energia.bateria import Bateria, autonomia_h, consumo_medio_ma

CFG = json.loads((Path(__file__).resolve().parents[3] / "config" / "energia.json").read_text("utf-8"))
pytestmark = pytest.mark.compuerta


def test_consumo_y_autonomia_del_diseno():
    ma = consumo_medio_ma(CFG, 300)
    assert ma == pytest.approx(28, abs=0.5)
    assert 95 <= autonomia_h(CFG, ma) <= 101


def test_el_ccs811_domina_el_consumo():
    ma = consumo_medio_ma(CFG, 300, 1)
    assert CFG["consumo"]["ccs811_modo_ma"]["1"] / ma > 0.9
    assert consumo_medio_ma(CFG, 300, 3) < ma / 10


def test_corte_al_minimo_y_vuelta_con_histeresis():
    b = Bateria(CFG, 0.2001)
    assert not b.paso(0, 1000, 300)
    assert not b.encendida
    pasos = 0
    while not b.paso(800, 28, 300):
        pasos += 1
        assert b.carga < b.minimo + CFG["histeresis"]
    assert pasos > 0 and b.carga >= b.minimo + CFG["histeresis"]


def test_la_carga_no_sale_de_0_a_1():
    b = Bateria(CFG)
    b.paso(1000, 0, 86400)
    assert b.carga == 1
    b.paso(0, 1e6, 86400)
    assert b.carga == 0

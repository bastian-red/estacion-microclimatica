"""Corridas completas: reproducibilidad, marca de origen y equivalencias."""
import csv
import filecmp
import json
import sqlite3

import numpy as np
import pytest

import composicion as c
import firmware
import sim_referencia
from contracts import UNIDADES
from services.enlace import red
from vivo import Motor


@pytest.fixture(scope="module")
def corrida(tmp_path_factory):
    """Dos corridas cortas idénticas y una con otra semilla."""
    base = tmp_path_factory.mktemp("corridas")
    for nombre, semilla in (("a", 2026), ("b", 2026), ("otra", 2027)):
        c.correr("base", semilla, 0.05, base / nombre)
    return base


ARCHIVOS = ["lecturas.csv", "eventos.jsonl", "resumen.json"]


@pytest.mark.compuerta
def test_misma_semilla_archivos_identicos(corrida):
    assert filecmp.cmpfiles(corrida / "a", corrida / "b", ARCHIVOS, shallow=False)[0] == ARCHIVOS
    assert not filecmp.cmp(corrida / "a" / "lecturas.csv", corrida / "otra" / "lecturas.csv", False)


def test_en_paralelo_sale_lo_mismo_que_en_serie(tmp_path):
    esc = c.cargar_escenario("base")
    for nombre, paralelo in (("p", True), ("s", False)):
        c.correr_variante(esc, 2026, 3, tmp_path / nombre, paralelo=paralelo)
    assert filecmp.cmpfiles(tmp_path / "p", tmp_path / "s", ARCHIVOS, shallow=False)[0] == ARCHIVOS


@pytest.mark.compuerta
def test_todas_las_salidas_llevan_el_origen(corrida, tmp_path):
    with open(corrida / "a" / "lecturas.csv", encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    assert len(filas) == 14 * 4 * len(UNIDADES)
    assert {x["origen"] for x in filas} == {"sintetico"}
    r = json.loads((corrida / "a" / "resumen.json").read_text("utf-8"))
    assert r["origen"] == "sintetico" and r["aviso"] == "Datos simulados"
    for sd in (corrida / "a" / "microsd").glob("*.sqlite"):
        with sqlite3.connect(sd) as db:
            assert db.execute("SELECT DISTINCT origen FROM cola").fetchall() == [("sintetico",)]
    esc = c.cargar_escenario("i2c_colgado")
    esc["montaje"]["i2c_colgado"]["inicio_h"] = 0
    c.correr_variante(esc, 1, 0.02, tmp_path)
    eventos = (tmp_path / "eventos.jsonl").read_text("utf-8").splitlines()
    assert eventos and all(json.loads(x)["origen"] == "sintetico" for x in eventos)


@pytest.mark.parametrize("semilla", [2026, 2041])
def test_los_servicios_reproducen_la_referencia(semilla):
    a, b = c.replica(semilla), sim_referencia.replica(semilla)
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == pytest.approx(b[k], abs=1e-9), k


@pytest.mark.compuerta
def test_los_registros_dan_lo_mismo_que_el_calculo_directo():
    esc, n = c.cargar_escenario("base"), 144
    nodo = c.crear_nodos(c.cargar_config(), esc, 2026, n, red.Receptor())[0]
    for _ in range(n):
        nodo.avanzar()
    assert np.abs(nodo.t_cruda - nodo.medible["temperatura"][:n]).max() <= 0.0101


@pytest.mark.parametrize("nombre", [e for e in c.lista_escenarios() if e != "base"])
def test_cada_escenario_demuestra_lo_que_dice(nombre):
    esc = c.cargar_escenario(nombre)
    fallas = [t for t, ok in c.comprobar(esc, c.correr(nombre, 2026)) if not ok]
    assert esc["demuestra"] and esc["esperado"] and not fallas


@pytest.mark.compuerta
def test_configuracion_no_acepta_parametros_mal_escritos():
    with pytest.raises(KeyError):
        c.cargar_config({"sensores.mtregg": 69})
    with pytest.raises(ValueError):
        c.cargar_escenario("../clima")


@pytest.mark.compuerta
def test_motor_en_vivo():
    m = Motor(dias=1)
    m.orden("falla", {"estacion": "E2", "tipo": "corte", "activa": True})
    m.orden("falla", {"estacion": "E1", "tipo": "colgado", "valor": 0x5A})
    for _ in range(20):
        m.paso()
    e = m.estado("E2", "temperatura", 6)
    por_id = {x["id"]: x for x in e["estaciones"]}
    assert e["origen"] == "sintetico" and e["aviso"] == "Datos simulados"
    assert por_id["E2"]["pendientes"] == 20 and not por_id["E2"]["enlace"]
    assert "eco2" not in por_id["E1"]["ultima"] and e["serie"]["calibrada"] is None
    m.orden("falla", {"estacion": "E2", "tipo": "corte", "activa": False})
    m.paso()
    m.paso()  # el canal puede perder un mensaje; el siguiente ciclo lo reenvía
    m.paso()
    assert m.estado("E2", "lluvia", 6)["estaciones"][1]["pendientes"] == 0
    assert all(",sintetico," in f for f in list(m.csv())[1:])


@pytest.mark.compuerta
@pytest.mark.parametrize("nombre, datos", [
    ("iniciar", {"escenario": "base", "semilla": -1}), ("iniciar", {"escenario": "x", "semilla": 1}),
    ("iniciar", {"escenario": "base", "semilla": 1, "variante": "x"}), ("velocidad", {"valor": 7}),
    ("falla", {"estacion": "E9", "tipo": "corte", "activa": True}), ("falla", {"estacion": []}),
    ("falla", {"estacion": "E1", "tipo": "colgado", "valor": 1}),
    ("falla", {"estacion": "E1", "tipo": "corte", "activa": 1}), ("borrar", {})])
def test_motor_rechaza_ordenes_no_validas(motor_corto, nombre, datos):
    with pytest.raises(ValueError):
        motor_corto.orden(nombre, datos)


@pytest.fixture(scope="module")
def motor_corto():
    return Motor(dias=1)


@pytest.mark.firmware
@pytest.mark.skipif(not firmware.BINARIO.is_file(), reason="falta compilar el firmware nativo")
@pytest.mark.parametrize("escenario, dias", [("base", 1), ("i2c_colgado", 1.2), ("corte_largo", 4)])
def test_el_firmware_lee_lo_mismo_que_python(escenario, dias):
    r = firmware.comparar(escenario, 2026, dias)
    for e, x in r["estaciones"].items():
        assert x["lecturas_firmware"] > 0 and x["diferentes"] == 0 and x["rechazados"] == 0, e
        assert x["sin_entregar_al_cierre"] + x["lecturas_firmware"] == x["lecturas_python"], e

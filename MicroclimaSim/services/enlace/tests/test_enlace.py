"""Cola, receptor, contrato de entrada y LoRa."""
import json

import pytest

from contracts import UNIDADES, ErrorContrato, Lectura, iso
from services.enlace import red

T0 = 1769922000  # 2026-02-01T00:00:00-05:00
pytestmark = pytest.mark.compuerta


def muestra(i: int, estacion="E1") -> list[Lectura]:
    return [Lectura(estacion, v, 20.0 + i, iso(T0 + 300 * i), 2026) for v in UNIDADES]


def test_cola_sobrevive_al_reinicio_y_conserva_el_orden(tmp_path):
    ruta = tmp_path / "sd.sqlite"
    cola = red.ColaSD(ruta)
    for i in range(5):
        cola.guardar(muestra(i))
    cola.confirmar("E1", [iso(T0), iso(T0 + 300)])
    cola.cerrar()
    cola = red.ColaSD(ruta)
    assert (cola.pendientes(), cola.total()) == (3, 5)
    assert [m[0].ts for m in cola.muestras_pendientes(10)] == [iso(T0 + 300 * i) for i in (2, 3, 4)]
    assert all(len(m) == len(UNIDADES) for m in cola.muestras_pendientes(10))
    cola.cerrar()


def test_receptor_descarta_repetidos():
    r = red.Receptor()
    r.recibir(muestra(0))
    r.recibir(muestra(0))
    r.recibir(muestra(0, "E2"))
    assert r.repetidas == len(UNIDADES)
    assert len(list(r.todas())) == 2 * len(UNIDADES)


def test_canal_caido_no_entrega():
    canal = red.Canal({"perdida": 0, "perdida_confirmacion": 0}, 1, 0)
    canal.arriba = False
    assert not canal.enviar(lambda: pytest.fail("no debía entregar"))


def test_confirmacion_perdida_entrega_pero_no_confirma():
    canal, n = red.Canal({"perdida": 0, "perdida_confirmacion": 1}, 1, 0), []
    assert not canal.enviar(lambda: n.append(1))
    assert n == [1]


def test_contrato_ida_y_vuelta():
    r, x = red.Receptor(), muestra(0)[0]
    assert r.recibir_json(json.dumps(x.a_dict())) == x


@pytest.mark.parametrize("cambio", [
    {"origen": "medido"}, {"origen": None}, {"v": 2}, {"variable": "ruido"}, {"unidad": "K"},
    {"valor": "22"}, {"valor": float("nan")}, {"valor": True}, {"ts": "2026-02-01T00:05:00"},
    {"ts": 5}, {"bandera": 7}, {"semilla": 1.5}, {"estacion": "../x"}, {"extra": 1}])
def test_contrato_rechaza(cambio):
    with pytest.raises(ErrorContrato):
        red.Receptor().recibir_json(json.dumps(muestra(0)[0].a_dict() | cambio))


def test_contrato_exige_el_origen():
    d = muestra(0)[0].a_dict()
    del d["origen"]
    with pytest.raises(ErrorContrato):
        red.Receptor().recibir_json(json.dumps(d))


def test_csv_lleva_el_origen_en_cada_fila():
    cab, *filas = red.filas_csv(muestra(0))
    assert cab.strip().split(",") == red.COLUMNAS_CSV
    assert len(filas) == 7 and all(f.split(",")[1] == "sintetico" for f in filas)


VALORES = {"temperatura": -1.5, "humedad": 84.25, "presion": 1009.3, "eco2": 612, "tvoc": 40,
           "iluminancia": 54000, "lluvia": 4095}


def test_paquete_lora():
    p = red.codificar_lora(1, 1769922300, VALORES, 2)
    # Mismo vector que PlataformIO/test/test_nucleo/test_nucleo.cpp.
    assert p.hex() == "5301697edefcff6a20e9276d0264002869780fff02"
    d = red.decodificar_lora(p)
    assert d["origen"] == "sintetico" and {k: d[k] for k in VALORES} == VALORES
    for malo in (p[:-1], b"\x4d" + p[1:], b""):
        with pytest.raises(ValueError):
            red.decodificar_lora(malo)


def test_tiempo_en_aire():
    """Calculado a mano con la fórmula de Semtech para 21 bytes, 125 kHz y CR 4/5."""
    ms = [red.tiempo_en_aire_ms(red.BYTES_LORA, sf) for sf in range(7, 13)]
    assert ms[0] == pytest.approx(56.576) and ms[5] == pytest.approx(1482.752)
    assert ms == sorted(ms)
    with pytest.raises(ValueError):
        red.tiempo_en_aire_ms(21, 6)

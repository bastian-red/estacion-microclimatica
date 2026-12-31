"""Ciclo de la estación con piezas falsas, y protocolo del puente TCP."""
from types import SimpleNamespace

import pytest

from contracts import ErrorADC, Nack, Reloj
from services.estacion import puente
from services.estacion.ciclo import Estacion, Hardware

pytestmark = pytest.mark.compuerta


class ColaFalsa:
    def __init__(self, orden):
        self.filas, self.orden = [], orden

    def guardar(self, x):
        self.orden.append("guardar")
        self.filas.append(x)

    def muestras_pendientes(self, n):
        return self.filas[:n]

    def confirmar(self, _, marcas):
        self.filas = [m for m in self.filas if m[0].ts not in marcas]

    def pendientes(self):
        return len(self.filas)


def montar(enviar=lambda m: True, ao=lambda: 4095, bme=lambda: (22.0, 80.0, 1008.0)):
    orden, reloj = [], Reloj(1769922000)
    gas = SimpleNamespace(t_activacion=0.0, iniciar=lambda m: None, leer=lambda: (450, 7, True),
                          compensar=lambda t, h: orden.append("compensar"))
    hw = Hardware(SimpleNamespace(leer=bme), gas, SimpleNamespace(leer=lambda: (100.0, False)),
                  lambda v: orden.append(f"wak={int(v)}"), lambda v: orden.append(f"vcc={int(v)}"),
                  ao, lambda v: orden.append(f"wifi={int(v)}"))
    cola = ColaFalsa(orden)

    def registrar(m):
        orden.append("enviar")
        return enviar(m)
    return Estacion("E1", hw, cola, registrar, reloj, 1, lambda v, x: 0), cola, orden, reloj


def test_orden_del_ciclo():
    est, cola, orden, _ = montar()
    r = est.ciclo()
    assert len(r.lecturas) == 7 and r.entrega_directa and cola.pendientes() == 0
    # Lee con el WiFi apagado, guarda antes de transmitir y deja todo apagado.
    assert orden == ["wifi=0", "wak=0", "compensar", "wak=1", "vcc=1", "vcc=0", "guardar",
                     "wifi=1", "enviar", "wifi=0"]


def test_un_sensor_caido_no_detiene_al_resto():
    def cae():
        raise Nack("sin respuesta de 0x76")
    est, *_ = montar(bme=cae)
    r = est.ciclo()
    assert {x.variable for x in r.lecturas} == {"eco2", "tvoc", "iluminancia", "lluvia"}
    assert [e.tipo for e in r.eventos] == ["error_bme280"]


def test_error_del_adc_apaga_el_modulo_de_lluvia():
    def falla():
        raise ErrorADC("ADC2 ocupado")
    est, _, orden, _ = montar(ao=falla)
    assert [e.tipo for e in est.ciclo().eventos] == ["error_yl83"]
    assert "vcc=0" in orden


def test_reenvio_en_orden_tras_un_corte():
    arriba, enviadas = [False], []

    def enviar(m):
        if arriba[0]:
            enviadas.append(m[0].ts)
        return arriba[0]
    est, cola, _, reloj = montar(enviar)
    for i in range(4):
        reloj.fijar(1769922000 + 300 * i)
        assert est.ciclo().entrega_directa is False
    arriba[0] = True
    reloj.fijar(1769922000 + 1200)
    assert est.ciclo().entrega_directa
    assert cola.pendientes() == 0 and len(enviadas) == 5 and enviadas == sorted(enviadas)


class MundoFalso:
    def hola(self): return "E1 1 2026"
    def escribir(self, d, datos): pass
    def leer(self, d, n):
        if d != 0x76:
            raise Nack("nadie")
        return bytes(range(n))
    def analogico(self, pin): raise ErrorADC("apagado")
    def conectar(self, activo): return False
    def publicar(self, tema, m): return (tema, m) == ("a/b", '{"x": 1}')
    def dormir(self): return False


@pytest.mark.parametrize("orden, respuesta", [
    ("HOLA 1", "OK E1 1 2026"), ("R 76 3", "OK 000102"), ("R 5a 1", "NACK"), ("A 34", "ERR"),
    ("C 1", "ERR"), ('P a/b {"x": 1}', "OK"), ("S", "FIN")])
def test_puente(orden, respuesta):
    assert puente.ejecutar(MundoFalso(), orden) == respuesta


@pytest.mark.parametrize("orden", ["", "X 1", "HOLA 2", "R 76", "W 76 zz"])
def test_puente_no_tapa_ordenes_mal_formadas(orden):
    with pytest.raises(ValueError):
        puente.ejecutar(MundoFalso(), orden)

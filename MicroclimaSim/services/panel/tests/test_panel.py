"""Servidor del panel con un motor falso."""
import http.client
import json
import threading

import pytest

from services.panel import servidor

pytestmark = pytest.mark.compuerta


class MotorFalso:
    def __init__(self):
        self.ordenes = []

    def opciones(self):
        return {"origen": "sintetico"}

    def estado(self, estacion, variable, horas):
        if variable == "mala":
            raise ValueError("variable o ventana no válida")
        return {"origen": "sintetico", "pedido": [estacion, variable, horas]}

    def orden(self, nombre, datos):
        if nombre == "mala":
            raise ValueError("orden desconocida")
        self.ordenes.append((nombre, datos))

    def csv(self):
        return iter(["v,origen\n", "1,sintetico\n"])


@pytest.fixture
def panel():
    motor = MotorFalso()
    s = servidor.crear(motor, 0)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None, **cabeceras):
        c = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=3)
        c.request(metodo, ruta, cuerpo, cabeceras)
        r = c.getresponse()
        datos = r.read()
        c.close()
        return r, datos
    yield motor, pedir, s
    s.shutdown()
    s.server_close()


JSON = {"Content-Type": "application/json"}


def test_solo_escucha_en_la_maquina_local(panel):
    assert panel[2].server_address[0] == "127.0.0.1"


def test_pagina_con_aviso_fijo(panel):
    r, html = panel[1]("GET", "/")
    assert r.status == 200 and "Datos simulados" in html.decode()
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    for ruta in ("/app.js", "/estilo.css"):
        assert panel[1]("GET", ruta)[0].status == 200


def test_estado_y_csv(panel):
    r, d = panel[1]("GET", "/api/estado?estacion=E2&variable=humedad&horas=6")
    assert json.loads(d)["pedido"] == ["E2", "humedad", 6]
    r, d = panel[1]("GET", "/api/lecturas.csv")
    assert "sintetic" in r.headers["Content-Disposition"] and b"sintetico" in d


@pytest.mark.parametrize("ruta, codigo", [
    ("/api/estado?variable=mala", 400), ("/api/estado?horas=x", 400), ("/nada", 404),
    ("/../servidor.py", 404), ("/%2e%2e/servidor.py", 404)])
def test_pedidos_no_validos(panel, ruta, codigo):
    assert panel[1]("GET", ruta)[0].status == codigo


def test_ordenes(panel):
    motor, pedir, _ = panel
    assert pedir("POST", "/api/velocidad", '{"valor": 3}', **JSON)[0].status == 200
    assert motor.ordenes == [("velocidad", {"valor": 3})]
    assert pedir("POST", "/api/mala", "{}", **JSON)[0].status == 400
    assert pedir("POST", "/api/pausar", "[1]", **JSON)[0].status == 400
    assert pedir("POST", "/api/pausar", "{", **JSON)[0].status == 400
    assert pedir("POST", "/api/pausar", "x" * 5000, **JSON)[0].status == 400


def test_rechaza_webs_ajenas(panel):
    motor, pedir, _ = panel
    assert pedir("GET", "/", Host="malo.example")[0].status == 403
    assert pedir("POST", "/api/pausar", "{}", Host="malo.example", **JSON)[0].status == 403
    # Un formulario de otra página no puede mandar JSON sin permiso del navegador.
    assert pedir("POST", "/api/pausar", "{}", **{"Content-Type": "text/plain"})[0].status == 415
    assert motor.ordenes == []

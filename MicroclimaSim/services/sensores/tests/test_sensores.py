import itertools

import pytest

from contracts import ErrorADC, Nack, Reloj
from services.sensores.dispositivos import (ADC, BH1750, BME280, CCS811, YL83, BusI2C,
                                            CalibBME280, compensar_p, compensar_t, t_fino)
from services.sensores.drivers import (DriverBH1750, DriverBME280, DriverCCS811,
                                       ErrorSensor)
from services.sensores.pines import PINES, ErrorPines, validar_pines

pytestmark = pytest.mark.compuerta
CFG_YL = {"ao_seco": 4095, "ao_mojado": 1100, "umbral_do": 3000}


@pytest.fixture
def reloj():
    return Reloj(1000.0)


# ---- BME280

def test_vector_de_compensacion():
    c = CalibBME280()
    tf = t_fino(c, 519888)
    assert compensar_t(tf) == 25.08
    assert compensar_p(c, tf, 415148) == pytest.approx(100653, abs=1)


def test_ida_y_vuelta_por_el_bus(reloj):
    d = BME280(reloj)
    drv = DriverBME280(BusI2C([d], reloj), reloj)
    drv.iniciar()
    for t, h, p in itertools.product((-5, 15.37, 25, 41.2), (5, 48.3, 84.6, 99), (890, 1009.3, 1080)):
        d.fijar(t, h, p)
        t2, h2, p2 = drv.leer()
        assert abs(t2 - t) <= 0.01 and abs(h2 - h) <= 0.02 and abs(p2 - p) <= 0.02


def test_calibracion_con_h4_h5_negativos(reloj):
    c = CalibBME280(H4=-321, H5=-7, H6=-3)
    drv = DriverBME280(BusI2C([BME280(reloj, calib=c)], reloj), reloj)
    drv.iniciar()
    assert drv._c == c


def test_ctrl_hum_solo_vale_tras_ctrl_meas(reloj):
    d = BME280(reloj)
    d.escribir(bytes([0xF4, 0x25]))
    d.escribir(bytes([0xF2, 0x01]))
    reloj.esperar(0.1)
    d.escribir(b"\xfd")
    assert d.leer(2) == b"\x80\x00"  # humedad omitida
    d.escribir(bytes([0xF4, 0x25]))
    reloj.esperar(0.1)
    d.escribir(b"\xfd")
    assert d.leer(2) != b"\x80\x00"


def test_reinicio_solo_con_b6(reloj):
    d = BME280(reloj)
    d.escribir(bytes([0xF5, 0x10]))
    d.escribir(bytes([0xE0, 0x00]))
    d.escribir(b"\xf5")
    assert d.leer(1) == b"\x10"
    d.escribir(bytes([0xE0, 0xB6]))
    d.escribir(b"\xf5")
    assert d.leer(1) == b"\x00"


# ---- CCS811

def test_ccs811_secuencia_correcta(reloj):
    d = CCS811(reloj)
    d.fijar(612, 40)
    drv = DriverCCS811(BusI2C([d], reloj), reloj)
    drv.iniciar(modo=1)
    assert drv.leer() is None
    reloj.esperar(1)
    assert drv.leer() == (612, 40, False)
    assert drv.leer() is None  # leer el resultado borra el aviso de dato listo
    reloj.esperar(20 * 60)
    assert drv.leer() == (612, 40, True)


def test_ccs811_sin_app_start_no_mide(reloj):
    d = CCS811(reloj)
    d.escribir(bytes([0x01, 0x10]))
    reloj.esperar(60)
    d.escribir(b"\x00")
    assert d.leer(1)[0] & 0x88 == 0  # ni aplicación ni dato listo
    assert d.leer(1)[0] & 0x01  # y deja constancia del error


@pytest.mark.parametrize("modo,periodo", [(1, 1), (2, 10), (3, 60)])
def test_ccs811_periodos(reloj, modo, periodo):
    d = CCS811(reloj)
    drv = DriverCCS811(BusI2C([d], reloj), reloj)
    drv.iniciar(modo)
    reloj.esperar(periodo - 0.01)
    assert drv.leer() is None
    reloj.esperar(0.01)
    assert drv.leer() is not None


def test_ccs811_wak_limites_y_entorno(reloj):
    d = CCS811(reloj)
    bus = BusI2C([d], reloj)
    drv = DriverCCS811(bus, reloj)
    drv.iniciar()
    d.fijar(90000, 90000)
    reloj.esperar(1)
    assert drv.leer()[:2] == (29206, 32768)
    drv.compensar(23.5, 48.5)
    assert d.env == bytes([0x61, 0, 0x61, 0])  # ejemplo de la hoja de datos
    d.wak = True
    with pytest.raises(Nack):
        drv.leer()
    d.wak = False
    d.encender()
    with pytest.raises(ErrorSensor):
        drv.leer()


def test_ccs811_sin_aplicacion_valida(reloj):
    with pytest.raises(ErrorSensor):
        DriverCCS811(BusI2C([CCS811(reloj, app_valida=False)], reloj), reloj).iniciar()


# ---- BH1750

@pytest.mark.parametrize("mt,maximo", [(69, 54612), (31, 121556)])
def test_bh1750_maximos(reloj, mt, maximo):
    d = BH1750(reloj)
    drv = DriverBH1750(BusI2C([d], reloj), reloj, mt)
    d.fijar(200000)
    lux, tope = drv.leer()
    assert tope and lux == pytest.approx(maximo, abs=1)
    d.fijar(1234)
    lux, tope = drv.leer()
    assert not tope and lux == pytest.approx(1234, abs=2)


def test_bh1750_leer_antes_devuelve_el_dato_anterior(reloj):
    d = BH1750(reloj)
    d.fijar(100)
    d.escribir(b"\x10")
    reloj.esperar(0.119)
    assert d.leer(2) == b"\x00\x00"
    reloj.esperar(0.001)
    assert int.from_bytes(d.leer(2), "big") == 120


def test_bh1750_reinicio_se_ignora_apagado(reloj):
    d = BH1750(reloj)
    d.fijar(100)
    d.escribir(b"\x20")
    reloj.esperar(0.2)
    assert d.leer(2) != b"\x00\x00"
    d.escribir(b"\x07")  # la medición única lo dejó en reposo
    assert d.leer(2) != b"\x00\x00"
    d.escribir(b"\x01\x07")
    assert d.leer(2) == b"\x00\x00"


# ---- YL-83, bus y pines

def test_yl83_y_adc2_con_wifi():
    y = YL83(CFG_YL)
    adc = ADC({34: y.ao, 27: y.ao})
    with pytest.raises(ErrorADC):
        adc.leer(34)
    y.vcc = True
    assert (adc.leer(34), y.do()) == (4095, 1)
    y.fijar(1.0)
    assert (adc.leer(34), y.do()) == (1100, 0)
    assert adc.leer(27) == 1100
    adc.wifi_activo = True
    assert adc.leer(34) == 1100
    with pytest.raises(ErrorADC):
        adc.leer(27)


def test_bus_nack_duplicados_y_trafico(reloj):
    bus = BusI2C([BME280(reloj), BH1750(reloj)], reloj)
    with pytest.raises(Nack):
        bus.leer(0x5A, 1)
    bus.colgados.add(0x23)
    with pytest.raises(Nack):
        bus.escribir(0x23, b"\x01")
    bus.escribir(0x76, b"\xd0")
    assert bus.leer(0x76, 1) == b"\x60"
    assert [(e["op"], e["ack"]) for e in bus.trafico] == [
        ("R", False), ("W", False), ("W", True), ("R", True)]
    with pytest.raises(ValueError):
        BusI2C([BH1750(reloj), BH1750(reloj)])


def test_pines_del_diseno_son_validos():
    validar_pines(PINES)


@pytest.mark.parametrize("cambio", [
    {"LED": 21}, {"LED": 34}, {"SD_CS": 6}, {"YL83_AO": 27, "LORA_NSS": 4}, {"LED": 41}])
def test_pines_que_deben_fallar(cambio):
    with pytest.raises(ErrorPines):
        validar_pines(PINES | cambio)

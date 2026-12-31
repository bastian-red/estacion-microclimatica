"""Dispositivos virtuales a nivel de registros y bus I2C.

Los mapas de registros están contrastados con las hojas de datos; las diferencias
con la especificación se listan en docs/HOJAS_DE_DATOS.md.
"""
from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, fields

from contracts import Dispositivo, ErrorADC, Nack, Reloj

# --------------------------------------------------------------------- bus


class BusI2C:
    def __init__(self, dispositivos: list[Dispositivo], reloj: Reloj | None = None,
                 historial: int = 200):
        self._disp: dict[int, Dispositivo] = {}
        for d in dispositivos:
            if d.direccion in self._disp:
                raise ValueError(f"dirección I2C duplicada: 0x{d.direccion:02X}")
            self._disp[d.direccion] = d
        self._reloj = reloj or Reloj()
        self.trafico: deque[dict] = deque(maxlen=historial)
        self.colgados: set[int] = set()

    def _anotar(self, op: str, direccion: int, datos: bytes, ok: bool) -> None:
        self.trafico.append({"t": self._reloj.ahora(), "op": op, "dir": f"0x{direccion:02X}",
                             "hex": datos.hex(" ").upper(), "ack": ok})

    def _buscar(self, direccion: int) -> Dispositivo:
        if direccion not in self._disp or direccion in self.colgados:
            raise Nack(f"sin respuesta de 0x{direccion:02X}")
        return self._disp[direccion]

    def escribir(self, direccion: int, datos: bytes) -> None:
        try:
            self._buscar(direccion).escribir(bytes(datos))
        except Nack:
            self._anotar("W", direccion, datos, False)
            raise
        self._anotar("W", direccion, datos, True)

    def leer(self, direccion: int, n: int) -> bytes:
        try:
            datos = self._buscar(direccion).leer(n)
        except Nack:
            self._anotar("R", direccion, b"", False)
            raise
        self._anotar("R", direccion, datos, True)
        return datos


# ------------------------------------------------------------------ BME280


@dataclass(frozen=True, slots=True)
class CalibBME280:
    """Coeficientes. T y P son los del vector de prueba; H son valores típicos (SUP)."""
    T1: int = 27504
    T2: int = 26435
    T3: int = -1000
    P1: int = 36477
    P2: int = -10685
    P3: int = 3024
    P4: int = 2855
    P5: int = 140
    P6: int = -7
    P7: int = 15500
    P8: int = -14600
    P9: int = 6000
    H1: int = 75
    H2: int = 362
    H3: int = 0
    H4: int = 313
    H5: int = 50
    H6: int = 30


def t_fino(c: CalibBME280, adc: int) -> int:
    v1 = (((adc >> 3) - (c.T1 << 1)) * c.T2) >> 11
    d = (adc >> 4) - c.T1
    return v1 + ((((d * d) >> 12) * c.T3) >> 14)


def compensar_t(tf: int) -> float:
    return ((tf * 5 + 128) >> 8) / 100


def compensar_p(c: CalibBME280, tf: int, adc: int) -> float:
    """Presión en Pa, fórmula de 64 bits."""
    v1 = tf - 128000
    v2 = v1 * v1 * c.P6 + ((v1 * c.P5) << 17) + (c.P4 << 35)
    v1 = ((v1 * v1 * c.P3) >> 8) + ((v1 * c.P2) << 12)
    v1 = (((1 << 47) + v1) * c.P1) >> 33
    if v1 == 0:
        return 0.0
    p = (((1048576 - adc) << 31) - v2) * 3125 // v1
    v1 = (c.P9 * (p >> 13) * (p >> 13)) >> 25
    v2 = (c.P8 * p) >> 19
    return (((p + v1 + v2) >> 8) + (c.P7 << 4)) / 256


def compensar_h(c: CalibBME280, tf: int, adc: int) -> float:
    v = tf - 76800
    v = ((((adc << 14) - (c.H4 << 20) - (c.H5 * v)) + 16384) >> 15) * (
        ((((((v * c.H6) >> 10) * (((v * c.H3) >> 11) + 32768)) >> 10) + 2097152)
         * c.H2 + 8192) >> 14)
    v -= ((((v >> 15) * (v >> 15)) >> 7) * c.H1) >> 4
    return (min(max(v, 0), 419430400) >> 12) / 1024


def _biseccion(f: Callable[[int], float], objetivo: float, bits: int, creciente: bool) -> int:
    """Valor crudo cuya magnitud compensada queda más cerca del objetivo."""
    a, b = 0, (1 << bits) - 1
    while a < b:
        m = (a + b) // 2
        if (f(m) < objetivo) == creciente and f(m) != objetivo:
            a = m + 1
        else:
            b = m
    return a if a == 0 or abs(f(a) - objetivo) <= abs(f(a - 1) - objetivo) else a - 1


class BME280:
    ID = 0x60
    _INICIO_MS = 2.0

    def __init__(self, reloj: Reloj, direccion: int = 0x76, calib: CalibBME280 | None = None):
        self.direccion = direccion
        self.calib = calib or CalibBME280()
        self._reloj = reloj
        self._fisico = (25.0, 50.0, 1013.25)
        self._reiniciar()

    def fijar(self, temperatura: float, humedad: float, presion_hpa: float) -> None:
        self._fisico = (temperatura, humedad, presion_hpa)

    def _reiniciar(self) -> None:
        r = bytearray(256)
        r[0xD0] = self.ID
        r[0xF7:0xFF] = bytes([0x80, 0, 0, 0x80, 0, 0, 0x80, 0])
        c = self.calib
        for i, f in enumerate(fields(c)[:12]):
            r[0x88 + 2 * i:0x8A + 2 * i] = (getattr(c, f.name) & 0xFFFF).to_bytes(2, "little")
        r[0xA1] = c.H1
        r[0xE1:0xE3] = (c.H2 & 0xFFFF).to_bytes(2, "little")
        r[0xE3] = c.H3
        # H4 y H5 comparten el registro 0xE5.
        r[0xE4] = (c.H4 >> 4) & 0xFF
        r[0xE5] = (c.H4 & 0xF) | ((c.H5 & 0xF) << 4)
        r[0xE6] = (c.H5 >> 4) & 0xFF
        r[0xE7] = c.H6 & 0xFF
        self._r = r
        self._puntero = 0
        self._osrs_h = 0  # copia interna, se actualiza al escribir ctrl_meas
        self._fin: float | None = None

    def _iniciar_medicion(self) -> None:
        ctrl = self._r[0xF4]
        muestras = sum(min(1 << (o - 1), 16) if o else 0
                       for o in (ctrl >> 5, (ctrl >> 2) & 7, self._osrs_h))
        self._fin = self._reloj.ahora() + (1.0 + 2.0 * muestras + 1.0) / 1000

    def _actualizar(self) -> None:
        if self._fin is None or self._reloj.ahora() < self._fin:
            return
        ctrl = self._r[0xF4]
        self._publicar(ctrl >> 5, (ctrl >> 2) & 7, self._osrs_h)
        if ctrl & 3 == 3:  # modo normal: sigue midiendo
            self._fin = self._reloj.ahora() + 0.01
        else:  # modo forzado: vuelve a reposo
            self._r[0xF4] &= 0xFC
            self._fin = None

    def _publicar(self, osrs_t: int, osrs_p: int, osrs_h: int) -> None:
        t, h, p = self._fisico
        c = self.calib
        filtro = (self._r[0xF5] >> 2) & 7

        def recortar(crudo: int, osrs: int) -> int:
            """Sin filtro IIR la resolución es de 16 bits más uno por sobremuestreo."""
            quitar = 0 if filtro else max(0, 5 - min(osrs, 5))
            medio = (1 << quitar) >> 1
            return min((crudo + medio) >> quitar << quitar, 0xFFFFF)

        crudo_t = crudo_p = 0x80000
        crudo_h = 0x8000
        if osrs_t:
            crudo_t = recortar(_biseccion(lambda a: t_fino(c, a) / 5120, t, 20, True), osrs_t)
        tf = t_fino(c, crudo_t)
        if osrs_p:
            crudo_p = recortar(
                _biseccion(lambda a: compensar_p(c, tf, a), p * 100, 20, False), osrs_p)
        if osrs_h:
            crudo_h = _biseccion(lambda a: compensar_h(c, tf, a), h, 16, True)
        self._r[0xF7:0xFA] = (crudo_p << 4).to_bytes(3, "big")
        self._r[0xFA:0xFD] = (crudo_t << 4).to_bytes(3, "big")
        self._r[0xFD:0xFF] = crudo_h.to_bytes(2, "big")

    def escribir(self, datos: bytes) -> None:
        self._actualizar()
        if not datos:
            return
        self._puntero = datos[0]
        # La escritura múltiple usa pares registro, dato.
        for reg, val in zip(datos[0::2], datos[1::2]):
            if reg == 0xE0:
                if val == 0xB6:
                    self._reiniciar()
            elif reg == 0xF2:
                self._r[reg] = val & 7
            elif reg == 0xF5:
                self._r[reg] = val
            elif reg == 0xF4:
                self._r[reg] = val
                self._osrs_h = self._r[0xF2]
                if val & 3:
                    self._iniciar_medicion()
                else:
                    self._fin = None

    def leer(self, n: int) -> bytes:
        self._actualizar()
        self._r[0xF3] = 0x08 if self._fin is not None else 0
        return bytes(self._r[(self._puntero + i) & 0xFF] for i in range(n))


# ------------------------------------------------------------------ CCS811


class CCS811:
    HW_ID = 0x81
    PERIODO = {1: 1.0, 2: 10.0, 3: 60.0, 4: 0.25}
    ECO2 = (400, 29206)   # hoja de datos v1-06
    TVOC = (0, 32768)
    ESTABILIZACION_S = 20 * 60
    ASENTAMIENTO_S = 48 * 3600
    _REINICIO = bytes([0x11, 0xE5, 0x72, 0x8A])

    def __init__(self, reloj: Reloj, direccion: int = 0x5A, app_valida: bool = True):
        self.direccion = direccion
        self._reloj = reloj
        self._app_valida = app_valida
        self._gas = (400.0, 0.0)
        self.wak = False  # nivel del pin: en alto, el sensor duerme
        self.encender()

    def fijar(self, eco2: float, tvoc: float) -> None:
        self._gas = (eco2, tvoc)

    def encender(self) -> None:
        """Alimentación aplicada o reinicio: vuelve a modo arranque."""
        self._app = False
        self._modo = 0
        self._meas_mode = 0
        self._t_modo = self._reloj.ahora()
        self._muestra_leida = 0
        self._resultado = bytes(8)
        self._puntero = 0
        self._error_id = 0
        self.env = bytes([0x64, 0, 0x64, 0])
        self.linea_base = bytes([0x84, 0x7B])

    def _muestras(self) -> int:
        if not self._modo:
            return 0
        return int((self._reloj.ahora() - self._t_modo) / self.PERIODO[self._modo] + 1e-9)

    def _estado(self) -> int:
        listo = self._modo in (1, 2, 3) and self._muestras() > self._muestra_leida
        return (self._app << 7) | (self._app_valida << 4) | (listo << 3) | bool(self._error_id)

    def _registro(self, reg: int) -> bytes:
        if reg == 0x00:
            return bytes([self._estado()])
        if reg == 0x20:
            return bytes([self.HW_ID])
        if reg == 0xE0:
            e, self._error_id = self._error_id, 0
            return bytes([e])
        if not self._app:
            self._error_id |= 0x02  # READ_REG_INVALID
            return b""
        if reg == 0x01:
            return bytes([self._meas_mode])
        if reg == 0x02:
            estado = self._estado()
            if estado & 0x08:
                eco2, tvoc = (int(round(min(max(v, a), b)))
                              for v, (a, b) in zip(self._gas, (self.ECO2, self.TVOC)))
                crudo = (10 << 10) | min(1023, 300 + tvoc // 4)
                self._resultado = (eco2.to_bytes(2, "big") + tvoc.to_bytes(2, "big")
                                   + bytes([0, 0]) + crudo.to_bytes(2, "big"))
                self._muestra_leida = self._muestras()
            r = bytearray(self._resultado)
            r[4], r[5] = estado, self._error_id
            return bytes(r)
        if reg == 0x11:
            return self.linea_base
        self._error_id |= 0x02
        return b""

    def escribir(self, datos: bytes) -> None:
        if self.wak:
            raise Nack("CCS811 dormido: WAK en alto")
        if not datos:
            return
        reg, carga = datos[0], datos[1:]
        self._puntero = reg
        if reg == 0xFF and carga == self._REINICIO:
            self.encender()
        elif reg == 0xF4 and not carga and not self._app:
            self._app = self._app_valida
        elif carga and not self._app:
            self._error_id |= 0x01  # WRITE_REG_INVALID
        elif reg == 0x01 and carga:
            modo = (carga[0] >> 4) & 7
            if modo > 4:
                self._error_id |= 0x04  # MEASMODE_INVALID
                return
            self._meas_mode = carga[0]
            self._modo = modo
            self._t_modo = self._reloj.ahora()
            self._muestra_leida = 0
        elif reg == 0x05 and len(carga) == 4:
            self.env = carga
        elif reg == 0x11 and len(carga) == 2:
            self.linea_base = carga

    def leer(self, n: int) -> bytes:
        if self.wak:
            raise Nack("CCS811 dormido: WAK en alto")
        return self._registro(self._puntero)[:n].ljust(n, b"\x00")


# ------------------------------------------------------------------ BH1750


class BH1750:
    def __init__(self, reloj: Reloj, direccion: int = 0x23):
        self.direccion = direccion
        self._reloj = reloj
        self._lux = 0.0
        self._encendido = False
        self._mt = 69
        self._mt_alto = 69 >> 5
        self._dato = 0
        self._pendiente: tuple[float, int, bool] | None = None

    def fijar(self, lux: float) -> None:
        self._lux = lux

    def _medir(self, continuo: bool) -> None:
        crudo = min(0xFFFF, max(0, int(round(self._lux * 1.2 * self._mt / 69))))
        self._pendiente = (self._reloj.ahora() + 0.120 * self._mt / 69, crudo, continuo)

    def _actualizar(self) -> None:
        if self._pendiente and self._reloj.ahora() >= self._pendiente[0] - 1e-9:
            _, self._dato, continuo = self._pendiente
            self._pendiente = None
            if continuo:
                self._medir(True)
            else:
                self._encendido = False

    def escribir(self, datos: bytes) -> None:
        self._actualizar()
        for cmd in datos:
            if cmd == 0x00:
                self._encendido, self._pendiente = False, None
            elif cmd == 0x01:
                self._encendido = True
            elif cmd == 0x07:
                if self._encendido:  # la hoja de datos lo ignora en reposo
                    self._dato = 0
            elif cmd in (0x10, 0x20):
                self._encendido = True
                self._medir(cmd == 0x10)
            elif cmd >> 3 == 0b01000:
                self._mt_alto = cmd & 7
            elif cmd >> 5 == 0b011:
                self._mt = min(254, max(31, (self._mt_alto << 5) | (cmd & 0x1F)))

    def leer(self, n: int) -> bytes:
        self._actualizar()
        return self._dato.to_bytes(2, "big")[:n].ljust(n, b"\x00")


# ------------------------------------------------------------- YL-83 y ADC


class YL83:
    def __init__(self, cfg: dict):
        self._seco, self._mojado = cfg["ao_seco"], cfg["ao_mojado"]
        self._umbral = cfg["umbral_do"]
        self.vcc = False
        self._humedo = 0.0

    def fijar(self, humedo: float) -> None:
        self._humedo = humedo

    def ao(self) -> int:
        if not self.vcc:
            raise ErrorADC("YL-83 sin alimentación: GPIO 33 en bajo")
        return int(round(self._seco - self._humedo * (self._seco - self._mojado)))

    def do(self) -> int:
        """Salida del LM393, activa en bajo."""
        return 0 if self.ao() < self._umbral else 1


ADC1 = frozenset(range(32, 40))
ADC2 = frozenset({0, 2, 4, 12, 13, 14, 15, 25, 26, 27})


class ADC:
    """Convertidor del ESP32: el ADC2 no está disponible con el WiFi activo."""

    def __init__(self, canales: dict[int, Callable[[], int]]):
        self._canales = canales
        self.wifi_activo = False

    def leer(self, pin: int) -> int:
        if pin in ADC2 and self.wifi_activo:
            raise ErrorADC(f"GPIO {pin} es de ADC2 y el WiFi está activo")
        if pin not in ADC1 | ADC2 or pin not in self._canales:
            raise ErrorADC(f"GPIO {pin} no tiene una entrada analógica conectada")
        v = self._canales[pin]()
        if not math.isfinite(v):
            raise ErrorADC("lectura no finita")
        return v

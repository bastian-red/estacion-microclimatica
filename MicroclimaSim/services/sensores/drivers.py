"""Drivers que leen por el bus, como lo haría el firmware. No conocen los dispositivos."""
from __future__ import annotations

from contracts import Bus, Nack, Reloj

from .dispositivos import CalibBME280, compensar_h, compensar_p, compensar_t, t_fino


class ErrorSensor(Exception):
    """El sensor responde, pero no en el estado esperado."""


def _i16(b: bytes) -> int:
    return int.from_bytes(b, "little", signed=True)


class DriverBME280:
    def __init__(self, bus: Bus, reloj: Reloj, direccion: int = 0x76):
        self._bus, self._reloj, self._dir = bus, reloj, direccion
        self._c: CalibBME280 | None = None

    def _leer(self, reg: int, n: int) -> bytes:
        self._bus.escribir(self._dir, bytes([reg]))
        return self._bus.leer(self._dir, n)

    def iniciar(self) -> None:
        if self._leer(0xD0, 1)[0] != 0x60:
            raise ErrorSensor("identificador inesperado, no es un BME280")
        a, h = self._leer(0x88, 26), self._leer(0xE1, 7)

        def con_signo12(v: int) -> int:
            return v - 4096 if v & 0x800 else v
        self._c = CalibBME280(
            int.from_bytes(a[0:2], "little"), _i16(a[2:4]), _i16(a[4:6]),
            int.from_bytes(a[6:8], "little"), *(_i16(a[i:i + 2]) for i in range(8, 24, 2)),
            H1=a[25], H2=_i16(h[0:2]), H3=h[2],
            H4=con_signo12((h[3] << 4) | (h[4] & 0xF)),
            H5=con_signo12((h[5] << 4) | (h[4] >> 4)),
            H6=int.from_bytes(h[6:7], "little", signed=True))

    def leer(self) -> tuple[float, float, float]:
        """Temperatura (C), humedad (%) y presión (hPa) en modo forzado."""
        if self._c is None:
            self.iniciar()
        # osrs_h x1; osrs_t x2, osrs_p x4, modo forzado. ctrl_hum va antes de ctrl_meas.
        self._bus.escribir(self._dir, bytes([0xF2, 0x01]))
        self._bus.escribir(self._dir, bytes([0xF4, (2 << 5) | (3 << 2) | 1]))
        for _ in range(20):
            self._reloj.esperar(0.005)
            if not self._leer(0xF3, 1)[0] & 0x08:
                break
        else:
            raise ErrorSensor("el BME280 no termina la medición")
        d = self._leer(0xF7, 8)
        p, t = ((d[i] << 12) | (d[i + 1] << 4) | (d[i + 2] >> 4) for i in (0, 3))
        tf = t_fino(self._c, t)
        return (compensar_t(tf), compensar_h(self._c, tf, (d[6] << 8) | d[7]),
                compensar_p(self._c, tf, p) / 100)


class DriverCCS811:
    ESTABILIZACION_S = 20 * 60

    def __init__(self, bus: Bus, reloj: Reloj, direccion: int = 0x5A):
        self._bus, self._reloj, self._dir = bus, reloj, direccion
        self.t_activacion: float | None = None

    def _leer(self, reg: int, n: int) -> bytes:
        self._bus.escribir(self._dir, bytes([reg]))
        return self._bus.leer(self._dir, n)

    def iniciar(self, modo: int = 1) -> None:
        if self._leer(0x20, 1)[0] != 0x81:
            raise ErrorSensor("identificador inesperado, no es un CCS811")
        estado = self._leer(0x00, 1)[0]
        if not estado & 0x80:
            if not estado & 0x10:
                raise ErrorSensor("CCS811 sin aplicación válida")
            self._bus.escribir(self._dir, bytes([0xF4]))
            self._reloj.esperar(0.001)
            if not self._leer(0x00, 1)[0] & 0x80:
                raise ErrorSensor("el CCS811 no pasó a modo aplicación")
        self._bus.escribir(self._dir, bytes([0x01, modo << 4]))
        self.t_activacion = self._reloj.ahora()

    def compensar(self, temperatura: float, humedad: float) -> None:
        h = min(0xFFFF, max(0, int(round(humedad * 512))))
        t = min(0xFFFF, max(0, int(round((temperatura + 25) * 512))))
        self._bus.escribir(self._dir, bytes([0x05]) + h.to_bytes(2, "big") + t.to_bytes(2, "big"))

    def leer(self) -> tuple[int, int, bool] | None:
        """eCO2, TVOC y si ya completó la estabilización. None si no hay dato nuevo."""
        d = self._leer(0x02, 8)
        if not d[4] & 0x80:
            # Se reinició y volvió a modo arranque: hay que configurarlo de nuevo.
            self.t_activacion = None
            raise ErrorSensor("CCS811 en modo arranque")
        if d[4] & 0x01:
            raise ErrorSensor(f"CCS811 informa error 0x{d[5]:02X}")
        if not d[4] & 0x08:
            return None
        # Segundos enteros y estricto, igual que el firmware.
        listo = (self.t_activacion is not None
                 and int(self._reloj.ahora()) - int(self.t_activacion) > self.ESTABILIZACION_S)
        return int.from_bytes(d[0:2], "big"), int.from_bytes(d[2:4], "big"), listo


class DriverBH1750:
    def __init__(self, bus: Bus, reloj: Reloj, mtreg: int = 69, direccion: int = 0x23):
        if not 31 <= mtreg <= 254:
            raise ValueError("MTreg debe estar entre 31 y 254")
        self._bus, self._reloj, self._dir, self.mtreg = bus, reloj, direccion, mtreg

    @property
    def maximo(self) -> float:
        return 65535 / 1.2 * 69 / self.mtreg

    def leer(self) -> tuple[float, bool]:
        """Iluminancia en lux y si la lectura llegó al tope."""
        for cmd in (0x01, 0x40 | (self.mtreg >> 5), 0x60 | (self.mtreg & 0x1F), 0x20):
            self._bus.escribir(self._dir, bytes([cmd]))
        self._reloj.esperar(0.180 * self.mtreg / 69)  # máximo de la hoja de datos
        crudo = int.from_bytes(self._bus.leer(self._dir, 2), "big")
        return crudo / 1.2 * 69 / self.mtreg, crudo == 0xFFFF


__all__ = ["DriverBME280", "DriverCCS811", "DriverBH1750", "ErrorSensor", "Nack"]

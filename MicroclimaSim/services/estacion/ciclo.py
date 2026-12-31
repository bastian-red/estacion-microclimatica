"""Ciclo del ESP32: despertar, leer, guardar, transmitir, dormir.

La estación recibe sus piezas ya construidas. No sabe si detrás hay un simulador.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from contracts import ErrorADC, Evento, Lectura, Nack, Reloj, iso


@dataclass
class Hardware:
    """Lo que la estación ve del mundo."""
    bme280: Any
    ccs811: Any
    bh1750: Any
    fijar_wak: Callable[[bool], None]
    fijar_vcc_lluvia: Callable[[bool], None]
    leer_ao: Callable[[], int]
    fijar_wifi: Callable[[bool], None]


@dataclass
class Resultado:
    lecturas: list[Lectura] = field(default_factory=list)
    eventos: list[Evento] = field(default_factory=list)
    entrega_directa: bool = False


class Estacion:
    def __init__(self, nombre: str, hw: Hardware, cola: Any, enviar: Callable[[list[Lectura]], bool],
                 reloj: Reloj, semilla: int, calificar: Callable[[str, float], int],
                 modo_ccs811: int = 1, wifi_durante_lectura: bool = False,
                 lote_reenvio: int = 60, errores_sensor: tuple[type[Exception], ...] = ()):
        self.nombre, self.hw, self.cola, self._enviar = nombre, hw, cola, enviar
        self._reloj, self._semilla, self._calificar = reloj, semilla, calificar
        self._modo = modo_ccs811
        self._wifi_antes = wifi_durante_lectura
        self._lote = lote_reenvio
        self._errores = (Nack, ErrorADC, *errores_sensor)

    def ciclo(self) -> Resultado:
        r = Resultado()
        ts = iso(self._reloj.ahora())
        self.hw.fijar_wifi(self._wifi_antes)
        valores, confiable_gas = self._leer(r, ts)
        r.lecturas = [Lectura(self.nombre, v, x, ts, self._semilla, int(self._calificar(v, x)),
                              confiable_gas if v in ("eco2", "tvoc") else True)
                      for v, x in valores.items()]
        if r.lecturas:
            self.cola.guardar(r.lecturas)
        self.hw.fijar_wifi(True)
        r.entrega_directa = self._transmitir(ts)
        self.hw.fijar_wifi(False)
        return r

    def _intentar(self, r: Resultado, ts: str, tipo: str, f: Callable[[], Any]) -> Any:
        """Un sensor que falla deja un evento y no detiene a los demás."""
        try:
            return f()
        except self._errores as e:
            r.eventos.append(Evento(self.nombre, tipo, str(e), ts))
            return None

    def _leer(self, r: Resultado, ts: str) -> tuple[dict[str, float], bool]:
        v: dict[str, float] = {}
        clima = self._intentar(r, ts, "error_bme280", self.hw.bme280.leer)
        if clima:
            v["temperatura"], v["humedad"], v["presion"] = (round(clima[0], 2), round(clima[1], 2),
                                                             round(clima[2], 2))
        gas = self._intentar(r, ts, "error_ccs811", lambda: self._leer_gas(clima))
        if gas:
            v["eco2"], v["tvoc"] = float(gas[0]), float(gas[1])
        luz = self._intentar(r, ts, "error_bh1750", self.hw.bh1750.leer)
        if luz:
            v["iluminancia"] = round(luz[0], 1)
            if luz[1]:
                r.eventos.append(Evento(self.nombre, "bh1750_saturado",
                                        "lectura en el tope del sensor", ts))
        ao = self._intentar(r, ts, "error_yl83", self._leer_lluvia)
        if ao is not None:
            v["lluvia"] = float(ao)
        return v, bool(gas and gas[2])

    def _leer_gas(self, clima: tuple | None) -> tuple[int, int, bool] | None:
        self.hw.fijar_wak(False)
        self._reloj.esperar(50e-6)
        try:
            if self.hw.ccs811.t_activacion is None:
                self.hw.ccs811.iniciar(self._modo)
                # La primera muestra tarda un periodo; en modo 1 se espera aquí mismo.
                self._reloj.esperar(1.0)
            gas = self.hw.ccs811.leer()
            if clima:
                self.hw.ccs811.compensar(clima[0], clima[1])
            return gas
        except self._errores:
            self.hw.ccs811.t_activacion = None  # se reinicia en el próximo ciclo
            raise
        finally:
            self.hw.fijar_wak(True)

    def _leer_lluvia(self) -> int:
        self.hw.fijar_vcc_lluvia(True)
        self._reloj.esperar(0.01)
        try:
            return self.hw.leer_ao()
        finally:
            self.hw.fijar_vcc_lluvia(False)

    def _transmitir(self, ts_actual: str) -> bool:
        """Envía lo pendiente en orden y se detiene en el primer fallo."""
        confirmadas = []
        for muestra in self.cola.muestras_pendientes(self._lote):
            if not self._enviar(muestra):
                break
            confirmadas.append(muestra[0].ts)
        if confirmadas:
            self.cola.confirmar(self.nombre, confirmadas)
        return ts_actual in confirmadas

    def vaciar(self) -> None:
        """Repite el envío hasta agotar la cola. El enlace debe estar disponible."""
        while self.cola.pendientes():
            self._transmitir("")

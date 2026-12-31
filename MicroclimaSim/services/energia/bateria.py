"""Balance de energía: panel, batería y consumo medio por ciclo."""
from __future__ import annotations


def consumo_medio_ma(cfg: dict, paso_s: float, modo_ccs811: int = 1) -> float:
    """Corriente media vista por la batería, por componente y ciclo de trabajo."""
    c = cfg["consumo"]
    activo = (c["esp32_activo_ma"] * c["esp32_activo_s"] + c["wifi_ma"] * c["wifi_s"]) / paso_s
    return c["ccs811_modo_ma"][str(modo_ccs811)] + c["reposo_ma"] + activo


class Bateria:
    def __init__(self, cfg: dict, carga: float = 1.0):
        self._cfg = cfg
        self.capacidad = cfg["capacidad_mah"]
        self.minimo = 1 - cfg["fraccion_util"]
        self.carga = carga  # fracción de la capacidad
        self.encendida = carga > self.minimo

    def paso(self, radiacion: float, consumo_ma: float, segundos: float) -> bool:
        """Avanza el balance. Devuelve si la estación tiene energía."""
        c = self._cfg
        carga_ma = min(c["panel_w"] * radiacion / 1000 * c["eficiencia_carga"]
                       / c["tension_v"] * 1000, c["carga_max_ma"])
        gasto = consumo_ma if self.encendida else c["consumo"]["apagada_ma"]
        delta = (carga_ma - gasto) * segundos / 3600 / self.capacidad
        self.carga = min(1.0, max(0.0, self.carga + delta))
        if self.carga <= self.minimo + 1e-12:
            self.encendida = False
        elif self.carga >= self.minimo + c["histeresis"]:
            self.encendida = True
        return self.encendida

    @property
    def tension(self) -> float:
        """Aproximación lineal de una celda Li-Ion (SUP), solo para mostrar."""
        return 3.0 + 1.2 * self.carga


def autonomia_h(cfg: dict, consumo_ma: float, paso_s: float = 300) -> float:
    """Horas hasta el corte partiendo de batería llena y sin sol."""
    b, pasos = Bateria(cfg), 0
    while b.paso(0.0, consumo_ma, paso_s):
        pasos += 1
    return pasos * paso_s / 3600

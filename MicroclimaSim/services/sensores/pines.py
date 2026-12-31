"""Mapa de pines del ESP32-WROOM-32 (Anexo 1, figura 2) y su validación."""
from __future__ import annotations

from .dispositivos import ADC1

PINES = {
    "I2C_SDA": 21, "I2C_SCL": 22, "CCS811_WAK": 25, "CCS811_INT": 32,
    "YL83_VCC": 33, "YL83_AO": 34, "YL83_DO": 35, "LED": 2,
    "SPI_SCK": 18, "SPI_MISO": 19, "SPI_MOSI": 23, "SD_CS": 5,
    "LORA_NSS": 27, "LORA_RST": 14, "LORA_DIO0": 26,
}
ENTRADAS = {"CCS811_INT", "YL83_AO", "YL83_DO", "SPI_MISO", "LORA_DIO0"}


class ErrorPines(ValueError):
    pass


def validar_pines(pines: dict[str, int]) -> None:
    errores = []
    vistos: dict[int, str] = {}
    for nombre, pin in pines.items():
        if pin in vistos:
            errores.append(f"GPIO {pin} repetido en {vistos[pin]} y {nombre}")
        vistos[pin] = nombre
        if not 0 <= pin <= 39:
            errores.append(f"{nombre}: GPIO {pin} no existe")
        if 6 <= pin <= 11:
            errores.append(f"{nombre}: GPIO {pin} está reservado para la memoria flash")
        if 34 <= pin <= 39 and nombre not in ENTRADAS:
            errores.append(f"{nombre}: GPIO {pin} solo admite entrada")
    if pines.get("YL83_AO") not in ADC1:
        errores.append("YL83_AO debe estar en ADC1 (GPIO 32 a 39)")
    if errores:
        raise ErrorPines("; ".join(errores))

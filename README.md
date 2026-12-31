# Estación microclimática

Estación de bajo costo para el monitoreo ambiental urbano en Trujillo, Perú. Este repositorio reúne el firmware de la estación y el simulador con el que se verifica el diseño antes de armarla.

| Carpeta | Contenido |
|---|---|
| [PlataformIO](PlataformIO/README.md) | Firmware del ESP32-WROOM-32 (C++): sensores, control de calidad, cola en microSD, MQTT y LoRa |
| [MicroclimaSim](MicroclimaSim/README.md) | Simulador (Python): sensores emulados a nivel de registros, fallas, batería, calibración y panel web |

> **Los datos del simulador son sintéticos** (`origen = sintetico`). No son mediciones de Trujillo. El firmware compila para la placa, pero todavía no se ha probado en una.

## Inicio rápido

Requiere Python 3.11 o superior y, para el firmware nativo, un compilador de C++.

```
git clone https://github.com/bastian-red/estacion-microclimatica.git
cd estacion-microclimatica
python3 -m venv .venv
source .venv/bin/activate                  # Windows: .venv\Scripts\activate
pip install "numpy>=2" "pytest>=8" platformio

cd PlataformIO
pio test -e pruebas                        # pruebas del núcleo
pio run -e native                          # firmware para la PC

cd ../MicroclimaSim
python simular.py --panel                  # http://localhost:8000
python simular.py --firmware --dias 2      # firmware contra los sensores emulados
pytest -q
```

Mantén las dos carpetas juntas: el simulador busca el firmware en `../PlataformIO`.

## Cómo se conectan

El firmware tiene un núcleo que no depende del hardware. En la placa usa los sensores reales; en la PC, el simulador le sirve el bus I2C, la microSD y el enlace por TCP. Así se compara lo que lee el firmware con lo que leen los drivers de Python.

## Documentos

- [Especificación](MicroclimaSim/docs/ESPECIFICACION.md)
- [Escenarios de falla](MicroclimaSim/docs/ESCENARIOS.md)
- [Hojas de datos](MicroclimaSim/docs/HOJAS_DE_DATOS.md)
- [Decisiones de diseño](MicroclimaSim/docs/DECISIONES.md)

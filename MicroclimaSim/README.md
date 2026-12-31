# MicroclimaSim

Simulador de la estación microclimática. Corre en una PC, sin hardware: emula los sensores a nivel de registros, simula cuatro estaciones con clima, fallas, cortes y batería, y lo muestra en un panel web local.

> **Todo lo que produce son datos simulados.** Llevan `origen = sintetico` y no son mediciones de Trujillo. Las estaciones E1 a E4 no corresponden a direcciones reales.

## Instalación

Python 3.11 o superior.

```
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install "numpy>=2" "pytest>=8"
pip install "paho-mqtt>=2"         # opcional, solo para --mqtt
```

## Uso

```
python simular.py --escenario base --semilla 2026 --dias 30 --salida resultados/
python simular.py --panel                          # http://localhost:8000
python simular.py --firmware --dias 2              # ejecuta el firmware de ../PlataformIO
python simular.py --mqtt 127.0.0.1                 # copia los datos a un broker local
pytest -q                                          # todas las pruebas, cerca de un minuto
pytest -q -m compuerta                             # las rápidas, unos 2 s
python -m evals.correr --replicas 30               # tabla de evaluaciones, unos 30 s
```

`--firmware` necesita compilar antes el programa nativo: `pio run -e native` en `../PlataformIO`.

Cada corrida deja en la carpeta de salida:

- `lecturas.csv`: lo que recibió el servidor, con su bandera de calidad (0 válido, 1 rango, 2 tasa, 3 atípico, 4 persistencia).
- `eventos.jsonl`: errores de sensores y cortes de energía. Vacío si no hubo ninguno.
- `resumen.json`: métricas.
- `microsd/`: la cola de cada estación en SQLite.

Una nueva corrida en la misma carpeta reemplaza esos archivos.

## Documentos

- [Escenarios](docs/ESCENARIOS.md): los siete problemas del diseño y lo que demuestra cada uno.
- [Hojas de datos](docs/HOJAS_DE_DATOS.md): diferencias entre la especificación y los fabricantes.
- [Decisiones](docs/DECISIONES.md): por qué está hecho así.
- [Especificación](docs/ESPECIFICACION.md)

## Supuestos (SUP)

Se cambian en `config/`, nunca en el código. Cada archivo lista los suyos en `_SUP`.

| Archivo | Supuestos |
|---|---|
| `clima.json` | Nubosidad, variabilidad, 3 % de humedad por grado, 110 lx por W/m², CO₂ base de 420 ppm y picos de tráfico, lluvia y secado de 25 min |
| `sitios.json` | Temperatura, sombra, altitud y tráfico de cada estación |
| `sensores.json` | Sesgo, ganancia y ruido de cada sensor; niveles del YL-83; modo del CCS811 |
| `energia.json` | Consumos, eficiencia de carga e histéresis |
| `enlace.json` | Frecuencia y duración de cortes, pérdida de mensajes |
| `calidad.json` | Umbrales, fallas inyectadas y ruido del patrón de calibración |

## Límites

- **Calibración.** Corrige errores que el propio modelo introdujo en forma lineal. Un RMSE bajo verifica el procedimiento, no la exactitud del sensor real. Esa solo se conoce comparando con un instrumento patrón.
- **Referencia reconstruida.** El `sim_referencia.py` original no estaba disponible. El que hay aquí se ajustó a la tabla de la especificación, así que cumplirla no confirma por separado las cifras del informe.
- **Consumo.** Los 26 mA del CCS811 son de la hoja de datos a 1.8 V. La autonomía de 98 h depende de ese número y hay que medirlo en el módulo.
- **eCO₂.** Es una estimación del sensor a partir de compuestos orgánicos, no una medición de CO₂.
- **Lluvia.** El YL-83 indica presencia de agua, no milímetros.
- **Enlace.** Los cortes y pérdidas son un modelo, no una medición de cobertura. La opción `--mqtt` no se ha probado contra un broker Mosquitto real.
- **Firmware.** El que se ejecuta aquí es el de `../PlataformIO`, escrito junto con este simulador. No es el firmware citado en el informe semestral y no demuestra nada sobre él.

## Por revisar en el circuito

Solo DIO0 del RFM95W está conectado. El firmware usa la biblioteca `LoRa` de Sandeep Mistry, que transmite usando solo DIO0. Si se pasa a LoRaWAN, algunas bibliotecas exigen también DIO1: hay que decidirlo antes de fabricar la placa.

Tiempo en aire por paquete de 21 bytes (125 kHz, CR 4/5):

| SF7 | SF8 | SF9 | SF10 | SF11 | SF12 |
|---|---|---|---|---|---|
| 57 ms | 103 ms | 185 ms | 371 ms | 741 ms | 1483 ms |

# Especificación del simulador de la estación microclimática

Documento de partida del simulador. Se construye por fases: cada una se cierra con sus pruebas en verde.

## 1. Qué se construye

Un simulador que corre en una PC, sin hardware, y permite:

1. Emular BME280, CCS811, BH1750 y YL-83 a nivel de registros, para que un driver los lea como si fueran reales.
2. Simular cuatro estaciones con clima sintético de Trujillo, fallas, cortes de enlace y batería.
3. Ver todo en un panel web local, mover controles y exportar datos.

**Resultado medible:** detectar errores de diseño y de procesamiento antes de armar la estación. Cada corrida deja un `resumen.json` con las métricas de la sección 8.

### Lo que ya existe

`sim_referencia.py` es un modelo de comportamiento ya probado. Generó las cifras del informe final. Úsalo como oráculo numérico: la fase 2 debe reproducirlo. No emula registros ni ejecuta firmware. Eso es lo que falta construir.

> **Nota (30-12-2026):** el archivo original no estaba disponible. El `sim_referencia.py` de esta carpeta se reconstruyó a partir de las secciones 6 y 8, y se ajustó a la tabla. No es el que generó las cifras del informe. Ver [DECISIONES.md](DECISIONES.md), punto 4.

### Reglas que no se negocian

- Todo dato generado lleva `"origen": "sintetico"` en CSV, JSON, MQTT y panel. El panel muestra siempre el aviso "Datos simulados".
- Los datos simulados nunca se presentan como mediciones de Trujillo.
- Misma semilla y mismo entorno, mismo resultado. Entre equipos distintos se aceptan diferencias menores a 1e-9 por redondeo.
- Los parámetros marcados SUP son supuestos. Se cambian en `config/`, nunca dentro del código.
- Los mapas de registros de la sección 4 se contrastan con la hoja de datos del fabricante antes de programarlos. Si algo difiere, manda la hoja de datos, y se anota la diferencia.

## 2. Tecnología

- Python 3.11 o superior, `numpy`, `pytest`. Panel: biblioteca estándar `http.server`, HTML y JavaScript sin framework, y SVG para los gráficos.
- MQTT opcional: `paho-mqtt` contra un broker Mosquitto local. Sin broker, el simulador usa una cola en memoria y todo sigue funcionando.
- Almacenamiento: SQLite. El esquema se mantiene compatible con PostgreSQL.
- No usa modelos de lenguaje ni servicios externos.

## 3. Estructura

```
contracts/            esquemas compartidos (lectura, bandera de calidad, evento)
config/               clima.json, sitios.json, sensores.json, energia.json, escenarios/
services/ambiente/    verdad ambiental: T, HR, P, radiación, lux, CO2, lluvia
services/sensores/    dispositivos virtuales con registros y bus I2C
services/estacion/    ciclo del ESP32: despertar, leer, guardar, transmitir, dormir
services/enlace/      WiFi, LoRa, cortes, pérdida, reenvío desde microSD
services/energia/     panel, batería, consumo
services/calidad/     control de calidad y calibración
services/panel/       servidor local y página web
simular.py            punto de entrada, sin lógica
```

Cada servicio tiene su código, sus pruebas en `tests/`, sus evaluaciones en `evals/` y un README corto. Un servicio solo importa `contracts/`, nunca el interior de otro.

### Contrato de lectura (v1)

```json
{"v": 1, "origen": "sintetico", "estacion": "E1", "sensor": "bme280",
 "variable": "temperatura", "unidad": "C", "valor": 22.41,
 "ts": "2026-02-01T00:05:00-05:00", "bandera": 0, "semilla": 2026}
```

Tema MQTT: `pic/sim/{estacion}/{variable}`. Banderas: 0 válido, 1 rango, 2 tasa de cambio, 3 atípico, 4 persistencia. Un registro marcado no se borra.

## 4. Hardware que se emula

### Pines del ESP32-WROOM-32

| Señal | GPIO | Señal | GPIO |
|---|---|---|---|
| I²C SDA | 21 | SPI SCK | 18 |
| I²C SCL | 22 | SPI MISO | 19 |
| CCS811 WAK | 25 | SPI MOSI | 23 |
| CCS811 INT | 32 | microSD CS | 5 |
| YL-83 VCC conmutado | 33 | LoRa NSS | 27 |
| YL-83 AO (ADC1) | 34 | LoRa RST | 14 |
| YL-83 DO | 35 | LoRa DIO0 | 26 |
| LED con 330 Ω | 2 | | |

El arranque valida: sin pines duplicados, ninguna salida en GPIO 34 a 39, nada en GPIO 6 a 11, AO en ADC1.

### Bus I²C virtual

`escribir(dir, bytes)` y `leer(dir, n)`. Una dirección sin dispositivo responde NACK. Dos dispositivos con la misma dirección producen un error al construir el bus.

### BME280, dirección 0x76

| Registro | Uso |
|---|---|
| 0xD0 | identificador, devuelve 0x60 |
| 0xE0 | reinicio, se escribe 0xB6 |
| 0xF2, 0xF4, 0xF5 | ctrl_hum, ctrl_meas, config |
| 0xF3 | estado |
| 0xF7 a 0xFE | presión (3 bytes), temperatura (3), humedad (2), byte alto primero |
| 0x88 a 0xA1, 0xE1 a 0xE7 | coeficientes de calibración |

El dispositivo recibe la magnitud física, busca por bisección el valor crudo que la produce con las fórmulas de compensación de Bosch y lo publica en los registros. El driver aplica la compensación normal. `ctrl_hum` solo tiene efecto después de escribir `ctrl_meas`.

Vector de prueba para la compensación:

- T1=27504, T2=26435, T3=-1000, crudo 519888: 25.08 °C
- P1=36477, P2=-10685, P3=3024, P4=2855, P5=140, P6=-7, P7=15500, P8=-14600, P9=6000, crudo 415148: 100653 Pa

Error: ±1.0 °C, ±3 %HR, ±1 hPa. Resolución 0.01 °C.

### CCS811, dirección 0x5A

| Registro | Uso |
|---|---|
| 0x00 STATUS | bit 7 modo aplicación, bit 4 aplicación válida, bit 3 dato listo, bit 0 error |
| 0x01 MEAS_MODE | bits 6 a 4: modo de medición |
| 0x02 ALG_RESULT_DATA | eCO₂ (2 bytes), TVOC (2 bytes), estado, error, crudo (2) |
| 0x05 ENV_DATA | HR×512 y (T+25)×512, 2 bytes cada uno |
| 0x11 BASELINE | línea base |
| 0x20 HW_ID | devuelve 0x81 |
| 0xF4 APP_START | escritura sin datos, pasa de arranque a aplicación |

Comportamiento que debe reproducir:

- No responde si WAK está en alto.
- En modo arranque no mide hasta recibir APP_START.
- Modo 1 mide cada segundo, modo 2 cada 10 s, modo 3 cada 60 s.
- Durante 20 minutos tras activar la medición las lecturas se marcan como no confiables. El asentamiento inicial es de 48 horas.
- eCO₂ entre 400 y 8192 ppm. TVOC entre 0 y 1187 ppb.
- La línea base deriva (SUP). El eCO₂ es una estimación a partir de VOC, no una medición de CO₂.

### BH1750, dirección 0x23

No tiene registros, usa comandos: 0x01 encender, 0x00 apagar, 0x07 reiniciar, 0x10 alta resolución continua, 0x20 alta resolución única. MTreg se escribe en dos bytes: `0x40 | (mt >> 5)` y `0x60 | (mt & 0x1F)`.

`lux = crudo / 1.2 × 69 / MTreg`, con crudo de 16 bits.

| MTreg | Máximo |
|---|---|
| 69 (por defecto) | 54 612 lx, se satura a pleno sol |
| 31 | 121 556 lx |

La medición tarda unos 120 ms con MTreg 69. Leer antes devuelve el dato anterior.

### YL-83 con LM393

AO baja cuando la placa se moja: 4095 en seco, cerca de 1100 mojada (SUP). DO se activa bajo un umbral de 3000 (SUP). Con GPIO 33 en bajo, el módulo está apagado y la lectura no es válida. La placa sigue mojada tras la lluvia, con constante de secado de 25 minutos (SUP). Indica presencia de agua, no milímetros.

### Enlace y registro

- microSD: cola persistente. Cada muestra se guarda antes de transmitirse y se marca al confirmarse la entrega.
- Tras un corte se reenvía lo pendiente en orden, sin duplicados. La clave es estación, variable y marca de tiempo.
- RFM95W: carga útil binaria. Informar el tiempo en aire por paquete para SF7 a SF12.

### Energía

Batería de 3400 mAh, 80 % utilizable, panel de 6 V y 3 W, muestreo de 5 minutos: 28 mA de media y 97 horas sin sol, según el diseño. Los 26 mA del CCS811 en modo 1 dominan el consumo (SUP).

## 5. Problemas del diseño que el simulador debe exponer

Crea un escenario para cada uno en `config/escenarios/`:

1. `bh1750_saturado`: pleno sol con MTreg 69 y con 31.
2. `sensor_congelado`: valor repetido 6 horas. Con tres pruebas de calidad no se detecta, con cuatro sí.
3. `ccs811_ciclado`: el sensor se apaga entre muestras. Nunca completa los 20 minutos de estabilización.
4. `corte_largo`: 48 horas sin enlace. No debe perderse ninguna muestra.
5. `semana_nublada`: batería con el sitio de más sombra en agosto.
6. `adc2_con_wifi`: AO movido a un pin de ADC2. La lectura falla con WiFi activo.
7. `i2c_colgado`: un dispositivo deja de responder. La estación sigue con los demás y registra el error.

Punto por revisar en el circuito: solo DIO0 del RFM95W está conectado. Algunas bibliotecas LoRaWAN también usan DIO1 para los tiempos de recepción. Comprobarlo con la biblioteca elegida antes de fabricar la placa.

## 6. Modelo de ambiente

Tomar las ecuaciones de `sim_referencia.py`:

- Temperatura: ciclo diario con máximo a las 14:00, más anomalía diaria y ruido autocorrelacionado.
- Humedad: baja 3 puntos por cada grado sobre la media (SUP).
- Radiación: posición solar para latitud -8.11 y cielo despejado de Haurwitz, por nubosidad (SUP).
- Iluminancia: 110 lx por W/m² (SUP).
- CO₂: 420 ppm más picos de tráfico a las 7:30 y 18:30 (SUP).

| Mes | T mínima | T máxima | HR |
|---|---|---|---|
| Febrero | 19.7 °C | 26.2 °C | 84 % |
| Agosto | 15.3 °C | 20.6 °C | 85 % |

Los sitios E1 a E4 son virtuales. No corresponden a direcciones reales.

## 7. Panel web

Una sola página en `http://localhost:8000`:

- Arriba: aviso "Datos simulados", semilla, escenario, botones iniciar, pausar, velocidad y exportar CSV.
- Centro: serie de la variable elegida con tres líneas (verdad, cruda, calibrada) y los puntos marcados por calidad.
- Derecha: una tarjeta por estación con batería, enlace, muestras pendientes y última lectura.
- Abajo: controles para inyectar una falla en vivo y registro de tráfico I²C en hexadecimal.

Debe funcionar en pantalla de laptop y con teclado. Nada depende solo del color.

## 8. Pruebas y evaluaciones

### Pruebas de compuerta (menos de 2 s, en cada commit)

- Vectores de compensación del BME280 de la sección 4.
- Ida y vuelta por el bus: valor físico, registros, driver. Error máximo 0.01 °C, 0.02 %HR y 0.02 hPa sin ruido.
- Secuencia de arranque del CCS811, correcta y con APP_START omitido.
- Máximos del BH1750 con MTreg 69 y 31.
- Pines y direcciones I²C, con casos que deben fallar.
- Dos corridas con la misma semilla dan archivos idénticos.
- Reenvío tras corte sin pérdidas ni duplicados.

### Evaluaciones (30 réplicas, semillas 2026 a 2055)

| Métrica | Referencia | Se acepta |
|---|---|---|
| RMSE de temperatura sin calibrar | 0.74 °C | 0.55 a 1.05 |
| RMSE de temperatura calibrada | 0.11 °C | máximo 0.13 |
| Picos detectados | 99.96 % | mínimo 99 % |
| Sensor congelado, 3 pruebas | 0.01 % | máximo 1 % |
| Sensor congelado, 4 pruebas | 100 % | mínimo 99 % |
| Datos buenos marcados por error | 0.06 % | máximo 0.2 % |
| Lecturas diurnas saturadas, MTreg 69 | 23.3 % | 16 a 32 % |
| Lecturas diurnas saturadas, MTreg 31 | 0.25 % | máximo 1 % |
| Entrega directa | 92.5 % | 91 a 94 % |
| Entrega tras reenvío desde microSD | sin referencia | 100 % |
| Autonomía sin sol, 5 min | 98 h | 95 a 101 h |

Si una evaluación falla, corregir el modelo. No ampliar el margen para que pase.

**Límite que debe constar en el README:** la calibración corrige errores que el propio modelo introdujo en forma lineal. Un RMSE bajo verifica el procedimiento, no la exactitud del sensor real.

## 9. Fases

1. **Bus y sensores.** Los cuatro dispositivos y sus drivers. Cierra con las pruebas de compuerta de sensores.
2. **Ambiente, calidad y calibración.** Migrar `sim_referencia.py` a los servicios. Cierra al reproducir la tabla de evaluaciones.
3. **Estación, enlace y energía.** Ciclo completo con microSD y reenvío. Cierra con los siete escenarios.
4. **Panel web.** Cierra abriendo la página y recorriendo cada control.
5. **Firmware real, opcional.** Si se dispone del proyecto PlatformIO: agregar un entorno `native`, separar el acceso a hardware tras una interfaz y conectarla al bus virtual por TCP. Solo entonces se puede afirmar que el simulador ejecuta el firmware.

## 10. Comandos finales

```
python simular.py --escenario base --semilla 2026 --dias 30 --salida resultados/
python simular.py --panel
pytest -q
python -m evals.correr --replicas 30
```

## 11. Terminado significa

- Pruebas y evaluaciones en verde, con la salida mostrada.
- Los siete escenarios documentados con lo que cada uno demuestra.
- README con instalación, uso, supuestos SUP y límites.
- Ninguna salida sin la marca de origen sintético.

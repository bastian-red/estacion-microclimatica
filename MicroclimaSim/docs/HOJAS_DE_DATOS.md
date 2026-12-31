# Contraste con las hojas de datos

Fuentes: Bosch BME280 (BST-BME280-DS002, rev. 1.6), ams CCS811 (v1-06, 2019) y ROHM BH1750FVI. Cuando algo difiere de la especificación, el código sigue la hoja de datos.

## Diferencias

| Sensor | Especificación | Hoja de datos | En el código |
|---|---|---|---|
| CCS811 | eCO₂ de 400 a 8192 ppm | 400 a 29206 ppm | 400 a 29206 |
| CCS811 | TVOC de 0 a 1187 ppb | 0 a 32768 ppb | 0 a 32768 |
| CCS811 | Asentamiento inicial de 48 h | Las lecturas sirven tras 60 min de la primera operación; la resistencia cambia sobre todo en las primeras 48 h | No se simula. Para el sensor real, conviene dejarlo 48 h encendido antes de usarlo |
| BH1750 | La medición tarda unos 120 ms | 120 ms típico, 180 ms máximo | El driver espera 180 ms, en proporción a MTreg |

## Detalles que la especificación no menciona

**BME280**
- H4 y H5 comparten el registro 0xE5. Leerlos como dos enteros de 16 bits da humedad errónea.
- Una medición omitida devuelve 0x80000 (T y P) o 0x8000 (H).
- La exactitud de ±1.0 °C vale de 0 a 65 °C. A 25 °C es ±0.5 °C.

**CCS811**
- Tras bajar WAK hay que esperar 50 µs, y 1 ms tras APP_START.
- WAK en alto apaga el I²C, pero el sensor sigue midiendo. Por eso la estación puede dormir sin perder la estabilización.
- El reinicio exige escribir 0xFF seguido de 11 E5 72 8A.
- Pasar a un modo más lento exige 10 minutos en modo 0.
- Consumo a 1.8 V: 26 mA en modo 1 y 0.7 mA en modo 3. Lo que ve la batería depende del regulador del módulo: **hay que medirlo.**

**BH1750**
- El reinicio (0x07) se ignora si está apagado, y solo borra el dato.
- La medición única lo apaga al terminar, así que hay que encenderlo en cada ciclo.

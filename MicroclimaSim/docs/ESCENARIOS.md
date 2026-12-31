# Escenarios

Resultados simulados con la semilla 2026. Cada escenario declara en su JSON lo que debe demostrar, y el comando termina con código 1 si no se cumple:

```
python simular.py --escenario corte_largo --salida resultados/corte_largo
```

| Escenario | Qué compara | Resultado | Qué demuestra |
|---|---|---|---|
| `bh1750_saturado` | Cielo despejado con MTreg 69 y 31 | 53.8 % de las lecturas diurnas en el tope con 69; 0 % con 31 | El valor de fábrica no sirve a pleno sol. Hay que usar 31. |
| `sensor_congelado` | Tres y cuatro pruebas de calidad, 6 h repetidas | 0 % detectado con tres; 100 % con cuatro | Rango, tasa y atípicos no ven un sensor trabado. Falta la prueba de persistencia. |
| `ccs811_ciclado` | Alimentación permanente y cortada entre muestras | 99.1 % de lecturas confiables; 0 % si se corta | No se puede ahorrar energía apagando el CCS811: nunca se estabiliza. |
| `corte_largo` | 48 h sin enlace | 58.0 % de entrega directa; 100 % tras el reenvío; 161 lecturas repetidas descartadas | La cola en microSD no pierde ni duplica muestras. |
| `semana_nublada` | Semana cubierta de agosto en E4, CCS811 en modo 1 y 3 | Carga mínima de 80.5 % en modo 1 y 99.1 % en modo 3 | La batería alcanza incluso en el sitio con más sombra. El modo 3 baja el consumo de 27.7 a 2.4 mA. |
| `adc2_con_wifi` | AO en ADC1 (GPIO 34) y en ADC2 (GPIO 4) | 1152 lecturas de lluvia con ADC1; 0 con ADC2 | AO debe quedar en ADC1. La validación de pines rechaza el otro montaje. |
| `i2c_colgado` | El CCS811 calla 12 h | 576 errores registrados; los demás sensores, completos | Un sensor caído no detiene la estación, y el gas vuelve solo. |

`base` es el funcionamiento normal durante 30 días. Con la semilla 2026 da 89.6 % de entrega directa y 100 % tras el reenvío.

La semana nublada depende de dos supuestos que conviene medir: el consumo real del CCS811 y la eficiencia de carga (70 %).

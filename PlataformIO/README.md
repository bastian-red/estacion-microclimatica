# Firmware de la estación microclimática

ESP32-WROOM-32 con BME280, CCS811, BH1750, YL-83, microSD y RFM95W. Cada 5 minutos despierta, lee, guarda en la microSD, transmite y vuelve a dormir.

El mismo núcleo se compila para la placa y para la PC. En la PC, el hardware lo sirve [MicroclimaSim](../MicroclimaSim/README.md) por TCP.

```
lib/nucleo/       drivers, control de calidad, cola y ciclo. Solo conoce la interfaz Hal.h
src/esp32/        Hal sobre Arduino: I2C, WiFi, MQTT, LoRa, SD y sueño profundo
src/native/       Hal sobre TCP, para el simulador
test/             pruebas del núcleo en la PC
```

## Uso

```
pip install platformio
pio test -e pruebas                       # pruebas del núcleo
pio run -e native                         # programa para el simulador
pio run -e esp32dev -t upload             # placa
```

Antes de cargar la placa, copia `include/secretos.ejemplo.h` como `include/secretos.h` y completa la red, el broker y el nombre de la estación. `secretos.h` está en `.gitignore`.

Para compararlo con los drivers de Python: `python simular.py --firmware` en MicroclimaSim.

## Comportamiento

- **Hora.** NTP al arrancar y una vez al día. Sin hora válida no se guarda nada, y reintenta en un minuto.
- **Cola.** `/cola.csv` solo crece y `/cola.pos` guarda hasta dónde se confirmó. Un dato se da por entregado con el PUBACK (QoS 1). Tras un corte de energía se saltan las líneas dañadas; si se pierde la posición se reenvía todo y el servidor descarta los repetidos.
- **LoRa.** Sin WiFi se envía un aviso de 21 bytes sin confirmación. La muestra sigue pendiente en la cola.
- **CCS811.** Queda alimentado durante el sueño, en modo 1. Las lecturas de los primeros 20 minutos llevan `confiable: false`.
- **Origen.** La placa publica `medido` en `pic/{estación}/{variable}`. La versión de PC publica `sintetico` en `pic/sim/...`.
- **Pines.** `Config.h` detiene la compilación si hay pines repetidos, salidas en GPIO 34 a 39, pines de la flash o AO fuera de ADC1.

## Límites

- **No se ha probado en una placa.** El entorno `esp32dev` compila, pero WiFi, MQTT, SD, LoRa y el sueño profundo de `src/esp32` solo se verifican con el hardware.
- La conexión MQTT va sin cifrar: úsala solo en una red local de confianza.
- `/cola.csv` no se recorta. Son unos 46 KB por día, unos 17 MB por año.
- Los límites de calidad están repetidos en `Ciclo.cpp` y en `MicroclimaSim/config/calidad.json`. Si cambias uno, cambia el otro: la comparación detecta la diferencia.

# Dispositivos virtuales

`dispositivos.py` emula registros, tiempos y bus I²C. `drivers.py` los lee por el bus, como el firmware. `errores.py` añade error instrumental y fallas. `pines.py` valida la asignación del ESP32.

Evaluaciones: lecturas saturadas con MTreg 69 y 31. Pruebas en `tests/`.

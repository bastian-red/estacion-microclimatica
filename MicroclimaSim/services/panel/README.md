# Panel web

`servidor.py` atiende la página y su API en 127.0.0.1. No conoce al simulador: recibe un motor (`vivo.py`) con `estado`, `orden` y `csv`. La página está en `estatico/`, sin dependencias externas.

Sin evaluaciones: se verifica recorriendo cada control en el navegador. Pruebas en `tests/`.

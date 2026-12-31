# Decisiones

Cada una: qué se decidió, por qué y qué cuesta.

1. **Los servicios se conectan en `composicion.py`.** Un servicio solo importa `contracts/`; `tests/test_limites.py` lo comprueba. Costo: la raíz de composición es el archivo más largo.
2. **Reloj virtual.** Nada consulta la hora real, así que un mes corre en segundos y la misma semilla da archivos idénticos. El panel usa tiempo real solo para la velocidad.
3. **Un generador aleatorio por estación y magnitud.** Agregar una variable o una falla no altera las demás series.
4. **`sim_referencia.py` está reconstruido.** El original no estaba disponible. Se escribió a partir de las secciones 6 y 8 de la especificación y sus supuestos se ajustaron para caer en la tabla. Reproducirlo demuestra que la migración a servicios no cambió los cálculos. No confirma de forma independiente las cifras del informe. Si aparece el original, se reemplaza y se vuelve a correr `pytest`.
5. **Dos caminos para la misma cuenta.** Las evaluaciones usan un cálculo directo, rápido para 30 réplicas. Las corridas pasan por registros, bus, driver y cola. Una prueba exige que coincidan en 0.01 °C.
6. **Control de calidad en dos lugares.** La estación aplica rango, tasa y persistencia, que solo miran al pasado. El servidor repite el control con la serie completa y añade los atípicos. La bandera final es la del servidor.
7. **Campo `confiable` en el contrato v1.** Es un añadido: marca el gas leído durante los 20 minutos de estabilización. Un consumidor de v1 puede ignorarlo, y si falta se asume verdadero.
8. **Se guarda antes de transmitir y se confirma después.** Si se pierde la confirmación, el mensaje se repite y el servidor lo descarta por su clave (estación, variable, hora).
9. **`origen` separa lo real de lo simulado.** El firmware compilado para la placa escribe `medido` en `pic/...`; el nativo escribe `sintetico` en `pic/sim/...`. El simulador rechaza todo lo que no sea sintético.
10. **Las evaluaciones se aceptan por la media de las réplicas.** En réplicas sueltas la entrega directa sale del margen (de 89.9 a 95.3 %), porque depende de cuántos cortes toquen ese mes.
11. **MTreg 31 por defecto.** El escenario `bh1750_saturado` conserva el 69 para mostrar el problema.

Del método de trabajo elegido se usaron: contratos primero, límites entre módulos, pruebas por servicio y revisión al cerrar cada fase. No se usaron pagos, multiempresa, pruebas de carga ni despliegue, porque esto corre en una sola PC.

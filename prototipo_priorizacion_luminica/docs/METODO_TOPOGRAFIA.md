# Método topográfico del prototipo

## Qué se calcula

Para cada par zona–sitio, el ETL muestrea NASADEM a lo largo de la trayectoria entre el centroide de la zona y el receptor.

Se calculan dos magnitudes geométricas:

- **Barrera sobre línea de visión (m):** máxima diferencia positiva entre la elevación del terreno y la recta que une las elevaciones de fuente y receptor.
- **Ángulo de screening (°):** máximo exceso angular del terreno observado desde la fuente respecto del ángulo directo hacia el receptor.

Un ángulo positivo indica que alguna muestra del relieve cruza la línea de visión geométrica.

## Qué NO se afirma

Estas métricas no indican que el terreno bloquee exactamente un porcentaje determinado del skyglow. La propagación real incluye dispersión atmosférica y puede superar obstáculos topográficos.

Por eso el ranking principal permanece basado en VIIRS + distancia Duriscoe. La app incluye un **escenario geométrico estricto de sensibilidad** que anula la contribución de trayectorias bloqueadas solo para mostrar un caso límite, no como predicción física final.

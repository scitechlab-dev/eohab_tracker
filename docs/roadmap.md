# Roadmap

Ideas y mejoras planteadas para el proyecto, derivadas de la spec original
(`spec-original.txt`) y de huecos detectados en la implementación actual.

## Análisis de riesgo y zonas

- **Sitios críticos / zonas prohibidas**: cargar puntos o polígonos que deben
  quedar **fuera del radio de operación** (aeropuertos, zonas urbanas, fronteras).
- **Capa de zonas seguras**: visualizar dónde es de bajo riesgo operar.
- **Probabilidad de operar en zona de riesgo** para un punto de lanzamiento:

  ```
  P(riesgo) = (1 − simulaciones_sin_riesgo / simulaciones_totales) · 100 %
  ```

  Aprovecha que ya re-simulamos cada sitio en múltiples datasets y días: el
  histórico de aterrizajes da la distribución empírica.

## Mapa de calor de zonas frecuentadas

- **Heatmap de aterrizajes** (densidad sobre el mapa) a partir de
  `landing_lat/landing_lon` en `simulations.db`. ✅ **Implementado**
  (`lib/heatmap.py`, capa "🔥 Aterrizajes", recalculado en cada corrida).
- Pendiente: ponderar por anticipación (day_offset) o por sitio, y permitir
  filtrar el heatmap por rango de fechas.

## Optimización de sitios de lanzamiento

- **Algoritmo genético** para proponer puntos de lanzamiento. Función objetivo:
  - **Premios**: cercanía a carreteras (facilita acceso y recuperación).
  - **Castigos**: mayor altitud del terreno (más difícil), zonas urbanas (riesgo
    a personas/viviendas).
- **Reducción de costos**: minimizar el **helio consumido** (relacionado con
  `neck_lift_g`/volumen de llenado) sujeto a alcanzar la altitud de burst.

## Calidad del modelo

- **Comparación por anticipación**: explotar la pareja
  (FECHAEJECUCION, FECHATRAYECTORIA) para cuantificar cuánto se desvía la
  predicción a N días vista respecto a la del mismo día. ✅ **Implementado**
  (`storage.get_prediction_accuracy` / `get_prediction_accuracy_summary`, pestaña
  "📐 Fiabilidad"): para cada `trajectory_date` compara el aterrizaje del día 0
  (referencia) contra el de cada `day_offset` N, y agrega mediana/p90/máx por
  anticipación sobre todo el histórico del sitio.
- Pendiente: ponderar por dataset/estación, e incorporar la dispersión entre
  horas de lanzamiento (hoy el cron solo simula 12Z).

## Operación

- **Política de retención** de simulaciones antiguas (purga o compactado).
- **Endurecimiento** de exposición pública (bind a localhost + Tailscale Serve,
  o Cloudflare Access) — ver `docs/operations.md` §8.

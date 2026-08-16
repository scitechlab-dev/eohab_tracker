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
  (`lib/heatmap.py`, capa "Aterrizajes (mapa de calor)", recalculado en cada corrida).
- **Filtrar el heatmap** por sitio, anticipación, rango de fechas, globo, masa o
  diámetro. ✅ **Implementado**: `/api/heatmap` acepta los mismos filtros que
  `/api/simulations` (`app.simulation_filters`), de modo que tabla y calor
  describen siempre el mismo subconjunto (ver `docs/data.md` §7).
- Pendiente: **ponderar** las celdas por anticipación (que un aterrizaje
  previsto con 7 días pese menos que uno del mismo día) en vez de contarlas por
  igual.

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
  "Fiabilidad"): para cada `trajectory_date` compara el aterrizaje del día 0
  (referencia) contra el de cada `day_offset` N, y agrega mediana/p90/máx por
  anticipación sobre todo el histórico del sitio.
- Pendiente: ponderar por dataset/estación. La dispersión entre horas de
  lanzamiento ya se recoge (el cron simula la malla completa 00/06/12/18Z
  desde el 16-08-2026) y la clave única incluye el dataset, así que también
  es posible comparar ciclos (00Z vs 12Z) de un mismo día.

## Operación

- **Política de retención** de simulaciones antiguas (purga o compactado).
- **Endurecimiento** de exposición pública (bind a localhost + Tailscale Serve,
  o Cloudflare Access) — ver `docs/operations.md` §8.

---

# Hallazgos de la revisión del 15-08-2026

Revisión completa del código y del estado en ejecución. Los puntos 1–6 y 8
fueron **corregidos el 16-08-2026**; el detalle de cada corrección va inline.

## Críticos

**1. La cadena de datos podía pararse en silencio. ✅ Corregido.**
El 15-08-2026 el pipeline llevaba 15 días parado exactamente así: el updater
descartaba cada ciclo por "Deadline reached" (cola atascada tras días sin
descargas completas) y `simulate.py` se limitaba a omitir cada corrida. Se
reinició el contenedor updater (recuperó el ciclo 2026081518 esa misma noche)
y se añadieron las dos alertas que faltaban:
- el chip NOAA del dashboard se pone en **rojo** cuando la vigencia del
  dataset pasa de 12 h (`dashboard.js`, `loadStatus`);
- `simulate.py` lleva la cuenta de corridas consecutivas sin dataset nuevo
  (`data/simulate_state.json`) y a partir de la cuarta (~1 día) imprime un
  AVISO en `simulate.log` con el comando de diagnóstico del updater.

**2. La clave única descartaba 3 de cada 4 simulaciones. ✅ Corregido.**
La migración `storage._migrate_unique_constraint` añade `dataset_validity` a
la clave `UNIQUE` (con backup previo en `data/simulations.db.pre-unique-migration.bak`)
y `scripts/reindex_orphan_csvs.py` reinsertó los **792 CSV huérfanos** que
había en disco: la base pasó de 943 a 1735 filas (una por CSV) y el análisis
de fiabilidad de 60 a 252 pares comparables, sin simular nada nuevo.

**3. El alta pública permitía sobrescribir un sitio existente. ✅ Corregido.**
`POST /api/sites` responde **409** si el nickname ya existe; el resto de las
guardas se mantienen.

## Importantes

**4. Un alta bloqueaba el servicio ~20 s. ✅ Corregido.**
La simulación del sitio nuevo corre ahora en un hilo de fondo
(`app._simulate_site_background`) y la petición responde de inmediato con
`simulations_scheduled: true`; el front reconsulta a los 25/75 s. Si el hilo
falla, el siguiente ciclo de cron re-simula el sitio igualmente. La unit de
systemd pasa a `--workers 2 --timeout 60` (plantilla en `deploy/`).

**5. El cron y el alta no generaban la misma malla. ✅ Corregido.**
`simulate.py` usa `simulate_site_grid` (day_offset 0–7 × horas 00/06/12/18Z),
la misma malla del alta. El wrapper `simulate_site_all_days` (solo 12Z) se
eliminó por no quedar llamadores.

**6. El despliegue documentado y el real no coincidían. ✅ Corregido.**
Se documenta la realidad: dependencias vía **apt** (`python3-flask`,
`python3-gunicorn`, `python3-requests`, `python3-numpy`) y python de sistema
(`/usr/bin/python3`) en unit y cron. Sin venv.

## Menores

**7. Sin paginación ni retención.** Paginación ✅ **corregida** el 16-08-2026
(`/api/simulations` con `limit`/`offset` y `X-Total-Count`). La **retención**
sigue pendiente: los CSV no se purgan nunca y el volumen crece ~400 filas y
~5 MB al día con 3 sitios.

**8. `prune.log` se escribía dos veces. ✅ Corregido.**
El script ya solo imprime a stdout; la redirección del cron es la única
escritura en el log.

> Corregido en esta misma revisión: la documentación decía que la escritura
> estaba protegida por `X-Admin-Token` (ninguna ruta lo comprueba desde que el
> alta es pública) y `query_simulations` admitía `launch_hour` sin que la API lo
> expusiera. Ambas cosas están al día en `docs/architecture.md` y `app.py`.

---

# Hallazgos de la revisión del 16-08-2026

Segunda pasada, sobre el código ya corregido el día anterior. Todo lo de esta
sección está **corregido y cubierto por tests** (`docs/testing.md`).

## Críticos

**A. La mitad de las corridas del cron producía cero simulaciones. ✅ Corregido.**
Regresión introducida al pasar el cron de solo 12Z a la malla completa
00/06/12/18Z (punto 5 de la revisión anterior). Tawhiri responde con el **mismo**
mensaje —`"Prediction did not complete: 'hour=N'"`— en dos situaciones opuestas,
distinguibles solo por el signo de `N`: la fecha excede la ventana de pronóstico
(`hour=210`) o la hora de lanzamiento **precede** a la vigencia del ciclo NOAA
(`hour=-12`). `simulate_core` trataba ambas como fin de la malla, y como el
recorrido empieza por `day_offset 0, hora 00Z`, las corridas posteriores al ciclo
del día (las de las 15:40Z y 21:40Z) abortaban en el **primer** slot:

```
antes:  cron 21:40Z ->  0/32 slots       después:  cron 21:40Z -> 29/32 slots
        cron 15:40Z ->  0/32 slots                 cron 15:40Z -> 29/32 slots
```

Ahora el borde pasado se **omite** (y se detecta antes de llamar a Tawhiri,
comparando con `dataset_validity`: dos peticiones menos por sitio y corrida) y
solo el borde futuro corta la malla. Además `simulate.py` imprime un AVISO
explícito si una malla no produce nada, para que no vuelva a pasar en silencio.

**B. Dos ciclos NOAA del mismo día se pisaban el CSV. ✅ Corregido.**
La clave única de la tabla incluye `dataset_validity` desde el 15-08, pero el
nombre del CSV no: dos filas distintas apuntaban al mismo archivo y la segunda
sobrescribía a la primera. Que no se perdiera *todo* era casualidad — el nombre
llevaba los minutos y segundos de arranque del cron, y solo colisionaba cuando
dos corridas del mismo día arrancaban en el mismo segundo. La evidencia: donde
debería haber 4 ciclos diarios, en disco sobrevivían 2. El nombre incluye ahora
el ciclo (`…-KAYMONT1500-2026081518-ZUYAT.csv`); `reindex_orphan_csvs.py`
entiende los dos formatos.

**C. La hora de lanzamiento no era la hora de lanzamiento. ✅ Corregido.**
`_build_trajectory_dt` heredaba minutos y segundos de `run_dt`, así que un
lanzamiento "12Z" se simulaba a las 12:40:01Z y el instante cambiaba de una
corrida a otra (`launch_time`: `12:40:01`, `12:40:02`, `12:44:31`…). Comparar
12Z contra 12Z entre días —el eje del panel de fiabilidad— exige que 12Z
signifique lo mismo siempre. Ahora la hora es exacta (`HH:00:00`).

## Rendimiento

- **Paginación** de `/api/simulations` (500 por defecto, `X-Total-Count` con el
  total) y montaje de la tabla en un `DocumentFragment`: antes se serializaban
  y se insertaban en el DOM las ~1 800 filas del histórico en cada recarga, una
  por una.
- **SQLite en modo WAL** + `busy_timeout` de 30 s: hay hasta cuatro
  escritores/lectores concurrentes (2 workers, cron, hilo de alta) y el journal
  por defecto los bloqueaba entre sí. `backup_data.sh` pasa a usar la API de
  backup de SQLite, que con WAL es la única forma de obtener una copia
  consistente.
- **Consultas estrechas**: el mapa de calor pedía las 19 columnas de cada fila
  para usar dos (`query_landings`), y la evaluación AAC ocho de 19. El
  constructor de filtros (`_build_where`) ahora se comparte entre los tres
  consumidores, así que siguen describiendo el mismo subconjunto por
  construcción.
- **`init_db()` una vez por proceso**: se ejecutaba al principio de *cada*
  consulta (dos conexiones y los PRAGMA de migración por petición HTTP).
- **Altas serializadas** con un semáforo: cada alta son ~32 peticiones a
  Tawhiri, y varias simultáneas competían por la CPU de la Pi.

## Menores

- `templates/add_site.html` (124 líneas) era código muerto desde que
  `/sitios/nuevo` redirige al dashboard: eliminado.
- `storage.DEFAULT_LAUNCH_HOURS` duplicaba la constante de `simulate_core` sin
  usarse: eliminada.

## Sigue pendiente

- **Retención** de simulaciones antiguas (purga o compactado de CSV).
- **Límite de tasa** en el alta pública: con el tope de 300 sitios, una corrida
  de cron serían ~9 600 predicciones, más de lo que la Pi hace en 6 h.
- `diameter_nm` es en realidad la **distancia** lanzamiento→aterrizaje (un
  radio) y así se compara contra el radio AAC. Es correcto, pero el nombre
  invita a un error de factor 2 en un cálculo que decide cumplimiento; conviene
  renombrarlo a `distance_nm` con una migración de la columna.

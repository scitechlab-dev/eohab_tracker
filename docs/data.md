# Tratamiento de datos

Toda la persistencia vive en `site_monitor/data/` y la gestiona
`site_monitor/lib/storage.py`. Hay **tres** almacenes complementarios:

1. `sites.json` — catálogo de sitios monitoreados (JSON).
2. `simulations.db` — índice de todas las simulaciones (SQLite).
3. `simulations/*.csv` — una trayectoria completa por archivo (CSV).

Más `heatmap.json` (cache del mapa de calor, derivado) y `simulate.log` (log de cron).

---

## 1. `sites.json` — sitios monitoreados

Diccionario `nickname → sitio`. Cada sitio guarda la entrada del usuario **más**
los valores derivados por la física (ver `docs/physics.md`). Campos requeridos
(`storage.REQUIRED_SITE_FIELDS`):

```
latitude, longitude, launch_altitude,
balloon_model, gas, payload_mass_g,
target_mode, target_value, parachute_diameter_m,
ascent_rate, burst_altitude, descent_rate, neck_lift_g
```

`ascent_rate`, `burst_altitude`, `descent_rate` y `neck_lift_g` **no** los
escribe el usuario: los calcula `balloon_physics` al dar de alta el sitio, y se
persisten para que las simulaciones sean reproducibles.

> Nota histórica: sitios creados antes de incorporar la física completa pueden
> tener solo el subconjunto básico (`ascent_rate`/`burst_altitude`/`descent_rate`
> directos). El runner los simula igual.

---

## 2. Convención de nombres de los CSV de trayectoria

Cada simulación se guarda como un CSV cuyo **nombre codifica toda su identidad**
(`storage.build_filename`). Formato:

```
TRAY-<FECHAEJECUCION dd-mm-aaaa>-<FECHATRAYECTORIA dd-mm-aaaa>-<LAT>-<LON>-<ALT>-<HH-MM-SS>-<BURST>-<MASS>-<BALLOONLABEL>-<CICLONOAA>-<NICKNAME>.csv
```

Ejemplo real:

```
TRAY-16-08-2026-18-08-2026-13.555184--88.430359-0-12-00-00-30000-2900-KAYMONT1500-2026081518-ZUYAT.csv
```

| Segmento | Ejemplo | Significado |
|---|---|---|
| `TRAY` | `TRAY` | Prefijo fijo |
| FECHAEJECUCION | `16-08-2026` | **Cuándo se calculó** la simulación (día de la corrida) |
| FECHATRAYECTORIA | `18-08-2026` | **Para qué fecha** se simula el lanzamiento |
| LAT, LON | `13.55…`, `-88.43…` | Coordenadas del sitio (el `--` es el signo menos de la longitud) |
| ALT | `0` | Altitud de lanzamiento (m) |
| HH-MM-SS | `12-00-00` | Hora de lanzamiento simulada (UTC), siempre en punto |
| BURST | `30000` | Altitud de burst (m) |
| MASS | `2900` | Masa de carga útil (g) |
| BALLOONLABEL | `KAYMONT1500` | Fabricante + masa del globo |
| CICLONOAA | `2026081518` | Ciclo GFS `AAAAMMDDHH` con el que se calculó |
| NICKNAME | `ZUYAT` | Sitio |

> **El ciclo NOAA es parte del nombre desde el 16-08-2026.** La clave única de
> la tabla incluye `dataset_validity`, así que dos ciclos del mismo día son dos
> simulaciones distintas; sin el ciclo en el nombre ambas apuntaban al mismo
> CSV y la segunda **sobrescribía** a la primera (se perdió así aproximadamente
> la mitad de las trayectorias del histórico anterior a esa fecha). Los CSV
> antiguos conservan el nombre sin ciclo y `scripts/reindex_orphan_csvs.py`
> entiende ambos formatos.
>
> **La hora de lanzamiento es exacta** (`HH-00-00`) desde la misma fecha. Antes
> heredaba los minutos y segundos de la corrida del cron, de modo que un
> lanzamiento "12Z" se simulaba a las 12:40:01Z y el instante cambiaba entre
> corridas: comparar 12Z contra 12Z exige que 12Z signifique lo mismo siempre.

**Por qué separar FECHAEJECUCION y FECHATRAYECTORIA** — es el corazón del
proyecto. Permite preguntar: *"¿Qué tan distinta es la trayectoria que predije
para el 23-jun cuando la calculé el 21-jun (anticipación 2 días) frente a cuando
la calculo el mismo 23-jun?"*. Comparando simulaciones con la misma
FECHATRAYECTORIA pero distinta FECHAEJECUCION se mide la **fiabilidad del modelo
según la anticipación** (`day_offset`).

### Contenido del CSV

Columnas: `stage, datetime, latitude, longitude, altitude, dataset_validity`.
Una fila por punto de la polilínea, en orden (ascenso y luego descenso).
`dataset_validity` registra qué dataset NOAA produjo esa trayectoria.

---

## 3. `simulations.db` — índice SQLite

Tabla única `simulations` (creada por `storage.init_db`). Es el **índice
consultable**; el detalle punto a punto vive en el CSV asociado (`csv_filename`).

Clave única: `UNIQUE (site_nickname, trajectory_date, day_offset, launch_hour,
dataset_validity)` — una fila por (sitio, fecha simulada, anticipación, hora de
lanzamiento, **ciclo NOAA**). Hasta el 16-08-2026 la clave no incluía el
dataset y los 4 ciclos diarios sobrescribían la misma fila; la migración
(`storage._migrate_unique_constraint`, con backup previo) y el script
`scripts/reindex_orphan_csvs.py` lo corrigieron reindexando los CSV huérfanos.

| Columna | Tipo | Notas |
|---|---|---|
| `id` | INTEGER PK | autoincremental |
| `site_nickname` | TEXT | sitio |
| `execution_date` | TEXT `dd-mm-aaaa` | FECHAEJECUCION |
| `trajectory_date` | TEXT `dd-mm-aaaa` | FECHATRAYECTORIA |
| `day_offset` | INTEGER | 0 = mismo día, …, 7 |
| `launch_time` | TEXT `HH:MM:SS` | hora de lanzamiento simulada |
| `launch_lat/lon/altitude` | REAL | punto de lanzamiento |
| `burst_altitude` | REAL | m |
| `payload_mass_g` | REAL | g |
| `balloon_model` | TEXT | código (`k1500`, …) |
| `dataset_validity` | TEXT | dataset NOAA usado |
| `landing_lat/lon` | REAL | aterrizaje (último punto) |
| `diameter_nm` | REAL | diámetro de operación (millas náuticas) |
| `csv_filename` | TEXT | enlace al CSV de detalle |
| `created_at` | TEXT ISO-8601 | timestamp de guardado |

### Consultas y filtros (`query_simulations`)

El dashboard filtra por: `site`, `balloon_model`, `day_offset`, `launch_hour`,
rango de `execution_date`, rango de `trajectory_date`, `payload_mass_g`, y
`diameter_nm` mín/máx. Como las fechas se guardan `dd-mm-aaaa` (texto), el
filtrado por rango las reordena en SQL a `aaaammdd` (`substr(...)`) para poder
compararlas correctamente.

La traducción de filtros a SQL vive en `storage._build_where`, y la comparten
la tabla, el mapa de calor (`query_landings`) y la evaluación AAC
(`get_radius_compliance`): los tres describen por construcción el **mismo
subconjunto**. Cada consumidor pide solo las columnas que necesita — el mapa de
calor, dos; la tabla, todas.

### Paginación

`query_simulations(filters, limit, offset)` acota el resultado y
`count_simulations(filters)` devuelve el total sin traer las filas. La API
(`/api/simulations`) aplica un límite por defecto de 500 filas (máximo 5000) y
publica el total en la cabecera **`X-Total-Count`**; el dashboard avisa cuando
la tabla está recortada. Con la malla completa el histórico crece ~400
filas/día, así que servirlo entero dejó de ser viable.

---

## 4. Normalización de coordenadas

- **Longitud hacia Tawhiri**: Tawhiri exige `[0, 360)`. El cliente envía
  `longitude % 360` (`tawhiri_client.predict`).
- **Longitud al guardar/mostrar**: Tawhiri devuelve `[0, 360)`; se normaliza a
  `[-180, 180]` con `((lon + 180) % 360) − 180` (`storage._normalize_longitude`)
  para almacenamiento y para Leaflet.

---

## 5. Datos de clima (`weather.py`, vía Open-Meteo)

Independientes de Tawhiri; alimentan los chips y las capas del mapa. Fuente:
**Open-Meteo** (modelo GFS), zona horaria `America/El_Salvador`.

- **Clima diario** (`get_daily_weather`): para un punto (por defecto el centroide
  de El Salvador) y una fecha → probabilidad de lluvia, temperatura máx/mín,
  amanecer y atardecer.
- **Malla de clima** (`get_weather_grid`): rejilla regular `6×6` sobre el
  recuadro de El Salvador `(13.05, 14.45, −90.13, −87.69)` en **una sola
  petición** (Open-Meteo acepta coordenadas múltiples). Cada punto trae
  probabilidad de lluvia, precipitación (mm), velocidad y dirección de viento, y
  temperatura máx. El frontend lo pinta como capas de **lluvia**, **viento**
  (flechas) y **temperatura** (mapa de color).

Si la fecha cae fuera de la ventana de pronóstico o falla la red, devuelven
`None` y la API responde 502 con mensaje legible.

---

## 6. Idempotencia y retención

- **Idempotencia**: `simulate.py` compara el dataset NOAA actual con el de la
  última corrida (`get_last_dataset_validity`); si no cambió, **no** re-simula.
  Así, aunque el cron dispare de más, no se duplican simulaciones del mismo
  dataset. Las omisiones consecutivas se cuentan en `data/simulate_state.json`
  y a partir de la cuarta (~1 día sin datos nuevos) se imprime un AVISO en el
  log: es la señal de que el updater puede estar atascado.
- **Bordes de la ventana de pronóstico**: `simulate_core` recorre la malla en
  orden cronológico y trata sus dos extremos de forma distinta, porque Tawhiri
  los reporta con el **mismo** mensaje (`"Prediction did not complete:
  'hour=N'"`) y solo el signo de `N` los distingue:

  | Borde | Mensaje | Qué significa | Qué hace el runner |
  |---|---|---|---|
  | Pasado | `hour=-12.0` | La hora de lanzamiento precede a la vigencia del ciclo NOAA (p. ej. simular las 00Z con el ciclo 12Z del mismo día) | **Omite ese slot** y sigue (`BeforeDatasetStart`) |
  | Futuro | `hour=210.0` | La fecha excede la ventana GFS cargada (~192 h) | **Corta la malla**: lo que sigue es aún más tarde (`OutOfForecastWindow`) |

  Los slots del borde pasado se detectan **antes** de llamar a Tawhiri
  comparando la hora de lanzamiento con `dataset_validity`, así que no cuestan
  ni una petición. Confundir ambos bordes dejaba en cero la mitad de las
  corridas de cron (ver `docs/roadmap.md`, revisión del 16-08-2026).
- **Retención**: hoy no hay purga automática; cada simulación deja un CSV + una
  fila. Con la clave única que incluye el dataset el crecimiento es de
  ~32 filas/CSV por sitio y corrida (8 días × 4 horas) — unas 400 filas y ~5 MB
  al día con 3 sitios —, así que la política de retención es candidata de
  roadmap. La API pagina para que el volumen no llegue al navegador.

---

## 7. Mapa de calor de aterrizajes (`heatmap.json`)

`lib/heatmap.py` agrega los puntos de aterrizaje (`landing_lat/landing_lon`) de
**todas** las simulaciones en celdas de rejilla de `0.05°` (~5.5 km) y cuenta
cuántas caen en cada celda. El resultado es un cache:

```json
{ "points": [[lat, lon, peso], ...], "max": 4, "count": 32, "cells": 21,
  "cell_deg": 0.05, "filtered": false }
```

Se **recalcula automáticamente** (escritura atómica con `os.replace`) cada vez
que se generan simulaciones: al final de `simulate.py` y tras un alta de sitio.
El front lo dibuja como capa Leaflet.heat. Al ser derivado, si se borra se
regenera solo (`load_cache` lo reconstruye al vuelo).

### Mapa de calor filtrado

`compute(filters=…)` acepta **el mismo diccionario de filtros** que
`query_simulations`, y `/api/heatmap` lo alimenta con los mismos parámetros de
query string que `/api/simulations` (ambos usan `app.simulation_filters`). El
resultado:

| Petición | Qué devuelve | Coste |
|---|---|---|
| `/api/heatmap` | El cache del histórico completo (`filtered: false`) | lectura de un JSON |
| `/api/heatmap?site=ZUYAT&day_offset=1` | Solo esos aterrizajes (`filtered: true`) | consulta SQLite + agregación |

Así el calor y la tabla nunca se contradicen: para un mismo filtro,
`count` del heatmap es exactamente el número de filas de `/api/simulations`.
Solo se cachea la vista sin filtros; las filtradas se calculan al vuelo porque
son una consulta indexada sobre una tabla pequeña.

---

## 8. Persistencia y backups

Los datos **persisten entre redeploys/recompilaciones**: viven en
`site_monitor/data/` en el disco del host, fuera de cualquier build o contenedor;
el esquema usa `CREATE TABLE IF NOT EXISTS` y el código nunca hace `DROP`/`DELETE`.

La base está en modo **WAL** (`PRAGMA journal_mode=WAL`, lo fija `init_db`):
hay hasta cuatro escritores/lectores simultáneos (los 2 workers de gunicorn, el
cron y el hilo de alta) y con el journal por defecto la corrida del cron
bloqueaba al dashboard. Las conexiones usan además `busy_timeout` de 30 s.

Backup automático diario vía `scripts/backup_data.sh` (cron, conserva 7 en
`~/eohab-backups/`). Lo crítico a respaldar:

```
sites.json          # catálogo de sitios (pequeño, crítico)
simulations.db      # índice (reconstruible desde CSVs, pero cómodo)
simulations/        # trayectorias históricas (la "memoria" del proyecto)
admin_token.txt     # secreto, si existe
```

> Con WAL, copiar `simulations.db` "en crudo" puede dejar fuera las
> transacciones que aún viven en el `-wal` (justo las de la última corrida). El
> script usa la **API de backup de SQLite** para obtener una copia consistente
> aunque haya escrituras en curso, y respalda esa copia.

`heatmap.json` y `simulate.log` son prescindibles (derivado / log). Ver
`docs/operations.md` §6 para restaurar.

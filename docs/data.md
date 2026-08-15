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
TRAY-<FECHAEJECUCION dd-mm-aaaa>-<FECHATRAYECTORIA dd-mm-aaaa>-<LAT>-<LON>-<ALT>-<HH-MM-SS>-<BURST>-<MASS>-<BALLOONLABEL>-<NICKNAME>.csv
```

Ejemplo real:

```
TRAY-21-06-2026-23-06-2026-13.555184086646742--88.43035912748475-0-00-59-33-30000-2900-KAYMONT1500-OMM.csv
```

| Segmento | Ejemplo | Significado |
|---|---|---|
| `TRAY` | `TRAY` | Prefijo fijo |
| FECHAEJECUCION | `21-06-2026` | **Cuándo se calculó** la simulación (día de la corrida) |
| FECHATRAYECTORIA | `23-06-2026` | **Para qué fecha** se simula el lanzamiento |
| LAT, LON | `13.55…`, `-88.43…` | Coordenadas del sitio (el `--` es el signo menos de la longitud) |
| ALT | `0` | Altitud de lanzamiento (m) |
| HH-MM-SS | `00-59-33` | Hora de lanzamiento simulada (UTC) |
| BURST | `30000` | Altitud de burst (m) |
| MASS | `2900` | Masa de carga útil (g) |
| BALLOONLABEL | `KAYMONT1500` | Fabricante + masa del globo |
| NICKNAME | `OMM` | Sitio |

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

El dashboard filtra por: `site`, `balloon_model`, `day_offset`, rango de
`execution_date`, rango de `trajectory_date`, `payload_mass_g`, y `diameter_nm`
mín/máx. Como las fechas se guardan `dd-mm-aaaa` (texto), el filtrado por rango
las reordena en SQL a `aaaammdd` (`substr(...)`) para poder compararlas
correctamente.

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
  Así, aunque el cron dispare de más, no se duplican simulaciones del mismo dataset.
- **Ventana de pronóstico**: `simulate_core` recorre `day_offset` 0→7 y se
  **detiene** en cuanto Tawhiri responde "fuera de ventana" (`OutOfForecastWindow`),
  evitando peticiones inútiles para días sin datos GFS.
- **Retención**: hoy no hay purga automática; cada simulación deja un CSV + una
  fila. El crecimiento es modesto (≈ 8 archivos por sitio por dataset). Una
  política de retención es candidata de roadmap.

---

## 7. Mapa de calor de aterrizajes (`heatmap.json`)

`lib/heatmap.py` agrega los puntos de aterrizaje (`landing_lat/landing_lon`) de
**todas** las simulaciones en celdas de rejilla de `0.05°` (~5.5 km) y cuenta
cuántas caen en cada celda. El resultado es un cache:

```json
{ "points": [[lat, lon, peso], ...], "max": 4, "count": 32, "cells": 21, "cell_deg": 0.05 }
```

Se **recalcula automáticamente** (escritura atómica con `os.replace`) cada vez
que se generan simulaciones: al final de `simulate.py` y tras un alta de sitio.
El front lo dibuja como capa Leaflet.heat. Al ser derivado, si se borra se
regenera solo (`load_cache` lo reconstruye al vuelo).

---

## 8. Persistencia y backups

Los datos **persisten entre redeploys/recompilaciones**: viven en
`site_monitor/data/` en el disco del host, fuera de cualquier build o contenedor;
el esquema usa `CREATE TABLE IF NOT EXISTS` y el código nunca hace `DROP`/`DELETE`.

Backup automático diario vía `scripts/backup_data.sh` (cron, conserva 7 en
`~/eohab-backups/`). Lo crítico a respaldar:

```
sites.json          # catálogo de sitios (pequeño, crítico)
simulations.db      # índice (reconstruible desde CSVs, pero cómodo)
simulations/        # trayectorias históricas (la "memoria" del proyecto)
```

`heatmap.json` y `simulate.log` son prescindibles (derivado / log). Ver
`docs/operations.md` §6 para restaurar.

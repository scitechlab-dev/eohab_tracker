# eohab_tracker — Monitoreo y Predicción de Trayectorias HAB

Plataforma self-hosted (Raspberry Pi 5) para **monitorear sitios candidatos de
lanzamiento de globos de gran altitud (HAB)** y predecir sus trayectorias usando
el motor **Tawhiri** (CUSF / SondeHub) con datos meteorológicos **GFS de NOAA**.

El sistema vigila N sitios, y en cada nuevo ciclo de datos NOAA simula —para cada
sitio— el lanzamiento de **hoy** y de los **próximos días dentro de la ventana de
pronóstico** (day_offset 0–7). Así se puede comparar a posteriori qué tan fiable
es la predicción según la anticipación con la que se calculó.

Sitio público: **https://hab.scitechlab-dev.com**

El dashboard es de **acceso público**: cualquier visitante puede explorar el
mapa, ver el historial de simulaciones y **agregar lugares a monitorear** desde
la interfaz. Incluye un botón **"i"** con la explicación del proyecto, forma de
uso, créditos (Equipo de Investigación del proyecto EOHAB) y contacto
(`scitechlab.dev@gmail.com`). La **gestión del servidor** (SSH/VNC/systemd) es
aparte y va **solo por Tailscale** — ver `docs/operations.md` §4 y §7.

Capas del mapa: 5 tipos de mapa base y 7 capas de datos combinables —sitios,
**radio máximo AAC (5 nm)** alrededor de cada sitio, trayectorias, **mapa de
calor de zonas de aterrizaje** y precipitación/temperatura/viento de NOAA sobre
El Salvador—, con botones para **mostrar u ocultar todas de una vez**. Los
**filtros gobiernan el tablero completo**: la tabla, las trayectorias dibujadas
y el mapa de calor describen siempre el mismo subconjunto de simulaciones. La
pestaña **“AAC”** evalúa el cumplimiento regulatorio por sitio y período
(distancias de aterrizaje, probabilidad de superar el radio máximo e intervalo
de confianza). Detalle en [`docs/frontend.md`](docs/frontend.md).

---

## Mapa de la documentación

| Documento | Contenido |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Arquitectura de infraestructura: servicios, puertos, planos público/administración, flujo de datos, Docker, túnel, cron. |
| [`docs/physics.md`](docs/physics.md) | **Física del proyecto**: cómo se calcula ascenso, altitud de burst, velocidad de descenso, sustentación, diámetro de operación. Todas las fórmulas. |
| [`docs/data.md`](docs/data.md) | **Tratamiento de datos**: esquema de `simulations.db`, convención de nombres de CSV, `sites.json`, normalización de trayectorias, datos de clima, mapa de calor filtrable. |
| [`docs/frontend.md`](docs/frontend.md) | **La interfaz**: identidad visual y favicon, capas del mapa y "mostrar/ocultar todo", trayectorias superpuestas, filtros que gobiernan el tablero, panel de fiabilidad, adaptación a celular. |
| [`docs/testing.md`](docs/testing.md) | **Los tests**: cómo correrlos, qué cubre cada módulo, los casos de regresión y cómo añadir uno nuevo. |
| [`docs/operations.md`](docs/operations.md) | Operación: arrancar/parar/reiniciar servicios, cron, reapuntar/revertir el túnel, backups, troubleshooting. |
| [`docs/roadmap.md`](docs/roadmap.md) | Mejoras pendientes y futuras (zonas de riesgo, análisis estadístico, optimización de sitios). |
| [`docs/spec-original.txt`](docs/spec-original.txt) | Notas/spec original del usuario, preservadas verbatim. |
| [`deploy/`](deploy/) | Plantillas de despliegue: unit systemd, crontab y config de Cloudflare (sin secretos). |

---

## Estructura del proyecto

```
eohab_tracker/
├── README.md                  ← este archivo (referencia principal)
├── docs/                      ← documentación detallada
│   ├── architecture.md
│   ├── physics.md
│   ├── data.md
│   ├── frontend.md
│   ├── testing.md
│   ├── operations.md
│   ├── roadmap.md
│   └── spec-original.txt
│
├── site_monitor/              ← LA aplicación web (Flask + Leaflet)
│   ├── app.py                 ← rutas HTTP / API REST
│   ├── simulate.py            ← runner disparado por cron en cada ciclo NOAA
│   ├── requirements.txt
│   ├── lib/                   ← lógica de dominio
│   │   ├── balloon_physics.py ← física globo/paracaídas (ver docs/physics.md)
│   │   ├── geo.py             ← haversine, diámetro de operación (nm)
│   │   ├── tawhiri_client.py  ← cliente del motor Tawhiri (localhost:8000)
│   │   ├── simulate_core.py   ← orquesta sim. de un sitio para day_offset 0..7
│   │   ├── storage.py         ← sites.json + SQLite + CSV de trayectorias
│   │   ├── weather.py         ← clima diario y malla (Open-Meteo / GFS)
│   │   └── heatmap.py         ← mapa de calor de aterrizajes (cache en data/)
│   ├── scripts/
│   │   ├── backup_data.sh           ← backup diario de data/ (cron, conserva 7)
│   │   ├── prune_noaa_datasets.sh   ← poda datasets GFS viejos (cron)
│   │   ├── regenerate_simulations.py ← re-simula la malla completa de todos los sitios
│   │   └── reindex_orphan_csvs.py   ← reindexa CSV huérfanos en la BD (idempotente)
│   ├── tests/                 ← suite unittest, 160 casos (ver docs/testing.md)
│   ├── templates/             ← HTML (dashboard de vista única + modal info "i")
│   ├── static/                ← JS/CSS/favicon del dashboard (ver docs/frontend.md)
│   └── data/                  ← DATOS (no es código; persisten entre redeploys)
│       ├── sites.json         ← sitios monitoreados
│       ├── simulations.db     ← índice SQLite de todas las simulaciones
│       ├── simulations/       ← un CSV por trayectoria (ver docs/data.md)
│       ├── heatmap.json       ← cache del mapa de calor (se regenera solo)
│       ├── simulate_state.json ← contador de corridas sin dataset nuevo
│       └── simulate.log       ← log de las corridas de cron
│
├── deploy/                    ← plantillas de despliegue (systemd, cron, cloudflared)
│
├── tawhiri-docker-compose/    ← BACKEND: stack Docker de Tawhiri
│   │                             (API de predicción + downloader de GFS NOAA)
│   └── ...                     ← contenedores: tawhiri (:8000) + updater
│
└── leaflet_predictor/         ← REFERENCIA: clon del predictor SondeHub/CUSF
                                  (origen del burst-calculator portado a
                                  lib/balloon_physics.py). No es parte del
                                  servicio en producción.
```

---

## Componentes en una línea

- **Tawhiri** (Docker, `localhost:8000`): motor de predicción de trayectorias. Backend interno, **no expuesto**.
- **updater** (Docker): descarga los datasets GFS de NOAA cada ciclo (00/06/12/18 UTC).
- **site_monitor** (Flask/gunicorn, `:8002`, `site-monitor.service`): la web. Dashboard de vista única + API + proxy a Tawhiri.
- **cron `simulate.py`**: cada 6 h corre las simulaciones de todos los sitios (day_offset 0–7) con el dataset NOAA más reciente.
- **cloudflared** (`cloudflared.service`): túnel que publica `hab.scitechlab-dev.com → localhost:8002`.
- **Tailscale**: plano de administración privado (SSH, VNC). Separado del plano público.
- **Open-Meteo**: API externa de clima (basada en GFS) para El Salvador.

Detalle completo en [`docs/architecture.md`](docs/architecture.md).

## Arranque rápido (local)

```bash
# La app ya corre como servicio:
systemctl status site-monitor       # web en :8002
systemctl status cloudflared        # túnel público
crontab -l                          # corridas de simulación

# Forzar una corrida de simulaciones ahora:
cd ~/Documents/eohab_tracker/site_monitor && python3 simulate.py

# Tests (no tocan data/ ni la red; <1 s):
cd ~/Documents/eohab_tracker/site_monitor && python3 -m unittest discover -s tests -t .
```

Operación y reversión detalladas en [`docs/operations.md`](docs/operations.md).

---

## Instalación en una máquina nueva (desde cero)

Pasos para levantar el proyecto en otro dispositivo (probado en Raspberry Pi 5,
Python 3.13). Los archivos de despliegue de referencia están en [`deploy/`](deploy/).

**1. Clonar el repositorio**
```bash
git clone https://github.com/scitechlab-dev/eohab_tracker.git
cd eohab_tracker
```

**2. Backend de predicción (Tawhiri) — clone externo, no incluido en este repo**
```bash
# Stack Docker de Tawhiri + updater de GFS (projecthorus). Expone la API en :8000.
git clone https://github.com/projecthorus/tawhiri-docker-compose.git
cd tawhiri-docker-compose && docker compose up -d && cd ..
# La primera descarga de datasets GFS por el updater tarda; verifica con:
#   curl -s localhost:8000/api/datasetcheck
```

**3. Dependencias de Python de la web**

El servicio usa el Python del sistema (`/usr/bin/python3`, así lo invocan la
unit de systemd y el cron) con los paquetes de la distribución:
```bash
sudo apt install python3-flask python3-gunicorn python3-requests python3-numpy
# equivalente: pip install -r site_monitor/requirements.txt
```

**4. Probar la web a mano**
```bash
cd site_monitor
python3 -m unittest discover -s tests -t .   # 160 tests, sin red ni datos reales
python3 app.py                               # http://localhost:8002
```
`data/` (SQLite + CSV + sitios + heatmap) se crea solo en el primer arranque.

**5. Servicios permanentes (systemd) y tareas programadas (cron)**
```bash
# Web como servicio (ajusta usuario/ruta en el archivo si difieren):
sudo cp deploy/site-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now site-monitor

# Simulaciones + backup + poda (revisa las rutas antes):
crontab deploy/crontab.example      # o pégalas con: crontab -e

# Publicación pública opcional (Cloudflare Tunnel):
#   ver deploy/cloudflared-config.example.yml y docs/operations.md §5
```

> **Lo que NO está en el repo** (por diseño): la carpeta `site_monitor/data/`
> (estado de runtime + `admin_token.txt` secreto; se respalda aparte), el backend
> `tawhiri-docker-compose/` y el `leaflet_predictor/` de referencia (clones de
> projecthorus con su propio git), y el JSON de credenciales del túnel. Ver
> [`.gitignore`](.gitignore) y [`deploy/`](deploy/).

# Arquitectura de la infraestructura

## 1. Vista general

```
                          INTERNET
                              │  HTTPS (SSL de Cloudflare)
                              ▼
                       ┌─────────────┐
                       │ Cloudflare  │   hab.scitechlab-dev.com
                       └──────┬──────┘
                              │  túnel cifrado (QUIC, saliente)
        ════════════════ Raspberry Pi 5 (scitechlab-pi) ════════════════
                              │
                   cloudflared.service (systemd)
                              │  http://localhost:8002
                              ▼
   ┌───────────────────────────────────────────────────────────┐
   │  site-monitor.service  (Flask + gunicorn, 0.0.0.0:8002)    │
   │  · Dashboard Leaflet de vista única        (GET /)          │
   │  · API REST                                (GET/POST /api/*)│
   │  · Escritura protegida por X-Admin-Token                   │
   └───────┬───────────────────────────────┬───────────────────┘
           │ http://localhost:8000          │ https (saliente)
           ▼                                ▼
   ┌────────────────────┐          ┌────────────────────┐
   │ Tawhiri (Docker)   │          │ Open-Meteo (nube)  │
   │ :8000  API predic. │          │ clima GFS El Salv. │
   └─────────┬──────────┘          └────────────────────┘
             │ lee datasets GFS
             ▼
   ┌────────────────────┐
   │ updater (Docker)   │  descarga GFS de NOAA cada ciclo
   │ datasets GFS NOAA  │
   └────────────────────┘

   cron: simulate.py ──(cada 6 h)──> site_monitor/lib ──> Tawhiri ──> data/
```

## 2. Separación de planos (seguridad)

La Pi mantiene **dos planos estrictamente separados**:

| Plano | Vía | Qué expone |
|---|---|---|
| **Público** | Cloudflare Tunnel | **Solo** `site_monitor` (`:8002`) en `hab.scitechlab-dev.com`. Lectura pública; escritura por token. |
| **Administración** | Tailscale (red privada) | SSH (`:22`), VNC/wayvnc (`:5900`). Nunca por el túnel público. |

Reglas que se respetan:

- Tawhiri (`:8000`) **nunca** se publica directamente; es backend interno. El
  dashboard lo consume por `localhost`. Verificado: `…/api/v1/` público → 404.
- SSH/VNC **no** están en el `config.yml` de cloudflared.
- No se abren puertos en el router/firewall: todo lo público sale por el túnel.

## 3. Servicios y puertos

| Servicio | Gestión | Bind | Rol |
|---|---|---|---|
| `tawhiri-docker-compose-tawhiri-1` | Docker | `0.0.0.0:8000` | API de predicción de trayectorias |
| `tawhiri-docker-compose-updater-1` | Docker | — | Descarga datasets GFS de NOAA |
| `site-monitor.service` | systemd | `0.0.0.0:8002` | Web (dashboard + API + proxy) |
| `cloudflared.service` | systemd | saliente | Túnel público → `localhost:8002` |
| cron `simulate.py` | crontab usuario | — | Simulaciones periódicas |
| cron `backup_data.sh` | crontab usuario | — | Backup diario de `data/` (conserva 7) |

> El predictor de referencia `leaflet_predictor` se servía en `:8001`
> (`leaflet-predictor.service`); se **retiró** por no formar parte del servicio
> en producción (queda como carpeta de referencia, sin servir).

> **Nota sobre el bind `0.0.0.0:8002`.** La web escucha en todas las interfaces
> para ser accesible también por Tailscale (uso de administración cómodo desde
> otros dispositivos). El acceso público pasa por el túnel a `localhost`. Si se
> quisiera blindar, se puede cambiar el bind a `127.0.0.1` y usar Tailscale Serve
> para el acceso interno; ver `docs/operations.md`.

## 4. Stack de software

| Capa | Tecnología |
|---|---|
| Predicción | **Tawhiri** (OCaml/Python, CUSF/SondeHub) en Docker |
| Datos meteo de vuelo | **GFS de NOAA** (descargados por el `updater`) |
| Clima de superficie | **Open-Meteo** (API pública, modelo GFS), zona El Salvador |
| Backend web | **Python 3.13 + Flask**, servido con **gunicorn** |
| Persistencia | **SQLite** (índice) + **CSV** (trayectorias) + **JSON** (sitios) |
| Frontend | **Leaflet** + JS vanilla (sin build step), 5 capas de mapa base |
| Publicación | **Cloudflare Tunnel** (`cloudflared`) |
| Programación | **cron** (crontab del usuario) |

## 5. Flujo de datos extremo a extremo

### a) Ciclo automático de simulación (cron)

1. NOAA publica un nuevo dataset GFS (ciclos 00/06/12/18 UTC).
2. El contenedor `updater` lo descarga; Tawhiri lo carga.
3. `cron` dispara `simulate.py` a las **:40 de las 03/09/15/21** (≈ con margen tras cada ciclo).
4. `simulate.py`:
   - consulta a Tawhiri la **vigencia del dataset** actual (`/api/datasetcheck`);
   - si es el **mismo** dataset ya usado en la última corrida → se omite (idempotente);
   - para **cada sitio** en `sites.json`, simula `day_offset = 0..7`
     (lanzamiento hoy, mañana, …) deteniéndose al salir de la ventana de pronóstico;
   - guarda cada trayectoria como **CSV** + una fila en **`simulations.db`**.

### b) Petición del usuario (dashboard)

1. El navegador carga el dashboard (`GET /`) y consulta la API:
   `/api/status`, `/api/sites`, `/api/simulations`, `/api/weather`, `/api/weather/grid`, `/api/balloons`.
2. El usuario filtra el historial de simulaciones (por sitio, modelo de globo,
   day_offset, rango de fechas de ejecución/trayectoria, masa, diámetro de operación).
3. Al elegir una simulación, `/api/simulations/<id>/trajectory` lee su CSV y la
   dibuja en el mapa (ascenso + descenso, lanzamiento y aterrizaje).
4. Las capas de clima (lluvia/viento/temperatura) se pintan desde
   `/api/weather/grid` sobre el recuadro de El Salvador, y el **mapa de calor de
   aterrizajes** desde `/api/heatmap` (capa "🔥 Aterrizajes").

### c) Alta de un sitio (pública, con guardas)

1. `POST /api/sites` **sin clave** (función pública del dashboard). Guardas:
   nickname 1–24 chars seguros, coordenadas válidas, tope de 300 sitios.
2. `balloon_physics` calcula ascenso/burst/descenso a partir de la física del
   globo y paracaídas (ver `docs/physics.md`).
3. Se persiste en `sites.json` y se dispara una **simulación inmediata** (day 0–7)
   con el último dataset; el siguiente ciclo de cron lo re-simulará. Tras simular
   se **recalcula el mapa de calor** de aterrizajes (`heatmap.json`).

> "Alta de sitio" es contenido público de la app; la **gestión del servidor**
> (SSH/VNC/systemd) es otra cosa y va solo por Tailscale (ver §2).

## 6. Dependencias externas

- **NOAA GFS** — modelo de pronóstico global; insumo del motor Tawhiri.
- **Open-Meteo** — clima de superficie (precipitación, viento, temperatura,
  amanecer/atardecer) para El Salvador. Sin API key.
- **Cloudflare** — DNS, SSL y túnel. Dominio `scitechlab-dev.com` en Cloudflare Registrar.
- **Tiles de mapa** — CARTO (claro/oscuro), Esri World Imagery (satélite),
  OpenTopoMap (relieve), OpenStreetMap (calles). Sin API key de pago.

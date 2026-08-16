# Operación y mantenimiento

Rutas base:
- App: `~/Documents/eohab_tracker/site_monitor`
- Datos: `~/Documents/eohab_tracker/site_monitor/data`
- Config del túnel: `~/.cloudflared/config.yml` (fuente) y `/etc/cloudflared/config.yml` (la que lee el servicio).

---

## 1. Servicios systemd

```bash
# Web (dashboard + API), puerto 8002
systemctl status site-monitor
sudo systemctl restart site-monitor
sudo systemctl stop site-monitor
journalctl -u site-monitor -f

# Túnel público
systemctl status cloudflared
sudo systemctl restart cloudflared
journalctl -u cloudflared -f
```

Ambos están `enabled` → arrancan solos tras un reinicio o corte de luz.
`site-monitor` y `cloudflared` usan `Restart=always`/`on-failure`.

Tras editar código en `site_monitor/` (Python/templates/JS): `sudo systemctl restart site-monitor`.

---

## 2. Simulaciones (cron)

Entradas en el crontab del usuario (`crontab -l`; plantilla versionada en
[`deploy/crontab.example`](../deploy/crontab.example)):

```
# Simulaciones (cada 6 h, con margen tras los ciclos NOAA 00/06/12/18 UTC)
40 3,9,15,21 * * * /usr/bin/python3 .../site_monitor/simulate.py >> .../data/simulate.log 2>&1
# Backup diario de data/ (conserva 7) — ver §6
10 3 * * *        .../site_monitor/scripts/backup_data.sh >> ~/eohab-backups/backup.log 2>&1
# Poda de datasets GFS de NOAA antiguos (libera disco tras cada ciclo)
50 3,9,15,21 * * * .../site_monitor/scripts/prune_noaa_datasets.sh >> .../data/prune.log 2>&1
```

`simulate.py` corre **cada 6 h** (≈ con margen tras los ciclos NOAA 00/06/12/18
UTC). Es idempotente: si el dataset no cambió desde la última corrida, no hace nada.
La poda corre 10 min después de cada simulación.

```bash
# Forzar una corrida ahora (útil tras agregar un sitio):
cd ~/Documents/eohab_tracker/site_monitor && python3 simulate.py

# Ver el log de corridas:
tail -f ~/Documents/eohab_tracker/site_monitor/data/simulate.log
```

---

## 3. Verificación rápida (salud del sistema)

```bash
# Local
curl -s localhost:8002/api/status | python3 -m json.tool

# Público (SSL de Cloudflare)
curl -sI https://hab.scitechlab-dev.com/ | head -1

# Backend Tawhiri (interno, NO debe ser público)
curl -s localhost:8000/api/datasetcheck | python3 -m json.tool
curl -sI https://hab.scitechlab-dev.com/api/v1/ | head -1   # debe dar 404
```

### Antes de reiniciar tras tocar el código

La suite de tests no toca `data/` ni la red, así que se puede correr en la
propia Pi en cualquier momento (tarda menos de un segundo):

```bash
cd ~/Documents/eohab_tracker/site_monitor && python3 -m unittest discover -s tests -t .
sudo systemctl restart site-monitor        # solo si los tests pasan
```

Detalle de qué cubre cada módulo en [`testing.md`](testing.md).

---

## 4. Alta de sitios: función PÚBLICA

El dashboard es de **lectura pública** y **el alta de sitios también es pública**:
cualquier visitante puede proponer un lugar a monitorear desde la interfaz
(`POST /api/sites`, sin clave). Para que "público" no signifique "abusable", el
endpoint tiene guardas (en `app.py`):

- nickname de 1–24 caracteres seguros (`[\w\- ]`),
- coordenadas válidas (lat −90..90, lon −180..180),
- tope de `MAX_SITES = 300` sitios.

> **Importante — separación de planos.** "Alta de sitios" es **contenido de la
> app** (público). La **gestión del servidor** (SSH, VNC, systemd, configuración,
> Docker) es algo **distinto** y sigue siendo accesible **solo por Tailscale** /
> en la consola local — nunca por el túnel público. Verifica que no haya fugas:
>
> ```bash
> grep -iE "ssh|:22|5900|vnc" /etc/cloudflared/config.yml   # no debe haber nada
> ss -ltn | grep -E ':22|:5900'                              # 22/5900 NO en el túnel
> tailscale status                                           # acceso de admin
> ```
>
> Si en el futuro se quiere restringir incluso la lectura/alta a "unos pocos",
> usar Cloudflare Access (Zero Trust) — ver §8.

### Mapa de calor de aterrizajes

Se recalcula **automáticamente** cada vez que se generan simulaciones (cron
`simulate.py` o alta de un sitio) y se cachea en `data/heatmap.json`. Servido en
`GET /api/heatmap`; en el mapa es la capa **"Aterrizajes (mapa de calor)"**.

El cache es solo la vista **sin filtros**. Cuando el dashboard aplica filtros,
`/api/heatmap` recibe los mismos parámetros que `/api/simulations` y recalcula
al vuelo, de modo que tabla y calor nunca se contradicen:

```bash
curl -s "localhost:8002/api/heatmap" | head -c 120                     # histórico completo (cache)
curl -s "localhost:8002/api/heatmap?site=ZUYAT&day_offset=1" | head -c 120   # subconjunto (al vuelo)
```

Para forzar un recálculo manual del cache:

```bash
cd ~/Documents/eohab_tracker/site_monitor
python3 -c "from lib import heatmap; print(heatmap.rebuild_cache())"
```

---

## 5. El túnel público (Cloudflare)

`hab.scitechlab-dev.com → http://localhost:8002`. Para cambiarlo:

```bash
nano ~/.cloudflared/config.yml          # edita el service del hostname
cloudflared tunnel ingress validate     # valida (usa ~/.cloudflared/config.yml)
sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml   # la que lee el servicio
sudo systemctl restart cloudflared
```

> Recordatorio: el servicio lee **`/etc/cloudflared/config.yml`**. Mantén ambos
> archivos sincronizados (el de `~` es la copia editable de referencia).

### Revertir el reapuntado

Hay backups con fecha en `~/.cloudflared/config.yml.bak-*`:

```bash
ls ~/.cloudflared/config.yml.bak-*
cp ~/.cloudflared/config.yml.bak-AAAAMMDD-HHMMSS ~/.cloudflared/config.yml
sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml
cloudflared tunnel ingress validate && sudo systemctl restart cloudflared
```

---

## 6. Persistencia de datos y backups

**Garantía de que un "recompilar"/redeploy NO borra el histórico:**

- Los datos viven en `site_monitor/data/` (en el disco del host), **fuera** de
  cualquier artefacto de build o contenedor. Reiniciar la web, recargarla
  (`HUP`), reconstruir los contenedores de Tawhiri o reiniciar la Pi **no** toca
  `data/`.
- El esquema se crea con `CREATE TABLE IF NOT EXISTS` y el código **nunca** hace
  `DROP`/`DELETE` de tablas: arrancar de nuevo respeta lo existente.
- `heatmap.json` es un cache derivado; si se borra, se regenera solo.

**Backup automático diario** (cron del usuario, sin sudo): el script
`site_monitor/scripts/backup_data.sh` empaqueta `data/` en `~/eohab-backups/` y
conserva los **últimos 7**. Entrada de cron:

```
10 3 * * * .../site_monitor/scripts/backup_data.sh >> ~/eohab-backups/backup.log 2>&1
```

```bash
# Backup manual ahora:
~/Documents/eohab_tracker/site_monitor/scripts/backup_data.sh
ls -lt ~/eohab-backups/

# Restaurar:
tar xzf ~/eohab-backups/eohab-data-AAAAMMDD-HHMMSS.tgz \
    -C ~/Documents/eohab_tracker/site_monitor/data
```

---

## 7. Separación de planos — qué NO tocar

- No agregar SSH (`:22`) ni VNC (`:5900`) al `config.yml` de cloudflared.
- No exponer Tawhiri (`:8000`) como hostname público: es backend interno.
- No abrir puertos en el router/firewall: todo lo público sale por el túnel.
- SSH/VNC se administran **solo** por Tailscale.

---

## 8. Endurecimiento opcional

- **Bind a localhost**: cambiar `ExecStart` de `site-monitor.service` a
  `-b 127.0.0.1:8002` para que la web no escuche en la LAN; usar Tailscale Serve
  para el acceso interno. El túnel público seguiría funcionando (va a `localhost`).
- **Cloudflare Access**: poner el dashboard detrás de login (Zero Trust) si se
  quiere restringir incluso la lectura a "unos pocos".

---

## 9. Troubleshooting

| Síntoma | Causa probable | Acción |
|---|---|---|
| Dashboard carga pero "sin datos NOAA" | `updater` aún descargando / Tawhiri sin dataset | `docker logs tawhiri-docker-compose-updater-1 --tail 30` |
| Simulación dice "did not complete" | Fecha fuera de la ventana de pronóstico | Normal para días lejanos; el runner se detiene ahí |
| `502` en `/api/weather*` | Open-Meteo caído o fecha fuera de ventana | Reintentar; verificar salida a internet |
| Público da 404/502 | `site-monitor` caído o túnel mal apuntado | `systemctl status site-monitor cloudflared` |
| Cron no simula | dataset sin cambios (idempotente) o crontab | `tail data/simulate.log`; `crontab -l` |
| El dataset NOAA lleva días sin cambiar | El `updater` descarta cada ciclo por fecha límite vencida (típico tras días con la Pi apagada) | Ver el bloque siguiente |

### El dataset NOAA se quedó congelado

Síntoma: el chip NOAA muestra una vigencia de hace días, `simulate.log` repite
"Dataset … ya fue usado en la última corrida" y el log del updater repite
`Deadline for AAAAMMDDHH reached, skipping`. La descarga de un ciclo GFS pesa
~9,5 GB; si no termina antes de su fecha límite, se descarta entera y se pasa al
siguiente, que puede volver a llegar tarde.

```bash
# 1) Confirmar qué dataset sirve Tawhiri y qué está intentando el updater
curl -s localhost:8000/api/datasetcheck
docker logs tawhiri-docker-compose-updater-1 --tail 30
docker exec tawhiri-docker-compose-tawhiri-1 ls -la /srv/tawhiri-datasets

# 2) Un archivo `download-AAAAMMDDHH` es una descarga en curso; los nombres de
#    10 dígitos son ciclos completos y utilizables.
# 3) Reiniciar el updater para que reenganche con el ciclo vigente:
docker restart tawhiri-docker-compose-updater-1

# 4) Cuando aparezca un ciclo nuevo, forzar la corrida sin esperar al cron:
cd ~/Documents/eohab_tracker/site_monitor && python3 simulate.py
```

Mientras el dataset no cambie, `simulate.py` **no** vuelve a simular: es el
comportamiento idempotente correcto, no un fallo del runner.

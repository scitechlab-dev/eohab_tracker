#!/usr/bin/env bash
# Poda de los datasets GFS de NOAA cacheados por el downloader de Tawhiri.
#
# El contenedor `tawhiri-docker-compose-updater-1` descarga el ciclo GFS completo
# (~9.5 GB sin comprimir por ciclo, 4 ciclos al día) en el volumen Docker
# `tawhiri-docker-compose_model`, montado en /srv/tawhiri-datasets dentro del
# contenedor `tawhiri`. Tawhiri solo necesita el ciclo vigente para predecir;
# los ciclos anteriores ya no son consultables por su API y solo ocupan disco.
#
# Este script conserva los ultimos N ciclos (donde N = KEEP) y borra el resto,
# dentro del contenedor de Tawhiri. Es idempotente: si ya hay <= KEEP archivos
# no hace nada. NO toca `ruaumoko-dataset` (es estatico, se baja una sola vez).
#
# Cron:  50 3,9,15,21 * * *   (10 min despues del simulate.py de cada ciclo)
# Log :  ~/.../site_monitor/data/prune.log

set -euo pipefail

CONTAINER="tawhiri-docker-compose-tawhiri-1"
DATASETS_DIR="/srv/tawhiri-datasets"
KEEP=2                  # ciclo actual + uno anterior de margen
LOG_DIR="/home/scitechlab-pi/Documents/eohab_tracker/site_monitor/data"
LOG_FILE="$LOG_DIR/prune.log"

mkdir -p "$LOG_DIR"

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG_FILE"; }

# 1) El contenedor debe estar en pie; si no, salimos silenciosamente (otro
#    cron/servicio lo reportara) en vez de fallar el cron.
if ! docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    log "WARN: contenedor $CONTAINER no esta corriendo. Omitiendo poda."
    exit 0
fi

# 2) Listar los archivos del directorio de datasets. Se espera que se llamen
#    `YYYYMMDDHH` (ej. 2026062118) segun la convencion del downloader.
mapfile -t files < <(docker exec "$CONTAINER" sh -c "ls -1 $DATASETS_DIR 2>/dev/null" | grep -E '^[0-9]{10}$' || true)

count=${#files[@]}
log "Datasets NOAA encontrados: $count (KEEP=$KEEP)"

if (( count <= KEEP )); then
    log "Nada que podar."
    exit 0
fi

# 3) Orden lexicografico sobre nombres `YYYYMMDDHH` = orden cronologico
#    correcto. Tomamos los $KEEP ultimos (mas recientes) y borramos el resto.
mapfile -t to_delete < <(printf '%s\n' "${files[@]}" | sort | head -n $((count - KEEP)))

log "A borrar: ${to_delete[*]}"
for name in "${to_delete[@]}"; do
    if docker exec "$CONTAINER" rm -f "$DATASETS_DIR/$name"; then
        log "  - $name eliminado"
    else
        log "  - ERROR eliminando $name"
    fi
done

# 4) Resumen del espacio liberado (post-poda).
remaining=$(docker exec "$CONTAINER" du -sh "$DATASETS_DIR" 2>/dev/null | awk '{print $1}')
log "Poda completa. Volumen restante en $DATASETS_DIR: ${remaining:-?}"
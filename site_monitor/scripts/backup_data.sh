#!/usr/bin/env bash
# Respaldo de los datos históricos del proyecto EOHAB.
# Empaqueta site_monitor/data (sitios, base de datos, trayectorias, token) en
# ~/eohab-backups y conserva los últimos 7. Idempotente y seguro: solo lee.
set -euo pipefail

DATA_DIR="/home/scitechlab-pi/Documents/eohab_tracker/site_monitor/data"
DEST="/home/scitechlab-pi/eohab-backups"
KEEP=7

mkdir -p "$DEST"
STAMP="$(date +%Y%m%d-%H%M%S)"
tar czf "$DEST/eohab-data-$STAMP.tgz" -C "$DATA_DIR" \
    sites.json simulations.db simulations admin_token.txt 2>/dev/null || \
tar czf "$DEST/eohab-data-$STAMP.tgz" -C "$DATA_DIR" sites.json simulations.db simulations

# Rotación: conservar solo los $KEEP más recientes.
ls -1t "$DEST"/eohab-data-*.tgz | tail -n +$((KEEP + 1)) | xargs -r rm -f
echo "Backup creado: $DEST/eohab-data-$STAMP.tgz"

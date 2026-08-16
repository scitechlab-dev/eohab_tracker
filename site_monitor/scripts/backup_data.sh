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

# La BD está en modo WAL: copiar simulations.db "en crudo" puede dejar fuera
# las transacciones que aún viven en el -wal (justo las de la última corrida
# del cron). La API de backup de SQLite produce una copia consistente aunque
# haya escrituras en curso; se respalda ESA copia.
SNAPSHOT="$(mktemp -t simulations-backup-XXXXXX.db)"
trap 'rm -f "$SNAPSHOT" "$SNAPSHOT"-wal "$SNAPSHOT"-shm' EXIT
python3 - "$DATA_DIR/simulations.db" "$SNAPSHOT" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as s, sqlite3.connect(dst) as d:
    s.backup(d)
PY

tar czf "$DEST/eohab-data-$STAMP.tgz" \
    -C "$(dirname "$SNAPSHOT")" --transform "s|$(basename "$SNAPSHOT")|simulations.db|" \
    "$(basename "$SNAPSHOT")" \
    -C "$DATA_DIR" sites.json simulations $([ -f "$DATA_DIR/admin_token.txt" ] && echo admin_token.txt)

# Rotación: conservar solo los $KEEP más recientes.
ls -1t "$DEST"/eohab-data-*.tgz | tail -n +$((KEEP + 1)) | xargs -r rm -f
echo "Backup creado: $DEST/eohab-data-$STAMP.tgz"

#!/usr/bin/env python3
"""
Disparado por cron en cada ciclo NOAA (00/06/12/18 UTC + margen).
Para cada sitio monitoreado, simula el lanzamiento de HOY y de cada día
futuro dentro de la ventana de pronóstico de Tawhiri (FECHAEJECUCION = hoy,
FECHATRAYECTORIASIMULADA = hoy+N), en la malla completa de horas de
lanzamiento (00/06/12/18Z), para poder comparar después cómo varía la
predicción según la anticipación Y la hora de lanzamiento con la que se
calculó.
"""
import json
import os
import sys
import traceback
from datetime import datetime, timezone

from lib import heatmap, simulate_core, storage, tawhiri_client

# Estado del runner (contador de corridas consecutivas sin dataset nuevo).
STATE_FILE = os.path.join(storage.DATA_DIR, "simulate_state.json")

# Cuatro corridas seguidas sin cambios = un día entero sin datos NOAA nuevos:
# casi seguro el updater está fallando y hay que avisar.
SKIP_WARN_THRESHOLD = 4


def _load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(state):
    os.makedirs(storage.DATA_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def main():
    now = datetime.now(timezone.utc)
    print(f"[{now.isoformat()}] Iniciando corrida de simulaciones")

    try:
        dataset_validity = tawhiri_client.get_dataset_validity()
    except tawhiri_client.TawhiriError as e:
        print(f"No se pudo obtener el dataset NOAA actual: {e}")
        sys.exit(1)

    state = _load_state()
    last_used = storage.get_last_dataset_validity()
    if dataset_validity == last_used:
        skips = int(state.get("consecutive_skips", 0)) + 1
        _save_state({"consecutive_skips": skips, "dataset_validity": dataset_validity})
        msg = (f"Dataset {dataset_validity} ya fue usado en la última corrida. "
               f"Sin cambios, se omite (corrida {skips} seguida sin datos nuevos).")
        if skips >= SKIP_WARN_THRESHOLD:
            # Cada eslabón por separado parece sano (Tawhiri responde, el cron
            # corre), pero el conjunto deja de producir datos. Avisar en el log.
            msg += (f"\nAVISO: {skips} corridas consecutivas (~{skips * 6} h) sin "
                    f"dataset NOAA nuevo. El updater puede estar atascado; revisar con: "
                    f"docker logs --tail 50 tawhiri-docker-compose-updater-1")
        print(msg)
        return

    sites = storage.load_sites()
    if not sites:
        print("No hay sitios monitoreados en sites.json. Nada que simular.")
        _save_state({"consecutive_skips": 0, "dataset_validity": dataset_validity})
        return

    hours = simulate_core.DEFAULT_LAUNCH_HOURS
    slots_por_sitio = (simulate_core.MAX_DAY_OFFSET + 1) * len(hours)
    total_ok, total_failed = 0, 0
    for nickname, site in sites.items():
        try:
            results = simulate_core.simulate_site_grid(nickname, site, now, dataset_validity)
            max_offset = max((d for d, _h, _sid in results), default="-")
            print(f"  [{nickname}] {len(results)}/{slots_por_sitio} simulación(es) guardadas "
                  f"(day_offset 0-{max_offset} x horas {list(hours)}), dataset {dataset_validity}")
            if not results:
                # Sin esto, una malla que no produce nada se lee igual que una
                # corrida sana: la unica diferencia era un 0 en medio del log.
                print(f"  [{nickname}] AVISO: la malla no produjo ninguna simulación con el "
                      f"dataset {dataset_validity}. Revisar la ventana de pronóstico de "
                      f"Tawhiri (curl -s localhost:8000/api/datasetcheck).")
            total_ok += len(results)
        except Exception as e:
            print(f"  [{nickname}] ERROR: {type(e).__name__}: {e}")
            traceback.print_exc()
            total_failed += 1

    print(f"Corrida completa: {total_ok} simulaciones guardadas, {total_failed} sitios con error.")
    _save_state({"consecutive_skips": 0, "dataset_validity": dataset_validity})

    # Recalcular el mapa de calor de aterrizajes "de una vez" con los nuevos datos.
    if total_ok:
        hm = heatmap.rebuild_cache()
        print(f"Mapa de calor recalculado: {hm['count']} aterrizajes en {hm['cells']} celdas.")


if __name__ == "__main__":
    main()

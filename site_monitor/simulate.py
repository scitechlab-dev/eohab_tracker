#!/usr/bin/env python3
"""
Disparado por cron en cada ciclo NOAA (00/06/12/18 UTC + margen).
Para cada sitio monitoreado, simula el lanzamiento de HOY y de cada día
futuro dentro de la ventana de pronóstico de Tawhiri (FECHAEJECUCION = hoy,
FECHATRAYECTORIASIMULADA = hoy+N), para poder comparar después cómo varía
la predicción según la anticipación con la que se calculó.
"""
import sys
import traceback
from datetime import datetime, timezone

from lib import heatmap, simulate_core, storage, tawhiri_client


def main():
    now = datetime.now(timezone.utc)
    print(f"[{now.isoformat()}] Iniciando corrida de simulaciones")

    try:
        dataset_validity = tawhiri_client.get_dataset_validity()
    except tawhiri_client.TawhiriError as e:
        print(f"No se pudo obtener el dataset NOAA actual: {e}")
        sys.exit(1)

    last_used = storage.get_last_dataset_validity()
    if dataset_validity == last_used:
        print(f"Dataset {dataset_validity} ya fue usado en la última corrida. Sin cambios, se omite.")
        return

    sites = storage.load_sites()
    if not sites:
        print("No hay sitios monitoreados en sites.json. Nada que simular.")
        return

    total_ok, total_failed = 0, 0
    for nickname, site in sites.items():
        try:
            results = simulate_core.simulate_site_all_days(nickname, site, now, dataset_validity)
            print(f"  [{nickname}] {len(results)} simulación(es) guardadas (day_offset 0-{results[-1][0] if results else '-'}), dataset {dataset_validity}")
            total_ok += len(results)
        except Exception as e:
            print(f"  [{nickname}] ERROR: {type(e).__name__}: {e}")
            traceback.print_exc()
            total_failed += 1

    print(f"Corrida completa: {total_ok} simulaciones guardadas, {total_failed} sitios con error.")

    # Recalcular el mapa de calor de aterrizajes "de una vez" con los nuevos datos.
    if total_ok:
        hm = heatmap.rebuild_cache()
        print(f"Mapa de calor recalculado: {hm['count']} aterrizajes en {hm['cells']} celdas.")


if __name__ == "__main__":
    main()

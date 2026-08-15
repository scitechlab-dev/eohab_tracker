"""Regenera el grid day_offset x launch_hour para todos los sitios existentes.

Uso:
    python3 scripts/regenerate_simulations.py

Idempotente: usa UPSERT por (site, trajectory_date, day_offset, launch_hour),
asi que re-ejecuciones solo actualizan, no duplican.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

# Permite ejecutar tanto como modulo como script directo
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import simulate_core, storage, tawhiri_client  # noqa: E402


def main():
    sites = storage.load_sites()
    if not sites:
        print("No hay sitios registrados. Nada que regenerar.")
        return

    dataset_validity = tawhiri_client.get_dataset_validity()
    now = datetime.now(timezone.utc)
    print(f"Dataset NOAA: {dataset_validity}")
    print(f"run_dt:       {now.isoformat()}")

    for nickname, site in sites.items():
        missing = [k for k in storage.REQUIRED_SITE_FIELDS if k not in site]
        if missing:
            print(f"[skip] {nickname}: faltan campos {missing}")
            continue
        print(f"\n[nick] {nickname} -> {len(simulate_core.DEFAULT_LAUNCH_HOURS)}h x 8d = "
              f"{8 * len(simulate_core.DEFAULT_LAUNCH_HOURS)} simulaciones")
        try:
            results = simulate_core.simulate_site_grid(
                nickname, site, now, dataset_validity,
            )
            print(f"[ok]   {nickname}: {len(results)} simulaciones creadas/actualizadas")
        except tawhiri_client.TawhiriError as e:
            print(f"[warn] {nickname}: Tawhiri fallo: {e}")
        except Exception as e:
            print(f"[err]  {nickname}: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
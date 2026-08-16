#!/usr/bin/env python3
"""Reindexa los CSV de trayectorias huérfanos hacia simulations.db.

Contexto: hasta el 15-08-2026 la clave UNIQUE de la tabla `simulations` no
incluía `dataset_validity`, así que los 4 ciclos NOAA de un mismo día
sobrescribían la misma fila (UPSERT) y los CSV de los ciclos anteriores
quedaban en disco sin fila que los referenciara. Este script parsea cada
archivo del histórico (el nombre de archivo codifica todos los campos, ver
docs/data.md §2), lee el dataset y el aterrizaje del propio CSV, e inserta
las filas faltantes.

Uso:
    python3 scripts/reindex_orphan_csvs.py            # dry-run: solo reporta
    python3 scripts/reindex_orphan_csvs.py --apply    # inserta en la BD

Idempotente: INSERT ... ON CONFLICT DO NOTHING sobre la clave
(sitio, fecha de trayectoria, day_offset, hora, dataset). Requiere el esquema
migrado (storage.init_db lo hace automáticamente).
"""
import csv
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import balloon_physics, geo, storage  # noqa: E402

FILENAME_RE = re.compile(
    r"^TRAY-"
    r"(\d{2})-(\d{2})-(\d{4})-"        # fecha de ejecucion dd-mm-yyyy
    r"(\d{2})-(\d{2})-(\d{4})-"        # fecha de trayectoria dd-mm-yyyy
    r"(-?\d+(?:\.\d+)?)-"              # latitud de lanzamiento
    r"(-?\d+(?:\.\d+)?)-"              # longitud de lanzamiento
    r"(-?\d+(?:\.\d+)?)-"              # altitud de lanzamiento (m)
    r"(\d{2})-(\d{2})-(\d{2})-"        # hora de lanzamiento HH-MM-SS (UTC)
    r"(-?\d+(?:\.\d+)?)-"              # altitud de burst (m)
    r"(-?\d+(?:\.\d+)?)-"              # masa de payload (g)
    r"([A-Z]+\d+)-"                    # etiqueta de globo (ej. KAYMONT1500)
    r"(?:(\d{10})-)?"                  # ciclo NOAA YYYYMMDDHH (desde 16-08-2026)
    r"(.+)\.csv$"                      # nickname (puede contener - y espacios)
)

# Etiqueta de filename -> codigo de BALLOON_DB (ej. KAYMONT1500 -> k1500).
LABEL_TO_CODE = {
    f"{info['manufacturer'].upper()}{info['mass_g']}": code
    for code, info in balloon_physics.BALLOON_DB.items()
}


def parse_filename(filename):
    m = FILENAME_RE.match(filename)
    if not m:
        return None
    (ed, em, ey, td, tm, ty, lat, lon, alt, hh, mm, ss,
     burst, mass, label, _cycle, nickname) = m.groups()
    exec_date = date(int(ey), int(em), int(ed))
    traj_date = date(int(ty), int(tm), int(td))
    balloon_model = LABEL_TO_CODE.get(label)
    if balloon_model is None:
        return None
    return {
        "execution_date": exec_date.strftime("%d-%m-%Y"),
        "trajectory_date": traj_date.strftime("%d-%m-%Y"),
        "day_offset": (traj_date - exec_date).days,
        "launch_hour": int(hh),
        "launch_time": f"{hh}:{mm}:{ss}",
        "launch_lat": float(lat),
        "launch_lon": float(lon),
        "launch_altitude": float(alt),
        "burst_altitude": float(burst),
        "payload_mass_g": float(mass),
        "balloon_model": balloon_model,
        "nickname": nickname,
    }


def read_csv_facts(filepath):
    """dataset_validity (primera fila) y aterrizaje (ultima fila) del CSV."""
    with open(filepath) as f:
        reader = csv.DictReader(f)
        first = last = None
        for row in reader:
            if first is None:
                first = row
            last = row
    if not first or not last:
        return None
    dataset_validity = first.get("dataset_validity")
    if not dataset_validity:
        return None
    return {
        "dataset_validity": dataset_validity,
        "landing_lat": float(last["latitude"]),
        "landing_lon": float(last["longitude"]),
    }


def main():
    apply = "--apply" in sys.argv
    storage.init_db()

    files = sorted(os.listdir(storage.SIMULATIONS_DIR))
    stats = {"total": len(files), "unparsed": [], "no_dataset": [],
             "existing": 0, "inserted": 0}

    conn = storage.get_connection()
    try:
        for filename in files:
            meta = parse_filename(filename)
            if meta is None:
                stats["unparsed"].append(filename)
                continue
            facts = read_csv_facts(os.path.join(storage.SIMULATIONS_DIR, filename))
            if facts is None:
                stats["no_dataset"].append(filename)
                continue

            diameter_nm = geo.operation_diameter_nm(
                meta["launch_lat"], meta["launch_lon"],
                facts["landing_lat"], facts["landing_lon"],
            )
            created_at = datetime.fromtimestamp(
                os.path.getmtime(os.path.join(storage.SIMULATIONS_DIR, filename)),
                tz=timezone.utc,
            ).isoformat()

            if apply:
                cur = conn.execute("""
                    INSERT INTO simulations (
                        site_nickname, execution_date, trajectory_date, day_offset,
                        launch_hour, launch_time, launch_lat, launch_lon,
                        launch_altitude, burst_altitude, payload_mass_g,
                        balloon_model, dataset_validity, landing_lat, landing_lon,
                        diameter_nm, csv_filename, created_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(site_nickname, trajectory_date, day_offset,
                                launch_hour, dataset_validity) DO NOTHING
                """, (
                    meta["nickname"], meta["execution_date"], meta["trajectory_date"],
                    meta["day_offset"], meta["launch_hour"], meta["launch_time"],
                    meta["launch_lat"], meta["launch_lon"], meta["launch_altitude"],
                    meta["burst_altitude"], meta["payload_mass_g"],
                    meta["balloon_model"], facts["dataset_validity"],
                    facts["landing_lat"], facts["landing_lon"], diameter_nm,
                    filename, created_at,
                ))
                if cur.rowcount:
                    stats["inserted"] += 1
                else:
                    stats["existing"] += 1
            else:
                stats["inserted"] += 1  # candidato en dry-run
        conn.commit()
    finally:
        conn.close()

    mode = "APLICADO" if apply else "DRY-RUN (nada escrito; usar --apply)"
    print(f"Modo: {mode}")
    print(f"Archivos examinados : {stats['total']}")
    if apply:
        print(f"Filas insertadas    : {stats['inserted']}")
        print(f"Ya indexadas        : {stats['existing']}")
    else:
        print(f"Candidatos a insertar: {stats['inserted']}")
    if stats["unparsed"]:
        print(f"No parseables ({len(stats['unparsed'])}): {stats['unparsed'][:5]} ...")
    if stats["no_dataset"]:
        print(f"Sin dataset_validity en el CSV ({len(stats['no_dataset'])}): "
              f"{stats['no_dataset'][:5]} ...")


if __name__ == "__main__":
    main()

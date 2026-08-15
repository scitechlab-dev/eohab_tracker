import csv
import json
import os
import sqlite3
import statistics
from datetime import datetime, timezone

from . import geo

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
SITES_FILE = os.path.join(DATA_DIR, "sites.json")
DB_FILE = os.path.join(DATA_DIR, "simulations.db")
SIMULATIONS_DIR = os.path.join(DATA_DIR, "simulations")

# Campos persistidos por sitio: entrada de usuario + derivados de balloon_physics.
REQUIRED_SITE_FIELDS = [
    "latitude", "longitude", "launch_altitude",
    "balloon_model", "gas", "payload_mass_g",
    "target_mode", "target_value", "parachute_diameter_m",
    "ascent_rate", "burst_altitude", "descent_rate", "neck_lift_g",
]

# Horas de lanzamiento (UTC) que se simulan para cada (sitio, trajectory_date).
# 00/06/12/18 cubre las 4 corridas diarias tipicas del modelo GFS/NOAA.
DEFAULT_LAUNCH_HOURS = (0, 6, 12, 18)


def get_connection():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Crea el esquema si no existe. La columna launch_hour es NOT NULL con
    DEFAULT 12 para tolerar inserciones externas que no la provean."""
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS simulations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            site_nickname TEXT NOT NULL,
            execution_date TEXT NOT NULL,
            trajectory_date TEXT NOT NULL,
            day_offset INTEGER NOT NULL,
            launch_hour INTEGER NOT NULL DEFAULT 12
                CHECK (launch_hour BETWEEN 0 AND 23),
            launch_time TEXT NOT NULL,
            launch_lat REAL NOT NULL,
            launch_lon REAL NOT NULL,
            launch_altitude REAL NOT NULL,
            burst_altitude REAL NOT NULL,
            payload_mass_g REAL NOT NULL,
            balloon_model TEXT NOT NULL,
            dataset_validity TEXT NOT NULL,
            landing_lat REAL,
            landing_lon REAL,
            diameter_nm REAL,
            csv_filename TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (site_nickname, trajectory_date, day_offset, launch_hour)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_sim_accuracy
            ON simulations (site_nickname, trajectory_date, day_offset, launch_hour)
    """)
    conn.commit()
    conn.close()


def load_sites():
    if not os.path.exists(SITES_FILE):
        return {}
    with open(SITES_FILE) as f:
        return json.load(f)


def save_sites(sites):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SITES_FILE, "w") as f:
        json.dump(sites, f, indent=2, ensure_ascii=False)


def add_site(nickname, site):
    missing = [k for k in REQUIRED_SITE_FIELDS if k not in site]
    if missing:
        raise ValueError(f"Faltan campos requeridos: {', '.join(missing)}")
    sites = load_sites()
    sites[nickname] = {k: site[k] for k in REQUIRED_SITE_FIELDS}
    save_sites(sites)
    return sites[nickname]


def _fmt_num(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def build_filename(nickname, site, execution_dt, trajectory_dt, launch_hour):
    """El filename codifica execution_dt / trajectory_dt / coords / burst /
    payload / balloon / nickname. launch_hour se agrega para que CSVs de
    distintas horas del mismo dia no colisionen."""
    from . import balloon_physics
    fields = [
        "TRAY",
        f"{execution_dt.day:02d}", f"{execution_dt.month:02d}", f"{execution_dt.year:04d}",
        f"{trajectory_dt.day:02d}", f"{trajectory_dt.month:02d}", f"{trajectory_dt.year:04d}",
        _fmt_num(site["latitude"]),
        _fmt_num(site["longitude"]),
        _fmt_num(site["launch_altitude"]),
        f"{launch_hour:02d}", f"{trajectory_dt.minute:02d}", f"{trajectory_dt.second:02d}",
        _fmt_num(site["burst_altitude"]),
        _fmt_num(site["payload_mass_g"]),
        balloon_physics.balloon_label(site["balloon_model"]),
        str(nickname),
    ]
    return "-".join(fields) + ".csv"


def _normalize_longitude(lon):
    # Tawhiri devuelve longitud en [0, 360); la normalizamos a [-180, 180]
    # para almacenamiento y visualizacion estandar (Leaflet, etc).
    return ((lon + 180) % 360) - 180


def _flatten_trajectory(tawhiri_response):
    rows = []
    for stage in tawhiri_response.get("prediction", []):
        stage_name = stage.get("stage")
        for point in stage.get("trajectory", []):
            rows.append({
                "stage": stage_name,
                "datetime": point["datetime"],
                "latitude": point["latitude"],
                "longitude": _normalize_longitude(point["longitude"]),
                "altitude": point["altitude"],
            })
    return rows


def save_simulation(nickname, site, execution_dt, trajectory_dt, day_offset,
                    launch_hour, tawhiri_response, dataset_validity):
    """Inserta una simulacion para (site, trajectory_date, day_offset, launch_hour).
    La UNIQUE constraint del esquema protege contra duplicados; en ese caso se
    hace UPDATE del registro existente (idempotente para re-corridas)."""
    if not (0 <= launch_hour <= 23):
        raise ValueError(f"launch_hour fuera de rango: {launch_hour}")

    os.makedirs(SIMULATIONS_DIR, exist_ok=True)
    init_db()

    trajectory = _flatten_trajectory(tawhiri_response)
    if not trajectory:
        raise ValueError("La prediccion de Tawhiri no devolvio puntos de trayectoria.")

    landing = trajectory[-1]
    diameter_nm = geo.operation_diameter_nm(
        site["latitude"], site["longitude"], landing["latitude"], landing["longitude"]
    )

    filename = build_filename(nickname, site, execution_dt, trajectory_dt, launch_hour)
    filepath = os.path.join(SIMULATIONS_DIR, filename)
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["stage", "datetime", "latitude", "longitude", "altitude", "dataset_validity"],
        )
        writer.writeheader()
        for row in trajectory:
            writer.writerow({**row, "dataset_validity": dataset_validity})

    launch_time_str = f"{launch_hour:02d}:{trajectory_dt.minute:02d}:{trajectory_dt.second:02d}"

    conn = get_connection()
    try:
        cur = conn.execute("""
            INSERT INTO simulations (
                site_nickname, execution_date, trajectory_date, day_offset, launch_hour,
                launch_time, launch_lat, launch_lon, launch_altitude,
                burst_altitude, payload_mass_g, balloon_model, dataset_validity,
                landing_lat, landing_lon, diameter_nm, csv_filename, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(site_nickname, trajectory_date, day_offset, launch_hour)
            DO UPDATE SET
                execution_date = excluded.execution_date,
                launch_time = excluded.launch_time,
                launch_lat = excluded.launch_lat,
                launch_lon = excluded.launch_lon,
                launch_altitude = excluded.launch_altitude,
                burst_altitude = excluded.burst_altitude,
                payload_mass_g = excluded.payload_mass_g,
                balloon_model = excluded.balloon_model,
                dataset_validity = excluded.dataset_validity,
                landing_lat = excluded.landing_lat,
                landing_lon = excluded.landing_lon,
                diameter_nm = excluded.diameter_nm,
                csv_filename = excluded.csv_filename,
                created_at = excluded.created_at
        """, (
            nickname,
            execution_dt.strftime("%d-%m-%Y"),
            trajectory_dt.strftime("%d-%m-%Y"),
            day_offset,
            launch_hour,
            launch_time_str,
            site["latitude"], site["longitude"], site["launch_altitude"],
            site["burst_altitude"], site["payload_mass_g"], site["balloon_model"],
            dataset_validity,
            landing["latitude"], landing["longitude"], diameter_nm,
            filename,
            datetime.now(timezone.utc).isoformat(),
        ))
        conn.commit()
        sim_id = cur.lastrowid
    finally:
        conn.close()
    return sim_id


def get_last_dataset_validity():
    init_db()
    conn = get_connection()
    row = conn.execute("SELECT dataset_validity FROM simulations ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return row[0] if row else None


_ROW_COLUMNS = [
    "id", "site_nickname", "execution_date", "trajectory_date", "day_offset",
    "launch_hour", "launch_time",
    "launch_lat", "launch_lon", "launch_altitude", "burst_altitude", "payload_mass_g",
    "balloon_model", "dataset_validity", "landing_lat", "landing_lon", "diameter_nm",
    "csv_filename", "created_at",
]


def _row_to_dict(row):
    return dict(zip(_ROW_COLUMNS, row))


def _date_to_sortable(date_str):
    # date_str viene como "YYYY-MM-DD" (de un <input type=date>); sim se guarda DD-MM-YYYY.
    return date_str.replace("-", "")


def query_simulations(filters=None):
    init_db()
    filters = filters or {}
    clauses = []
    params = []

    def date_range(column, date_from, date_to):
        sortable = f"substr({column},7,4) || substr({column},4,2) || substr({column},1,2)"
        if date_from:
            clauses.append(f"{sortable} >= ?")
            params.append(_date_to_sortable(date_from))
        if date_to:
            clauses.append(f"{sortable} <= ?")
            params.append(_date_to_sortable(date_to))

    if filters.get("site"):
        clauses.append("site_nickname = ?")
        params.append(filters["site"])
    if filters.get("balloon_model"):
        clauses.append("balloon_model = ?")
        params.append(filters["balloon_model"])
    if filters.get("day_offset") is not None:
        clauses.append("day_offset = ?")
        params.append(filters["day_offset"])
    if filters.get("launch_hour") is not None:
        clauses.append("launch_hour = ?")
        params.append(filters["launch_hour"])
    date_range("execution_date", filters.get("execution_date_from"), filters.get("execution_date_to"))
    date_range("trajectory_date", filters.get("trajectory_date_from"), filters.get("trajectory_date_to"))
    if filters.get("payload_mass_g"):
        clauses.append("payload_mass_g = ?")
        params.append(filters["payload_mass_g"])
    if filters.get("diameter_min") is not None:
        clauses.append("diameter_nm >= ?")
        params.append(filters["diameter_min"])
    if filters.get("diameter_max") is not None:
        clauses.append("diameter_nm <= ?")
        params.append(filters["diameter_max"])

    sql = "SELECT * FROM simulations"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC"

    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]


def get_simulation_by_id(sim_id):
    init_db()
    conn = get_connection()
    row = conn.execute("SELECT * FROM simulations WHERE id = ?", (sim_id,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


def read_trajectory_csv(csv_filename):
    filepath = os.path.join(SIMULATIONS_DIR, csv_filename)
    with open(filepath) as f:
        return list(csv.DictReader(f))


def get_summary():
    init_db()
    sites = load_sites()
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) FROM simulations").fetchone()[0]
    per_site = conn.execute(
        "SELECT site_nickname, MAX(created_at) FROM simulations GROUP BY site_nickname"
    ).fetchall()
    conn.close()
    return {
        "sites_count": len(sites),
        "simulations_count": total,
        "last_simulation_by_site": dict(per_site),
    }


# ---------------------------------------------------------------------------
# Fiabilidad: comparacion por ANTICIPACION en dias.
#
# Nucleo del proyecto: para una misma fecha de trayectoria (trajectory_date),
# se compara el aterrizaje predicho con N dias de anticipacion (day_offset=N,
# calculado N dias antes) contra el aterrizaje predicho el MISMO dia
# (day_offset=0, la "verdad operativa"). El desvio en km/nm entre ambos
# aterrizajes cuantifica cuanto se degrada la prediccion al calcularla con
# mas antelacion.
#
# Para que dos simulaciones sean comparables deben coincidir en
# (site_nickname, trajectory_date). El baseline es el day_offset=0 en su hora
# canonica (12Z, la corrida de mediodia de GFS); si no existe 12Z se toma el
# day_offset=0 con hora mas cercana al mediodia. Cada day_offset aporta su
# propia hora canonica, de modo que la comparacion es 12Z-contra-12Z cuando
# los datos provienen del cron (que simula solo la hora 12Z).
# ---------------------------------------------------------------------------


def _percentile_p90(vals):
    """Percentil 90 con interpolacion lineal (metodo 'inclusive' de R /
    statistics.quantiles n=10). Para len(vals)==1 devuelve el unico valor
    (no hay interpolacion posible)."""
    vals = sorted(vals)
    if len(vals) == 1:
        return vals[0]
    return statistics.quantiles(vals, n=10, method="inclusive")[8]


def _aggregate_deviations(deviations_km):
    """Convierte una lista de desviaciones en km al dict de estadisticas de
    fiabilidad. Maneja lista vacia devolviendo None (no es un error)."""
    if not deviations_km:
        return None
    return {
        "samples": len(deviations_km),
        "median_km": round(statistics.median(deviations_km), 2),
        "p90_km": round(_percentile_p90(deviations_km), 2),
        "max_km": round(max(deviations_km), 2),
    }


def _canonical_slot(rows_for_date, day_offset):
    """Para un day_offset dado, elige la prediccion canonica: launch_hour=12
    (12Z, corrida de mediodia de GFS) o la hora mas cercana a 12Z si no existe.
    Devuelve None si no hay filas de ese day_offset."""
    candidates = [r for r in rows_for_date if r["day_offset"] == day_offset]
    if not candidates:
        return None
    candidates.sort(key=lambda r: (abs(r["launch_hour"] - 12), r["launch_hour"]))
    return candidates[0]


def get_prediction_accuracy(site_nickname, trajectory_date):
    """Curva de anticipacion para una (site, trajectory_date).

    Mide cuanto se desvia el aterrizaje predicho con N dias de anticipacion
    (day_offset=N) respecto al predicho el mismo dia (day_offset=0). El
    baseline es el day_offset=0 en su hora canonica (12Z o mas cercana); cada
    day_offset aporta su slot canonico y se compara su aterrizaje contra el del
    baseline. Con datos de cron (solo 12Z) la comparacion es 12Z-contra-12Z.

    Salida:
        {
          "site": "...", "trajectory_date": "dd-mm-yyyy",
          "baseline": {simulation_id, day_offset:0, launch_hour,
                       execution_date, dataset_validity,
                       landing:{lat,lon}, diameter_nm} | None,
          "series": [   # ordenada por day_offset ascendente, incluye el 0
              {simulation_id, day_offset, launch_hour, execution_date,
               dataset_validity, landing:{lat,lon}, diameter_nm,
               deviation_km, deviation_nm}   # deviation None en day_offset 0
          ],
          "has_baseline": bool
        }

    None si no hay simulaciones para (sitio, trajectory_date).
    """
    if not site_nickname or not trajectory_date:
        raise ValueError("site_nickname y trajectory_date son requeridos.")

    init_db()
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT id, day_offset, launch_hour, execution_date, dataset_validity,
               landing_lat, landing_lon, diameter_nm
        FROM simulations
        WHERE site_nickname = ? AND trajectory_date = ?
          AND landing_lat IS NOT NULL AND landing_lon IS NOT NULL
        ORDER BY day_offset ASC, launch_hour ASC, id ASC
        """,
        (site_nickname, trajectory_date),
    ).fetchall()
    conn.close()

    if not rows:
        return None

    fields = ["simulation_id", "day_offset", "launch_hour", "execution_date",
              "dataset_validity", "landing_lat", "landing_lon", "diameter_nm"]
    parsed = [dict(zip(fields, r)) for r in rows]
    for p in parsed:
        p["landing"] = {"lat": p.pop("landing_lat"), "lon": p.pop("landing_lon")}

    # Baseline = prediccion del mismo dia (day_offset=0) en su hora canonica.
    baseline_row = _canonical_slot(parsed, 0)
    baseline = None
    if baseline_row:
        baseline = {
            "simulation_id": baseline_row["simulation_id"],
            "day_offset": 0,
            "launch_hour": baseline_row["launch_hour"],
            "execution_date": baseline_row["execution_date"],
            "dataset_validity": baseline_row["dataset_validity"],
            "landing": baseline_row["landing"],
            "diameter_nm": baseline_row["diameter_nm"],
        }

    # Serie por anticipacion: el slot canonico de cada day_offset, con su
    # desvio de aterrizaje contra el baseline (day_offset=0). El propio dia 0
    # queda con deviation None (es la referencia).
    series = []
    for day_offset in sorted({p["day_offset"] for p in parsed}):
        slot = _canonical_slot(parsed, day_offset)
        if not slot:
            continue
        entry = {
            "simulation_id": slot["simulation_id"],
            "day_offset": slot["day_offset"],
            "launch_hour": slot["launch_hour"],
            "execution_date": slot["execution_date"],
            "dataset_validity": slot["dataset_validity"],
            "landing": slot["landing"],
            "diameter_nm": slot["diameter_nm"],
            "deviation_km": None,
            "deviation_nm": None,
        }
        if baseline and day_offset != 0:
            d_km = geo.haversine_km(
                baseline["landing"]["lat"], baseline["landing"]["lon"],
                slot["landing"]["lat"], slot["landing"]["lon"],
            )
            entry["deviation_km"] = round(d_km, 2)
            entry["deviation_nm"] = round(d_km / geo.KM_PER_NM, 2)
        series.append(entry)

    return {
        "site": site_nickname,
        "trajectory_date": trajectory_date,
        "baseline": baseline,
        "series": series,
        "has_baseline": baseline is not None,
    }


def get_prediction_accuracy_summary(site_nickname):
    """Resumen de anticipacion agregado por sitio.

    Para cada trajectory_date con un baseline (day_offset=0), mide el desvio
    del aterrizaje de cada day_offset=N (N>0) contra ese baseline, y agrega por
    day_offset sobre TODAS las fechas del sitio. El resultado responde: "en
    promedio, ¿cuanto se desvia la prediccion hecha con N dias de anticipacion
    respecto a la del mismo dia?".

    Salida:
        {
          "site": "...", "samples": int,
          "by_day_offset": [ {day_offset, samples, median_km, p90_km, max_km}, ... ]
        }
    """
    if not site_nickname:
        raise ValueError("site_nickname es requerido.")

    init_db()
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT trajectory_date, day_offset, launch_hour, landing_lat, landing_lon
        FROM simulations
        WHERE site_nickname = ?
          AND landing_lat IS NOT NULL AND landing_lon IS NOT NULL
        ORDER BY trajectory_date ASC, day_offset ASC, launch_hour ASC
        """,
        (site_nickname,),
    ).fetchall()
    conn.close()

    by_date = {}
    for traj_date, offset, hour, lat, lon in rows:
        by_date.setdefault(traj_date, []).append({
            "day_offset": offset, "launch_hour": hour, "lat": lat, "lon": lon,
        })

    devs_by_offset = {}
    samples = 0

    for traj_date, items in by_date.items():
        base = _canonical_slot(items, 0)
        if not base:
            continue  # sin verdad del mismo dia no hay con que comparar
        b_lat, b_lon = base["lat"], base["lon"]
        for day_offset in sorted({it["day_offset"] for it in items}):
            if day_offset == 0:
                continue
            slot = _canonical_slot(items, day_offset)
            if not slot:
                continue
            d_km = geo.haversine_km(b_lat, b_lon, slot["lat"], slot["lon"])
            devs_by_offset.setdefault(day_offset, []).append(d_km)
            samples += 1

    by_day_offset = []
    for offset in sorted(devs_by_offset):
        agg = _aggregate_deviations(devs_by_offset[offset])
        if agg:
            agg = {"day_offset": offset, **agg}
            by_day_offset.append(agg)

    return {
        "site": site_nickname,
        "samples": samples,
        "by_day_offset": by_day_offset,
    }
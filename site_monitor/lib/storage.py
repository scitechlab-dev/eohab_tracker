import csv
import json
import math
import os
import shutil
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

# Las horas de lanzamiento de la malla viven en simulate_core.DEFAULT_LAUNCH_HOURS
# (aqui habia una copia sin usar; duplicarla invitaba a que divergieran).


# Espera máxima por un lock de SQLite. Hay tres escritores potenciales a la vez
# (los 2 workers de gunicorn, el cron y el hilo de alta), así que sin esto una
# escritura concurrente falla en el acto con "database is locked".
SQLITE_TIMEOUT_S = 30


def get_connection():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_FILE, timeout=SQLITE_TIMEOUT_S)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_TIMEOUT_S * 1000}")
    return conn


_CREATE_TABLE_SQL = """
    CREATE TABLE simulations (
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
        UNIQUE (site_nickname, trajectory_date, day_offset, launch_hour,
                dataset_validity)
    )
"""

# Columnas en orden fisico de la tabla: la migracion las copia con SELECT *.
_TABLE_COLUMNS = [
    "id", "site_nickname", "execution_date", "trajectory_date", "day_offset",
    "launch_hour", "launch_time", "launch_lat", "launch_lon", "launch_altitude",
    "burst_altitude", "payload_mass_g", "balloon_model", "dataset_validity",
    "landing_lat", "landing_lon", "diameter_nm", "csv_filename", "created_at",
]


def _unique_includes_dataset(conn):
    """True si la constraint UNIQUE de `simulations` ya incluye dataset_validity."""
    for _seq, name, unique, origin, _partial in conn.execute(
        "PRAGMA index_list('simulations')"
    ):
        if unique and origin == "u":
            cols = [r[2] for r in conn.execute(f"PRAGMA index_info('{name}')")]
            if "dataset_validity" in cols:
                return True
    return False


def _migrate_unique_constraint(conn):
    """Reconstruye la tabla para añadir dataset_validity a la clave unica.

    Motivacion: sin el dataset en la clave, los 4 ciclos NOAA de un dia
    sobrescribian la misma fila (UPSERT) y se perdia el 75 % de la muestra;
    con el se conserva una fila por (sitio, fecha, anticipacion, hora, dataset).
    La nueva clave es mas estricta que la anterior, asi que los datos existentes
    la cumplen siempre. Se hace copia de seguridad antes de reconstruir."""
    backup = DB_FILE + ".pre-unique-migration.bak"
    if not os.path.exists(backup):
        shutil.copy2(DB_FILE, backup)

    conn.execute("ALTER TABLE simulations RENAME TO simulations_old")
    conn.execute(_CREATE_TABLE_SQL)
    cols = ", ".join(_TABLE_COLUMNS)
    conn.execute(f"INSERT INTO simulations ({cols}) SELECT {cols} FROM simulations_old")
    conn.execute("DROP TABLE simulations_old")


# El esquema solo hay que revisarlo una vez por proceso: cada llamada abría una
# conexion extra y corria los PRAGMA de la migracion, y init_db() se invoca al
# principio de CADA consulta (dos conexiones por peticion HTTP).
_schema_ready = False


def init_db(force=False):
    """Crea el esquema si no existe y migra la clave unica de las bases
    antiguas (sin dataset_validity). La columna launch_hour es NOT NULL con
    DEFAULT 12 para tolerar inserciones externas que no la provean.

    Solo hace trabajo real la primera vez en el proceso; `force=True` lo repite
    (util en tests, que cambian DATA_DIR entre casos)."""
    global _schema_ready
    if _schema_ready and not force:
        return
    conn = get_connection()
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='simulations'"
        ).fetchone()
        if not exists:
            conn.execute(_CREATE_TABLE_SQL)
        elif not _unique_includes_dataset(conn):
            _migrate_unique_constraint(conn)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sim_accuracy
                ON simulations (site_nickname, trajectory_date, day_offset, launch_hour)
        """)
        conn.commit()
        # WAL: el cron escribe mientras el dashboard lee. En el modo por
        # defecto (rollback journal) cada corrida bloqueaba a los lectores;
        # con WAL lectores y escritor conviven. Es persistente en el archivo,
        # basta ejecutarlo una vez. Ver docs/data.md §8 (y backup_data.sh, que
        # respalda con la API de backup para no perder el contenido del -wal).
        conn.execute("PRAGMA journal_mode = WAL")
    finally:
        conn.close()
    _schema_ready = True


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


def dataset_cycle(dataset_validity):
    """Ciclo NOAA compacto para el nombre de archivo: "2026-08-15T18:00:00Z"
    -> "2026081518" (la misma convencion que usa el downloader de Tawhiri para
    nombrar sus datasets). Devuelve "" si la vigencia no es parseable, en cuyo
    caso el nombre queda como el historico (sin segmento de ciclo)."""
    if not dataset_validity:
        return ""
    digits = "".join(ch for ch in str(dataset_validity) if ch.isdigit())
    return digits[:10] if len(digits) >= 10 else ""


def build_filename(nickname, site, execution_dt, trajectory_dt, launch_hour,
                   dataset_validity=None):
    """El filename codifica execution_dt / trajectory_dt / coords / hora /
    burst / payload / balloon / CICLO NOAA / nickname.

    El ciclo NOAA es parte de la identidad desde el 16-08-2026: la clave UNIQUE
    de la tabla incluye `dataset_validity`, asi que dos ciclos del mismo dia
    generan DOS filas para el mismo (sitio, fecha, anticipacion, hora). Sin el
    ciclo en el nombre ambas apuntaban al mismo CSV y el segundo pisaba al
    primero (se perdieron asi ~2 de los 4 ciclos diarios hasta esa fecha)."""
    from . import balloon_physics
    cycle = dataset_cycle(dataset_validity)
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
    ]
    if cycle:
        fields.append(cycle)
    fields.append(str(nickname))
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
    """Inserta una simulacion para (site, trajectory_date, day_offset,
    launch_hour, dataset_validity). La UNIQUE constraint del esquema protege
    contra duplicados; en ese caso se hace UPDATE del registro existente
    (idempotente para re-corridas). Incluir el dataset en la clave conserva una
    fila por ciclo NOAA: re-corridas con datasets distintos no se pisan."""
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

    filename = build_filename(nickname, site, execution_dt, trajectory_dt,
                              launch_hour, dataset_validity)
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
            ON CONFLICT(site_nickname, trajectory_date, day_offset, launch_hour,
                        dataset_validity)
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


def _build_where(filters):
    """Traduce el diccionario de filtros a (SQL WHERE, params).

    Lo comparten la tabla (`query_simulations`), el mapa de calor y la
    evaluacion AAC, de modo que los tres describen exactamente el mismo
    subconjunto de simulaciones. Devuelve ("", []) sin filtros."""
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

    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def count_simulations(filters=None):
    """Cuantas simulaciones cumplen los filtros (sin traerlas). Lo usa la API
    para informar el total cuando la pagina devuelta esta recortada."""
    init_db()
    where, params = _build_where(filters)
    conn = get_connection()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM simulations{where}", params).fetchone()[0]
    finally:
        conn.close()


def query_simulations(filters=None, limit=None, offset=0):
    """Filas de `simulations` que cumplen los filtros, de la mas reciente a la
    mas antigua. `limit`/`offset` pagina el resultado: sin limite devuelve todo
    el historico, que con la malla completa crece ~400 filas/dia."""
    init_db()
    where, params = _build_where(filters)
    sql = f"SELECT * FROM simulations{where} ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params = [*params, int(limit), int(offset)]

    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [_row_to_dict(r) for r in rows]


def query_landings(filters=None):
    """Solo (lat, lon) de aterrizaje de las simulaciones filtradas.

    El mapa de calor no necesita las otras 17 columnas: pedirlas obligaba a
    materializar un dict por fila del historico completo en cada peticion."""
    init_db()
    where, params = _build_where(filters)
    conn = get_connection()
    try:
        return conn.execute(
            f"SELECT landing_lat, landing_lon FROM simulations{where}"
            f"{' AND' if where else ' WHERE'} landing_lat IS NOT NULL"
            " AND landing_lon IS NOT NULL",
            params,
        ).fetchall()
    finally:
        conn.close()


def get_simulation_by_id(sim_id):
    init_db()
    conn = get_connection()
    row = conn.execute("SELECT * FROM simulations WHERE id = ?", (sim_id,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


def read_trajectory_csv(csv_filename):
    # Defensa en profundidad: csv_filename sale de la BD (lo generamos nosotros),
    # pero igualmente se normaliza para impedir escapar de SIMULATIONS_DIR.
    safe = os.path.basename(csv_filename)
    if safe != csv_filename:
        raise ValueError(f"Nombre de CSV inválido: {csv_filename!r}")
    filepath = os.path.join(SIMULATIONS_DIR, safe)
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


# ---------------------------------------------------------------------------
# Cumplimiento regulatorio (AAC): la autoridad exige que el aterrizaje caiga
# dentro de un radio maximo (5 nm por defecto) alrededor del punto de
# lanzamiento. Sobre el historial de simulaciones se estima la probabilidad
# de incumplirlo y la estadistica de la distancia lanzamiento->aterrizaje.
# ---------------------------------------------------------------------------


def _ci95_wilson_pct(sucesos, n):
    """Intervalo de confianza 95 % para una proporcion binomial (intervalo de
    Wilson, en por ciento). A diferencia de la aproximacion normal, esta
    definido tambien en los extremos p=0 y p=1. None si la muestra es
    demasiado corta."""
    if n < 10:
        return None
    z = 1.96
    p = sucesos / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    lo = max(0.0, (center - half) * 100.0)
    hi = min(100.0, (center + half) * 100.0)
    return [round(lo, 2), round(hi, 2)]


def get_radius_compliance(filters=None, radio_nm=5.0):
    """Evaluacion regulatoria del sitio: distancia lanzamiento→aterrizaje de la
    muestra filtrada contra el radio maximo `radio_nm`.

    Salida:
        {
          "radio_nm": 5.0, "samples": N,
          "dist_nm": {min, median, mean, p90, max} | None,
          "dentro_radio": int, "fuera_radio": int,
          "prob_fuera_pct": float | None,
          "prob_fuera_ci95_pct": [lo, hi] | None,   # None con muestra < 10
          "by_day_offset": [{day_offset, samples, median_nm, fuera_radio,
                             prob_fuera_pct}, ...],  # degradacion por anticipacion
          "worst": {simulation_id, execution_date, trajectory_date, day_offset,
                    launch_hour, diameter_nm, landing:{lat,lon}} | None
        }

    Con muestra vacia devuelve samples=0 y el resto nulo (no es un error).
    """
    init_db()
    where, params = _build_where(filters)
    cols = ["id", "execution_date", "trajectory_date", "day_offset",
            "launch_hour", "diameter_nm", "landing_lat", "landing_lon"]
    conn = get_connection()
    try:
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM simulations{where}"
            f"{' AND' if where else ' WHERE'} diameter_nm IS NOT NULL",
            params,
        ).fetchall()
    finally:
        conn.close()
    sims = [dict(zip(cols, r)) for r in rows]
    n = len(sims)
    result = {
        "radio_nm": radio_nm,
        "samples": n,
        "dist_nm": None,
        "dentro_radio": 0,
        "fuera_radio": 0,
        "prob_fuera_pct": None,
        "prob_fuera_ci95_pct": None,
        "by_day_offset": [],
        "worst": None,
    }
    if not n:
        return result

    dists = [s["diameter_nm"] for s in sims]
    dentro = sum(1 for d in dists if d <= radio_nm)
    fuera = n - dentro
    result.update({
        "dist_nm": {
            "min": round(min(dists), 2),
            "median": round(statistics.median(dists), 2),
            "mean": round(statistics.fmean(dists), 2),
            "p90": round(_percentile_p90(dists), 2),
            "max": round(max(dists), 2),
        },
        "dentro_radio": dentro,
        "fuera_radio": fuera,
        "prob_fuera_pct": round(fuera / n * 100.0, 2),
        "prob_fuera_ci95_pct": _ci95_wilson_pct(fuera, n),
    })

    # Desglose por anticipacion: la prediccion del mismo dia (0) deberia
    # cumplir mejor que la hecha una semana antes.
    by_offset = {}
    for s in sims:
        by_offset.setdefault(s["day_offset"], []).append(s["diameter_nm"])
    for offset in sorted(by_offset):
        ds = by_offset[offset]
        fuera_off = sum(1 for d in ds if d > radio_nm)
        result["by_day_offset"].append({
            "day_offset": offset,
            "samples": len(ds),
            "median_nm": round(statistics.median(ds), 2),
            "fuera_radio": fuera_off,
            "prob_fuera_pct": round(fuera_off / len(ds) * 100.0, 2),
        })

    worst = max(sims, key=lambda s: s["diameter_nm"])
    result["worst"] = {
        "simulation_id": worst["id"],
        "execution_date": worst["execution_date"],
        "trajectory_date": worst["trajectory_date"],
        "day_offset": worst["day_offset"],
        "launch_hour": worst["launch_hour"],
        "diameter_nm": round(worst["diameter_nm"], 2),
        "landing": {"lat": worst["landing_lat"], "lon": worst["landing_lon"]},
    }
    return result
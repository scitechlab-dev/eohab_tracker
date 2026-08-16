import os
import re
import threading
import traceback
from datetime import datetime, timezone

from flask import Flask, jsonify, redirect, render_template, request, url_for

from lib import balloon_physics, heatmap, simulate_core, storage, tawhiri_client, weather

app = Flask(__name__)


@app.context_processor
def inject_static_version():
    """Versiona los estáticos con su mtime (?v=...) para invalidar la caché del
    navegador/Cloudflare en cuanto un archivo cambia. Uso en plantillas:
    {{ static_v('css/dashboard.css') }}."""
    def static_v(filename):
        try:
            v = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            v = 0
        return f"{url_for('static', filename=filename)}?v={v}"
    return {"static_v": static_v}


@app.route("/favicon.ico")
def favicon():
    return app.send_static_file("favicon.svg")

# El alta de sitios es una función PÚBLICA del dashboard: cualquier visitante
# puede proponer un lugar a monitorear desde la interfaz. La administración del
# servidor (SSH/VNC/systemd) es algo aparte y vive solo en la red de Tailscale.
# Para que "público" no signifique "abusable", el alta tiene guardas básicas:
MAX_SITES = 300                       # tope de sitios monitoreados
NICKNAME_RE = re.compile(r"^[\w\- ]{1,24}$", re.UNICODE)  # 1-24 chars seguros


@app.route("/")
def dashboard():
    return render_template("dashboard.html")


@app.route("/sitios/nuevo")
def add_site_view():
    # La alta de puntos ahora vive en la vista única del dashboard.
    return redirect(url_for("dashboard"))


@app.route("/api/balloons", methods=["GET"])
def api_balloons():
    return jsonify(balloon_physics.BALLOON_DB)


@app.route("/api/sites", methods=["GET"])
def api_list_sites():
    return jsonify(storage.load_sites())


@app.route("/api/sites/<nickname>/compliance", methods=["GET"])
def api_site_compliance(nickname):
    """Evaluación regulatoria AAC de un sitio: distancia lanzamiento→aterrizaje
    contra el radio máximo (5 nm por defecto, ajustable con `radio_nm`). Acepta
    los mismos filtros de período que `/api/simulations` (trajectory_date_from/to,
    day_offset, launch_hour, etc.); el sitio lo fija la URL."""
    if nickname not in storage.load_sites():
        return jsonify({"error": f"No existe el sitio “{nickname}”."}), 404

    radio_raw = request.args.get("radio_nm")
    radio_nm = 5.0
    if radio_raw is not None:
        try:
            radio_nm = float(radio_raw)
        except ValueError:
            return jsonify({"error": "El radio debe ser un número (nm)."}), 400
    if radio_nm <= 0:
        return jsonify({"error": "El radio debe ser positivo (nm)."}), 400

    filters = simulation_filters()
    filters["site"] = nickname
    return jsonify(storage.get_radius_compliance(filters, radio_nm))


# Las mallas de alta se simulan de una en una: cada una son ~32 peticiones a
# Tawhiri, y varias altas seguidas (o un abuso del endpoint público) pondrían
# a competir por la CPU de la Pi a tantos hilos como altas.
_alta_lock = threading.Semaphore(1)


def _simulate_site_background(nickname, site):
    """Simula la malla completa del sitio recién dado de alta, fuera de la
    petición HTTP (son ~32 predicciones Tawhiri; en un worker síncrono
    bloquearían el servicio decenas de segundos). Si falla, el siguiente ciclo
    de cron re-simula el sitio igualmente, así que no se pierde cobertura."""
    with _alta_lock:
        _simulate_site_grid_logged(nickname, site)


def _simulate_site_grid_logged(nickname, site):
    try:
        dataset_validity = tawhiri_client.get_dataset_validity()
        now = datetime.now(timezone.utc)
        results = simulate_core.simulate_site_grid(nickname, site, now, dataset_validity)
        if results:
            hm = heatmap.rebuild_cache()
            print(f"[alta] {nickname}: {len(results)} simulaciones en segundo plano "
                  f"(dataset {dataset_validity}); heatmap: {hm['count']} aterrizajes.", flush=True)
    except Exception:
        print(f"[alta] {nickname}: error en la simulación en segundo plano "
              f"(el próximo ciclo de cron lo reintenta):\n{traceback.format_exc()}", flush=True)


@app.route("/api/sites", methods=["POST"])
def api_add_site():
    # Alta pública: sin clave. Guardas para evitar abuso del endpoint público.
    body = request.get_json(silent=True) or request.form
    nickname = (body.get("nickname") or "").strip()
    if not nickname:
        return jsonify({"error": "El campo 'nickname' es requerido."}), 400
    if not NICKNAME_RE.match(nickname):
        return jsonify({"error": "El nickname debe tener 1-24 caracteres (letras, números, espacio, - o _)."}), 400

    existing = storage.load_sites()
    if nickname in existing:
        # Sin esto, un visitante sobrescribiría las coordenadas y el perfil de
        # vuelo de un sitio real (y el cron pasaría a simular el punto cambiado).
        return jsonify({"error": f"Ya existe un sitio llamado “{nickname}”. Elige otro nickname."}), 409
    if len(existing) >= MAX_SITES:
        return jsonify({"error": f"Se alcanzó el máximo de {MAX_SITES} sitios monitoreados."}), 429

    try:
        lat = float(body["latitude"])
        lon = float(body["longitude"])
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return jsonify({"error": "Coordenadas fuera de rango (lat -90..90, lon -180..180)."}), 400
        balloon_model = str(body["balloon_model"]).strip()
        gas = str(body["gas"]).strip()
        payload_mass_g = float(body["payload_mass_g"])
        target_mode = str(body["target_mode"]).strip()
        target_value = float(body["target_value"])
        parachute_diameter_m = float(body["parachute_diameter_m"])

        profile = balloon_physics.compute_ascent_profile(
            balloon_model, gas, payload_mass_g, target_mode, target_value
        )
        descent_rate = balloon_physics.compute_descent_rate(payload_mass_g, parachute_diameter_m)

        site = {
            "latitude": lat,
            "longitude": lon,
            "launch_altitude": float(body.get("launch_altitude", 0)),
            "balloon_model": balloon_model,
            "gas": gas,
            "payload_mass_g": payload_mass_g,
            "target_mode": target_mode,
            "target_value": target_value,
            "parachute_diameter_m": parachute_diameter_m,
            "ascent_rate": profile["ascent_rate"],
            "burst_altitude": profile["burst_altitude"],
            "descent_rate": descent_rate,
            "neck_lift_g": profile["neck_lift_g"],
        }
    except (KeyError, ValueError) as e:
        return jsonify({"error": f"Datos inválidos o incompletos: {e}"}), 400

    saved = storage.add_site(nickname, site)

    # La simulación (malla day_offset x launch_hour) se despacha a un hilo y la
    # respuesta vuelve de inmediato: el front reconsulta a los segundos.
    threading.Thread(
        target=_simulate_site_background, args=(nickname, saved), daemon=True
    ).start()

    return jsonify({
        "nickname": nickname,
        "site": saved,
        "simulations": [],
        "simulations_scheduled": True,
    }), 201


def simulation_filters():
    """Filtros de simulaciones leídos del query string, sin las claves vacías.

    Los comparten `/api/simulations` y `/api/heatmap` para que la tabla y el
    mapa de calor describan siempre el MISMO subconjunto de simulaciones."""
    raw = {
        "site": request.args.get("site"),
        "balloon_model": request.args.get("balloon_model"),
        "day_offset": request.args.get("day_offset", type=int),
        "launch_hour": request.args.get("launch_hour", type=int),
        "execution_date_from": request.args.get("execution_date_from"),
        "execution_date_to": request.args.get("execution_date_to"),
        "trajectory_date_from": request.args.get("trajectory_date_from"),
        "trajectory_date_to": request.args.get("trajectory_date_to"),
        "payload_mass_g": request.args.get("payload_mass_g", type=float),
        "diameter_min": request.args.get("diameter_min", type=float),
        "diameter_max": request.args.get("diameter_max", type=float),
    }
    return {k: v for k, v in raw.items() if v is not None and v != ""}


@app.route("/api/heatmap", methods=["GET"])
def api_heatmap():
    """Mapa de calor de zonas de aterrizaje: celdas agregadas [lat, lon, peso]
    para Leaflet.heat. Admite los mismos filtros que `/api/simulations`; sin
    filtros sirve el cache precalculado en cada corrida."""
    return jsonify(heatmap.load_cache(simulation_filters()))


# Paginacion de /api/simulations. Con la malla completa el historico crece
# ~400 filas/dia: servirlo entero (y pintarlo entero en el DOM) deja de ser
# viable en semanas. El limite por defecto acota la respuesta; el total real
# viaja en la cabecera X-Total-Count para que el front pueda decirlo.
DEFAULT_SIM_LIMIT = 500
MAX_SIM_LIMIT = 5000


def _pagination():
    limit = request.args.get("limit", type=int)
    offset = request.args.get("offset", type=int) or 0
    if limit is None:
        limit = DEFAULT_SIM_LIMIT
    limit = max(1, min(limit, MAX_SIM_LIMIT))
    return limit, max(0, offset)


@app.route("/api/simulations", methods=["GET"])
def api_list_simulations():
    filters = simulation_filters()
    limit, offset = _pagination()
    rows = storage.query_simulations(filters, limit=limit, offset=offset)
    total = storage.count_simulations(filters) if len(rows) == limit or offset else len(rows)
    response = jsonify(rows)
    response.headers["X-Total-Count"] = str(total)
    return response


@app.route("/api/simulations/<int:sim_id>/trajectory", methods=["GET"])
def api_simulation_trajectory(sim_id):
    sim = storage.get_simulation_by_id(sim_id)
    if not sim:
        return jsonify({"error": "Simulación no encontrada."}), 404
    try:
        points = storage.read_trajectory_csv(sim["csv_filename"])
    except (OSError, ValueError) as e:
        return jsonify({"error": f"La trayectoria no está disponible en disco: {e}"}), 404
    return jsonify({"simulation": sim, "trajectory": points})


@app.route("/api/prediction_accuracy", methods=["GET"])
def api_prediction_accuracy():
    """Fiabilidad por anticipacion en dias para un (sitio, trajectory_date).

    Mide cuanto se desvia el aterrizaje predicho con N dias de anticipacion
    (day_offset=N) respecto al del mismo dia (day_offset=0).

    Query params:
      - site (requerido): nickname del sitio.
      - trajectory_date (requerido salvo con summary): formato dd-mm-yyyy.
      - summary=true: devuelve el resumen agregado por day_offset (mediana,
        p90, max) sobre todas las trajectory_date del sitio.

    Responde 400 si faltan parametros, 404 si no hay simulaciones.
    """
    site = (request.args.get("site") or "").strip()
    traj_date = (request.args.get("trajectory_date") or "").strip()
    summary = request.args.get("summary", "").lower() in ("1", "true", "yes")

    if not site:
        return jsonify({"error": "Falta el parámetro 'site'."}), 400
    if not summary and not traj_date:
        return jsonify({"error": "Falta el parámetro 'trajectory_date' (dd-mm-yyyy)."}), 400

    try:
        if summary:
            result = storage.get_prediction_accuracy_summary(site)
            return jsonify(result)
        result = storage.get_prediction_accuracy(site, traj_date)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if result is None:
        return jsonify({"error": "No hay simulaciones para ese (sitio, fecha)."}), 404
    return jsonify(result)


@app.route("/api/status", methods=["GET"])
def api_status():
    try:
        dataset_validity = tawhiri_client.get_dataset_validity()
        noaa_ok = True
    except Exception:
        dataset_validity = None
        noaa_ok = False

    summary = storage.get_summary()
    return jsonify({
        "noaa_dataset_validity": dataset_validity,
        "noaa_reachable": noaa_ok,
        **summary,
    })


@app.route("/api/weather", methods=["GET"])
def api_weather():
    date_str = request.args.get("date")
    lat = request.args.get("latitude", type=float)
    lon = request.args.get("longitude", type=float)
    if not date_str:
        return jsonify({"error": "Falta el parámetro 'date' (YYYY-MM-DD)."}), 400

    kwargs = {}
    if lat is not None:
        kwargs["latitude"] = lat
    if lon is not None:
        kwargs["longitude"] = lon

    result = weather.get_daily_weather(date_str, **kwargs)
    if result is None:
        return jsonify({"error": "No hay datos de clima disponibles para esa fecha/ubicación."}), 502
    return jsonify(result)


@app.route("/api/weather/grid", methods=["GET"])
def api_weather_grid():
    date_str = request.args.get("date")
    if not date_str:
        return jsonify({"error": "Falta el parámetro 'date' (YYYY-MM-DD)."}), 400
    result = weather.get_weather_grid(date_str)
    if result is None:
        return jsonify({"error": "No hay datos de clima en malla para esa fecha."}), 502
    return jsonify(result)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8002, debug=False)

import requests

TAWHIRI_BASE_URL = "http://localhost:8000"
TIMEOUT_S = 30


class TawhiriError(Exception):
    pass


def _parse_response(resp):
    """Convierte una respuesta de Tawhiri en su JSON, o en TawhiriError legible.

    Tawhiri reporta los errores de prediccion como JSON con clave "error"
    (incluso con codigos HTTP de error), asi que primero se intenta parsear el
    cuerpo; solo si no es JSON se recurre al estado HTTP."""
    try:
        data = resp.json()
    except ValueError:
        if resp.status_code >= 400:
            raise TawhiriError(
                f"Tawhiri respondió HTTP {resp.status_code} sin cuerpo JSON."
            )
        raise TawhiriError("Tawhiri devolvió una respuesta no-JSON.")
    if "error" in data:
        raise TawhiriError(data["error"]["description"])
    if resp.status_code >= 400:
        raise TawhiriError(f"Tawhiri respondió HTTP {resp.status_code}.")
    return data


def get_dataset_validity():
    """Returns the RFC3339 timestamp of the currently loaded NOAA/GFS dataset."""
    try:
        resp = requests.get(f"{TAWHIRI_BASE_URL}/api/datasetcheck", timeout=TIMEOUT_S)
    except requests.RequestException as e:
        raise TawhiriError(f"No se pudo contactar a Tawhiri: {e}") from e
    data = _parse_response(resp)
    return data["request"]["dataset"]


def predict(site, launch_datetime_iso):
    """
    site: dict with latitude, longitude, launch_altitude, ascent_rate,
          burst_altitude, descent_rate.
    launch_datetime_iso: RFC3339 string, e.g. "2026-06-20T18:30:00Z".
    Returns the parsed Tawhiri API JSON response.
    """
    params = {
        "launch_latitude": site["latitude"],
        # Tawhiri exige longitud en [0, 360), no [-180, 180].
        "launch_longitude": site["longitude"] % 360,
        "launch_datetime": launch_datetime_iso,
        "launch_altitude": site["launch_altitude"],
        "ascent_rate": site["ascent_rate"],
        "burst_altitude": site["burst_altitude"],
        "descent_rate": site["descent_rate"],
    }
    try:
        resp = requests.get(f"{TAWHIRI_BASE_URL}/api/v1/", params=params, timeout=TIMEOUT_S)
    except requests.RequestException as e:
        raise TawhiriError(f"No se pudo contactar a Tawhiri: {e}") from e
    return _parse_response(resp)

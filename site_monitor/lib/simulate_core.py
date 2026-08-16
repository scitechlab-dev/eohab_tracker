"""Generacion de simulaciones Tawhiri en grid (day_offset x launch_hour).

Estrategia:
  - Para cada sitio se genera una malla de N dias hacia adelante por M horas
    UTC del dia (00/06/12/18). Total: (max_day_offset+1) * len(hours) llamadas
    a Tawhiri por sitio.
  - trajectory_date = run_dt.date() + day_offset dias.
  - launch_datetime_iso = trajectory_date + launch_hour:00:00 UTC (NO la hora
    actual). Esto permite comparar predicciones del mismo trajectory_date
    lanzadas a distintas horas, que es el nucleo del panel de fiabilidad.
  - La malla tiene DOS bordes, y Tawhiri los reporta con el MISMO mensaje
    ("Prediction did not complete: 'hour=N'"), distinguibles solo por el signo
    de N:
      · borde futuro  (hour > 0): la fecha excede la ventana de pronostico
        cargada. Como las horas se recorren en orden creciente, todo lo que
        sigue tambien queda fuera -> se corta la malla.
      · borde pasado  (hour < 0): la hora de lanzamiento es ANTERIOR a la
        vigencia del dataset (p.ej. simular las 00Z con el ciclo 12Z del mismo
        dia). Solo afecta a ESE slot -> se omite y se sigue con el resto.
    Tratar el borde pasado como fin de la malla dejaba en cero las corridas de
    cron posteriores al ciclo del dia (ver docs/roadmap.md, revision 16-08-2026).
"""
import re
from datetime import datetime, timedelta, timezone

from . import storage, tawhiri_client

MAX_DAY_OFFSET = 7
DEFAULT_LAUNCH_HOURS = (0, 6, 12, 18)

# "Prediction did not complete: 'hour=-12.0'." -> -12.0
_HOUR_IN_ERROR_RE = re.compile(r"hour\s*=\s*(-?\d+(?:\.\d+)?)")


class OutOfForecastWindow(Exception):
    """La fecha solicitada excede la ventana de pronostico NOAA/GFS cargada
    en Tawhiri. Se debe tratar como 'omitido', no como error."""


class BeforeDatasetStart(Exception):
    """La hora de lanzamiento es anterior a la vigencia del dataset cargado.
    El slot no se puede simular con ese ciclo NOAA, pero los posteriores si."""


def parse_dataset_validity(dataset_validity):
    """"2026-08-15T18:00:00Z" -> datetime UTC. None si no es parseable (no se
    puede pre-filtrar, se deja que responda Tawhiri)."""
    if not dataset_validity:
        return None
    try:
        dt = datetime.fromisoformat(str(dataset_validity).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _classify_tawhiri_error(exc):
    """Traduce un TawhiriError de 'prediccion incompleta' al borde de la malla
    que corresponde. Devuelve None si el error es otra cosa (un error real)."""
    msg = str(exc)
    if "did not complete" not in msg.lower():
        return None
    match = _HOUR_IN_ERROR_RE.search(msg)
    if match and float(match.group(1)) < 0:
        return BeforeDatasetStart(msg)
    return OutOfForecastWindow(msg)


def _normalize_run_dt(run_dt):
    """run_dt siempre se trata en UTC; se aceptan datetimes naive asumiendo
    UTC por convencion del caller (datetime.now(timezone.utc) en app.py)."""
    if run_dt.tzinfo is None:
        return run_dt.replace(tzinfo=timezone.utc)
    return run_dt.astimezone(timezone.utc)


def _build_trajectory_dt(run_dt, day_offset, launch_hour):
    """trajectory_dt = (run_dt + day_offset dias) a las launch_hour:00:00Z.

    La hora es exacta (minutos y segundos en cero): antes se heredaban de
    run_dt, asi que un lanzamiento "12Z" se simulaba en realidad a las
    12:40:01Z y el instante cambiaba con el segundo en que arrancaba el cron.
    Comparar 12Z contra 12Z entre dias exige que 12Z signifique lo mismo."""
    base_date = (run_dt + timedelta(days=day_offset)).date()
    return datetime(
        base_date.year, base_date.month, base_date.day,
        launch_hour, 0, 0,
        tzinfo=timezone.utc,
    )


def simulate_site_for_slot(nickname, site, run_dt, day_offset, launch_hour, dataset_validity):
    """Simula UNA celda del grid (day_offset, launch_hour).

    Lanza BeforeDatasetStart si la hora de lanzamiento precede a la vigencia
    del dataset (se comprueba antes de llamar a Tawhiri: es una peticion que se
    sabe fallida) y OutOfForecastWindow si excede la ventana de pronostico."""
    trajectory_dt = _build_trajectory_dt(run_dt, day_offset, launch_hour)
    launch_datetime_iso = trajectory_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    dataset_dt = parse_dataset_validity(dataset_validity)
    if dataset_dt and trajectory_dt < dataset_dt:
        raise BeforeDatasetStart(
            f"{launch_datetime_iso} es anterior a la vigencia del dataset "
            f"({dataset_validity})."
        )

    try:
        response = tawhiri_client.predict(site, launch_datetime_iso)
    except tawhiri_client.TawhiriError as e:
        edge = _classify_tawhiri_error(e)
        if edge is not None:
            raise edge from e
        raise

    return storage.save_simulation(
        nickname, site, run_dt, trajectory_dt, day_offset, launch_hour,
        response, dataset_validity,
    )


def simulate_site_grid(nickname, site, run_dt, dataset_validity,
                       max_day_offset=MAX_DAY_OFFSET,
                       launch_hours=DEFAULT_LAUNCH_HOURS):
    """Itera la malla day_offset x launch_hour.

    Devuelve: list[(day_offset, launch_hour, sim_id)] en orden de generacion.

    Recorrido y bordes (los slots se visitan en orden cronologico estricto):
      - BeforeDatasetStart: el slot precede a la vigencia del dataset. Se OMITE
        y se continua; los slots posteriores del mismo dia si son simulables.
      - OutOfForecastWindow: se agoto la ventana de pronostico. Todo lo que
        sigue es aun mas tarde, asi que se corta la malla.
      - Cualquier otra excepcion se propaga (es un error real).
    """
    run_dt = _normalize_run_dt(run_dt)
    results = []
    for day_offset in range(max_day_offset + 1):
        for launch_hour in launch_hours:
            try:
                sim_id = simulate_site_for_slot(
                    nickname, site, run_dt, day_offset, launch_hour, dataset_validity
                )
                results.append((day_offset, launch_hour, sim_id))
            except BeforeDatasetStart:
                # Hora ya pasada para este ciclo NOAA: el resto del dia sirve.
                continue
            except OutOfForecastWindow:
                # Sin pronostico a partir de aqui: la ventana es monotona
                # hacia adelante, no queda nada mas que simular.
                return results
            except Exception:
                # Error real: propaga y aborta toda la corrida.
                raise
    return results

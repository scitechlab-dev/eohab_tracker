"""Generacion de simulaciones Tawhiri en grid (day_offset x launch_hour).

Estrategia:
  - Para cada sitio se genera una malla de N dias hacia adelante por M horas
    UTC del dia (00/06/12/18). Total: (max_day_offset+1) * len(hours) llamadas
    a Tawhiri por sitio.
  - trajectory_date = run_dt.date() + day_offset dias.
  - launch_datetime_iso = trajectory_date + launch_hour:00:00 UTC (NO la hora
    actual). Esto permite comparar predicciones del mismo trajectory_date
    lanzadas a distintas horas, que es el nucleo del panel de fiabilidad.
  - Optimizacion: si Tawhiri reporta OutOfForecastWindow para un (day_offset,
    launch_hour), se asume que las horas posteriores del mismo dia tampoco
    tienen pronostico y se salta al siguiente dia.
"""
from datetime import datetime, timedelta, timezone

from . import storage, tawhiri_client

MAX_DAY_OFFSET = 7
DEFAULT_LAUNCH_HOURS = (0, 6, 12, 18)


class OutOfForecastWindow(Exception):
    """La fecha solicitada excede la ventana de pronostico NOAA/GFS cargada
    en Tawhiri. Se debe tratar como 'omitido', no como error."""


def _normalize_run_dt(run_dt):
    """run_dt siempre se trata en UTC; se aceptan datetimes naive asumiendo
    UTC por convencion del caller (datetime.now(timezone.utc) en app.py)."""
    if run_dt.tzinfo is None:
        return run_dt.replace(tzinfo=timezone.utc)
    return run_dt.astimezone(timezone.utc)


def _build_trajectory_dt(run_dt, day_offset, launch_hour):
    """trajectory_dt = (run_dt + day_offset dias) con hora = launch_hour:00:00Z.
    Los minutos/segundos se toman de run_dt para reproducibilidad intra-corrida,
    pero el panel de fiabilidad agrupa por hora asi que es indiferente."""
    base_date = (run_dt + timedelta(days=day_offset)).date()
    return datetime(
        base_date.year, base_date.month, base_date.day,
        launch_hour, run_dt.minute, run_dt.second,
        tzinfo=timezone.utc,
    )


def simulate_site_for_slot(nickname, site, run_dt, day_offset, launch_hour, dataset_validity):
    """Simula UNA celda del grid (day_offset, launch_hour). Lanza
    OutOfForecastWindow si Tawhiri no tiene pronostico."""
    trajectory_dt = _build_trajectory_dt(run_dt, day_offset, launch_hour)
    launch_datetime_iso = trajectory_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        response = tawhiri_client.predict(site, launch_datetime_iso)
    except tawhiri_client.TawhiriError as e:
        if "did not complete" in str(e).lower():
            raise OutOfForecastWindow(str(e)) from e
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

    Detencion:
      - OutOfForecastWindow: se aborta el dia completo (las horas mas tardias
        del mismo dia solo se ejecutan si las tempranas devolvieron datos).
        Esto aprovecha que la ventana GFS es por fecha, no por hora exacta.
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
            except OutOfForecastWindow:
                # Sin pronostico para esta fecha: saltar el resto del dia y
                # todos los dias siguientes (la ventana es monotona hacia adelante).
                return results
            except Exception:
                # Error real: propaga y aborta toda la corrida.
                raise
    return results


# Compatibilidad con callers existentes: simulate_site_all_days se conserva
# como wrapper que corre solo 1 hora (12Z) para no romper callers que no
# esperan el grid completo.
def simulate_site_all_days(nickname, site, run_dt, dataset_validity,
                           max_day_offset=MAX_DAY_OFFSET):
    return [
        (day_offset, sim_id)
        for day_offset, _launch_hour, sim_id in simulate_site_grid(
            nickname, site, run_dt, dataset_validity, max_day_offset, (12,)
        )
    ]
import requests

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "America/El_Salvador"

# Centroide aproximado de El Salvador, usado cuando no se pide clima de un sitio específico.
DEFAULT_LAT = 13.6929
DEFAULT_LON = -89.2182

TIMEOUT_S = 15


# Recuadro aproximado de El Salvador (lat_min, lat_max, lon_min, lon_max).
EL_SALVADOR_BBOX = (13.05, 14.45, -90.13, -87.69)


def get_weather_grid(date_str, bbox=EL_SALVADOR_BBOX, nx=6, ny=6):
    """
    Malla regular de pronóstico (modelo GFS de NOAA vía Open-Meteo) sobre un
    recuadro. Devuelve lista de puntos con precipitación y viento, o None si falla.
    Una sola petición en bloque (Open-Meteo acepta coordenadas múltiples).
    """
    lat_min, lat_max, lon_min, lon_max = bbox
    lats, lons = [], []
    for j in range(ny):
        for i in range(nx):
            # Con una sola fila/columna no hay paso que repartir: se toma el
            # borde inferior del recuadro (evita dividir entre cero).
            lats.append(round(lat_min + (lat_max - lat_min) * j / (ny - 1), 4)
                        if ny > 1 else round(lat_min, 4))
            lons.append(round(lon_min + (lon_max - lon_min) * i / (nx - 1), 4)
                        if nx > 1 else round(lon_min, 4))

    params = {
        "latitude": ",".join(str(v) for v in lats),
        "longitude": ",".join(str(v) for v in lons),
        "daily": ("precipitation_probability_max,precipitation_sum,"
                  "wind_speed_10m_max,wind_direction_10m_dominant,temperature_2m_max"),
        "timezone": TIMEZONE,
        "start_date": date_str,
        "end_date": date_str,
    }
    try:
        resp = requests.get(FORECAST_URL, params=params, timeout=TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
        # Con varias coordenadas Open-Meteo devuelve una lista; con una, un objeto.
        entries = data if isinstance(data, list) else [data]
        points = []
        for entry in entries:
            daily = entry.get("daily")
            if not daily or not daily.get("time"):
                continue
            points.append({
                "latitude": entry["latitude"],
                "longitude": entry["longitude"],
                "rain_probability_pct": daily["precipitation_probability_max"][0],
                "precipitation_mm": daily["precipitation_sum"][0],
                "wind_speed_kmh": daily["wind_speed_10m_max"][0],
                "wind_direction_deg": daily["wind_direction_10m_dominant"][0],
                "temperature_max_c": daily["temperature_2m_max"][0],
            })
        if not points:
            return None
        return {"date": date_str, "points": points}
    except requests.RequestException:
        return None


def get_daily_weather(date_str, latitude=DEFAULT_LAT, longitude=DEFAULT_LON):
    """
    date_str: "YYYY-MM-DD". Returns dict with rain probability, temps, sunrise/sunset,
    or None if the date is outside Open-Meteo's forecast window or the request fails.
    """
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "daily": "precipitation_probability_max,temperature_2m_max,temperature_2m_min,sunrise,sunset",
        "timezone": TIMEZONE,
        "start_date": date_str,
        "end_date": date_str,
    }
    try:
        resp = requests.get(FORECAST_URL, params=params, timeout=TIMEOUT_S)
        resp.raise_for_status()
        daily = resp.json().get("daily")
        if not daily or not daily.get("time"):
            return None
        return {
            "date": daily["time"][0],
            "rain_probability_pct": daily["precipitation_probability_max"][0],
            "temperature_max_c": daily["temperature_2m_max"][0],
            "temperature_min_c": daily["temperature_2m_min"][0],
            "sunrise": daily["sunrise"][0],
            "sunset": daily["sunset"][0],
        }
    except requests.RequestException:
        return None

"""Cliente de clima (Open-Meteo). Nunca sale a la red: se simula `requests`."""
import unittest
from unittest import mock

import requests

from lib import weather

DAILY = {
    "time": ["2026-08-16"],
    "precipitation_probability_max": [80],
    "precipitation_sum": [12.5],
    "wind_speed_10m_max": [18.0],
    "wind_direction_10m_dominant": [95],
    "temperature_2m_max": [31.2],
    "temperature_2m_min": [22.1],
    "sunrise": ["2026-08-16T05:40"],
    "sunset": ["2026-08-16T18:20"],
}


def respuesta(payload):
    resp = mock.Mock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class DailyWeatherTest(unittest.TestCase):
    def test_traduce_la_respuesta_del_proveedor(self):
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta({"daily": DAILY})):
            datos = weather.get_daily_weather("2026-08-16")
        self.assertEqual(datos["date"], "2026-08-16")
        self.assertEqual(datos["rain_probability_pct"], 80)
        self.assertEqual(datos["temperature_max_c"], 31.2)

    def test_usa_la_zona_horaria_del_pais(self):
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta({"daily": DAILY})) as get:
            weather.get_daily_weather("2026-08-16")
        self.assertEqual(get.call_args.kwargs["params"]["timezone"],
                         "America/El_Salvador")

    def test_acepta_coordenadas_propias(self):
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta({"daily": DAILY})) as get:
            weather.get_daily_weather("2026-08-16", latitude=13.55, longitude=-88.43)
        self.assertEqual(get.call_args.kwargs["params"]["latitude"], 13.55)

    def test_sin_datos_devuelve_none(self):
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta({"daily": {"time": []}})):
            self.assertIsNone(weather.get_daily_weather("2026-08-16"))

    def test_un_fallo_de_red_no_propaga_la_excepcion(self):
        # La API responde 502 con mensaje legible; el dashboard no debe romperse
        # porque un proveedor externo esté caído.
        with mock.patch.object(weather.requests, "get",
                               side_effect=requests.RequestException("timeout")):
            self.assertIsNone(weather.get_daily_weather("2026-08-16"))


class WeatherGridTest(unittest.TestCase):
    def malla(self, **kwargs):
        entradas = [{"latitude": 13.5, "longitude": -89.0, "daily": DAILY}]
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta(entradas)) as get:
            resultado = weather.get_weather_grid("2026-08-16", **kwargs)
        return resultado, get

    def test_pide_una_sola_peticion_en_bloque(self):
        _, get = self.malla()
        self.assertEqual(get.call_count, 1)
        params = get.call_args.kwargs["params"]
        self.assertEqual(len(params["latitude"].split(",")), 36)   # 6 x 6

    def test_la_malla_cubre_el_recuadro(self):
        _, get = self.malla()
        lats = [float(v) for v in get.call_args.kwargs["params"]["latitude"].split(",")]
        self.assertAlmostEqual(min(lats), weather.EL_SALVADOR_BBOX[0], places=2)
        self.assertAlmostEqual(max(lats), weather.EL_SALVADOR_BBOX[1], places=2)

    def test_una_sola_fila_o_columna_no_divide_entre_cero(self):
        resultado, get = self.malla(nx=1, ny=1)
        self.assertIsNotNone(resultado)
        self.assertEqual(get.call_args.kwargs["params"]["latitude"], "13.05")

    def test_traduce_cada_punto(self):
        resultado, _ = self.malla()
        punto = resultado["points"][0]
        self.assertEqual(punto["rain_probability_pct"], 80)
        self.assertEqual(punto["wind_direction_deg"], 95)

    def test_ignora_los_puntos_sin_pronostico(self):
        with mock.patch.object(weather.requests, "get",
                               return_value=respuesta([{"latitude": 1, "longitude": 2}])):
            self.assertIsNone(weather.get_weather_grid("2026-08-16"))

    def test_un_fallo_de_red_devuelve_none(self):
        with mock.patch.object(weather.requests, "get",
                               side_effect=requests.RequestException("timeout")):
            self.assertIsNone(weather.get_weather_grid("2026-08-16"))


if __name__ == "__main__":
    unittest.main()

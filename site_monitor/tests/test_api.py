"""API HTTP: contrato del dashboard y guardas del alta pública.

El alta es un endpoint abierto a internet, así que sus validaciones (nickname,
duplicados, coordenadas, tope de sitios) se prueban una a una.
"""
from unittest import mock

import app as flask_app
from lib import storage, tawhiri_client
from tests.support import SITE, DataDirTestCase

ALTA_VALIDA = {
    "nickname": "PRUEBA",
    "latitude": 13.55,
    "longitude": -88.43,
    "launch_altitude": 0,
    "balloon_model": "k1500",
    "gas": "he",
    "payload_mass_g": 2900,
    "target_mode": "burst_altitude",
    "target_value": 30000,
    "parachute_diameter_m": 1.2,
}


class ApiTestCase(DataDirTestCase):
    def setUp(self):
        super().setUp()
        flask_app.app.config["TESTING"] = True
        self.client = flask_app.app.test_client()
        # Nada de red en los tests: ni Tawhiri ni Open-Meteo.
        for target, attr, value in [
            (flask_app.tawhiri_client, "get_dataset_validity", lambda: "2026-08-15T18:00:00Z"),
            (flask_app, "_simulate_site_background", lambda *a, **k: None),
        ]:
            patch = mock.patch.object(target, attr, value)
            patch.start()
            self.addCleanup(patch.stop)

    def json(self, resp):
        return resp.get_json()


class VistasTest(ApiTestCase):
    def test_el_dashboard_responde(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_favicon(self):
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 200)
        resp.close()   # el archivo lo abre Flask al servirlo; cerrarlo evita el warning

    def test_la_vista_antigua_de_alta_redirige_al_dashboard(self):
        resp = self.client.get("/sitios/nuevo")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/"))


class CatalogosTest(ApiTestCase):
    def test_catalogo_de_globos(self):
        datos = self.json(self.client.get("/api/balloons"))
        self.assertIn("k1500", datos)
        self.assertEqual(datos["k1500"]["manufacturer"], "Kaymont")

    def test_sitios_vacio_al_principio(self):
        self.assertEqual(self.json(self.client.get("/api/sites")), {})

    def test_estado_con_tawhiri_caido(self):
        with mock.patch.object(flask_app.tawhiri_client, "get_dataset_validity",
                               side_effect=tawhiri_client.TawhiriError("sin contacto")):
            datos = self.json(self.client.get("/api/status"))
        self.assertFalse(datos["noaa_reachable"])
        self.assertIsNone(datos["noaa_dataset_validity"])
        self.assertEqual(datos["sites_count"], 0)


class AltaDeSitiosTest(ApiTestCase):
    def test_alta_valida_calcula_la_fisica(self):
        resp = self.client.post("/api/sites", json=ALTA_VALIDA)
        self.assertEqual(resp.status_code, 201)
        datos = self.json(resp)
        self.assertTrue(datos["simulations_scheduled"])
        self.assertAlmostEqual(datos["site"]["burst_altitude"], 30000, delta=1)
        self.assertGreater(datos["site"]["ascent_rate"], 0)
        self.assertIn("PRUEBA", storage.load_sites())

    def test_rechaza_nickname_vacio(self):
        resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "nickname": "  "})
        self.assertEqual(resp.status_code, 400)

    def test_rechaza_nicknames_peligrosos(self):
        # El nickname entra en el nombre de archivo del CSV: nada de rutas.
        for malo in ["../../etc/passwd", "a" * 25, "con/barra", "con\\barra"]:
            with self.subTest(nickname=malo):
                resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "nickname": malo})
                self.assertEqual(resp.status_code, 400)

    def test_acepta_acentos_y_espacios(self):
        resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "nickname": "Cabañas Norte"})
        self.assertEqual(resp.status_code, 201)

    def test_no_sobrescribe_un_sitio_existente(self):
        self.client.post("/api/sites", json=ALTA_VALIDA)
        resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "latitude": 0.0})
        self.assertEqual(resp.status_code, 409)
        self.assertAlmostEqual(storage.load_sites()["PRUEBA"]["latitude"], 13.55)

    def test_rechaza_coordenadas_fuera_de_rango(self):
        for lat, lon in [(91, 0), (-91, 0), (0, 181), (0, -181)]:
            with self.subTest(lat=lat, lon=lon):
                resp = self.client.post("/api/sites",
                                        json={**ALTA_VALIDA, "latitude": lat, "longitude": lon})
                self.assertEqual(resp.status_code, 400)

    def test_rechaza_campos_faltantes_o_ilegibles(self):
        sin_globo = {k: v for k, v in ALTA_VALIDA.items() if k != "balloon_model"}
        self.assertEqual(self.client.post("/api/sites", json=sin_globo).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/sites", json={**ALTA_VALIDA, "payload_mass_g": "mucho"}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/sites", json={**ALTA_VALIDA, "balloon_model": "x999"}).status_code, 400)

    def test_rechaza_configuraciones_sin_solucion_fisica(self):
        resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "payload_mass_g": 50000})
        self.assertEqual(resp.status_code, 400)

    def test_respeta_el_tope_de_sitios(self):
        with mock.patch.object(flask_app, "MAX_SITES", 1):
            self.client.post("/api/sites", json=ALTA_VALIDA)
            resp = self.client.post("/api/sites", json={**ALTA_VALIDA, "nickname": "OTRO"})
        self.assertEqual(resp.status_code, 429)


class SimulacionesTest(ApiTestCase):
    def test_lista_vacia(self):
        resp = self.client.get("/api/simulations")
        self.assertEqual(self.json(resp), [])
        self.assertEqual(resp.headers["X-Total-Count"], "0")

    def test_pagina_e_informa_del_total(self):
        for offset in range(4):
            self.save_sim(day_offset=offset)
        resp = self.client.get("/api/simulations?limit=2")
        self.assertEqual(len(self.json(resp)), 2)
        self.assertEqual(resp.headers["X-Total-Count"], "4")

    def test_los_filtros_llegan_a_la_consulta(self):
        self.save_sim(nickname="ZUYAT", day_offset=0)
        self.save_sim(nickname="OMM", day_offset=1)
        datos = self.json(self.client.get("/api/simulations?site=OMM"))
        self.assertEqual([s["site_nickname"] for s in datos], ["OMM"])

    def test_trayectoria_de_una_simulacion(self):
        sim_id = self.save_sim()
        datos = self.json(self.client.get(f"/api/simulations/{sim_id}/trajectory"))
        self.assertEqual(datos["simulation"]["id"], sim_id)
        self.assertTrue(datos["trajectory"])

    def test_trayectoria_inexistente(self):
        self.assertEqual(self.client.get("/api/simulations/999/trajectory").status_code, 404)

    def test_trayectoria_con_el_csv_borrado(self):
        import os
        sim_id = self.save_sim()
        sim = storage.get_simulation_by_id(sim_id)
        os.remove(os.path.join(storage.SIMULATIONS_DIR, sim["csv_filename"]))
        self.assertEqual(
            self.client.get(f"/api/simulations/{sim_id}/trajectory").status_code, 404)

    def test_mapa_de_calor(self):
        self.save_sim(landing=(13.60, -88.40))
        datos = self.json(self.client.get("/api/heatmap"))
        self.assertEqual(datos["count"], 1)
        self.assertEqual(len(datos["points"][0]), 3)


class FiabilidadApiTest(ApiTestCase):
    def test_exige_sitio(self):
        self.assertEqual(self.client.get("/api/prediction_accuracy").status_code, 400)

    def test_exige_fecha_salvo_en_el_resumen(self):
        self.assertEqual(
            self.client.get("/api/prediction_accuracy?site=ZUYAT").status_code, 400)
        self.assertEqual(
            self.client.get("/api/prediction_accuracy?site=ZUYAT&summary=true").status_code, 200)

    def test_sin_datos_para_esa_fecha(self):
        resp = self.client.get(
            "/api/prediction_accuracy?site=ZUYAT&trajectory_date=16-08-2026")
        self.assertEqual(resp.status_code, 404)

    def test_serie_completa(self):
        self.save_sim(day_offset=0, landing=(13.60, -88.40))
        self.save_sim(day_offset=1, landing=(13.70, -88.40))
        datos = self.json(self.client.get(
            "/api/prediction_accuracy?site=ZUYAT&trajectory_date=16-08-2026"))
        self.assertTrue(datos["has_baseline"])
        self.assertEqual(len(datos["series"]), 2)


class ComplianceApiTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        storage.add_site("ZUYAT", SITE)

    def test_sitio_inexistente(self):
        self.assertEqual(self.client.get("/api/sites/NADA/compliance").status_code, 404)

    def test_radio_invalido(self):
        self.assertEqual(
            self.client.get("/api/sites/ZUYAT/compliance?radio_nm=cinco").status_code, 400)
        self.assertEqual(
            self.client.get("/api/sites/ZUYAT/compliance?radio_nm=-1").status_code, 400)

    def test_evaluacion(self):
        self.save_sim(nickname="ZUYAT", landing=(13.60, -88.40))
        datos = self.json(self.client.get("/api/sites/ZUYAT/compliance?radio_nm=5"))
        self.assertEqual(datos["samples"], 1)
        self.assertEqual(datos["radio_nm"], 5.0)

    def test_acepta_los_filtros_de_periodo(self):
        self.save_sim(nickname="ZUYAT", trajectory="2026-08-16", landing=(13.60, -88.40))
        datos = self.json(self.client.get(
            "/api/sites/ZUYAT/compliance?trajectory_date_from=2026-08-17"))
        self.assertEqual(datos["samples"], 0)


class ClimaApiTest(ApiTestCase):
    def test_exige_fecha(self):
        self.assertEqual(self.client.get("/api/weather").status_code, 400)
        self.assertEqual(self.client.get("/api/weather/grid").status_code, 400)

    def test_propaga_la_indisponibilidad_del_proveedor(self):
        with mock.patch.object(flask_app.weather, "get_daily_weather", return_value=None):
            self.assertEqual(
                self.client.get("/api/weather?date=2026-08-16").status_code, 502)
        with mock.patch.object(flask_app.weather, "get_weather_grid", return_value=None):
            self.assertEqual(
                self.client.get("/api/weather/grid?date=2026-08-16").status_code, 502)

    def test_devuelve_el_clima_del_proveedor(self):
        payload = {"date": "2026-08-16", "rain_probability_pct": 80,
                   "temperature_max_c": 31, "temperature_min_c": 22,
                   "sunrise": "", "sunset": ""}
        with mock.patch.object(flask_app.weather, "get_daily_weather", return_value=payload):
            datos = self.json(self.client.get("/api/weather?date=2026-08-16"))
        self.assertEqual(datos["rain_probability_pct"], 80)


if __name__ == "__main__":
    import unittest
    unittest.main()

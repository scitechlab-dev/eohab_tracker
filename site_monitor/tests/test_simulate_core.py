"""Recorrido de la malla (day_offset x launch_hour) y sus dos bordes.

REGRESIÓN PRINCIPAL (16-08-2026): Tawhiri usa el mismo mensaje para "la fecha
excede la ventana de pronóstico" y para "esa hora ya pasó para este ciclo",
distinguibles solo por el signo de la hora. Tratar el segundo como fin de la
malla dejaba en CERO las corridas de cron posteriores al ciclo NOAA del día
(la mitad de las corridas diarias), en silencio.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from lib import simulate_core, tawhiri_client

DATASET = "2026-08-15T12:00:00Z"
DATASET_DT = datetime(2026, 8, 15, 12, tzinfo=timezone.utc)
# Ventana de pronóstico de GFS cargada por Tawhiri: 192 h desde la vigencia.
WINDOW_H = 192

SITE = {"latitude": 13.55, "longitude": -88.43, "launch_altitude": 0.0,
        "ascent_rate": 5.0, "burst_altitude": 30000.0, "descent_rate": 5.0}


class FakeTawhiri:
    """Emula las respuestas del motor real, incluidos sus dos mensajes de
    error de borde (comprobados contra Tawhiri en ejecución)."""

    def __init__(self, dataset_dt=DATASET_DT, window_h=WINDOW_H):
        self.dataset_dt = dataset_dt
        self.window_h = window_h
        self.calls = []

    def predict(self, site, launch_datetime_iso):
        self.calls.append(launch_datetime_iso)
        launch = datetime.strptime(launch_datetime_iso, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
        delta_h = (launch - self.dataset_dt).total_seconds() / 3600.0
        if delta_h < 0:
            raise tawhiri_client.TawhiriError(
                f"Prediction did not complete: 'hour={delta_h}'.")
        if delta_h > self.window_h:
            raise tawhiri_client.TawhiriError(
                f"Prediction did not complete: 'hour={delta_h}'.")
        return {"prediction": [{"stage": "descent", "trajectory": [
            {"datetime": launch_datetime_iso, "latitude": 13.6,
             "longitude": 271.6, "altitude": 0},
        ]}]}


class GridTestCase(unittest.TestCase):
    """Ejecuta la malla real con Tawhiri y el guardado simulados."""

    def setUp(self):
        self.tawhiri = FakeTawhiri()
        self.saved = []
        patches = [
            mock.patch.object(simulate_core.tawhiri_client, "predict", self.tawhiri.predict),
            mock.patch.object(simulate_core.storage, "save_simulation",
                              side_effect=self._save),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _save(self, nickname, site, run_dt, traj_dt, day_offset, launch_hour,
              response, dataset_validity):
        self.saved.append(traj_dt)
        return len(self.saved)

    def grid(self, run_dt, dataset=DATASET, **kwargs):
        return simulate_core.simulate_site_grid("ZUYAT", SITE, run_dt, dataset, **kwargs)


class BordePasadoTest(GridTestCase):
    """Horas anteriores a la vigencia del dataset: se omiten, no cortan."""

    def test_la_corrida_de_la_noche_sigue_produciendo_la_malla(self):
        # Cron de las 21:40Z con el ciclo 12Z del mismo día: las 00Z y las 06Z
        # de hoy ya pasaron. Antes de la corrección esto devolvía 0 slots.
        resultados = self.grid(datetime(2026, 8, 15, 21, 40, tzinfo=timezone.utc))
        slots = {(d, h) for d, h, _ in resultados}
        self.assertNotIn((0, 0), slots)
        self.assertNotIn((0, 6), slots)
        self.assertIn((0, 12), slots)
        self.assertIn((0, 18), slots)
        self.assertEqual(len(slots), 30)          # 32 de la malla − 2 omitidos

    def test_todos_los_dias_siguientes_se_simulan_enteros(self):
        resultados = self.grid(datetime(2026, 8, 15, 21, 40, tzinfo=timezone.utc))
        por_dia = {}
        for day_offset, hour, _ in resultados:
            por_dia.setdefault(day_offset, []).append(hour)
        for day_offset in range(1, 8):
            self.assertEqual(sorted(por_dia[day_offset]), [0, 6, 12, 18])

    def test_no_se_gasta_una_peticion_en_un_slot_que_se_sabe_fallido(self):
        # El pre-chequeo contra la vigencia evita 2 peticiones por sitio y
        # corrida a un Tawhiri que solo puede contestar con un error.
        self.grid(datetime(2026, 8, 15, 21, 40, tzinfo=timezone.utc))
        self.assertNotIn("2026-08-15T00:00:00Z", self.tawhiri.calls)
        self.assertNotIn("2026-08-15T06:00:00Z", self.tawhiri.calls)

    def test_sin_prechequeo_el_mensaje_de_tawhiri_basta(self):
        # Si la vigencia no es parseable no hay pre-chequeo: la clasificación
        # tiene que salir igualmente del mensaje del motor.
        resultados = self.grid(datetime(2026, 8, 15, 21, 40, tzinfo=timezone.utc),
                               dataset="vigencia-ilegible")
        self.assertEqual(len({(d, h) for d, h, _ in resultados}), 30)


class BordeFuturoTest(GridTestCase):
    """Más allá de la ventana de pronóstico: se corta la malla."""

    def test_corta_al_agotarse_la_ventana(self):
        resultados = self.grid(datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc),
                               max_day_offset=9)
        slots = {(d, h) for d, h, _ in resultados}
        self.assertIn((8, 0), slots)          # 23-08 00Z: dentro de las 192 h
        self.assertNotIn((8, 18), slots)      # 23-08 18Z: fuera
        self.assertNotIn((9, 0), slots)       # y ya no se intenta nada más

    def test_no_sigue_pidiendo_predicciones_tras_el_corte(self):
        self.grid(datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc), max_day_offset=9)
        self.assertEqual(self.tawhiri.calls[-1], "2026-08-23T18:00:00Z")

    def test_la_malla_completa_cabe_en_la_ventana(self):
        # Caso real de producción: cron de las 03:40Z con el ciclo 18Z de la
        # víspera. Los 32 slots (0..7 días x 4 horas) caben en las 192 h de
        # pronóstico, así que la corrida sale entera.
        self.tawhiri.dataset_dt = datetime(2026, 8, 15, 18, tzinfo=timezone.utc)
        resultados = self.grid(datetime(2026, 8, 16, 3, 40, tzinfo=timezone.utc),
                               dataset="2026-08-15T18:00:00Z")
        self.assertEqual(len(resultados), 32)


class HoraDeLanzamientoTest(GridTestCase):
    def test_las_horas_son_exactas(self):
        # "12Z" tiene que ser 12:00:00 y no la hora en que arrancó el cron:
        # comparar 12Z contra 12Z entre días es el eje del panel de fiabilidad.
        self.grid(datetime(2026, 8, 16, 3, 40, 17, tzinfo=timezone.utc))
        for iso in self.tawhiri.calls:
            self.assertRegex(iso, r"T\d{2}:00:00Z$")

    def test_la_fecha_de_trayectoria_avanza_con_la_anticipacion(self):
        run = datetime(2026, 8, 16, 3, 40, tzinfo=timezone.utc)
        self.grid(run)
        fechas = sorted({dt.date() for dt in self.saved})
        self.assertEqual(fechas[0], run.date())
        self.assertEqual(fechas[-1], (run + timedelta(days=7)).date())

    def test_acepta_run_dt_naive_como_utc(self):
        resultados = self.grid(datetime(2026, 8, 16, 3, 40))
        self.assertTrue(resultados)


class ErroresRealesTest(GridTestCase):
    def test_un_error_de_tawhiri_que_no_es_de_borde_se_propaga(self):
        def explota(site, iso):
            raise tawhiri_client.TawhiriError("Internal server error")
        with mock.patch.object(simulate_core.tawhiri_client, "predict", explota):
            with self.assertRaises(tawhiri_client.TawhiriError):
                self.grid(datetime(2026, 8, 16, 3, 40, tzinfo=timezone.utc))

    def test_un_fallo_de_guardado_se_propaga(self):
        with mock.patch.object(simulate_core.storage, "save_simulation",
                               side_effect=OSError("disco lleno")):
            with self.assertRaises(OSError):
                self.grid(datetime(2026, 8, 16, 3, 40, tzinfo=timezone.utc))


class ClasificacionDeErroresTest(unittest.TestCase):
    def test_hora_negativa_es_borde_pasado(self):
        error = tawhiri_client.TawhiriError("Prediction did not complete: 'hour=-12.0'.")
        self.assertIsInstance(simulate_core._classify_tawhiri_error(error),
                              simulate_core.BeforeDatasetStart)

    def test_hora_positiva_es_borde_futuro(self):
        error = tawhiri_client.TawhiriError("Prediction did not complete: 'hour=210.0'.")
        self.assertIsInstance(simulate_core._classify_tawhiri_error(error),
                              simulate_core.OutOfForecastWindow)

    def test_sin_hora_en_el_mensaje_se_asume_borde_futuro(self):
        error = tawhiri_client.TawhiriError("Prediction did not complete.")
        self.assertIsInstance(simulate_core._classify_tawhiri_error(error),
                              simulate_core.OutOfForecastWindow)

    def test_otro_error_no_es_un_borde(self):
        error = tawhiri_client.TawhiriError("Invalid argument: ascent_rate")
        self.assertIsNone(simulate_core._classify_tawhiri_error(error))

    def test_parseo_de_la_vigencia(self):
        self.assertEqual(simulate_core.parse_dataset_validity("2026-08-15T18:00:00Z"),
                         datetime(2026, 8, 15, 18, tzinfo=timezone.utc))
        self.assertIsNone(simulate_core.parse_dataset_validity("cualquier cosa"))
        self.assertIsNone(simulate_core.parse_dataset_validity(None))


if __name__ == "__main__":
    unittest.main()

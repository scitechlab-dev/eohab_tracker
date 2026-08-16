"""Persistencia: nombre de archivo, clave única, filtros y paginación.

El caso central es la regresión del 16-08-2026: dos ciclos NOAA del mismo día
son DOS simulaciones distintas y no pueden compartir el CSV.
"""
import os
import unittest
from datetime import datetime, timezone

from lib import storage
from tests.support import DATASET, SITE, DataDirTestCase, fake_tawhiri_response


class BuildFilenameTest(unittest.TestCase):
    def setUp(self):
        self.exec_dt = datetime(2026, 8, 16, 3, 40, 2, tzinfo=timezone.utc)
        self.traj_dt = datetime(2026, 8, 18, 12, 0, 0, tzinfo=timezone.utc)

    def name(self, dataset=DATASET, launch_hour=12):
        return storage.build_filename("ZUYAT", SITE, self.exec_dt, self.traj_dt,
                                      launch_hour, dataset)

    def test_codifica_la_identidad_de_la_simulacion(self):
        nombre = self.name()
        self.assertTrue(nombre.startswith("TRAY-16-08-2026-18-08-2026-"))
        self.assertIn("KAYMONT1500", nombre)
        self.assertIn("2026081518", nombre)      # ciclo NOAA
        self.assertTrue(nombre.endswith("-ZUYAT.csv"))

    def test_dos_ciclos_del_mismo_dia_no_comparten_archivo(self):
        # REGRESIÓN: sin el ciclo en el nombre, el segundo ciclo del día
        # sobrescribía el CSV del primero (se perdieron ~2 de 4 ciclos diarios).
        self.assertNotEqual(self.name(dataset="2026-08-15T18:00:00Z"),
                            self.name(dataset="2026-08-16T00:00:00Z"))

    def test_dos_horas_de_lanzamiento_no_comparten_archivo(self):
        self.assertNotEqual(self.name(launch_hour=0), self.name(launch_hour=12))

    def test_el_nombre_es_estable_para_la_misma_simulacion(self):
        self.assertEqual(self.name(), self.name())

    def test_sin_dataset_cae_al_formato_historico(self):
        # Los CSV anteriores al 16-08-2026 no llevan ciclo; el nombre sigue
        # siendo válido para que `reindex_orphan_csvs.py` los reconozca.
        nombre = storage.build_filename("ZUYAT", SITE, self.exec_dt, self.traj_dt, 12, None)
        self.assertTrue(nombre.endswith("KAYMONT1500-ZUYAT.csv"))

    def test_dataset_cycle(self):
        self.assertEqual(storage.dataset_cycle("2026-08-15T18:00:00Z"), "2026081518")
        self.assertEqual(storage.dataset_cycle(""), "")
        self.assertEqual(storage.dataset_cycle("no-es-una-fecha"), "")


class SaveSimulationTest(DataDirTestCase):
    def test_guarda_fila_y_csv(self):
        sim_id = self.save_sim()
        sims = storage.query_simulations()
        self.assertEqual(len(sims), 1)
        self.assertEqual(sims[0]["id"], sim_id)
        self.assertTrue(os.path.exists(
            os.path.join(storage.SIMULATIONS_DIR, sims[0]["csv_filename"])))

    def test_normaliza_la_longitud_a_menos_180_180(self):
        # Tawhiri devuelve [0, 360); guardar 271.5 en vez de -88.5 pondría el
        # aterrizaje en mitad del Pacífico.
        self.save_sim(landing=(13.60, -88.40))
        sim = storage.query_simulations()[0]
        self.assertAlmostEqual(sim["landing_lon"], -88.40, places=6)
        puntos = storage.read_trajectory_csv(sim["csv_filename"])
        self.assertTrue(all(-180 <= float(p["longitude"]) <= 180 for p in puntos))

    def test_calcula_el_diametro_de_operacion(self):
        self.save_sim(landing=(13.60, -88.40))
        sim = storage.query_simulations()[0]
        self.assertAlmostEqual(sim["diameter_nm"], 3.5, delta=0.5)

    def test_la_hora_de_lanzamiento_es_exacta(self):
        # 12Z tiene que significar 12:00:00, no la hora en que corrió el cron.
        self.save_sim(launch_hour=12)
        self.assertEqual(storage.query_simulations()[0]["launch_time"], "12:00:00")

    def test_dos_ciclos_del_mismo_slot_son_dos_filas_y_dos_csv(self):
        self.save_sim(dataset="2026-08-15T18:00:00Z")
        self.save_sim(dataset="2026-08-16T00:00:00Z")
        sims = storage.query_simulations()
        self.assertEqual(len(sims), 2)
        self.assertEqual(len({s["csv_filename"] for s in sims}), 2)
        self.assertEqual(len(os.listdir(storage.SIMULATIONS_DIR)), 2)

    def test_repetir_la_misma_simulacion_es_idempotente(self):
        self.save_sim()
        self.save_sim()
        self.assertEqual(len(storage.query_simulations()), 1)

    def test_rechaza_horas_fuera_de_rango(self):
        with self.assertRaises(ValueError):
            self.save_sim(launch_hour=25)

    def test_rechaza_una_prediccion_sin_puntos(self):
        with self.assertRaises(ValueError):
            storage.save_simulation(
                "ZUYAT", SITE, datetime(2026, 8, 16, tzinfo=timezone.utc),
                datetime(2026, 8, 16, 12, tzinfo=timezone.utc), 0, 12,
                {"prediction": []}, DATASET,
            )


class ReadTrajectoryTest(DataDirTestCase):
    def test_lee_los_puntos_del_csv(self):
        self.save_sim()
        sim = storage.query_simulations()[0]
        puntos = storage.read_trajectory_csv(sim["csv_filename"])
        self.assertEqual({p["stage"] for p in puntos}, {"ascent", "descent"})
        self.assertEqual(puntos[0]["dataset_validity"], DATASET)

    def test_rechaza_rutas_que_escapan_del_directorio(self):
        with self.assertRaises(ValueError):
            storage.read_trajectory_csv("../../etc/passwd")


class QueryFiltersTest(DataDirTestCase):
    def setUp(self):
        super().setUp()
        self.save_sim(nickname="ZUYAT", trajectory="2026-08-16", day_offset=0,
                      launch_hour=12, landing=(13.60, -88.40))
        self.save_sim(nickname="ZUYAT", trajectory="2026-08-18", day_offset=2,
                      launch_hour=6, landing=(14.00, -88.40))
        self.save_sim(nickname="OMM", trajectory="2026-08-17", day_offset=1,
                      launch_hour=12, landing=(13.70, -88.50))

    def test_sin_filtros_devuelve_todo_de_lo_mas_nuevo_a_lo_mas_viejo(self):
        sims = storage.query_simulations()
        self.assertEqual(len(sims), 3)
        self.assertEqual([s["id"] for s in sims], sorted([s["id"] for s in sims], reverse=True))

    def test_filtra_por_sitio(self):
        self.assertEqual(len(storage.query_simulations({"site": "OMM"})), 1)

    def test_filtra_por_anticipacion_y_hora(self):
        self.assertEqual(len(storage.query_simulations({"day_offset": 2})), 1)
        self.assertEqual(len(storage.query_simulations({"launch_hour": 12})), 2)

    def test_filtra_por_rango_de_fechas_de_trayectoria(self):
        # Las fechas se guardan dd-mm-yyyy y el filtro llega yyyy-mm-dd: el
        # rango solo funciona si la comparación se hace sobre la forma ordenable.
        sims = storage.query_simulations({"trajectory_date_from": "2026-08-17",
                                          "trajectory_date_to": "2026-08-18"})
        self.assertEqual({s["trajectory_date"] for s in sims},
                         {"17-08-2026", "18-08-2026"})

    def test_el_rango_no_incluye_lo_anterior(self):
        sims = storage.query_simulations({"trajectory_date_from": "2026-08-17"})
        self.assertNotIn("16-08-2026", {s["trajectory_date"] for s in sims})

    def test_filtra_por_diametro(self):
        todas = storage.query_simulations()
        umbral = sorted(s["diameter_nm"] for s in todas)[1]
        acotadas = storage.query_simulations({"diameter_min": umbral})
        self.assertTrue(all(s["diameter_nm"] >= umbral for s in acotadas))

    def test_los_filtros_se_combinan(self):
        sims = storage.query_simulations({"site": "ZUYAT", "day_offset": 0})
        self.assertEqual(len(sims), 1)


class PaginationTest(DataDirTestCase):
    def setUp(self):
        super().setUp()
        for offset in range(5):
            self.save_sim(day_offset=offset, trajectory="2026-08-16")

    def test_limit_recorta_por_las_mas_recientes(self):
        pagina = storage.query_simulations(limit=2)
        self.assertEqual(len(pagina), 2)
        self.assertEqual([s["id"] for s in pagina],
                         [s["id"] for s in storage.query_simulations()][:2])

    def test_offset_avanza_sin_repetir(self):
        primera = storage.query_simulations(limit=2)
        segunda = storage.query_simulations(limit=2, offset=2)
        self.assertFalse({s["id"] for s in primera} & {s["id"] for s in segunda})

    def test_count_no_depende_del_limite(self):
        self.assertEqual(storage.count_simulations(), 5)
        self.assertEqual(storage.count_simulations({"day_offset": 0}), 1)


class SitesTest(DataDirTestCase):
    def test_guarda_y_lee_sitios(self):
        storage.add_site("ZUYAT", SITE)
        self.assertEqual(storage.load_sites()["ZUYAT"]["latitude"], SITE["latitude"])

    def test_solo_persiste_los_campos_del_esquema(self):
        storage.add_site("ZUYAT", {**SITE, "campo_extra": "no"})
        self.assertNotIn("campo_extra", storage.load_sites()["ZUYAT"])

    def test_rechaza_sitios_incompletos(self):
        incompleto = {k: v for k, v in SITE.items() if k != "descent_rate"}
        with self.assertRaises(ValueError):
            storage.add_site("ZUYAT", incompleto)

    def test_sin_archivo_devuelve_catalogo_vacio(self):
        self.assertEqual(storage.load_sites(), {})


class SummaryTest(DataDirTestCase):
    def test_resume_sitios_y_simulaciones(self):
        storage.add_site("ZUYAT", SITE)
        self.save_sim(nickname="ZUYAT")
        resumen = storage.get_summary()
        self.assertEqual(resumen["sites_count"], 1)
        self.assertEqual(resumen["simulations_count"], 1)
        self.assertIn("ZUYAT", resumen["last_simulation_by_site"])

    def test_ultimo_dataset_usado(self):
        self.assertIsNone(storage.get_last_dataset_validity())
        self.save_sim(dataset="2026-08-16T00:00:00Z")
        self.assertEqual(storage.get_last_dataset_validity(), "2026-08-16T00:00:00Z")


class TrajectoryFlattenTest(unittest.TestCase):
    def test_conserva_el_orden_y_las_etapas(self):
        filas = storage._flatten_trajectory(fake_tawhiri_response(points=2))
        self.assertEqual([f["stage"] for f in filas],
                         ["ascent", "ascent", "descent", "descent"])

    def test_normaliza_longitudes(self):
        filas = storage._flatten_trajectory(fake_tawhiri_response())
        self.assertTrue(all(-180 <= f["longitude"] <= 180 for f in filas))


if __name__ == "__main__":
    unittest.main()

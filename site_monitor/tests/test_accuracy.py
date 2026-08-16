"""Fiabilidad por anticipación: el análisis que justifica el proyecto.

Compara el aterrizaje predicho con N días de anticipación contra el predicho el
mismo día (día 0). Que el baseline sea el correcto y que el desvío se mida
contra ÉL es lo único que hace interpretables las cifras del panel.
"""
import unittest

from lib import geo, storage
from tests.support import DataDirTestCase

BASE = (13.60, -88.40)


class PredictionAccuracyTest(DataDirTestCase):
    def test_sin_datos_devuelve_none(self):
        self.assertIsNone(storage.get_prediction_accuracy("ZUYAT", "16-08-2026"))

    def test_exige_sitio_y_fecha(self):
        with self.assertRaises(ValueError):
            storage.get_prediction_accuracy("", "16-08-2026")
        with self.assertRaises(ValueError):
            storage.get_prediction_accuracy("ZUYAT", "")

    def test_el_dia_0_es_la_referencia_y_no_tiene_desvio(self):
        self.save_sim(day_offset=0, launch_hour=12, landing=BASE)
        resultado = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")
        self.assertTrue(resultado["has_baseline"])
        self.assertEqual(resultado["baseline"]["day_offset"], 0)
        self.assertIsNone(resultado["series"][0]["deviation_km"])

    def test_mide_el_desvio_contra_el_dia_0(self):
        self.save_sim(day_offset=0, launch_hour=12, landing=BASE,
                      execution="2026-08-16", trajectory="2026-08-16")
        self.save_sim(day_offset=2, launch_hour=12, landing=(13.70, -88.40),
                      execution="2026-08-14", trajectory="2026-08-16",
                      dataset="2026-08-14T12:00:00Z")
        resultado = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")
        anticipada = [s for s in resultado["series"] if s["day_offset"] == 2][0]
        esperado = geo.haversine_km(*BASE, 13.70, -88.40)
        self.assertAlmostEqual(anticipada["deviation_km"], round(esperado, 2), places=2)
        self.assertAlmostEqual(anticipada["deviation_nm"],
                               round(esperado / geo.KM_PER_NM, 2), places=2)

    def test_el_baseline_canonico_es_las_12z(self):
        for hora in (0, 6, 12, 18):
            self.save_sim(day_offset=0, launch_hour=hora,
                          landing=(13.60 + hora / 100, -88.40))
        resultado = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")
        self.assertEqual(resultado["baseline"]["launch_hour"], 12)

    def test_sin_12z_toma_la_hora_mas_cercana_al_mediodia(self):
        for hora in (0, 6, 18):
            self.save_sim(day_offset=0, launch_hour=hora, landing=BASE)
        resultado = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")
        # 06Z y 18Z empatan en distancia a las 12Z; el desempate es la hora
        # menor, para que el baseline sea reproducible y no dependa del orden.
        self.assertEqual(resultado["baseline"]["launch_hour"], 6)

    def test_sin_dia_0_no_hay_referencia_pero_si_serie(self):
        self.save_sim(day_offset=3, launch_hour=12, landing=BASE,
                      execution="2026-08-13", trajectory="2026-08-16")
        resultado = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")
        self.assertFalse(resultado["has_baseline"])
        self.assertIsNone(resultado["baseline"])
        self.assertEqual(len(resultado["series"]), 1)
        self.assertIsNone(resultado["series"][0]["deviation_km"])

    def test_la_serie_va_ordenada_por_anticipacion(self):
        for offset in (3, 1, 0, 2):
            self.save_sim(day_offset=offset, launch_hour=12, landing=BASE,
                          trajectory="2026-08-16",
                          dataset=f"2026-08-1{offset}T12:00:00Z")
        serie = storage.get_prediction_accuracy("ZUYAT", "16-08-2026")["series"]
        self.assertEqual([s["day_offset"] for s in serie], [0, 1, 2, 3])

    def test_no_mezcla_sitios(self):
        self.save_sim(nickname="ZUYAT", day_offset=0, landing=BASE)
        self.save_sim(nickname="OMM", day_offset=0, landing=(14.5, -89.0))
        resultado = storage.get_prediction_accuracy("OMM", "16-08-2026")
        self.assertEqual(resultado["baseline"]["landing"]["lat"], 14.5)


class AccuracySummaryTest(DataDirTestCase):
    def test_exige_sitio(self):
        with self.assertRaises(ValueError):
            storage.get_prediction_accuracy_summary("")

    def test_sin_datos_devuelve_estructura_vacia(self):
        resumen = storage.get_prediction_accuracy_summary("ZUYAT")
        self.assertEqual(resumen["samples"], 0)
        self.assertEqual(resumen["by_day_offset"], [])

    def test_agrega_por_anticipacion_sobre_varias_fechas(self):
        for dia, desvio in (("16", 0.10), ("17", 0.20)):
            self.save_sim(day_offset=0, launch_hour=12, landing=BASE,
                          trajectory=f"2026-08-{dia}")
            self.save_sim(day_offset=1, launch_hour=12,
                          landing=(BASE[0] + desvio, BASE[1]),
                          trajectory=f"2026-08-{dia}",
                          dataset=f"2026-08-{dia}T00:00:00Z")
        resumen = storage.get_prediction_accuracy_summary("ZUYAT")
        self.assertEqual(resumen["samples"], 2)
        fila = resumen["by_day_offset"][0]
        self.assertEqual(fila["day_offset"], 1)
        self.assertEqual(fila["samples"], 2)
        medio = (geo.haversine_km(*BASE, BASE[0] + 0.10, BASE[1]) +
                 geo.haversine_km(*BASE, BASE[0] + 0.20, BASE[1])) / 2
        self.assertAlmostEqual(fila["median_km"], round(medio, 2), places=1)
        self.assertGreaterEqual(fila["max_km"], fila["median_km"])

    def test_ignora_las_fechas_sin_dia_0(self):
        # Una fecha sin predicción del mismo día no aporta pares comparables.
        self.save_sim(day_offset=1, launch_hour=12, landing=BASE,
                      trajectory="2026-08-20")
        self.assertEqual(storage.get_prediction_accuracy_summary("ZUYAT")["samples"], 0)


class PercentileTest(unittest.TestCase):
    def test_p90_de_un_solo_valor(self):
        self.assertEqual(storage._percentile_p90([4.2]), 4.2)

    def test_p90_interpola(self):
        self.assertAlmostEqual(storage._percentile_p90(list(range(1, 11))), 9.1, places=2)

    def test_p90_no_depende_del_orden_de_entrada(self):
        self.assertEqual(storage._percentile_p90([5, 1, 3]),
                         storage._percentile_p90([1, 3, 5]))

    def test_agregado_de_lista_vacia(self):
        self.assertIsNone(storage._aggregate_deviations([]))

    def test_agregado_completo(self):
        agg = storage._aggregate_deviations([1.0, 2.0, 3.0])
        self.assertEqual(agg, {"samples": 3, "median_km": 2.0, "p90_km": 2.8, "max_km": 3.0})


if __name__ == "__main__":
    unittest.main()

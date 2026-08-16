"""Cumplimiento regulatorio AAC.

Estas cifras se presentan como evaluación de riesgo de una operación real, así
que el criterio (distancia lanzamiento→aterrizaje ≤ radio máximo), el conteo y
el intervalo de confianza tienen que ser exactos.
"""
import unittest

from lib import storage
from tests.support import DataDirTestCase

# Aterrizajes a distancias conocidas del sitio (13.555184, -88.430359):
# 0.01° de latitud ≈ 1.11 km ≈ 0.6 nm.
CERCA = (13.565184, -88.430359)     # ~0.6 nm
LEJOS = (13.755184, -88.430359)     # ~12 nm


class RadiusComplianceTest(DataDirTestCase):
    def test_muestra_vacia_no_es_un_error(self):
        resultado = storage.get_radius_compliance({"site": "ZUYAT"})
        self.assertEqual(resultado["samples"], 0)
        self.assertIsNone(resultado["dist_nm"])
        self.assertIsNone(resultado["prob_fuera_pct"])
        self.assertIsNone(resultado["worst"])
        self.assertEqual(resultado["by_day_offset"], [])

    def test_clasifica_dentro_y_fuera_del_radio(self):
        for _ in range(3):
            self.save_sim(day_offset=0, landing=CERCA, dataset=self._ds())
        self.save_sim(day_offset=1, landing=LEJOS)
        resultado = storage.get_radius_compliance({"site": "ZUYAT"}, radio_nm=5.0)
        self.assertEqual(resultado["samples"], 4)
        self.assertEqual(resultado["dentro_radio"], 3)
        self.assertEqual(resultado["fuera_radio"], 1)
        self.assertAlmostEqual(resultado["prob_fuera_pct"], 25.0, places=2)

    def test_el_radio_es_configurable(self):
        self.save_sim(landing=CERCA)
        self.assertEqual(
            storage.get_radius_compliance({"site": "ZUYAT"}, radio_nm=0.1)["fuera_radio"], 1)
        self.assertEqual(
            storage.get_radius_compliance({"site": "ZUYAT"}, radio_nm=5.0)["fuera_radio"], 0)

    def test_estadistica_de_distancias(self):
        self.save_sim(day_offset=0, landing=CERCA)
        self.save_sim(day_offset=1, landing=LEJOS)
        d = storage.get_radius_compliance({"site": "ZUYAT"})["dist_nm"]
        self.assertLess(d["min"], d["max"])
        self.assertAlmostEqual(d["min"], 0.6, delta=0.1)
        self.assertAlmostEqual(d["max"], 12.0, delta=0.5)
        self.assertLessEqual(d["median"], d["p90"])
        self.assertLessEqual(d["p90"], d["max"])

    def test_desglose_por_anticipacion(self):
        self.save_sim(day_offset=0, landing=CERCA)
        self.save_sim(day_offset=7, landing=LEJOS)
        filas = storage.get_radius_compliance({"site": "ZUYAT"})["by_day_offset"]
        self.assertEqual([f["day_offset"] for f in filas], [0, 7])
        self.assertEqual(filas[0]["prob_fuera_pct"], 0.0)
        self.assertEqual(filas[1]["prob_fuera_pct"], 100.0)

    def test_el_peor_caso_es_el_mas_lejano(self):
        self.save_sim(day_offset=0, landing=CERCA)
        self.save_sim(day_offset=1, landing=LEJOS)
        peor = storage.get_radius_compliance({"site": "ZUYAT"})["worst"]
        self.assertEqual(peor["day_offset"], 1)
        self.assertAlmostEqual(peor["landing"]["lat"], LEJOS[0], places=4)

    def test_respeta_los_filtros_de_la_tabla(self):
        self.save_sim(day_offset=0, landing=CERCA)
        self.save_sim(day_offset=1, landing=LEJOS)
        acotado = storage.get_radius_compliance({"site": "ZUYAT", "day_offset": 0})
        self.assertEqual(acotado["samples"], 1)
        self.assertEqual(acotado["fuera_radio"], 0)

    def test_no_mezcla_sitios(self):
        self.save_sim(nickname="ZUYAT", landing=CERCA)
        self.save_sim(nickname="OMM", landing=LEJOS)
        self.assertEqual(storage.get_radius_compliance({"site": "OMM"})["samples"], 1)

    def _ds(self, contador=[0]):
        """Vigencias distintas para que cada simulación sea una fila propia."""
        contador[0] += 1
        return f"2026-08-15T{contador[0]:02d}:00:00Z"


class WilsonIntervalTest(unittest.TestCase):
    def test_sin_muestra_suficiente_no_hay_intervalo(self):
        self.assertIsNone(storage._ci95_wilson_pct(2, 9))

    def test_intervalo_valido_desde_diez_muestras(self):
        lo, hi = storage._ci95_wilson_pct(2, 10)
        self.assertLess(lo, 20.0)
        self.assertGreater(hi, 20.0)
        self.assertGreaterEqual(lo, 0.0)
        self.assertLessEqual(hi, 100.0)

    def test_definido_en_los_extremos(self):
        # La aproximación normal daría [0, 0] con p=0; Wilson no.
        lo, hi = storage._ci95_wilson_pct(0, 20)
        self.assertEqual(lo, 0.0)
        self.assertGreater(hi, 0.0)
        lo, hi = storage._ci95_wilson_pct(20, 20)
        self.assertLess(lo, 100.0)
        self.assertEqual(hi, 100.0)

    def test_mas_muestra_estrecha_el_intervalo(self):
        estrecho = storage._ci95_wilson_pct(50, 100)
        ancho = storage._ci95_wilson_pct(5, 10)
        self.assertLess(estrecho[1] - estrecho[0], ancho[1] - ancho[0])

    def test_contiene_la_proporcion_observada(self):
        lo, hi = storage._ci95_wilson_pct(25, 100)
        self.assertLessEqual(lo, 25.0)
        self.assertGreaterEqual(hi, 25.0)


if __name__ == "__main__":
    unittest.main()

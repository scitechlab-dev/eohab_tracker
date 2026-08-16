"""Mapa de calor de aterrizajes: agregación en celdas y cache."""
import json
import os

from lib import heatmap, storage
from tests.support import DataDirTestCase


class ComputeTest(DataDirTestCase):
    def test_sin_simulaciones_no_hay_celdas(self):
        datos = heatmap.compute()
        self.assertEqual(datos["count"], 0)
        self.assertEqual(datos["cells"], 0)
        self.assertEqual(datos["max"], 0)

    def test_agrupa_los_aterrizajes_cercanos_en_una_celda(self):
        # Dos aterrizajes a 0.01° (~1.1 km) caen en la misma celda de 0.05°.
        self.save_sim(day_offset=0, landing=(13.600, -88.400))
        self.save_sim(day_offset=1, landing=(13.605, -88.402))
        datos = heatmap.compute()
        self.assertEqual(datos["count"], 2)
        self.assertEqual(datos["cells"], 1)
        self.assertEqual(datos["max"], 2)

    def test_separa_los_aterrizajes_lejanos(self):
        self.save_sim(day_offset=0, landing=(13.60, -88.40))
        self.save_sim(day_offset=1, landing=(14.20, -89.10))
        datos = heatmap.compute()
        self.assertEqual(datos["cells"], 2)
        self.assertEqual(datos["max"], 1)

    def test_cada_punto_es_lat_lon_peso(self):
        self.save_sim(landing=(13.60, -88.40))
        (lat, lon, peso), = heatmap.compute()["points"]
        self.assertAlmostEqual(lat, 13.60, delta=0.05)
        self.assertAlmostEqual(lon, -88.40, delta=0.05)
        self.assertEqual(peso, 1)

    def test_responde_a_los_mismos_filtros_que_la_tabla(self):
        self.save_sim(nickname="ZUYAT", landing=(13.60, -88.40))
        self.save_sim(nickname="OMM", landing=(14.20, -89.10))
        datos = heatmap.compute(filters={"site": "OMM"})
        self.assertEqual(datos["count"], 1)
        self.assertTrue(datos["filtered"])
        self.assertFalse(heatmap.compute()["filtered"])

    def test_el_tamano_de_celda_es_configurable(self):
        self.save_sim(day_offset=0, landing=(13.60, -88.40))
        self.save_sim(day_offset=1, landing=(13.68, -88.40))
        self.assertEqual(heatmap.compute(cell_deg=0.05)["cells"], 2)
        self.assertEqual(heatmap.compute(cell_deg=0.5)["cells"], 1)


class CacheTest(DataDirTestCase):
    def test_rebuild_escribe_el_archivo(self):
        self.save_sim(landing=(13.60, -88.40))
        datos = heatmap.rebuild_cache()
        self.assertTrue(os.path.exists(heatmap.HEATMAP_FILE))
        with open(heatmap.HEATMAP_FILE) as f:
            self.assertEqual(json.load(f)["count"], datos["count"])

    def test_sin_cache_lo_reconstruye(self):
        self.save_sim(landing=(13.60, -88.40))
        self.assertEqual(heatmap.load_cache()["count"], 1)

    def test_un_cache_corrupto_se_regenera(self):
        self.save_sim(landing=(13.60, -88.40))
        with open(heatmap.HEATMAP_FILE, "w") as f:
            f.write("{esto no es json")
        self.assertEqual(heatmap.load_cache()["count"], 1)

    def test_con_filtros_no_usa_el_cache(self):
        self.save_sim(nickname="ZUYAT", landing=(13.60, -88.40))
        heatmap.rebuild_cache()
        self.save_sim(nickname="OMM", landing=(14.20, -89.10))
        # El cache sigue teniendo 1 aterrizaje; la vista filtrada se calcula.
        self.assertEqual(heatmap.load_cache()["count"], 1)
        self.assertEqual(heatmap.load_cache({"site": "OMM"})["count"], 1)
        self.assertEqual(heatmap.compute()["count"], 2)

    def test_no_deja_archivos_temporales(self):
        self.save_sim(landing=(13.60, -88.40))
        heatmap.rebuild_cache()
        self.assertEqual([f for f in os.listdir(storage.DATA_DIR) if f.endswith(".tmp")], [])


if __name__ == "__main__":
    import unittest
    unittest.main()

"""Geodesia: es la base de TODA la estadística del proyecto (desvío por
anticipación y distancia lanzamiento→aterrizaje del cumplimiento AAC)."""
import unittest

from lib import geo


class HaversineTest(unittest.TestCase):
    def test_mismo_punto_es_cero(self):
        self.assertEqual(geo.haversine_km(13.5, -88.4, 13.5, -88.4), 0.0)

    def test_un_grado_de_latitud_son_111_km(self):
        # Un grado de meridiano ≈ 111.19 km con radio esférico 6371 km.
        self.assertAlmostEqual(geo.haversine_km(0, 0, 1, 0), 111.19, places=1)

    def test_un_grado_de_longitud_se_acorta_con_la_latitud(self):
        ecuador = geo.haversine_km(0, 0, 0, 1)
        en_el_salvador = geo.haversine_km(13.5, -88.4, 13.5, -87.4)
        self.assertAlmostEqual(en_el_salvador, ecuador * 0.9724, places=1)

    def test_es_simetrica(self):
        ida = geo.haversine_km(13.55, -88.43, 13.87, -88.62)
        vuelta = geo.haversine_km(13.87, -88.62, 13.55, -88.43)
        self.assertAlmostEqual(ida, vuelta, places=9)

    def test_cruza_el_antimeridiano_por_el_camino_corto(self):
        # 179.5°E → 179.5°W son 111 km, no media vuelta al mundo.
        self.assertAlmostEqual(geo.haversine_km(0, 179.5, 0, -179.5), 111.19, places=1)


class OperationDiameterTest(unittest.TestCase):
    def test_convierte_km_a_millas_nauticas(self):
        km = geo.haversine_km(13.55, -88.43, 13.87, -88.62)
        self.assertAlmostEqual(
            geo.operation_diameter_nm(13.55, -88.43, 13.87, -88.62),
            km / 1.852, places=9,
        )

    def test_una_milla_nautica_son_1852_metros(self):
        self.assertAlmostEqual(geo.KM_PER_NM, 1.852, places=6)


if __name__ == "__main__":
    unittest.main()

"""Física del globo (port del burst calculator de CUSF/SondeHub).

Es el código con menos verificación posible a ojo: fija el ascenso y el burst
que se le piden a Tawhiri, así que un error aquí desplaza TODAS las
trayectorias sin que nada falle de forma visible.
"""
import math
import unittest

from lib import balloon_physics as bp


class BalloonDbTest(unittest.TestCase):
    def test_el_catalogo_tiene_los_tres_fabricantes(self):
        fabricantes = {info["manufacturer"] for info in bp.BALLOON_DB.values()}
        self.assertEqual(fabricantes, {"Kaymont", "Hwoyee", "PAWAN"})

    def test_la_masa_sale_del_codigo(self):
        self.assertEqual(bp.BALLOON_DB["k1500"]["mass_g"], 1500)
        self.assertEqual(bp.BALLOON_DB["h800"]["mass_g"], 800)

    def test_todos_tienen_diametro_de_burst_y_cd_positivos(self):
        for code, info in bp.BALLOON_DB.items():
            with self.subTest(balloon=code):
                self.assertGreater(info["burst_diameter_m"], 0)
                self.assertGreater(info["drag_coefficient"], 0)

    def test_la_etiqueta_de_archivo_es_FABRICANTE_MASA(self):
        self.assertEqual(bp.balloon_label("k1500"), "KAYMONT1500")

    def test_la_etiqueta_rechaza_lo_que_no_es_un_codigo(self):
        # Pasar "KAYMONT1500" en vez de "k1500" generaría nombres de archivo
        # inconsistentes en silencio.
        with self.assertRaises(ValueError):
            bp.balloon_label("KAYMONT1500")


class AscentProfileTest(unittest.TestCase):
    def test_modo_burst_alcanza_la_altitud_pedida(self):
        perfil = bp.compute_ascent_profile("k1500", "he", 2900, "burst_altitude", 30000)
        self.assertAlmostEqual(perfil["burst_altitude"], 30000, delta=1.0)
        self.assertGreater(perfil["ascent_rate"], 0)
        self.assertGreater(perfil["neck_lift_g"], 0)

    def test_modo_ascenso_alcanza_la_tasa_pedida(self):
        # Valida la raíz de la cúbica (np.roots): resolver mal daba una tasa
        # distinta de la pedida sin lanzar ningún error.
        perfil = bp.compute_ascent_profile("k1500", "he", 2900, "ascent_rate", 5.0)
        self.assertAlmostEqual(perfil["ascent_rate"], 5.0, delta=0.05)

    def test_mas_payload_baja_el_burst_con_el_mismo_ascenso(self):
        ligero = bp.compute_ascent_profile("k1500", "he", 1000, "ascent_rate", 5.0)
        pesado = bp.compute_ascent_profile("k1500", "he", 3000, "ascent_rate", 5.0)
        self.assertLess(pesado["burst_altitude"], ligero["burst_altitude"])

    def test_el_hidrogeno_levanta_mas_que_el_helio(self):
        he = bp.compute_ascent_profile("k1500", "he", 2900, "burst_altitude", 30000)
        h2 = bp.compute_ascent_profile("k1500", "h", 2900, "burst_altitude", 30000)
        self.assertGreater(h2["ascent_rate"], he["ascent_rate"])

    def test_el_tiempo_hasta_burst_es_coherente(self):
        perfil = bp.compute_ascent_profile("k1500", "he", 2900, "burst_altitude", 30000)
        esperado = (perfil["burst_altitude"] / perfil["ascent_rate"]) / 60.0
        self.assertAlmostEqual(perfil["time_to_burst_min"], esperado, delta=0.1)

    def test_rechaza_entradas_invalidas(self):
        casos = [
            ("globo desconocido", ("x999", "he", 2900, "burst_altitude", 30000)),
            ("gas desconocido", ("k1500", "aire", 2900, "burst_altitude", 30000)),
            ("modo desconocido", ("k1500", "he", 2900, "altura", 30000)),
            ("burst fuera de rango", ("k1500", "he", 2900, "burst_altitude", 90000)),
            ("ascenso fuera de rango", ("k1500", "he", 2900, "ascent_rate", 50)),
        ]
        for nombre, args in casos:
            with self.subTest(caso=nombre), self.assertRaises(ValueError):
                bp.compute_ascent_profile(*args)

    def test_payload_imposible_para_el_globo(self):
        # 50 kg con un globo de 1500 g: no hay configuración con sustentación.
        with self.assertRaises(ValueError):
            bp.compute_ascent_profile("k1500", "he", 50000, "burst_altitude", 30000)


class DescentRateTest(unittest.TestCase):
    def test_formula_de_velocidad_terminal(self):
        v = bp.compute_descent_rate(2900, 1.2)
        area = math.pi * 0.6 ** 2
        esperado = math.sqrt((2 * 2.9 * bp.GA) / (bp.RHO_A * bp.DEFAULT_PARACHUTE_CD * area))
        self.assertAlmostEqual(v, esperado, places=3)

    def test_paracaidas_mas_grande_baja_mas_despacio(self):
        self.assertLess(bp.compute_descent_rate(2900, 2.0),
                        bp.compute_descent_rate(2900, 1.0))

    def test_el_doble_de_diametro_es_la_mitad_de_velocidad(self):
        self.assertAlmostEqual(bp.compute_descent_rate(2900, 2.4),
                               bp.compute_descent_rate(2900, 1.2) / 2, places=2)

    def test_rechaza_diametro_no_positivo(self):
        with self.assertRaises(ValueError):
            bp.compute_descent_rate(2900, 0)


if __name__ == "__main__":
    unittest.main()

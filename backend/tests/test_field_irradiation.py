"""PT5 Irradiação e PT6 Interseção linear a partir dos pontos P (decisão do Plinio, 10/12/2026)."""
import math
import unittest

from app.services.field_irradiation import chain_field_vertices
from tests._sgl_fixture import P as _P, local

KW = dict(utm_zone=22, hemisphere="N", sirgas2000_confirmed=True)


def P(name, e, n, s=0.02, h=12.0, sh=0.03):
    return _P(name, e - 500000, n - 100000, s, h=h, sh=sh)


def xy(r):
    return [tuple(round(c, 2) for c in local(v)) for v in r["vertices"]]


# Cadeia para leste: p1 (0,0) → p2 (100,0) → p3 (200,0).
E = [P("p1", 500000, 100000, h=10), P("p2", 500100, 100000, h=11), P("p3", 500200, 100000, h=12)]


class IrradiationTest(unittest.TestCase):
    def test_perpendicular_different_distances(self):
        r = chain_field_vertices(E, method="PT5", side="LEFT", distances_m=[20, 68, 40],
                                 distance_sigmas_m=[0.05, 0.05, 0.05], angle_sigma_deg=0.5, **KW)
        # Esquerda de quem anda para leste = norte; no último a ré é o anterior.
        self.assertEqual(xy(r), [(0, 20), (100, 68), (200, 40)])
        self.assertEqual(r["vertex_type"], "P")
        self.assertEqual(r["method"], "PT5")
        self.assertEqual([v["height_m"] for v in r["vertices"]], [10, 11, 12])
        # σ cresce com a distância (erro de direção): 68 m × 0,5° ≈ 0,59 m.
        self.assertGreater(r["vertices"][1]["sigma_horizontal_m"], 0.55)
        self.assertLess(r["vertices"][0]["sigma_horizontal_m"], 0.3)

    def test_right_side_and_zero_is_own_point(self):
        r = chain_field_vertices(E, method="PT5", side="RIGHT", distances_m=[0, 30, 30],
                                 distance_sigmas_m=[None, 0.05, 0.05], angle_sigma_deg=0.5, **KW)
        self.assertEqual(xy(r), [(0, 0), (100, -30), (200, -30)])
        self.assertTrue(r["vertices"][0]["is_support_point"])

    def test_angle_and_azimuth(self):
        r = chain_field_vertices(E, method="PT5", side="LEFT", distances_m=[10, 10, 10], direction_mode="ANGLE",
                                 directions_deg=[270, 45, 90], distance_sigmas_m=[0.01] * 3, angle_sigma_deg=0.1, **KW)
        s = 10 / math.sqrt(2)
        self.assertEqual(xy(r), [(0, 10), (round(100 + s, 2), round(-s, 2)), (200, 10)])
        r = chain_field_vertices(E, method="PT5", side="LEFT", distances_m=[10, 10, 10], direction_mode="AZIMUTH",
                                 directions_deg=[0, 90, 180], distance_sigmas_m=[0.01] * 3, angle_sigma_deg=0.1, **KW)
        self.assertEqual(xy(r), [(0, 10), (110, 0), (200, -10)])

    def test_over_limit_warns(self):
        r = chain_field_vertices(E, method="PT5", side="LEFT", distances_m=[20, 115, 40],
                                 distance_sigmas_m=[0.05] * 3, angle_sigma_deg=2.0, boundary_limit="NATURAL", **KW)
        self.assertTrue(any("acima de 3,00" in w or "acima de 3.00" in w for w in r["warnings"]))

    def test_missing_angle_sigma_leaves_sigma_empty(self):
        r = chain_field_vertices(E, method="PT5", side="LEFT", distances_m=[20, 20, 20],
                                 distance_sigmas_m=[0.05] * 3, **KW)
        self.assertIsNone(r["vertices"][0]["sigma_horizontal_m"])


class LinearIntersectionTest(unittest.TestCase):
    def test_two_distances(self):
        # Vértice em (50, 50): 70,71 m de p1 e de p2.
        d = math.hypot(50, 50)
        r = chain_field_vertices(E[:2], method="PT6", side="LEFT", distances_m=[d, d],
                                 second_distances_m=[d, d], distance_sigmas_m=[0.02, 0.02], second_sigmas_m=[0.02, 0.02], **KW)
        self.assertEqual(xy(r)[0], (50, 50))
        self.assertEqual(r["vertices"][0]["height_m"], 10.5)  # média de p1 e p2
        self.assertEqual(r["vertex_type"], "P")
        self.assertIsNotNone(r["vertices"][0]["sigma_horizontal_m"])

    def test_no_crossing_raises(self):
        with self.assertRaises(ValueError):
            chain_field_vertices(E[:2], method="PT6", side="LEFT", distances_m=[10, 10], second_distances_m=[10, 10], **KW)


if __name__ == "__main__":
    unittest.main()

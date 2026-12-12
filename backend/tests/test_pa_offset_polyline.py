"""Paralela a cadeia de pontos P (PA1/PA2) com vários segmentos."""
import math
import unittest

from app.services.pa_offset_intersection import offset_polyline
from tests._sgl_fixture import P as _P, close, local

KW = dict(utm_zone=22, hemisphere="N", sirgas2000_confirmed=True)


def P(name, e, n, s=0.02, h=12.0, sh=None):
    return _P(name, e - 500000, n - 100000, s, h=h, sh=sh)


def xy(r):
    return [tuple(round(c, 2) for c in local(v)) for v in r["vertices"]]


# Cadeia em "L": leste 100 m e depois norte 100 m.
L = [P("p1", 500000, 100000, h=10, sh=0.03), P("p2", 500100, 100000, h=11, sh=0.04),
     P("p3", 500100, 100100, h=12, sh=0.05)]


class OffsetPolylineTest(unittest.TestCase):
    def run_l(self, **kw):
        args = dict(method="PA1", offset_m=5, side="LEFT", offset_sigma_m=0.01,
                    utm_zone=22, hemisphere="N", sirgas2000_confirmed=True)
        args.update(kw)
        return offset_polyline(L, **args)

    def test_left_offset_of_l_shape(self):
        r = self.run_l()
        # Esquerda de leste = norte; esquerda de norte = oeste.
        self.assertEqual(xy(r), [(0, 5), (95, 5), (95, 100)])
        self.assertEqual([v["support_point"] for v in r["vertices"]], ["p1", "p2", "p3"])
        self.assertEqual(r["operation"], "OFFSET_POLYLINE")
        self.assertFalse(r["ready_for_sigef"])

    def test_right_offset(self):
        r = self.run_l(side="RIGHT")
        self.assertEqual(xy(r), [(0, -5), (105, -5), (105, 100)])

    def test_height_is_mean_of_reference_vertices(self):
        r = self.run_l()
        # Pontas: média dos 2 pontos do segmento; interno: média dos 3 pontos.
        self.assertEqual([v["height_m"] for v in r["vertices"]], [10.5, 11.0, 11.5])
        self.assertEqual(r["vertices"][1]["reference_points"], ["p1", "p2", "p3"])
        self.assertAlmostEqual(r["vertices"][0]["sigma_h_m"], math.sqrt(0.03**2 + 0.04**2) / 2, places=4)
        self.assertTrue(all(v["height_source"] == "MEAN_OF_REFERENCE_VERTICES" for v in r["vertices"]))

    def test_sigma_propagated(self):
        r = self.run_l()
        corner = r["vertices"][1]
        self.assertEqual(r["sigma_model"], "FIRST_ORDER_UNCORRELATED")
        self.assertGreater(corner["sigma_horizontal_m"], 0.02)
        self.assertLess(corner["sigma_horizontal_m"], 0.1)
        # Ponta inicial: depende sobretudo de p1 (0,02) e do afastamento (0,01).
        start = r["vertices"][0]
        self.assertTrue(math.isclose(start["sigma_n_m"], math.sqrt(0.02**2 + 0.01**2), abs_tol=2e-3))

    def test_missing_sigma_means_no_propagation(self):
        r = self.run_l(offset_sigma_m=None)
        self.assertIsNone(r["sigma_model"])
        self.assertIsNone(r["vertices"][0]["sigma_horizontal_m"])

    def test_collinear_points(self):
        pts = [P("a", 0 + 500000, 100000), P("b", 500050, 100000), P("c", 500100, 100000)]
        r = offset_polyline(pts, method="PA2", offset_m=3, side="LEFT", offset_sigma_m=0, **KW)
        self.assertEqual([c[1] for c in xy(r)], [3, 3, 3])

    def test_end_mode_none(self):
        r = self.run_l(end_mode="NONE")
        self.assertEqual(len(r["vertices"]), 1)
        self.assertEqual(r["vertices"][0]["support_point"], "p2")

    def test_anchored_corners_stay_fixed(self):
        pts = [P("M1", 500000, 100000), P("p1", 500050, 100000), P("p2", 500100, 100000),
               P("p3", 500100, 100050), P("M2", 500100, 100100)]
        r = offset_polyline(pts, method="PA1", offset_m=5, side="LEFT", offset_sigma_m=0,
                            anchor_start=True, anchor_end=True, **KW)
        self.assertEqual([v["support_point"] for v in r["vertices"]], ["p1", "p2", "p3"])
        self.assertEqual(xy(r), [(50, 5), (95, 5), (95, 50)])
        self.assertEqual((r["anchor_start"], r["anchor_end"]), ("M1", "M2"))

    def test_offset_from_corner_mark(self):
        # M1 a 5 m ao norte (esquerda) da reta p1–p2: afastamento = 5 m, lado esquerdo.
        pts = [P("M1", 500000, 100005), P("p1", 500050, 100000), P("p2", 500100, 100000),
               P("p3", 500100, 100050), P("M2", 500095, 100100)]
        r = offset_polyline(pts, method="PA1", offset_from="START",
                            anchor_start=True, anchor_end=True, **KW)
        info = r["offset_from_mark"]
        self.assertEqual((info["mark"], info["side"]), ("M1", "LEFT"))
        self.assertAlmostEqual(info["offset_m"], 5.0, places=3)
        self.assertGreater(info["offset_sigma_m"], 0)
        self.assertEqual(xy(r)[1], (95, 5))
        self.assertEqual(r["sigma_model"], "FIRST_ORDER_UNCORRELATED")
        self.assertIsNotNone(r["vertices"][0]["sigma_horizontal_m"])

    def test_offset_from_mark_requires_anchor(self):
        with self.assertRaises(ValueError):
            self.run_l(offset_from="START")

    def test_missing_sigma_names_what(self):
        r = self.run_l(offset_sigma_m=None)
        self.assertTrue(any("desvio-padrão do afastamento" in w for w in r["warnings"]))

    def test_requires_sirgas_confirmation(self):
        with self.assertRaises(ValueError):
            self.run_l(sirgas2000_confirmed=False)

    def test_offset_too_large_inverts_segment(self):
        pts = [P("a", 500000, 100000), P("b", 500010, 100000), P("c", 500010, 100010),
               P("d", 500000, 100010)]
        with self.assertRaises(ValueError):
            offset_polyline(pts, method="PA1", offset_m=20, side="LEFT", offset_sigma_m=0, **KW)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.run_l(method="PS4")
        with self.assertRaises(ValueError):
            self.run_l(offset_m=0)
        with self.assertRaises(ValueError):
            self.run_l(side=None)
        with self.assertRaises(ValueError):
            offset_polyline([L[0], L[0]], method="PA1", offset_m=5, side="LEFT", **KW)
        with self.assertRaises(ValueError):
            offset_polyline(L[:2], method="PA1", offset_m=5, side="LEFT", end_mode="NONE", **KW)

    def test_sharp_return_rejected(self):
        pts = [P("a", 500000, 100000), P("b", 500100, 100000), P("c", 500000, 100001)]
        with self.assertRaises(ValueError):
            offset_polyline(pts, method="PA1", offset_m=1, side="LEFT", **KW)


if __name__ == "__main__":
    unittest.main()


class PerPointOffsetTest(unittest.TestCase):
    """Afastamento medido em cada ponto P (decisão do RT em 01/12/2026)."""
    def run_l(self, offsets, sigmas=None, **kw):
        return offset_polyline(L, method="PA1", side="LEFT", offsets_m=offsets,
                               offset_sigmas_m=sigmas, **KW, **kw)

    def test_equal_values_match_uniform_parallel(self):
        r = self.run_l([5, 5, 5], [0.01, 0.01, 0.01])
        u = offset_polyline(L, method="PA1", offset_m=5, side="LEFT", offset_sigma_m=0.01, **KW)
        self.assertEqual(xy(r), xy(u))
        for a, b in zip(r["vertices"], u["vertices"]):
            self.assertAlmostEqual(a["sigma_horizontal_m"], b["sigma_horizontal_m"], places=4)
        self.assertFalse(any("não é paralela" in w for w in r["warnings"]))

    def test_each_vertex_uses_its_own_offset(self):
        r = self.run_l([4, 5, 6], [0.01, 0.01, 0.01])
        # p1: 4 m ao norte; p2 (canto): 5 m de cada segmento; p3: 6 m a oeste.
        self.assertEqual(xy(r), [(0, 4), (95, 5), (94, 100)])
        self.assertEqual(r["offsets_m"], [4.0, 5.0, 6.0])
        self.assertTrue(any("não é paralela" in w for w in r["warnings"]))

    def test_offset_sigma_enters_only_its_vertex(self):
        small = self.run_l([5, 5, 5], [0.0, 0.0, 0.0])
        big = self.run_l([5, 5, 5], [0.0, 0.5, 0.0])
        self.assertAlmostEqual(big["vertices"][0]["sigma_horizontal_m"], small["vertices"][0]["sigma_horizontal_m"], places=4)
        self.assertGreater(big["vertices"][1]["sigma_horizontal_m"], 0.5)

    def test_missing_offset_sigma_is_reported(self):
        r = self.run_l([5, 5, 5], [0.01, None, 0.01])
        self.assertIsNone(r["vertices"][0]["sigma_horizontal_m"])
        self.assertTrue(any("p2" in w and "afastamento" in w for w in r["warnings"]))

    def test_rejects_missing_negative_or_all_zero_offset(self):
        with self.assertRaises(ValueError):
            self.run_l([5, -1, 5], [0.01] * 3)
        with self.assertRaises(ValueError):
            self.run_l([0, 0, 0], [0.01] * 3)
        with self.assertRaises(ValueError):
            self.run_l([5, 5], [0.01] * 2)

    def test_zero_offset_uses_the_point_itself(self):
        # Decisão do Plinio (09/12/2026): afastamento 0 = o próprio P é o vértice.
        r = self.run_l([5, 0, 5], [0.01, None, 0.01])
        self.assertEqual(xy(r), [(0, 5), (100, 0), (95, 100)])
        mid = r["vertices"][1]
        self.assertTrue(mid["is_support_point"])
        self.assertEqual(mid["reference_points"], ["p2"])
        self.assertEqual(mid["height_source"], "SUPPORT_POINT")
        self.assertAlmostEqual(mid["height_m"], 11.0, places=3)
        self.assertAlmostEqual(mid["sigma_h_m"], 0.04, places=4)
        # σ do V = σ do próprio P (sem afastamento a propagar).
        self.assertAlmostEqual(mid["sigma_horizontal_m"], math.hypot(0.02, 0.02), places=4)
        self.assertEqual(r["offset_sigmas_m"][1], 0.0)
        self.assertFalse(r["vertices"][0]["is_support_point"])
        self.assertTrue(any("próprio ponto rastreado" in w and "p2" in w for w in r["warnings"]))

    def test_zero_offset_at_free_end(self):
        r = self.run_l([0, 5, 5], [None, 0.01, 0.01])
        self.assertEqual(xy(r)[0], (0, 0))
        self.assertTrue(r["vertices"][0]["is_support_point"])

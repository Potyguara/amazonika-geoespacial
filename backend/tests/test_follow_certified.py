import unittest

from pyproj import Transformer
from shapely.geometry import Polygon, mapping

from app.services.follow_certified import follow_certified, parse_certified_vertices

INV = Transformer.from_crs(31982, 4674, always_xy=True)  # UTM 22S
E0, N0 = 450000.0, 9990000.0


def ll(x, y):
    return INV.transform(E0 + x, N0 + y)


def ring(points, codes):
    out = []
    for (x, y), c in zip(points, codes):
        lon, lat = ll(x, y)
        out.append({"sigef_vertex_code": c, "name": c, "longitude": lon, "latitude": lat, "boundary_type": "LA1"})
    return out


CERT_XY = [(0, 0), (100, 0), (100, 100), (0, 100), (-5, 50)]
CERT_CODES = ["ABCD-M-0001", "ABCD-M-0002", "ABCD-M-0003", "ABCD-M-0004", "ABCD-M-0005"]


def cert_list():
    return [{"code": c, **dict(zip(("longitude", "latitude"), ll(x, y))), "ellipsoidal_height_m": 10.0,
             "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.02, "sigef_method": "PG1"}
            for (x, y), c in zip(CERT_XY, CERT_CODES)]


def cert_geom():
    return mapping(Polygon([ll(x, y) for x, y in CERT_XY]))


class FollowCertifiedTest(unittest.TestCase):
    def test_adopts_corners_and_inserts_skipped_corner(self):
        ours = ring([(-100, 0), (0.1, 0.1), (0.1, 99.9), (-100, 100)],
                    ["CPBR-M-0001", "CPBR-M-0002", "CPBR-M-0003", "CPBR-M-0004"])
        r = follow_certified(ours, list(reversed(cert_list())), cert_geom())
        self.assertEqual({a["vertex"]: a["neighbor"]["code"] for a in r["adopt"]},
                         {"CPBR-M-0002": "ABCD-M-0001", "CPBR-M-0003": "ABCD-M-0004"})
        self.assertEqual(r["insert"], [{"after": "CPBR-M-0002", "vertices": [r["insert"][0]["vertices"][0]]}])
        self.assertEqual(r["insert"][0]["vertices"][0]["code"], "ABCD-M-0005")
        self.assertGreater(r["overlap_before_m2"], 200)
        self.assertLess(r["overlap_after_m2"], 0.01)
        self.assertTrue(r["valid"])

    def test_removes_our_points_on_certified_line(self):
        ours = ring([(-100, 0), (0.1, 0.1), (-4.0, 40.0), (0.1, 99.9), (-100, 100)],
                    ["CPBR-M-0001", "CPBR-M-0002", "CPBR-M-0010", "CPBR-M-0003", "CPBR-M-0004"])
        r = follow_certified(ours, cert_list(), cert_geom())
        self.assertEqual(r["remove"], ["CPBR-M-0010"])
        self.assertEqual(r["insert"][0]["vertices"][0]["code"], "ABCD-M-0005")
        self.assertLess(r["overlap_after_m2"], 0.01)

    def test_keeps_own_points_away_from_certified(self):
        ours = ring([(-100, 0), (0.1, 0.1), (-40.0, 50.0), (0.1, 99.9), (-100, 100)],
                    ["CPBR-M-0001", "CPBR-M-0002", "CPBR-V-0447", "CPBR-M-0003", "CPBR-M-0004"])
        r = follow_certified(ours, cert_list(), cert_geom())
        self.assertEqual(r["remove"], [])
        self.assertEqual(r["insert"], [])
        self.assertTrue(r["skipped"])

    def test_rejects_list_of_other_parcel(self):
        ours = ring([(-100, 0), (0.1, 0.1), (0.1, 99.9), (-100, 100)], ["A-M-1", "A-M-2", "A-M-3", "A-M-4"])
        far = [dict(c, longitude=c["longitude"] + 0.01) for c in cert_list()]
        with self.assertRaises(ValueError):
            follow_certified(ours, far, cert_geom())

    def test_parse_sigef_table_text(self):
        text = (
            "Código\tLongitude\tSigma Long. (m)\tLatitude\tSigma Lat. (m)\tAltitude (m)\tSigma Altitude (m)\tMétodo\n"
            "ABCD-M-0001\t-51°12'34,5678\"\t0,012\t-0°03'21,1234\"\t0,015\t12,345\t0,031\tPG6\n"
            "ABCD-V-0002 | 51°12'30,0000\" W | 0,500 | 00°03'20,0000\" S | 0,600 | 13,00 | 1,00 | PA1\n"
            "ABCD-P-0003;-51.20833333;0.020;-0.05555556;0.021;14.5;0.04;PG1\n"
        )
        vs = parse_certified_vertices(text)
        self.assertEqual([v["code"] for v in vs], ["ABCD-M-0001", "ABCD-V-0002", "ABCD-P-0003"])
        a = vs[0]
        self.assertAlmostEqual(a["longitude"], -(51 + 12 / 60 + 34.5678 / 3600), places=9)
        self.assertAlmostEqual(a["latitude"], -(3 / 60 + 21.1234 / 3600), places=9)
        self.assertEqual((a["sigma_lon_m"], a["sigma_lat_m"], a["ellipsoidal_height_m"], a["sigma_h_m"], a["sigef_method"]),
                         (0.012, 0.015, 12.345, 0.031, "PG6"))
        self.assertLess(vs[1]["longitude"], 0)
        self.assertLess(vs[1]["latitude"], 0)
        self.assertEqual(vs[1]["sigef_method"], "PA1")
        self.assertAlmostEqual(vs[2]["longitude"], -51.20833333)
        self.assertEqual(vs[2]["sigma_lon_m"], 0.02)
        self.assertEqual(vs[2]["ellipsoidal_height_m"], 14.5)


if __name__ == "__main__":
    unittest.main()


class ContourTest(unittest.TestCase):
    def _run(self, cert_xy, ours_xy, codes, **kw):
        certs = [{"code": f"ABCD-M-{k:04d}", **dict(zip(("longitude", "latitude"), ll(x, y))), "ellipsoidal_height_m": 5.0,
                  "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.02, "sigef_method": "PG1"}
                 for k, (x, y) in enumerate(cert_xy, 1)]
        geom = mapping(Polygon([ll(x, y) for x, y in cert_xy]))
        return follow_certified(ring(ours_xy, codes), certs, geom, mode="CONTOUR", **kw)

    def test_cuts_corner_takes_corner_vertex(self):
        r = self._run([(0, 0), (100, 0), (100, 100), (0, 100)],
                      [(-200, 120), (-20, 120), (30, -20), (-200, -20)],
                      ["A-M-0001", "A-M-0002", "A-M-0003", "A-M-0004"])
        self.assertGreater(r["overlap_before_m2"], 500)
        self.assertLess(r["overlap_after_m2"], 0.01)
        # Entra pelo lado oeste perto do canto (0,100) e sai pelo sul perto de (0,0): contorna o lado oeste.
        self.assertEqual([v["code"] for i in r["insert"] for v in i["vertices"]], ["ABCD-M-0004", "ABCD-M-0001"])
        self.assertEqual(r["remove"], [])
        more = self._run([(0, 0), (100, 0), (100, 100), (0, 100)],
                         [(-200, 120), (-20, 120), (30, -20), (-200, -20)],
                         ["A-M-0001", "A-M-0002", "A-M-0003", "A-M-0004"], extend_end=1)
        self.assertEqual([v["code"] for i in more["insert"] for v in i["vertices"]], ["ABCD-M-0004", "ABCD-M-0001", "ABCD-M-0002"])

    def test_contours_whole_side_and_removes_inner_points(self):
        cert = [(0, 0), (100, 0), (100, 100), (0, 100), (-5, 70), (-5, 30)]
        ours = [(-200, 120), (-10, 120), (3, 50), (-10, -20), (-200, -20)]
        r = self._run(cert, ours, ["A-M-0001", "A-M-0002", "A-V-0003", "A-M-0004", "A-M-0005"])
        self.assertEqual(r["remove"], ["A-V-0003"])
        codes = [v["code"] for i in r["insert"] for v in i["vertices"]]
        self.assertEqual(codes, ["ABCD-M-0005", "ABCD-M-0006"])
        self.assertLess(r["overlap_after_m2"], 0.01)
        self.assertTrue(r["valid"])

    def test_no_crossing(self):
        with self.assertRaises(ValueError):
            self._run([(0, 0), (100, 0), (100, 100), (0, 100)],
                      [(-200, 120), (-20, 120), (-20, -20), (-200, -20)], ["A-1", "A-2", "A-3", "A-4"])


class SigefCsvTest(unittest.TestCase):
    def test_parse_sigef_csv_download(self):
        text = (
            "PARCELA;CODIGO;METODO_POSICIONAMENTO;TIPO_VERTICE;SIGMA_X;SIGMA_Y;SIGMA_Z;LADO;INDICE;X;Y;Z;GEOMETRIA_WKT;\n"
            "d19d3018-034b-4231-bf81-4312e7186fbb;WGP6-M-0001;PG1;M;0,01;0,02;0,03;EXTERNO;1;503684,60;46666,18;6,1;"
            "POINT (-50.9676017789787 0.422280012477);\n"
            "d19d3018-034b-4231-bf81-4312e7186fbb;WGP6-M-0002;PG6;M;0,05;0,06;0,07;EXTERNO;2;503191,27;45762,20;-1,45;"
            "POINT (-50.9713201186 0.4140285)\n"
            "d19d3018-034b-4231-bf81-4312e7186fbb;WGP6-M-0099;PG1;M;0,01;0,01;0,01;INTERNO;3;1;1;1;POINT (-50.97 0.41)\n"
        )
        vs = parse_certified_vertices(text)
        self.assertEqual([v["code"] for v in vs], ["WGP6-M-0001", "WGP6-M-0002"])
        a = vs[0]
        self.assertAlmostEqual(a["longitude"], -50.9676017789787)
        self.assertAlmostEqual(a["latitude"], 0.422280012477)
        self.assertEqual((a["sigma_lon_m"], a["sigma_lat_m"], a["sigma_h_m"], a["ellipsoidal_height_m"], a["sigef_method"]),
                         (0.01, 0.02, 0.03, 6.1, "PG1"))
        self.assertEqual(vs[1]["ellipsoidal_height_m"], -1.45)


class ContourFallbackTest(unittest.TestCase):
    def test_already_contoured_refreshes_coincident(self):
        certs = cert_list()
        ours = ring([(-100, 0), (0, 0), (-5, 50), (0, 100), (-100, 100)],
                    ["CPBR-M-0001", "ABCD-M-0001", "ABCD-M-0005", "ABCD-M-0004", "CPBR-M-0004"])
        r = follow_certified(ours, certs, cert_geom(), mode="CONTOUR")
        self.assertEqual(r["mode"], "COINCIDENT")
        self.assertEqual(sorted(a["neighbor"]["code"] for a in r["adopt"]), ["ABCD-M-0001", "ABCD-M-0004", "ABCD-M-0005"])
        self.assertEqual(len(r["ring"]), 5)


RAQ = [("WGFG-M-0001", 300, 300), ("WGFG-M-0009", 0, 300), ("WGFG-V-0021", 5, 150), ("WGFG-V-0020", 5, 120),
       ("WGFG-V-0019", -10, 50), ("WGFG-V-0018", -35, -60), ("WGFG-M-0008", -30, -80), ("WGFG-M-0007", 40, -90)]


class FollowFullSideTest(unittest.TestCase):
    """Caso Fazenda Raquel: a nossa linha só encosta em 2 vértices e depois se afasta da lateral."""

    def setUp(self):
        self.certs = [{"code": c, **dict(zip(("longitude", "latitude"), ll(x, y))), "ellipsoidal_height_m": 1.0,
                       "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.02, "sigef_method": "PG1"} for c, x, y in RAQ]
        self.geom = mapping(Polygon([ll(x, y) for _, x, y in RAQ]))
        self.ours = ring([(0.1, 300.1), (5.05, 150.05), (-200, -100), (-300, 400), (0, 500)],
                         ["NOVO:A:1", "NOVO:A:2", "CPBR-M-0010", "CPBR-M-0011", "CPBR-M-0012"])

    def test_full_side_takes_whole_lateral(self):
        r = follow_certified(self.ours, self.certs, self.geom, mode="FULL")
        self.assertEqual(r["lateral"], ["WGFG-M-0009", "WGFG-V-0021", "WGFG-V-0020", "WGFG-V-0019", "WGFG-V-0018", "WGFG-M-0008"])
        self.assertEqual({a["vertex"]: a["neighbor"]["code"] for a in r["adopt"]},
                         {"NOVO:A:1": "WGFG-M-0009", "NOVO:A:2": "WGFG-V-0021"})
        self.assertEqual([(i["after"], [v["code"] for v in i["vertices"]]) for i in r["insert"]],
                         [("NOVO:A:2", ["WGFG-V-0020", "WGFG-V-0019", "WGFG-V-0018", "WGFG-M-0008"])])
        self.assertEqual(r["remove"], [])
        self.assertTrue(r["valid"])
        self.assertLess(r["overlap_after_m2"], 0.1)
        self.assertGreater(r["area_after_m2"], r["area_before_m2"])

    def test_full_side_user_range(self):
        r = follow_certified(self.ours, self.certs, self.geom, mode="FULL", full_from="WGFG-M-0009", full_to="WGFG-M-0007")
        codes = [v["code"] for i in r["insert"] for v in i["vertices"]]
        self.assertEqual(codes[-1], "WGFG-M-0007")
        self.assertIn("WGFG-M-0008", codes)
        self.assertLess(r["overlap_after_m2"], 0.1)

    def test_crossing_mode_unchanged(self):
        # "Só onde a linha cruza": não avança pela lateral até V-0018/M-0008.
        r = follow_certified(self.ours, self.certs, self.geom, mode="CONTOUR")
        codes = [v["code"] for i in r["insert"] for v in i["vertices"]] + [a["neighbor"]["code"] for a in r["adopt"]]
        self.assertNotIn("WGFG-V-0018", codes)
        self.assertNotIn("WGFG-M-0008", codes)


class FollowFullSideCornerTest(unittest.TestCase):
    """Fazenda Raquel (11/12/2026): a nossa linha pega dois lados da certificada (lado de cima e lateral)."""

    def test_full_side_takes_both_crossed_segments(self):
        certs = [{"code": c, **dict(zip(("longitude", "latitude"), ll(x, y))), "ellipsoidal_height_m": 1.0,
                  "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.02, "sigef_method": "PG1"} for c, x, y in RAQ]
        geom = mapping(Polygon([ll(x, y) for _, x, y in RAQ]))
        ours = ring([(150, 300.02), (0.1, 300.1), (5.05, 150.05), (-200, -100), (-300, 400), (150, 450)],
                    ["NOVO:A:3", "NOVO:A:1", "NOVO:A:2", "CPBR-M-0010", "CPBR-M-0011", "CPBR-M-0012"])
        r = follow_certified(ours, certs, geom, mode="FULL")
        self.assertEqual(r["lateral"], ["WGFG-M-0001", "WGFG-M-0009", "WGFG-V-0021", "WGFG-V-0020", "WGFG-V-0019",
                                        "WGFG-V-0018", "WGFG-M-0008"])
        codes = {a["neighbor"]["code"] for a in r["adopt"]} | {v["code"] for i in r["insert"] for v in i["vertices"]}
        self.assertTrue({"WGFG-M-0001", "WGFG-M-0009", "WGFG-M-0008"} <= codes)
        self.assertTrue(r["valid"])
        self.assertLess(r["overlap_after_m2"], 0.1)


class SliverTest(unittest.TestCase):
    def test_sliver_detection(self):
        from app.services.overlap_review import _overlap_geojson, is_sliver
        thin = Polygon([ll(0, 0), ll(100, 0), ll(100, 0.004), ll(0, 0.004)])
        wide = Polygon([ll(0, 0), ll(100, 0), ll(100, 0.5), ll(0, 0.5)])
        self.assertTrue(is_sliver(thin))
        self.assertFalse(is_sliver(wide))
        tiny = Polygon([ll(0, 0), ll(100, 0), ll(50, 0.0004)])
        self.assertIsNotNone(_overlap_geojson(tiny))

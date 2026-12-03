"""Proposta de correção de sobreposição pequena (relocação em campo)."""
import unittest

from app.services.overlap_correction import propose_correction

# Parcela 0,001° x 0,001° (~111 m) com o canto leste 2 m dentro da vizinha.
D = 0.001
E2 = 2 / 111320


def verts(east_in=E2):
    return [{"sigef_vertex_code": "X-M-0001", "longitude": -51.0, "latitude": 0.0, "sigef_method": "PG1"},
            {"sigef_vertex_code": "X-M-0002", "longitude": -51.0 + D + east_in, "latitude": 0.0, "sigef_method": "PG1"},
            {"sigef_vertex_code": "X-M-0003", "longitude": -51.0 + D + east_in, "latitude": D, "sigef_method": "PG1"},
            {"sigef_vertex_code": "X-M-0004", "longitude": -51.0, "latitude": D, "sigef_method": "PG1"}]


OTHER = {"type": "Polygon", "coordinates": [[[-51.0 + D, -D], [-51.0 + 3 * D, -D], [-51.0 + 3 * D, 2 * D],
                                             [-51.0 + D, 2 * D], [-51.0 + D, -D]]]}


class OverlapCorrectionTest(unittest.TestCase):
    def test_own_vertices_projected_to_boundary_remove_overlap(self):
        r = propose_correction(verts(), OTHER, strategy="PROPRIO", margin_m=0.05)
        self.assertEqual([m["vertex"] for m in r["vertices"]], ["X-M-0002", "X-M-0003"])
        for m in r["vertices"]:
            self.assertAlmostEqual(m["displacement_m"], 2.05, delta=0.05)
            self.assertAlmostEqual(m["azimuth_deg"], 270, delta=1)  # para oeste, para fora da vizinha
        self.assertGreater(r["overlap_before_m2"], 200)
        self.assertLess(r["overlap_after_m2"], 0.01)
        self.assertFalse(r["applied_to_piece"])
        self.assertTrue(any("GNSS" in n for n in r["notes"]))

    def test_own_vertices_retreat_side_when_neighbor_bends_between_marks(self):
        # Nenhum marco dentro da vizinha: um vértice DELA entra 3 m na parcela no meio do lado leste.
        x3 = 3 / 111320
        other = {"type": "Polygon", "coordinates": [[[-51.0 + D, -D], [-51.0 + 3 * D, -D], [-51.0 + 3 * D, 2 * D],
                                                     [-51.0 + D, 2 * D], [-51.0 + D - x3, D / 2], [-51.0 + D, -D]]]}
        r = propose_correction(verts(east_in=0), other, strategy="PROPRIO", margin_m=0.1)
        self.assertGreater(r["overlap_before_m2"], 50)
        self.assertLess(r["overlap_after_m2"], 0.01)
        self.assertTrue(r["valid"])
        moved = {m["vertex"]: m for m in r["vertices"]}
        self.assertEqual(set(moved), {"X-M-0002", "X-M-0003"})
        for m in moved.values():
            self.assertEqual(m["rule"], "PROPRIO")
            self.assertAlmostEqual(m["displacement_m"], 3.1, delta=0.15)  # recuo paralelo do lado leste
            self.assertAlmostEqual(m["azimuth_deg"], 270, delta=1)

    def test_adopt_neighbor_vertex_within_tolerance(self):
        other = {"type": "Polygon", "coordinates": [[[-51.0 + D, 0.0], [-51.0 + 3 * D, 0.0], [-51.0 + 3 * D, D],
                                                     [-51.0 + D, D], [-51.0 + D, 0.0]]]}
        v = verts(east_in=1 / 111320)
        for x in v:
            x["boundary_type"] = "LA1"
        r = propose_correction(v, other, strategy="ADOTAR_VIZINHO", other_certified=True)
        self.assertEqual({m["rule"] for m in r["vertices"]}, {"ADOTAR_VIZINHO"})
        self.assertTrue(any("solidária" in n for n in r["notes"]))
        self.assertLess(r["overlap_after_m2"], 0.01)

    def test_manual_avalia_os_vertices_arrastados(self):
        w = 2.2 / 111320
        manual = {"X-M-0002": [-51.0 + D - w, 0.0], "X-M-0003": [-51.0 + D - w, D]}
        r = propose_correction(verts(), OTHER, strategy="MANUAL", manual=manual)
        self.assertEqual(sorted(m["vertex"] for m in r["vertices"]), ["X-M-0002", "X-M-0003"])
        self.assertTrue(all(m["rule"] == "MANUAL" for m in r["vertices"]))
        self.assertLess(r["overlap_after_m2"], 0.01)
        # Arrastar só um deixa sobreposição (triângulo).
        r1 = propose_correction(verts(), OTHER, strategy="MANUAL", manual={"X-M-0002": manual["X-M-0002"]})
        self.assertGreater(r1["overlap_after_m2"], 50)

    def test_manual_recusa_vertice_estranho_e_salto_grande(self):
        with self.assertRaises(ValueError):
            propose_correction(verts(), OTHER, strategy="MANUAL", manual={"Y-M-9": [-51, 0]})
        with self.assertRaises(ValueError):
            propose_correction(verts(), OTHER, strategy="MANUAL", manual={"X-M-0002": [-50.99, 0.0]})

    def test_rejects_bad_strategy(self):
        with self.assertRaises(ValueError):
            propose_correction(verts(), OTHER, strategy="MOVER_TUDO")


class ApplyCorrectionCodesTest(unittest.TestCase):
    def test_adotar_vizinho_leva_o_codigo_informado(self):
        from app.api.routes.technical_pieces import apply_overlap_correction
        other = {"type": "Polygon", "coordinates": [[[-51.0 + D, 0.0], [-51.0 + 3 * D, 0.0], [-51.0 + 3 * D, D],
                                                     [-51.0 + D, D], [-51.0 + D, 0.0]]]}
        v = verts(east_in=1 / 111320)
        for x in v:
            x["boundary_type"] = "LA1"
        parcels = [{"number": "1", "vertices": v}]
        corr = {"parcel_number": "1", "other_geometry": other, "strategy": "ADOTAR_VIZINHO",
                "adopted_codes": {"X-M-0002": "cb7-m-9921"}}
        out, result = apply_overlap_correction(parcels, corr)
        codes = [x["sigef_vertex_code"] for x in out[0]["vertices"]]
        self.assertIn("CB7-M-9921", codes)
        self.assertIn("X-M-0003", codes)  # sem código informado, mantém o próprio
        with self.assertRaises(ValueError):
            apply_overlap_correction(parcels, {**corr, "adopted_codes": {"X-M-0002": "errado"}})

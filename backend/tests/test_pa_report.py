"""Relatório de cálculo PA1: refaz a paralela a partir da peça salva."""
import unittest

from app.services.pa_offset_intersection import offset_polyline
from app.services.pa_report import build_pa_report, collect_chains
from tests._sgl_fixture import P


def _preview_point(p, s=0.02, su=0.03):
    return {"name": p["name"], "latitude": p["latitude"], "longitude": p["longitude"],
            "easting_m": None, "northing_m": None, "sigma_e_m": s, "sigma_n_m": s, "sigma_u_m": su,
            "ellipsoidal_height_reported_m": p["ellipsoidal_height_m"], "point_role": "UNCLASSIFIED",
            "sigma_source": "Relatório GNSS"}


def _snapshot(offset=5.0, chain_side="LEFT", edit=None, offsets=None):
    pts = [P("P1", 0, 0, h=10), P("P2", 100, 0, h=11), P("P3", 100, 100, h=12), P("P4", 180, 140, h=13)]
    preview = [_preview_point(p) for p in pts]
    inputs = [{"name": p["name"], "latitude": p["latitude"], "longitude": p["longitude"],
               "easting_m": None, "northing_m": None, "sigma_e_m": 0.02, "sigma_n_m": 0.02,
               "ellipsoidal_height_m": p["ellipsoidal_height_m"], "sigma_h_m": 0.03} for p in pts]
    kw = (dict(offsets_m=offsets, offset_sigmas_m=[0.05 if d else None for d in offsets]) if offsets
          else dict(offset_m=offset, offset_sigma_m=0.05))
    result = offset_polyline(inputs, method="PA1", side=chain_side, **kw,
                             utm_zone=22, hemisphere="N", sirgas2000_confirmed=True)
    calc_base = {**result, "chain_points": [p["name"] for p in pts], "generated_at": "2026-12-04T12:00:00Z"}
    calc_base.pop("vertices")
    boundary = []
    for i, v in enumerate(result["vertices"], start=1):
        boundary.append({"name": f"AMZ-V-{i:04d}", "sigef_vertex_code": f"AMZ-V-{i:04d}",
                         "latitude": v["latitude"], "longitude": v["longitude"],
                         "easting_m": v["easting_m"], "northing_m": v["northing_m"],
                         "ellipsoidal_height_m": v["height_m"], "sigma_lat_m": v["sigma_n_m"],
                         "sigma_lon_m": v["sigma_e_m"], "sigma_h_m": v["sigma_h_m"], "boundary_type": "LA1",
                         "sigef_method": "PA1", "derived_calculation": {**calc_base, "vertex": v}})
    if edit:
        boundary[0].update(edit)
    return {
        "data": {"title": "Fazenda Teste", "owner": "Fulano"},
        "professional": {"full_name": "RT Teste", "crea": "123", "incra_code": "AMZ"},
        "topcon": {"preview": {"filename": "rel.txt", "project": {"utm_zone": 22, "hemisphere": "N"},
                               "points": preview},
                   "boundary": boundary,
                   "construction": {"pa_chains": [{"points": ["P1", "P2", "P3", "P4"], "offsetSource": "MEDIDO",
                                                   "offsetSigma": "0.05"}]}},
    }


class PaReportTest(unittest.TestCase):
    def test_recomputes_same_vertices(self):
        chains = collect_chains(_snapshot())
        self.assertEqual(len(chains), 1)
        chain = chains[0]
        self.assertIsNone(chain["error"])
        self.assertEqual(chain["offset_source"], "MEDIDO")
        stored = {p["derived_calculation"]["vertex"]["support_point"]: p for p in chain["stored"]}
        for v in chain["result"]["vertices"]:
            s = stored[v["support_point"]]
            self.assertAlmostEqual(v["easting_m"], s["easting_m"], places=3)
            self.assertAlmostEqual(v["northing_m"], s["northing_m"], places=3)
        detail = chain["result"]["_detail"]
        self.assertEqual(len(detail["labels"]), len(detail["sigmas"]))
        self.assertEqual(detail["labels"][-1], "d (afastamento)")

    def test_zero_offset_point_in_report(self):
        snap = _snapshot(offsets=[5.0, 0.0, 6.0, 5.0])
        chain = collect_chains(snap)[0]
        self.assertIsNone(chain["error"])
        self.assertTrue(chain["result"]["vertices"][1]["is_support_point"])
        pdf = build_pa_report("Fazenda Teste", "abc", snap)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pdf_is_generated(self):
        pdf = build_pa_report("Fazenda Teste", "abc", _snapshot())
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 5000)

    def test_flags_vertex_edited_after_calculation(self):
        chains = collect_chains(_snapshot(edit={"ellipsoidal_height_m": 99.0}))
        self.assertIsNone(chains[0]["error"])
        pdf = build_pa_report("Fazenda Teste", "abc", _snapshot(edit={"ellipsoidal_height_m": 99.0}))
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_without_pa_vertices(self):
        with self.assertRaises(ValueError):
            build_pa_report("x", "y", {"topcon": {"boundary": [{"name": "M1"}]}})

    def test_offset_polyline_route_output_unchanged(self):
        pts = [P("A", 0, 0, s=0.02, sh=0.03), P("B", 100, 0, s=0.02, sh=0.03)]
        r = offset_polyline(pts, method="PA1", offset_m=3, side="LEFT", offset_sigma_m=0.01,
                            utm_zone=22, hemisphere="N", sirgas2000_confirmed=True)
        self.assertNotIn("_detail", r)


if __name__ == "__main__":
    unittest.main()

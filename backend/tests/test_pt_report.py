"""Memória de cálculo PT5/PT6: refaz os vértices a partir das observações gravadas na peça."""
import unittest

from app.services.field_irradiation import chain_field_vertices
from app.services.pt_report import build_pt_report, collect_field_chains
from tests._sgl_fixture import P
from tests.test_pa_report import _preview_point


def _snapshot(method="PT5", mode="ANGLE"):
    pts = [P("P1", 0, 0, h=10), P("P2", 100, 0, h=11), P("P3", 200, 20, h=12)]
    inputs = [{"name": p["name"], "latitude": p["latitude"], "longitude": p["longitude"], "easting_m": None,
               "northing_m": None, "sigma_e_m": 0.02, "sigma_n_m": 0.02,
               "ellipsoidal_height_m": p["ellipsoidal_height_m"], "sigma_h_m": 0.03} for p in pts]
    kw = dict(direction_mode=mode, directions_deg=[270, 280, 95], angle_sigma_deg=0.5) if method == "PT5" else \
        dict(second_distances_m=[60, 70, 60], second_sigmas_m=[0.05] * 3)
    dist = [20, 0, 40] if method == "PT5" else [60, 0, 50]
    result = chain_field_vertices(inputs, method=method, side="LEFT", distances_m=dist,
                                  distance_sigmas_m=[0.05, None, 0.05], utm_zone=22, hemisphere="N",
                                  sirgas2000_confirmed=True, **kw)
    calc = {**result, "chain_points": ["P1", "P2", "P3"], "generated_at": "2026-12-10T22:00:00Z"}
    calc.pop("vertices")
    boundary = []
    for i, v in enumerate(result["vertices"], start=1):
        if v["is_support_point"]:
            boundary.append({"name": v["support_point"], "sigef_vertex_code": "AMZ-P-0100", "latitude": v["latitude"],
                             "longitude": v["longitude"], "ellipsoidal_height_m": v["height_m"], "boundary_type": "LN1"})
            continue
        boundary.append({"name": f"AMZ-P-{i:04d}", "sigef_vertex_code": f"AMZ-P-{i:04d}", "latitude": v["latitude"],
                         "longitude": v["longitude"], "easting_m": v["easting_m"], "northing_m": v["northing_m"],
                         "ellipsoidal_height_m": v["height_m"], "boundary_type": "LN1", "sigef_method": method,
                         "derived_calculation": {**calc, "vertex": v}})
    return {"data": {"title": "Fazenda Teste", "owner": "Fulano"},
            "professional": {"full_name": "RT Teste", "crea": "123", "incra_code": "AMZ"},
            "topcon": {"preview": {"project": {"utm_zone": 22, "hemisphere": "N"}, "points": [_preview_point(p) for p in pts]},
                       "boundary": boundary}}


class PtReportTest(unittest.TestCase):
    def test_pt5_recomputes_and_builds(self):
        snap = _snapshot("PT5")
        chain = collect_field_chains(snap)[0]
        self.assertIsNone(chain["error"])
        stored = {p["derived_calculation"]["vertex"]["support_point"]: p for p in chain["stored"]}
        for v in chain["result"]["vertices"]:
            if v["support_point"] in stored:
                self.assertAlmostEqual(v["easting_m"], stored[v["support_point"]]["easting_m"], places=3)
        pdf = build_pt_report("Fazenda Teste", "abc", snap)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pt5_perpendicular_and_pt6(self):
        for snap in (_snapshot("PT5", "PERPENDICULAR"), _snapshot("PT6")):
            self.assertIsNone(collect_field_chains(snap)[0]["error"])
            self.assertTrue(build_pt_report("Fazenda Teste", "abc", snap).startswith(b"%PDF"))

    def test_no_chains_raises(self):
        with self.assertRaises(ValueError):
            collect_field_chains({"topcon": {"boundary": []}})


if __name__ == "__main__":
    unittest.main()

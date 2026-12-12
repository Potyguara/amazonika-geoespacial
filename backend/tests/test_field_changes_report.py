import math
import unittest

from app.services.field_changes_report import build_csv, build_field_report, collect_changes, field_action


def _v(code, lon, lat, **extra):
    return {"name": code, "sigef_vertex_code": code, "longitude": lon, "latitude": lat,
            "ellipsoidal_height_m": 10.0, "sigef_method": "PG1", **extra}


def _parcel():
    d = 0.001  # ~110 m
    return [{"number": "1", "vertices": [
        _v("CPBR-M-0001", -51.0, 0.0 + d),
        _v("CPBR-M-0002", -51.0 + d, 0.0 + d),
        _v("ABCD-M-0900", -51.0 + d, 0.0, adopted_from_certified={
            "neighbor_code": "ABCD-M-0900", "original_code": "CPBR-M-0003",
            "original": {"longitude": -51.0 + d + 0.00001, "latitude": 0.0}, "tolerance_m": 2.0}),
        _v("CPBR-V-0004", -51.0, 0.0, derived_calculation={
            "operation": "OFFSET_POLYLINE", "vertex": {"support_point": "P050"},
            "offset_adjustments": [{"point": "P050", "from": 55.0, "to": 52.0, "vertex": "CPBR-V-0004",
                                    "v_from": {"longitude": -51.0 - 0.00002, "latitude": 0.0}}]}),
    ]}]


class FieldChangesReportTest(unittest.TestCase):
    def test_collects_piece_and_plan_changes(self):
        d = 0.001
        plan = {"moves": {"CPBR-M-0002": [-51.0 + d - 0.00001, 0.0 + d]},
                "inserts": {"CPBR-M-0001": [[-51.0 + d / 2, 0.0 + d + 0.00001]]},
                "removed": [], "adopted_codes": {}}
        ch = collect_changes(_parcel(), plan, {"P050": {"longitude": -51.0005, "latitude": 0.0}})
        kinds = {it["kind"]: it for it in ch["items"]}
        self.assertEqual(set(kinds), {"NOVO", "MOVIDO", "ADOTADO_PECA", "V_AFASTADO"})
        self.assertEqual(kinds["NOVO"]["code"], "CPBR-M-0004")
        self.assertEqual(kinds["NOVO"]["between"], ("CPBR-M-0001", "CPBR-M-0002"))
        self.assertAlmostEqual(kinds["MOVIDO"]["displacement_m"], 1.113, delta=0.01)
        self.assertAlmostEqual(kinds["ADOTADO_PECA"]["displacement_m"], 1.113, delta=0.01)
        self.assertIn("ABCD-M-0900", field_action(kinds["ADOTADO_PECA"]))
        self.assertIn("52,000", field_action(kinds["V_AFASTADO"]))
        self.assertEqual(ch["zone"], "22N")
        csv = build_csv(ch).decode("utf-8-sig")
        self.assertIn("CPBR-M-0004", csv)
        self.assertIn("P050", csv)
        pdf = build_field_report("Teste", "00000000-0000-0000-0000-000000000000",
                                 {"data": {"title": "Fazenda Teste"}}, ch, plan_ready=True)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_removed_and_no_changes(self):
        parcels = [{"number": "1", "vertices": [_v(f"CPBR-M-000{i}", -51.0 + dx, dy) for i, (dx, dy) in
                                                enumerate([(0, 0), (0.001, 0), (0.001, 0.001), (0, 0.001)], 1)]}]
        ch = collect_changes(parcels, {"moves": {}, "inserts": {}, "removed": ["CPBR-M-0002"], "adopted_codes": {}})
        self.assertEqual([it["kind"] for it in ch["items"]], ["RETIRADO"])
        self.assertEqual(collect_changes(parcels, None)["items"], [])
        with self.assertRaises(ValueError):
            build_field_report("t", "x", {}, {"items": [], "rings": [], "zone": "22N"}, None)

    def test_follow_certified_changes(self):
        parcels = [{"number": "1", "vertices": [
            _v("CPBR-M-0001", -51.0, 0.0), _v("CPBR-M-0002", -50.999, 0.0),
            _v("ABCD-M-0005", -50.999, 0.001, adopted_from_certified={
                "neighbor_code": "ABCD-M-0005", "original_code": None, "inserted": True,
                "replaced": [{"code": "CPBR-M-0010", "longitude": -50.9991, "latitude": 0.0008},
                             {"code": "NOVO:CPBR-M-0002:0", "longitude": -50.9991, "latitude": 0.0009}]}),
        ]}]
        ch = collect_changes(parcels, None)
        kinds = sorted((it["kind"], it["code"]) for it in ch["items"])
        self.assertEqual(kinds, [("CERT_INCLUIDO", "ABCD-M-0005"), ("RETIRADO", "CPBR-M-0010")])
        inc = next(it for it in ch["items"] if it["kind"] == "CERT_INCLUIDO")
        self.assertIn("Não precisa ser rastreado", field_action(inc))
        ret = next(it for it in ch["items"] if it["kind"] == "RETIRADO")
        self.assertIn("parcela certificada", field_action(ret))
        self.assertTrue(build_field_report("t", "x", {}, ch, None).startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()

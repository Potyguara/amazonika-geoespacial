import unittest

from shapely.geometry import box

from app.services.adjustment_plan import apply_plan
from app.services.overlap_correction import propose_correction
from app.services.overlap_review import Feature, Layer, needs_adjustment, parcels_with_geometry, review_overlaps

D = 0.001
X, Y = -51.0, 0.0


def vertex(code, lon, lat):
    return {"name": code, "sigef_vertex_code": code, "longitude": lon, "latitude": lat, "sigef_method": "PG6",
            "boundary_type": "LA1", "confrontant": "Vizinho", "ellipsoidal_height_m": 10.0,
            "height_reference_confirmed": True, "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.02}


def piece():
    corners = [(X, Y + D), (X + D, Y + D), (X + D, Y), (X, Y)]  # horário, começando ao norte
    return [{"number": "1", "name": "Parcela 1",
             "vertices": [vertex(f"CPBR-M-{568 + k}", lo, la) for k, (lo, la) in enumerate(corners)]}]


def layer(role, *features):
    return Layer(role=role, source_name=role, status="CONSULTADO", reference_date="2026-11-01", features=list(features))


class AdjustmentPlanTests(unittest.TestCase):
    """Caso tipo Retiro del Solo: duas parcelas SIGEF sobrepostas + faixa fora da gleba entre vértices."""

    def bases(self):
        strip = box(X + 0.9 * D, Y + 0.3 * D, X + 1.2 * D, Y + 0.6 * D)
        gleba = Feature("G1", "Gleba", box(-51.01, -0.01, -50.99, 0.01).difference(strip))
        north = Feature("S1", "Vizinha Norte", box(X - D, Y + 0.98 * D, X + 2 * D, Y + 2 * D), {"parcel_code": "a"})
        west = Feature("S2", "Vizinha Oeste", box(X - D, Y - D, X + 0.03 * D, Y + 2 * D), {"parcel_code": "b"})
        return [layer("SIGEF_CERTIFIED", north, west), layer("GLEBA", gleba), layer("SPU"), layer("SIGEF_VERTEX")]

    def review(self, parcels):
        return review_overlaps(parcels_with_geometry(parcels), self.bases())

    def test_all_adjustments_together_release_the_simulation(self):
        parcels = piece()
        first = self.review(parcels)
        pending = [i for i in first["items"] if needs_adjustment(i)]
        self.assertEqual(sorted(i["category"] for i in pending), ["GLEBA", "SIGEF_CERTIFIED", "SIGEF_CERTIFIED"])
        plan = {"moves": {}, "inserts": {}, "removed": [], "adopted_codes": {}}
        verts = parcels[0]["vertices"]
        # Um ajuste por vez, sempre sobre o resultado do plano até ali (vértice 568 está nas duas vizinhas).
        for item in sorted(pending, key=lambda i: i["category"], reverse=True):
            current, _ = apply_plan(parcels, plan) if (plan["moves"] or plan["inserts"]) else (parcels, None)
            cur = current[0]["vertices"]
            strategy = "RECORTAR" if item.get("gleba_outside") else "PROPRIO"
            fix = propose_correction(cur, item["other_geometry"], strategy=strategy, margin_m=0.1)
            self.assertTrue(fix["valid"])
            for m in fix["vertices"]:
                plan["moves"][m["vertex"]] = [m["proposed"]["longitude"], m["proposed"]["latitude"]]
            for n in fix.get("inserted", []):
                plan["inserts"].setdefault(n["after"], []).append([n["longitude"], n["latitude"]])
        self.assertIn("CPBR-M-568", plan["moves"])
        result, summary = apply_plan(parcels, plan)
        self.assertEqual(len(summary["inserted"]), 4)
        self.assertEqual([n["vertex"] for n in summary["inserted"]], [f"CPBR-M-{572 + k}" for k in range(4)])
        new = [v for v in result[0]["vertices"] if v.get("adjustment_new")]
        self.assertTrue(all(v["sigef_method"] == "PG6" and v["confrontant"] == "Vizinho" for v in new))
        self.assertNotIn("geometry", result[0])
        after = self.review(result)
        self.assertEqual([i["message"] for i in after["items"] if needs_adjustment(i)], [])
        # Ordem da ODS: começa no mais ao norte.
        lats = [v["latitude"] for v in result[0]["vertices"]]
        self.assertEqual(lats.index(max(lats)), 0)
        self.assertEqual(verts[0]["longitude"], X)  # a peça original não muda

    def test_plan_rejects_unknown_vertex_and_big_shift(self):
        with self.assertRaises(ValueError):
            apply_plan(piece(), {"moves": {"XX-M-1": [X, Y]}})
        with self.assertRaises(ValueError):
            apply_plan(piece(), {"moves": {"CPBR-M-568": [X + 0.01, Y + D]}})
        with self.assertRaises(ValueError):
            apply_plan(piece(), {})

    def test_removed_vertex(self):
        parcels = piece()
        parcels[0]["vertices"].insert(1, vertex("CPBR-M-580", X + D / 2, Y + D))
        out, summary = apply_plan(parcels, {"removed": ["CPBR-M-580"]})
        self.assertEqual(len(out[0]["vertices"]), 4)
        self.assertEqual(summary["removed"], ["CPBR-M-580"])


if __name__ == "__main__":
    unittest.main()


class PlanOpensNewOverlapTests(unittest.TestCase):
    def test_adjustment_that_enters_another_parcel_is_reported(self):
        east = Feature("S3", "Vizinha Leste", box(X + 1.02 * D, Y, X + 2 * D, Y + D), {"parcel_code": "c"})
        bases = [layer("SIGEF_CERTIFIED", east), layer("GLEBA", Feature("G", "G", box(-51.01, -0.01, -50.99, 0.01))),
                 layer("SPU"), layer("SIGEF_VERTEX")]
        before = review_overlaps(parcels_with_geometry(piece()), bases)
        self.assertFalse(any(needs_adjustment(i) for i in before["items"]))
        # Ajuste de outra sobreposição empurra o vértice 569 para dentro da vizinha leste.
        moved, _ = apply_plan(piece(), {"moves": {"CPBR-M-569": [X + 1.1 * D, Y + D]}})
        after = review_overlaps(parcels_with_geometry(moved), bases)
        fresh = [i for i in after["items"] if needs_adjustment(i)]
        self.assertEqual([i["feature"]["id"] for i in fresh], ["S3"])

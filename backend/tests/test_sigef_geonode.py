import json
import unittest

from app.services.sigef_geonode import LIMIT, fetch_bbox, tiles


def payload(n, total=None):
    feats = [{"type": "Feature", "id": f"sigef_geo.{i}",
              "geometry": {"type": "Point", "coordinates": [-51.0, 0.0]},
              "properties": {"status": "CERTIFICADA", "parcela_codigo": f"p{i}", "rt": "Fulano"}}
             for i in range(n)]
    body = {"type": "FeatureCollection", "features": feats}
    if total is not None:
        body["totalFeatures"] = total
    return json.dumps(body).encode()


class SigefGeonodeTests(unittest.TestCase):
    def test_tiles_split_and_cap(self):
        self.assertEqual(len(tiles((-51.0, 0.0, -50.95, 0.05))), 1)
        self.assertEqual(len(tiles((-51.0, 0.0, -50.75, 0.15))), 6)
        with self.assertRaises(ValueError):
            tiles((-52.0, 0.0, -51.0, 1.0))

    def test_merges_tiles_and_drops_rt(self):
        calls = []
        def http(url):
            calls.append(url)
            return payload(2)
        result = fetch_bbox("ap", (-51.0, 0.0, -50.85, 0.05), http)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result), 2)          # mesmo id nos dois blocos
        self.assertNotIn("rt", result[0]["properties"])
        self.assertIn("uf_id%3D16", calls[0])

    def test_truncated_or_bad_uf_raise(self):
        with self.assertRaisesRegex(ValueError, "truncada"):
            fetch_bbox("ap", (-51.0, 0.0, -50.95, 0.05), lambda url: payload(LIMIT))
        with self.assertRaisesRegex(ValueError, "truncada"):
            fetch_bbox("ap", (-51.0, 0.0, -50.95, 0.05), lambda url: payload(3, total=500))
        with self.assertRaisesRegex(ValueError, "UF"):
            fetch_bbox("", (-51.0, 0.0, -50.95, 0.05), lambda url: payload(1))


if __name__ == "__main__":
    unittest.main()

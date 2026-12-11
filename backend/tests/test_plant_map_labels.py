"""Rótulos da planta: todos os lados com azimute/distância, sem sobreposição."""
import io
import math
import unittest

from reportlab.pdfgen import canvas

from app.services.plant_map_labels import (
    MapLabeler, label_parcel, legible_angle, short_vertex_name, _chains,
)


class PlantMapLabelsTest(unittest.TestCase):
    def test_text_never_upside_down(self):
        for a in range(-360, 361, 5):
            r = legible_angle(a)
            self.assertTrue(-90 < r <= 90, (a, r))

    def test_short_vertex_name(self):
        self.assertEqual(short_vertex_name("CPBR-P-044"), "P-044")
        self.assertEqual(short_vertex_name("WGFG-M-00009"), "M-00009")
        self.assertEqual(short_vertex_name("PONTO 1"), "PONTO 1")

    def test_chains_wrap_around(self):
        names = ["A", "B", "B", "C", "A"]
        chains = _chains(names)
        self.assertIn([4, 0], chains)
        self.assertIn([1, 2], chains)

    def test_every_side_gets_azimuth_and_distance_without_overlap(self):
        # Polígono com um trecho de lados curtos (como P-041..P-046 da Raquel).
        coords = [(100, 100), (500, 120), (520, 300), (522, 318), (526, 333),
                  (531, 345), (537, 356), (540, 480), (110, 470)]
        n = len(coords)
        names = [f"CPBR-P-{40+i:03d}" for i in range(n)]
        segs = [{"azimuth": 90.0 + i, "distance": 100.0 + i} for i in range(n)]
        conf = ["Ramal"] * 4 + ["Córrego"] * 3 + ["Vizinho"] * 2
        pdf = canvas.Canvas(io.BytesIO(), pagesize=(700, 600))
        lab = MapLabeler((20, 20, 660, 560), font="Helvetica-Bold")
        label_parcel(pdf, lab, coords, names, segs, conf,
                     azimuth_text=lambda s: f"{s['azimuth']:.0f}°",
                     distance_text=lambda s: f"{s['distance']:.2f} m")
        self.assertEqual(lab.skipped_segments, 0)
        shapes = lab.labels
        self.assertGreaterEqual(len(shapes), 2 * n)
        for i, a in enumerate(shapes):
            for b in shapes[i+1:]:
                self.assertLess(a.intersection(b).area, 0.01)


if __name__ == "__main__":
    unittest.main()

import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import geopandas as gpd

from app.services.geospatial_export import export_polygon
from app.services.parcel_selection_export import export_parcels

SQUARE_XYZ = {"type": "Polygon", "coordinates": [[
    [-51.0, 0.1, 12.5], [-51.0, 0.2, 12.5], [-50.9, 0.2, 12.5], [-50.9, 0.1, 12.5], [-51.0, 0.1, 12.5],
]]}
MULTI = {"type": "MultiPolygon", "coordinates": [
    [[[-50.0, 0.0], [-50.0, 0.01], [-49.99, 0.01], [-50.0, 0.0]]],
    [[[-49.9, 0.0], [-49.9, 0.01], [-49.89, 0.01], [-49.9, 0.0]]],
]}


def _parcels():
    return [
        {"name": "Parcela SIGEF", "layer": "SIGEF — Público", "geometry": SQUARE_XYZ,
         "properties": {"parcela_codigo": "abc-123", "nome_area": "Fazenda Ação"}},
        {"name": "Lote 7", "layer": "Lotes Assentamentos Amapá", "geometry": MULTI,
         "properties": {"lote": 7, "parcela_codigo_secundario": "x"}},
    ]


class ExportSelectedParcelsTests(unittest.TestCase):
    def test_individual_export_accepts_xyz(self):
        # Antes: "too many values to unpack (expected 2)" com vértices com altitude.
        for fmt in ("txt", "kml", "shp"):
            with self.subTest(fmt=fmt):
                data, _, _ = export_polygon(geometry=SQUARE_XYZ, filename="Poligono 1", format=fmt)
                self.assertTrue(data)

    def test_kml_contains_every_parcel_with_attributes(self):
        data, name, media = export_parcels(parcels=_parcels(), filename="Seleção", format="kml")
        text = data.decode("utf-8")
        self.assertTrue(name.endswith(".kml") and "kml" in media)
        self.assertEqual(text.count("<Placemark>"), 2)
        self.assertIn("<MultiGeometry>", text)
        self.assertIn("Fazenda Ação", text)
        self.assertIn("abc-123", text)

    def test_shapefile_zip_contains_every_parcel(self):
        data, name, _ = export_parcels(parcels=_parcels(), filename="Seleção", format="shp")
        self.assertTrue(name.endswith(".zip"))
        archive = zipfile.ZipFile(io.BytesIO(data))
        self.assertLessEqual({"parcelas.shp", "parcelas.dbf", "parcelas.shx", "parcelas.prj", "atributos.csv"},
                             set(archive.namelist()))
        with tempfile.TemporaryDirectory() as tmp:
            archive.extractall(tmp)
            frame = gpd.read_file(Path(tmp) / "parcelas.shp")
        self.assertEqual(len(frame), 2)
        self.assertEqual(list(frame["NOME"]), ["Parcela SIGEF", "Lote 7"])
        self.assertEqual(frame.loc[0, "NOME_AREA"], "Fazenda Ação")
        # Campos truncados a 10 caracteres continuam únicos.
        self.assertIn("PARCELA_CO", frame.columns)
        self.assertIn("PARCELA_C1", frame.columns)
        self.assertGreater(frame.loc[0, "AREA_HA"], 0)

    def test_rejects_non_polygon(self):
        with self.assertRaises(ValueError):
            export_parcels(parcels=[{"name": "p", "geometry": {"type": "Point", "coordinates": [0, 0]}}],
                           filename="x", format="kml")


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
import zipfile
from pathlib import Path

import geopandas as gpd
from shapely.geometry import box

from app.services.importer import read_vector_zip


def write_zip(folder: Path, layers: dict[str, gpd.GeoDataFrame], *, drop_prj=False, drop=()) -> Path:
    shp_dir = folder / "shp"
    shp_dir.mkdir()
    for name, frame in layers.items():
        frame.to_file(shp_dir / f"{name}.shp", encoding="ISO-8859-1")
    archive = folder / "base.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for item in shp_dir.iterdir():
            if drop_prj and item.suffix.lower() == ".prj":
                continue
            if item.suffix.lower() in drop:
                continue
            z.write(item, f"pasta/{item.name}")
    return archive


def glebas(crs="EPSG:4674"):
    return gpd.GeoDataFrame({"nome_gleba": ["GLEBA AÇAÍ", "GLEBA MATAPI"]},
                            geometry=[box(-51.0, 0.0, -50.9, 0.1), box(-50.9, 0.0, -50.8, 0.1)], crs=crs)


class VectorZipImportTests(unittest.TestCase):
    def test_reads_single_shapefile_with_accents(self):
        with tempfile.TemporaryDirectory() as tmp:
            frame = read_vector_zip(write_zip(Path(tmp), {"glebas": glebas()}))
            self.assertEqual(len(frame), 2)
            self.assertIn("GLEBA AÇAÍ", list(frame["nome_gleba"]))
            self.assertEqual(frame.crs.to_epsg(), 4674)

    def test_missing_prj_requires_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = write_zip(Path(tmp), {"glebas": glebas()}, drop_prj=True)
            with self.assertRaisesRegex(ValueError, "prj"):
                read_vector_zip(archive)
            frame = read_vector_zip(archive, assume_crs="EPSG:4674", encoding="ISO-8859-1")
            self.assertEqual(frame.crs.to_epsg(), 4674)
            self.assertIn("GLEBA AÇAÍ", list(frame["nome_gleba"]))

    def test_multiple_layers_need_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = write_zip(Path(tmp), {"glebas": glebas(), "outra": glebas()})
            with self.assertRaisesRegex(ValueError, "várias camadas"):
                read_vector_zip(archive)
            self.assertEqual(len(read_vector_zip(archive, layer_name="glebas.shp")), 2)

    def test_incomplete_and_invalid_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = write_zip(Path(tmp), {"glebas": glebas()}, drop=(".dbf",))
            with self.assertRaisesRegex(ValueError, "incompleto"):
                read_vector_zip(archive)
        with tempfile.TemporaryDirectory() as tmp:
            archive = write_zip(Path(tmp), {"glebas": glebas()})
            with self.assertRaisesRegex(ValueError, "não suportad"):
                read_vector_zip(archive, assume_crs="EPSG:9999")

    def test_utf8_dbf_without_cpg_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shp_dir = folder / "shp"
            shp_dir.mkdir()
            frame = gpd.GeoDataFrame({"nome_area": ["Igarapé Da Serra", "RIO MAZAGÃO"]},
                                     geometry=[box(-51.0, 0.0, -50.9, 0.1), box(-50.9, 0.0, -50.8, 0.1)],
                                     crs="EPSG:4674")
            frame.to_file(shp_dir / "spu.shp", encoding="UTF-8")
            archive = folder / "spu.zip"
            with zipfile.ZipFile(archive, "w") as z:
                for item in shp_dir.iterdir():
                    if item.suffix.lower() != ".cpg":
                        z.write(item, item.name)
            names = list(read_vector_zip(archive)["nome_area"])
            self.assertEqual(names, ["Igarapé Da Serra", "RIO MAZAGÃO"])
        # Latin-1 sem .cpg continua lido como Latin-1.
        with tempfile.TemporaryDirectory() as tmp:
            archive = write_zip(Path(tmp), {"glebas": glebas()}, drop=(".cpg",))
            self.assertIn("GLEBA AÇAÍ", list(read_vector_zip(archive)["nome_gleba"]))


if __name__ == "__main__":
    unittest.main()

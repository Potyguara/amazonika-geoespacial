"""Cálculo analítico da área, relatório de vértices M/P/V e separação planta/memorial."""
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter

from app.api.routes import tools
from app.services.area_vertices_report import (
    _municipality, build_area_report, build_vertices_report, vertex_type,
)
from app.services.joint_pdf_parts import extract_part
from app.services.plant_memorial_v2 import _azimuth_dms, prepare_parcels


def dms(d, m, s):
    return d + m / 60 + s / 3600


# Poligonal com resultados conhecidos (calculados em outro programa topográfico).
LATS = [dms(0, 24, 31.025), dms(0, 23, 59.663), dms(0, 23, 54.536), dms(0, 23, 52.577)]
LONS = [-dms(50, 52, 28.415), -dms(50, 51, 58.926), -dms(50, 52, 6.271), -dms(50, 52, 13.282)]
RT = {"full_name": "Responsável Teste", "profession": "Engenheiro", "crea": "123", "visto": "AP 9",
      "specialization": "Mestre; Especialista", "incra_code": "ABCD", "art": "AP1", "cpf": "0", "rg": "1"}


def raw(names=("ABCD-M-0001", "ABCD-P-0002", "ABCD-V-0003", "ABCD-M-0004"), heights=(-17.76, -20.24, -20.06, -20.95)):
    ring = [[x, y] for x, y in zip(LONS, LATS)]
    return {"name": "Gleba", "geometry": {"type": "Polygon", "coordinates": [ring + ring[:1]]},
            "vertex_names": list(names), "confrontants": ["FULANO", "TERRAS", "TERRAS", "BELTRANO"],
            "altitudes_m": list(heights)}


def text(pdf):
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)


class AreaReportTest(unittest.TestCase):
    def test_matches_reference_values(self):
        out = text(build_area_report(prepare_parcels([raw()]), title="Imóvel Teste",
                                     municipality="Macapá-AP", professional=RT))
        for expected in ("MACAPÁ - AP", "00°24'31.025\"", "-50°52'28.415\"", "-17.76",
                         "136°34'18\"", "235°15'49\"", "254°29'16\"", "338°23'05\"",
                         "1326.41 m", "276.37 m", "224.98 m", "1270.26 m",
                         "3.098,02 m", "32,3269 ha", "ART: AP1", "CREA: 123 VISTO AP 9", "ESPECIALISTA"):
            self.assertIn(expected, out)
        self.assertNotIn("Métrica", out)

    def test_missing_height_is_refused(self):
        with self.assertRaisesRegex(ValueError, "ABCD-P-0002"):
            build_area_report(prepare_parcels([raw(heights=(1, None, 2, 3))]), title="X",
                              municipality=None, professional=RT)

    def test_azimuth_seconds(self):
        self.assertEqual([_azimuth_dms(v) for v in (0, 359.99999, 9.5, 59.9999999)],
                         ["00°00'00\"", "00°00'00\"", "09°30'00\"", "60°00'00\""])

    def test_municipality(self):
        self.assertEqual(_municipality("Macapá-AP; Porto Grande-AP"), "MACAPÁ - AP / PORTO GRANDE - AP")
        self.assertEqual(_municipality(None), "NÃO INFORMADO")


class VerticesReportTest(unittest.TestCase):
    def test_groups_and_missing_sigma(self):
        parcels = prepare_parcels([raw(), raw()])  # vértices comuns saem uma vez só
        sigmas = [[(.051, .06, .02), (None, None, None), (.03, .04, .01), (.01, .01, .01)]] * 2
        out = text(build_vertices_report(parcels, sigmas, title="Imóvel", professional=RT))
        for heading in ("Vértices M", "Vértices P", "Vértices V", "0,05", "-17,76", "—"):
            self.assertIn(heading, out)
        self.assertEqual(out.count("ABCD-M-0001"), 1)
        self.assertNotIn("sem código", out)

    def test_vertex_type(self):
        self.assertEqual([vertex_type(n) for n in ("ABCD-M-0001", "ABCD-p-12", "AB1C-V-0003", "P01-V02", "V01")],
                         ["M", "P", "V", "", ""])

    def test_long_list_paginates(self):
        import math
        ring = [[-51 + .01 * math.cos(-i * math.tau / 300), .03 + .01 * math.sin(-i * math.tau / 300)] for i in range(300)]
        item = {**raw(), "geometry": {"type": "Polygon", "coordinates": [ring + ring[:1]]},
                "vertex_names": [f"ABCD-P-{i:04d}" for i in range(300)], "confrontants": ["NOME LONGO " * 12] * 300,
                "altitudes_m": [10.0] * 300}
        parcels = prepare_parcels([item])
        for pdf in (build_vertices_report(parcels, [[(None,) * 3] * 300], title="X", professional=RT),
                    build_area_report(parcels, title="X", municipality="A-AP", professional=RT)):
            self.assertGreater(len(PdfReader(BytesIO(pdf)).pages), 3)


class RoutesTest(unittest.TestCase):
    user = SimpleNamespace(id=uuid4(), full_name="RT", professional_profile_json=RT, roles=[])

    def payload(self, **extra):
        parcel = {**raw(), "sigmas_e_m": [.01] * 4, "sigmas_n_m": [.01] * 4, "sigmas_h_m": [.02] * 4, **extra}
        return tools.MemorialRequest(title="Imóvel", parcels=[parcel], layout_template="classic_lateral",
                                     paper_format="A3", plant_elements={"situation": False},
                                     property_metadata={"municipality": "Macapá-AP"})

    def test_reports(self):
        self.assertIn("MACAPÁ - AP", text(tools.area_report_pdf(self.payload(), self.user).body))
        self.assertIn("0,02", text(tools.vertices_report_pdf(self.payload(), self.user).body))
        with self.assertRaises(HTTPException) as caught:
            tools.vertices_report_pdf(self.payload(sigmas_h_m=[.1]), self.user)
        self.assertEqual(caught.exception.status_code, 422)

    def test_plant_and_memorial_split(self):
        for template in ("classic_lateral", "cartographic_frame", "modern_lateral", "lateral"):
            with self.subTest(template), tempfile.TemporaryDirectory() as folder, \
                    patch.object(tools, "_generated_documents_dir", return_value=Path(folder)):
                payload = self.payload()
                payload.layout_template = template
                response = tools.plant_memorial_pdf(payload, self.user)
                document_id = response.headers["X-Document-Id"]
                from uuid import UUID
                full, plant, memorial = (
                    PdfReader(BytesIO(tools.download_saved_document(UUID(document_id), part, self.user).body))
                    for part in (None, "planta", "memorial"))
                self.assertEqual(len(full.pages), len(plant.pages) + len(memorial.pages))
                self.assertGreater(plant.pages[0].mediabox.width, 1000)
                self.assertTrue(all(round(p.mediabox.width) == 595 for p in memorial.pages))
                self.assertIn("MEMORIAL", memorial.pages[0].extract_text().upper())
                self.assertIn("136°34'18\"", "".join(p.extract_text() for p in memorial.pages))
                # Documento antigo, sem plant_pages no cadastro: mesma separação pelo texto.
                meta = next(Path(folder).glob("*.json"))
                saved = json.loads(meta.read_text())
                saved.pop("plant_pages")
                meta.write_text(json.dumps(saved))
                old = tools.download_saved_document(UUID(document_id), "planta", self.user).body
                self.assertEqual(len(PdfReader(BytesIO(old)).pages), len(plant.pages))

    def test_unsplittable(self):
        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        out = BytesIO()
        writer.write(out)
        with self.assertRaises(ValueError):
            extract_part(out.getvalue(), "planta")


if __name__ == "__main__":
    unittest.main()

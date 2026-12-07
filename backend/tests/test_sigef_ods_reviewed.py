"""Integração exportação ODS com o modelo SIGEF real instalado no repositório."""
import io
import unittest
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from app.services.sigef_ods_reviewed import build_reviewed_sigef_ods
from app.services.technical_import import parse_sigef_ods
from app.services.sigef_ods import _template_path, TABLE


def vertex(name, lon, lat):
    return {
        "name": name,
        "point_role": "BOUNDARY",
        "sigef_vertex_code": name,
        "longitude": lon, "latitude": lat,
        "ellipsoidal_height_m": -2.1,
        "height_reference_confirmed": True,
        "sigma_hz_m": 0.018,
        "sigma_lon_m": 0.01, "sigma_lat_m": 0.01, "sigma_h_m": 0.025,
        "sigef_method": "PG1", "boundary_type": "LA6",
        "confrontant": "CONFRONTANTE INFORMADO",
        "confrontant_cns": "", "confrontant_registration": "",
    }


def payload():
    return {
        "identification": {
            "holder_name": "TITULAR TESTE",
            "holder_document": "12345678901",
            "property_name": "FAZENDA TESTE",
            "situation": "Área não Titulada",
            "municipalities": ["Macapá-AP", "Santana-AP"],
        },
        "parcels": [
            {"number": "1", "name": "LOTE A", "vertices": [
                vertex("TEST-M-0001", -51.4, 0.4),
                vertex("TEST-M-0002", -51.39, 0.39),
                vertex("TEST-M-0003", -51.41, 0.39),
            ]},
            {"number": "2", "name": "LOTE B", "vertices": [
                vertex("TEST-M-0004", -51.38, 0.4),
                vertex("TEST-M-0005", -51.37, 0.39),
                vertex("TEST-M-0006", -51.39, 0.39),
            ]},
        ],
        "neighbors": [],
    }


class ReviewedSigefOdsTests(unittest.TestCase):
    def test_multi_sheet_roundtrip(self):
        if not _template_path().is_file():
            self.skipTest("Modelo SIGEF não está disponível.")
        blob = build_reviewed_sigef_ods(payload())
        with ZipFile(io.BytesIO(blob)) as z:
            self.assertEqual(z.namelist()[0], "mimetype")
            self.assertEqual(z.getinfo("mimetype").compress_type, 0)
            root = ET.fromstring(z.read("content.xml"))
            names = [
                t.get(TABLE + "name") for t in root.iter(TABLE + "table")
            ]
            self.assertIn("identificacao", names)
            self.assertIn("perimetro_1", names)
            self.assertIn("perimetro_2", names)
            # Modelo ODS oficial pode repetir a linha modelo N vezes:
            # cada vertice exportado deve representar uma unica linha.
            for name in ("perimetro_1", "perimetro_2"):
                tab = next(t for t in root.iter(TABLE + "table")
                           if t.get(TABLE + "name") == name)
                vertex_rows = tab.findall(TABLE + "table-row")[11:14]
                self.assertEqual(len(vertex_rows), 3)
                for row in vertex_rows:
                    self.assertNotIn(TABLE + "number-rows-repeated", row.attrib)
        parsed = parse_sigef_ods(blob)
        self.assertEqual(len(parsed["features"]), 2)
        self.assertEqual(parsed["vertex_count"], 6)
        self.assertEqual(parsed["features"][0]["properties"]["vertexNames"][0], "TEST-M-0001")
        self.assertEqual(parsed["features"][1]["properties"]["vertexNames"][0], "TEST-M-0004")
        self.assertAlmostEqual(
            parsed["features"][0]["properties"]["sigef_vertex_details"][0]["altitude_m"],
            -2.1,
        )

    def test_blocks_unconfirmed_height_reference(self):
        case = payload()
        case["parcels"][0]["vertices"][0]["height_reference_confirmed"] = False
        with self.assertRaisesRegex(ValueError, "referencial elipsoidal"):
            build_reviewed_sigef_ods(case)

    def test_blocks_missing_height_and_sigma(self):
        case = payload()
        case["parcels"][0]["vertices"][0]["sigma_lon_m"] = None
        with self.assertRaisesRegex(ValueError, "Sigmas individuais ausentes|sigma longitude"):
            build_reviewed_sigef_ods(case)

    def test_blocks_ps4_even_with_filled_h_if_accuracy_not_verified(self):
        case = payload()
        vertex_v = case["parcels"][0]["vertices"][0]
        vertex_v["sigef_vertex_code"] = "TEST-V-0001"
        vertex_v["sigef_method"] = "PS4"
        vertex_v["boundary_type"] = "LN1"
        vertex_v["derived_calculation"] = {
            "method": "PS4", "accuracy_verified": False,
        }
        with self.assertRaisesRegex(ValueError, "acurácia horizontal"):
            build_reviewed_sigef_ods(case)

    def ps1_case(self):
        case = payload()
        v = case["parcels"][0]["vertices"][1]
        v.update(sigef_vertex_code="TEST-V-0001", name="TEST-V-0001",
                 sigef_method="PS1", sigma_lon_m=.1, sigma_lat_m=.2, sigma_h_m=.3,
                 derived_calculation={"method": "PS1", "accuracy_verified": True})
        from copy import deepcopy
        return case, deepcopy(v)

    def test_ps1_rejects_client_approval(self):
        case, v = self.ps1_case()
        with self.assertRaisesRegex(ValueError, "PS1 sem aprovação"):
            build_reviewed_sigef_ods(case)

    def test_ps1_approved_exports(self):
        case, v = self.ps1_case()
        blob = build_reviewed_sigef_ods(case, approved_ps1_vertices=[v])
        parsed = parse_sigef_ods(blob)
        self.assertIn("TEST-V-0001", parsed["features"][0]["properties"]["vertexNames"])

    def test_ps1_changed_sigma_rejected(self):
        case, v = self.ps1_case()
        case["parcels"][0]["vertices"][1]["sigma_lon_m"] = .01
        with self.assertRaisesRegex(ValueError, "PS1 sem aprovação"):
            build_reviewed_sigef_ods(case, approved_ps1_vertices=[v])

    def test_pb1_requires_server_approval_and_exact_values(self):
        case, approved = self.ps1_case()
        v = case["parcels"][0]["vertices"][1]
        v["sigef_method"] = "PB1"
        approved["sigef_method"] = "PB1"
        with self.assertRaisesRegex(ValueError, "PB1 sem aprovação"):
            build_reviewed_sigef_ods(case)
        blob = build_reviewed_sigef_ods(case, approved_pb1_vertices=[approved])
        self.assertIn("TEST-V-0001", parse_sigef_ods(blob)["features"][0]["properties"]["vertexNames"])
        v["sigma_h_m"] = .31
        with self.assertRaisesRegex(ValueError, "PB1 sem aprovação"):
            build_reviewed_sigef_ods(case, approved_pb1_vertices=[approved])

    def test_blocks_internal_overlap(self):
        case = payload()
        case["parcels"][1]["vertices"] = [
            vertex("TEST-M-0004", -51.4, 0.4),
            vertex("TEST-M-0005", -51.39, 0.39),
            vertex("TEST-M-0006", -51.41, 0.39),
        ]
        with self.assertRaisesRegex(ValueError, "sobrepõem"):
            build_reviewed_sigef_ods(case)


if __name__ == "__main__":
    unittest.main()


class SigefValidatorCompatibilityTests(unittest.TestCase):
    """O validador do SIGEF (macros LibreOffice) e o SIGEF exigem o formato do modelo."""

    def setUp(self):
        case = payload()
        case["parcels"] = case["parcels"][:1]
        self.content = ZipFile(io.BytesIO(build_reviewed_sigef_ods(case))).read("content.xml").decode("utf-8")
        self.root = ET.fromstring(self.content)

    def test_mantem_declaracoes_e_prefixos_do_modelo(self):
        head = self.content[:self.content.index(">", self.content.index("<office:document-content")) + 1]
        for prefix in ("ooo", "form", "draw", "of", "dom"):
            self.assertIn(f"xmlns:{prefix}=", head)
        # Valores como "ooo:com.sun.star.form.component.Form" precisam do prefixo declarado.
        self.assertIn('form:control-implementation="ooo:', self.content)
        self.assertNotRegex(self.content, r"<ns\d+:")

    def test_identificacao_sem_texto_vazio_e_municipios_a_partir_de_b17(self):
        from app.services.sigef_ods import _sheet, _expand_row_cells
        office = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
        rows = _sheet(self.root, "identificacao").findall(TABLE + "table-row")
        for line in (13, 14, 15):  # SNCR, CNS e matrícula não informados
            cell = _expand_row_cells(rows[line - 1])[1]
            self.assertIsNone(cell.get(office + "value-type"), f"linha {line}")
        cells = _expand_row_cells(rows[16])
        texts = ["".join(c.itertext()) for c in cells[:4]]
        self.assertEqual(texts[:3], ["Macapá-AP", "Macapá-AP", "Santana-AP"])
        self.assertEqual(texts[3], "")
        self.assertIsNone(cells[3].get(office + "value-type"))


class SimulatedPrecisionTests(unittest.TestCase):
    def test_ignore_precision_only_skips_sigma_limit(self):
        if not _template_path().is_file():
            self.skipTest("Modelo SIGEF não está disponível.")
        case = payload()
        case["parcels"][0]["vertices"][1].update(sigma_lat_m=0.483, sigma_lon_m=0.205)
        with self.assertRaises(ValueError) as raised:
            build_reviewed_sigef_ods(case)
        self.assertIn("acima do padrão", str(raised.exception))
        ignored = []
        blob = build_reviewed_sigef_ods(case, ignore_precision=True, ignored=ignored)
        self.assertTrue(blob)
        self.assertEqual(len(ignored), 1)
        self.assertIn("TEST-M-0002", ignored[0])
        # Outras pendências continuam travando.
        case["parcels"][0]["vertices"][2]["confrontant"] = ""
        with self.assertRaises(ValueError):
            build_reviewed_sigef_ods(case, ignore_precision=True)

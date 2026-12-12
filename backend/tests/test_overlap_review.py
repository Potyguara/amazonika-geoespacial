import unittest

from shapely.geometry import Point, box

from app.services.overlap_review import (
    BLOCKS, INFO, SEVERE, UNVERIFIED, Feature, Layer, needs_adjustment, review_overlaps, role_for,
    vertex_tolerance_m,
)
from app.services.overlap_correction import propose_correction

# ~111 m por 0,001 grau perto do equador (Amapá).
D = 0.001


def parcel(number="1", x0=-51.0, y0=0.0, size=D, vertices=None):
    geom = box(x0, y0, x0 + size, y0 + size)
    return {"number": number, "geometry": geom.__geo_interface__, "vertices": vertices or []}


def layer(role, *features, status="CONSULTADO", name=None):
    return Layer(role=role, source_name=name or role, status=status, reference_date="2026-11-01",
                 features=list(features))


def full_bases(*extra):
    """Todas as bases obrigatórias presentes e vazias, mais as camadas indicadas."""
    roles = {l.role for l in extra}
    base = [layer(r) for r in ("SIGEF_CERTIFIED", "GLEBA", "SPU", "SIGEF_VERTEX") if r not in roles]
    return base + list(extra)


def gleba_covering():
    return Feature("G1", "Gleba Matapi", box(-51.01, -0.01, -50.99, 0.01))


class OverlapReviewTests(unittest.TestCase):
    def severities(self, result, category=None):
        return [i["severity"] for i in result["items"] if category is None or i["category"] == category]

    def test_clean_parcel_inside_gleba(self):
        result = review_overlaps([parcel()], full_bases(layer("GLEBA", gleba_covering())))
        self.assertEqual(result["status"], "SEM_PENDENCIAS")
        self.assertFalse(result["blocks_final_ods"])
        self.assertEqual(self.severities(result, "GLEBA"), [INFO])

    def test_sigef_overlap_blocks(self):
        neighbor = Feature("P-123", "Fazenda Vizinha", box(-51.0 + D / 2, 0.0, -51.0 + 2 * D, D))
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", neighbor),
                                                        layer("GLEBA", gleba_covering())))
        self.assertEqual(result["status"], "BLOQUEADO")
        self.assertTrue(result["blocks_final_ods"])
        item = [i for i in result["items"] if i["category"] == "SIGEF_CERTIFIED"][0]
        self.assertEqual(item["severity"], BLOCKS)
        self.assertAlmostEqual(item["overlap_percent"], 50.0, delta=0.5)
        self.assertEqual(item["feature"]["id"], "P-123")

    def test_sigef_neighbor_near_without_touching_is_info(self):
        gap = 2 / 111320  # ~2 m
        neighbor = Feature("P-9", "Vizinho", box(-51.0 + D + gap, 0.0, -51.0 + 2 * D, D))
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", neighbor),
                                                        layer("GLEBA", gleba_covering())), near_m=3)
        item = [i for i in result["items"] if i["category"] == "SIGEF_CERTIFIED"][0]
        self.assertEqual(item["severity"], INFO)
        self.assertAlmostEqual(item["distance_m"], 2.0, delta=0.1)
        self.assertFalse(result["blocks_final_ods"])

    def test_outside_and_partially_outside_gleba(self):
        result = review_overlaps([parcel()], full_bases(layer("GLEBA", Feature("G2", "Longe", box(-50.5, 0.5, -50.4, 0.6)))))
        self.assertEqual(self.severities(result, "GLEBA"), [SEVERE])
        self.assertIn("não está dentro de gleba nas bases consultadas", result["items"][0]["message"])
        half = Feature("G3", "Gleba Metade", box(-51.01, -0.01, -51.0 + D / 2, 0.01))
        result = review_overlaps([parcel()], full_bases(layer("GLEBA", half)))
        item = [i for i in result["items"] if i["category"] == "GLEBA"][0]
        self.assertEqual(item["severity"], SEVERE)
        self.assertAlmostEqual(item["outside_m2"] / (item["outside_m2"] + item["inside_m2"]), 0.5, delta=0.01)
        self.assertEqual(item["glebas"][0]["name"], "Gleba Metade")
        self.assertEqual(result["status"], "COM_AVISOS")
        self.assertFalse(result["blocks_final_ods"])

    def test_partially_outside_gleba_is_adjustable_like_a_neighbor(self):
        x, y = -51.0, 0.0
        verts = [
            {"sigef_vertex_code": "ABCD-V-0001", "longitude": x, "latitude": y, "boundary_type": "LA1"},
            {"sigef_vertex_code": "ABCD-V-0002", "longitude": x + D, "latitude": y, "boundary_type": "LA1"},
            {"sigef_vertex_code": "ABCD-V-0003", "longitude": x + D, "latitude": y + D, "boundary_type": "LA1"},
            {"sigef_vertex_code": "ABCD-V-0004", "longitude": x, "latitude": y + D, "boundary_type": "LA1"},
        ]
        # A gleba cobre 90% da parcela: a faixa leste (~11 m) fica fora.
        gleba = Feature("G3", "Gleba Quase", box(-51.01, -0.01, x + 0.9 * D, 0.01))
        result = review_overlaps([parcel(vertices=verts)], full_bases(layer("GLEBA", gleba)))
        item = [i for i in result["items"] if i["category"] == "GLEBA"][0]
        self.assertTrue(item["gleba_outside"])
        self.assertTrue(needs_adjustment(item))
        self.assertIn("overlap_geometry", item)
        self.assertIn("other_geometry", item)
        hinted = {h["vertex"] for h in item["vertex_hints"]}
        self.assertEqual(hinted, {"ABCD-V-0002", "ABCD-V-0003"})
        fix = propose_correction(verts, item["other_geometry"], strategy="PROPRIO", margin_m=0.1)
        self.assertTrue(fix["valid"])
        self.assertLess(fix["overlap_after_m2"], 0.01)
        new = {m["vertex"]: m["proposed"] for m in fix["vertices"]}
        self.assertEqual(set(new), {"ABCD-V-0002", "ABCD-V-0003"})
        # Com as coordenadas propostas a parcela fica inteira dentro da gleba.
        shifted = [dict(v, **{k: new[v["sigef_vertex_code"]][k] for k in ("longitude", "latitude")})
                   if v["sigef_vertex_code"] in new else v for v in verts]
        ring = [(v["longitude"], v["latitude"]) for v in shifted]
        geom = {"type": "Polygon", "coordinates": [ring + [ring[0]]]}
        again = review_overlaps([{"number": "1", "geometry": geom, "vertices": shifted}], full_bases(layer("GLEBA", gleba)))
        self.assertFalse(any(needs_adjustment(i) for i in again["items"]))

    def test_inside_gleba_and_info_items_need_no_adjustment(self):
        self.assertFalse(needs_adjustment({"severity": INFO}))
        self.assertFalse(needs_adjustment({"severity": SEVERE}))
        self.assertTrue(needs_adjustment({"severity": BLOCKS}))
        self.assertTrue(needs_adjustment({"severity": SEVERE, "gleba_outside": True}))

    def test_two_glebas_listed(self):
        a = Feature("GA", "Gleba A", box(-51.01, -0.01, -51.0 + D / 2, 0.01))
        b = Feature("GB", "Gleba B", box(-51.0 + D / 2, -0.01, -50.99, 0.01))
        result = review_overlaps([parcel()], full_bases(layer("GLEBA", a, b)))
        messages = [i["message"] for i in result["items"] if i["category"] == "GLEBA"]
        self.assertTrue(any("2 glebas" in m and "Gleba A" in m and "Gleba B" in m for m in messages))

    def test_protected_and_private_certified_block(self):
        area = Feature("Q1", "Comunidade quilombola", box(-51.0, 0.0, -51.0 + D / 3, D))
        for role in ("PROTECTED", "SNCI_CERTIFIED"):
            result = review_overlaps([parcel()], full_bases(layer(role, area), layer("GLEBA", gleba_covering())))
            self.assertEqual(self.severities(result, role), [BLOCKS])
            self.assertTrue(result["blocks_final_ods"])

    def test_live_sigef_brasil_layer(self):
        from app.services.overlap_review import Layer as L, _live_sigef_layer
        feat = {"id": "sigef_geo.1", "geometry": box(-51.0, 0.0, -51.0 + D / 2, D).__geo_interface__,
                "properties": {"status": "CERTIFICADA", "parcela_codigo": "abc", "nome_area": "FAZENDA X"}}
        ok = _live_sigef_layer(L(role="SIGEF_CERTIFIED", source_name="SIGEF Brasil"), "ap",
                               (-51.1, -0.1, -50.9, 0.1), True, fetch=lambda uf, b: [feat])
        self.assertEqual(ok.status, "CONSULTADO")
        result = review_overlaps([parcel()], full_bases(ok, layer("GLEBA", gleba_covering())))
        self.assertTrue(result["blocks_final_ods"])
        def down(uf, b):
            raise OSError("timeout")
        failed = _live_sigef_layer(L(role="SIGEF_CERTIFIED", source_name="SIGEF Brasil"), "ap",
                                   (-51.1, -0.1, -50.9, 0.1), True, fetch=down)
        self.assertEqual(failed.status, "FALHOU")
        result = review_overlaps([parcel()], full_bases(failed, layer("GLEBA", gleba_covering())))
        self.assertFalse(result["blocks_final_ods"])
        self.assertIn(UNVERIFIED, self.severities(result, "BASE"))

    def test_final_ods_check_flags_sigef_brasil_unverified(self):
        from unittest.mock import patch
        from app.services import overlap_review as orv
        p = parcel()
        def run(layers):
            with patch.object(orv, "parcels_with_geometry", lambda ps: ps), \
                 patch.object(orv, "load_layers", lambda db, ps, uf: layers):
                return orv.final_ods_check(None, [p], uf="AP")
        gleba = layer("GLEBA", gleba_covering())
        live = orv.Layer(role="SIGEF_CERTIFIED", source_name="SIGEF Brasil", slug=orv.SIGEF_BRASIL_SLUG)
        self.assertIsNone(run(full_bases(live, gleba))["sigef_unverified"])
        down = orv.Layer(role="SIGEF_CERTIFIED", source_name="SIGEF Brasil", slug=orv.SIGEF_BRASIL_SLUG,
                         status="FALHOU", message="timeout")
        checked = run(full_bases(down, gleba))
        self.assertEqual(checked["blockers"], [])
        self.assertIn("FALHOU", checked["sigef_unverified"])
        self.assertIn("não está cadastrado", run(full_bases(gleba))["sigef_unverified"])

    def test_monthly_internal_base_is_only_informative(self):
        self.assertEqual(role_for("sigef-interno", {}), "SIGEF_INTERNAL")
        own = Feature("m1", "FAZENDA Y", box(-51.0, 0.0, -51.0 + D / 2, D), {"status": "CERTIFICADA"})
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_INTERNAL", own), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "SIGEF_INTERNAL"), [INFO])
        self.assertFalse(result["blocks_final_ods"])

    def test_apa_and_embargo_only_warn(self):
        geom = box(-51.0, 0.0, -51.0 + D / 3, D)
        apa = Feature("U1", "APA DO RIO CURIAÚ", geom, {"categoria": "Área de Proteção Ambiental"})
        result = review_overlaps([parcel()], full_bases(layer("PROTECTED", apa), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "PROTECTED"), [SEVERE])
        self.assertFalse(result["blocks_final_ods"])
        rebio = Feature("U2", "RESERVA BIOLÓGICA DO PARAZINHO", geom, {"categoria": "Reserva Biológica"})
        result = review_overlaps([parcel()], full_bases(layer("PROTECTED", rebio), layer("GLEBA", gleba_covering())))
        self.assertTrue(result["blocks_final_ods"])
        embargo = Feature("E1", "Embargo 123", geom)
        result = review_overlaps([parcel()], full_bases(layer("EMBARGO", embargo), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "EMBARGO"), [SEVERE])
        self.assertFalse(result["blocks_final_ods"])

    def test_quilombo_rtid_warns_titled_blocks(self):
        geom = box(-51.0, 0.0, -51.0 + D / 3, D)
        def q(phase):
            return Layer(role="PROTECTED", source_name="INCRA Quilombolas", slug="incra-quilombolas", status="CONSULTADO",
                         reference_date="2026-11-01", features=[Feature("Q1", "AMBÉ", geom, {"fase": phase} if phase else {})])
        result = review_overlaps([parcel()], full_bases(q("RTID"), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "PROTECTED"), [SEVERE])
        self.assertFalse(result["blocks_final_ods"])
        self.assertIn("não titulado", next(i for i in result["items"] if i["category"] == "PROTECTED")["message"])
        for phase in ("TITULADO", "Decreto", "TITULO PARCIAL", "CCDRU", None):
            result = review_overlaps([parcel()], full_bases(q(phase), layer("GLEBA", gleba_covering())))
            self.assertTrue(result["blocks_final_ods"], phase)
        for phase in ("PORTARIA", "TITULO ANULADO"):
            result = review_overlaps([parcel()], full_bases(q(phase), layer("GLEBA", gleba_covering())))
            self.assertFalse(result["blocks_final_ods"], phase)
        dated = Layer(role="PROTECTED", source_name="INCRA Quilombolas", slug="incra-quilombolas", status="CONSULTADO",
                      reference_date="2026-11-01", features=[Feature("Q2", "X", geom, {"fase": "RTID", "dt_decreto": "2010-05-01"})])
        self.assertTrue(review_overlaps([parcel()], full_bases(dated, layer("GLEBA", gleba_covering())))["blocks_final_ods"])

    def test_spu_partial_warns_full_is_info(self):
        spu = Feature("S1", "Terreno marginal", box(-51.0, 0.0, -51.0 + D / 4, D))
        result = review_overlaps([parcel()], full_bases(layer("SPU", spu), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "SPU"), [SEVERE])
        self.assertFalse(result["blocks_final_ods"])
        # 100% em SPU e fora de gleba: lançamento possível, nada grave.
        whole = Feature("S2", "Terrenos de marinha", box(-51.01, -0.01, -51.0 + D + 0.01, D + 0.01))
        result = review_overlaps([parcel()], full_bases(layer("SPU", whole), layer("GLEBA")))
        self.assertEqual(self.severities(result, "SPU"), [INFO])
        self.assertEqual(self.severities(result, "GLEBA"), [INFO])
        self.assertFalse(result["blocks_final_ods"])

    def test_vertex_same_code_within_and_beyond_tolerance(self):
        x, y = -51.0, 0.0
        one_m = 1 / 111320
        verts = [
            {"sigef_vertex_code": "ABCD-M-0001", "longitude": x, "latitude": y, "boundary_type": "LA1"},
            {"sigef_vertex_code": "ABCD-M-0002", "longitude": x + D, "latitude": y, "boundary_type": "LA1"},
            {"sigef_vertex_code": "ABCD-V-0003", "longitude": x + D, "latitude": y + D, "boundary_type": "LN1"},
        ]
        certified = layer("SIGEF_VERTEX",
                          Feature("1", "ABCD-M-0001", Point(x, y), {"code": "ABCD-M-0001"}),
                          Feature("2", "ABCD-M-0002", Point(x + D + one_m, y), {"code": "ABCD-M-0002"}),
                          Feature("3", "ABCD-V-0003", Point(x + D + 5 * one_m, y + D), {"code": "ABCD-V-0003"}))
        result = review_overlaps([parcel(vertices=verts)], full_bases(certified, layer("GLEBA", gleba_covering())))
        by_vertex = {i["vertex"]: i for i in result["items"] if i["category"] == "VERTICE"}
        self.assertEqual(by_vertex["ABCD-M-0001"]["severity"], INFO)
        self.assertEqual(by_vertex["ABCD-M-0002"]["severity"], SEVERE)   # 1 m <= 1,5 m (LA)
        self.assertEqual(by_vertex["ABCD-V-0003"]["severity"], SEVERE)   # 5 m <= 9 m (LN)
        verts[1]["longitude"] = x + D - one_m  # agora 2 m > 1,5 m
        result = review_overlaps([parcel(vertices=verts)], full_bases(certified, layer("GLEBA", gleba_covering())))
        by_vertex = {i["vertex"]: i for i in result["items"] if i["category"] == "VERTICE"}
        self.assertEqual(by_vertex["ABCD-M-0002"]["severity"], BLOCKS)
        self.assertTrue(result["blocks_final_ods"])

    def test_missing_or_failed_base_is_unverified_not_clean(self):
        result = review_overlaps([parcel()], [layer("SIGEF_CERTIFIED", status="FALHOU")])
        self.assertEqual(result["status"], "INCOMPLETO")
        self.assertFalse(result["complete"])
        self.assertGreaterEqual(result["counts"][UNVERIFIED], 4)

    def test_lot_parcels_overlap_blocks(self):
        result = review_overlaps([parcel("1"), parcel("2", x0=-51.0 + D / 2)],
                                 full_bases(layer("GLEBA", gleba_covering())))
        self.assertTrue(result["blocks_final_ods"])
        self.assertEqual(self.severities(result, "LOTE"), [BLOCKS])

    def test_roles_and_tolerances(self):
        self.assertEqual(role_for("incra-sigef-particular", {}), "SIGEF_CERTIFIED")
        self.assertEqual(role_for("glebas-federais-ap", {}), "GLEBA")
        self.assertEqual(role_for("incra-imoveis-certificados-publicos", {}), "GLEBA")
        self.assertEqual(role_for("qualquer", {"overlap_role": "SPU"}), "SPU")
        self.assertIsNone(role_for("iphan-sitios", {}))
        self.assertEqual(role_for("regional-ap-123", {"custom_category": "GLEBA_ESTADUAL"}), "GLEBA")
        self.assertEqual(role_for("regional-ap-456", {"custom_category": "SIGEF_VERTICES"}), "SIGEF_VERTEX")
        self.assertEqual(role_for("regional-ap-789", {"custom_category": "SIGEF_PARCELAS"}), "SIGEF_CERTIFIED")
        self.assertAlmostEqual(vertex_tolerance_m("LA3"), 1.5)
        self.assertAlmostEqual(vertex_tolerance_m("LN2"), 9.0)
        self.assertAlmostEqual(vertex_tolerance_m("LN2", "Limite inacessível"), 22.5)

    def test_glebas_inside_certified_layers_are_not_overlaps(self):
        # SNCI público mistura glebas e outros imóveis públicos; SIGEF público também traz glebas.
        gleba_snci = Feature("335", "GLEBA MATAPI - AD01", box(-51.01, -0.01, -50.99, 0.01))
        other_public = Feature("400", "ESCOLA ESTADUAL", box(-51.0, 0.0, -51.0 + D / 4, D))
        gleba_sigef = Feature("S9", "GLEBA MATAPI - AD01", box(-51.01, -0.01, -50.99, 0.01),
                              {"natureza": "Gleba Pública", "situacao": "CERTIFICADA"})
        snci = Layer(role="GLEBA", source_name="SNCI público", slug="incra-snci-certificados-publicos",
                     features=[gleba_snci, other_public])
        sigef = Layer(role="SIGEF_CERTIFIED", source_name="SIGEF público", features=[gleba_sigef])
        result = review_overlaps([parcel()], full_bases(snci, sigef))
        self.assertFalse(result["blocks_final_ods"])
        gleba = [i for i in result["items"] if i["category"] == "GLEBA"]
        self.assertEqual([i["severity"] for i in gleba], [INFO])  # mesma gleba nas duas bases conta uma vez
        public = [i for i in result["items"] if i["category"] == "PUBLIC_CERTIFIED"]
        self.assertEqual(public[0]["severity"], SEVERE)
        self.assertIn("ESCOLA ESTADUAL", public[0]["message"])

    def test_sigef_nature_and_status_decide(self):
        cover = box(-51.01, -0.01, -50.99, 0.01)
        # "GLEBA" no nome de área particular não é gleba: continua impedindo.
        private = Feature("P1", "Sítio Gleba Nova", cover, {"natureza": "Particular", "situacao": "CERTIFICADA"})
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", private)))
        self.assertTrue(result["blocks_final_ods"])
        # Em titulação: impede por padrão (decisão do RT em 01/12/2026), configurável.
        pending = Feature("P2", "Lote 7", cover, {"natureza": "Particular", "situacao": "Em titulação"})
        bases = full_bases(layer("SIGEF_CERTIFIED", pending), layer("GLEBA", gleba_covering()))
        result = review_overlaps([parcel()], bases)
        item = [i for i in result["items"] if i["category"] == "SIGEF_CERTIFIED"][0]
        self.assertEqual(item["severity"], BLOCKS)
        self.assertIn("ainda não certificada", item["message"])
        self.assertFalse(review_overlaps([parcel()], bases, uncertified_severity=SEVERE)["blocks_final_ods"])
        # Gleba pública pela natureza, mesmo sem "GLEBA" no nome.
        oiapoque = Feature("G43", "OIAPOQUE", cover, {"natureza": "Gleba Pública"})
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", oiapoque)))
        self.assertFalse(result["blocks_final_ods"])
        self.assertTrue(any(i["category"] == "GLEBA" and "OIAPOQUE" in i["message"] for i in result["items"]))

    def test_parcel_status_not_property_status(self):
        # Combinações reais da mensal do AP: status da parcela + situação do imóvel.
        cover = box(-51.01, -0.01, -50.99, 0.01)
        for imovel in ("NAO_TITULADA", "TITULADA_NAO_REGISTRADA", ""):
            for status, blocks in (("CERTIFICADA", True), ("REGISTRADA", True), ("EM TITULACAO", False)):
                feature = Feature("P", "GLEBA SAO JOSE", cover,
                                  {"natureza": "Particular", "status": status, "situacao_i": imovel})
                # Com "só avisa" para não certificadas, separa certificada de em titulação.
                result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", feature)),
                                         uncertified_severity=SEVERE)
                self.assertEqual(result["blocks_final_ods"], blocks, (imovel, status))

    def test_production_slugs(self):
        self.assertEqual(role_for("incra-snci-certificados-publicos", {}), "GLEBA")
        self.assertEqual(role_for("incra-snci-certificados-privados", {}), "SNCI_CERTIFIED")
        self.assertEqual(role_for("incra-sigef-privado", {}), "SIGEF_CERTIFIED")
        self.assertEqual(role_for("incra-assentamentos-federais", {}), "PROTECTED")

    def test_replaced_parcel_does_not_block(self):
        own = Feature("abc-123", "", box(-51.01, -0.01, -50.99, 0.01),
                      {"natureza": "Particular", "status": "EM TITULACAO", "parcela_co": "abc-123"})
        bases = full_bases(layer("SIGEF_CERTIFIED", own), layer("GLEBA", gleba_covering()))
        self.assertTrue(review_overlaps([parcel()], bases)["blocks_final_ods"])
        result = review_overlaps([parcel()], bases, replaced_parcel_ids=["ABC-123"])
        self.assertFalse(result["blocks_final_ods"])
        self.assertEqual([i["severity"] for i in result["items"] if i["category"] == "PARCELA_SUBSTITUIDA"], [INFO])
        # Nome da área e id interno não liberam: só o código da parcela.
        named = Feature("id-interno", "FAZENDA BOA VISTA", own.geometry,
                        {"status": "CERTIFICADA", "parcela_co": "xyz-999"})
        bases = full_bases(layer("SIGEF_CERTIFIED", named), layer("GLEBA", gleba_covering()))
        named.properties["codigo_imo"] = "IMOVEL-1"
        for wrong in ("FAZENDA BOA VISTA", "id-interno", "IMOVEL-1"):
            self.assertTrue(review_overlaps([parcel()], bases, replaced_parcel_ids=[wrong])["blocks_final_ods"])

    def test_cancellation_request_never_blocks_and_is_labelled(self):
        own = Feature("abc-123", "", box(-51.01, -0.01, -50.99, 0.01),
                      {"status": "CERTIFICADA", "parcela_co": "abc-123"})
        bases = full_bases(layer("SIGEF_CERTIFIED", own), layer("GLEBA", gleba_covering()))
        result = review_overlaps([parcel()], bases, replaced_parcel_ids=["abc-123"],
                                 replacement_note={"kind": "CANCELAMENTO", "justification": "Parcela inserida irregularmente."})
        self.assertFalse(result["blocks_final_ods"])
        [item] = [i for i in result["items"] if i["category"] == "PARCELA_CANCELAMENTO"]
        self.assertIn("cancelamento", item["message"])
        self.assertEqual(item["extent"], "QUASE_TOTAL")

    def test_blocking_item_carries_parcel_code_and_kinds_per_code(self):
        # Caso Shinzo: duas parcelas em sobreposição, uma a cancelar (em titulação) e outra substituída.
        cancel = Feature("f1", "AGROPECUARIA N SRA DE FATIMA - PARTE 1", box(-51.01, -0.01, -50.99, 0.01),
                         {"natureza": "Particular", "status": "TITULACAO", "parcela_codigo": "0eaa6a71-25b4"})
        swap = Feature("f2", "OUTRA", box(-51.01, -0.01, -50.99, 0.01),
                       {"status": "CERTIFICADA", "parcela_codigo": "bbb-222"})
        bases = full_bases(layer("SIGEF_CERTIFIED", cancel, swap), layer("GLEBA", gleba_covering()))
        blocked = review_overlaps([parcel()], bases)
        self.assertTrue(blocked["blocks_final_ods"])
        codes = sorted(i["feature"].get("parcel_code") for i in blocked["items"] if i["severity"] == BLOCKS)
        self.assertEqual(codes, ["0eaa6a71-25b4", "bbb-222"])
        result = review_overlaps([parcel()], bases, replaced_parcel_ids=["0EAA6A71-25B4", "bbb-222"],
                                 replacement_note={"kind": "SUBSTITUICAO", "justification": "x" * 20,
                                                   "kinds": {"0EAA6A71-25B4": "CANCELAMENTO", "bbb-222": "SUBSTITUICAO"}})
        self.assertFalse(result["blocks_final_ods"])
        cats = {i["feature"]["parcel_code"]: i["category"] for i in result["items"]
                if i["category"] in ("PARCELA_CANCELAMENTO", "PARCELA_SUBSTITUIDA")}
        self.assertEqual(cats, {"0eaa6a71-25b4": "PARCELA_CANCELAMENTO", "bbb-222": "PARCELA_SUBSTITUIDA"})

    def test_overlap_extent_classes_and_geometry(self):
        from app.services.overlap_review import overlap_extent
        self.assertEqual([overlap_extent(v) for v in (99.7, 50, 10, 9.9, 0.19)],
                         ["QUASE_TOTAL", "GRANDE", "GRANDE", "PEQUENA", "PEQUENA"])
        small = Feature("s1", "VIZINHA", box(-51.0, 0.0, -51.0 + D / 50, D), {"status": "CERTIFICADA"})
        result = review_overlaps([parcel()], full_bases(layer("SIGEF_CERTIFIED", small), layer("GLEBA", gleba_covering())))
        [item] = [i for i in result["items"] if i["category"] == "SIGEF_CERTIFIED"]
        self.assertEqual(item["extent"], "PEQUENA")
        self.assertEqual(item["overlap_geometry"]["type"], "Polygon")
        self.assertIn("pequena parte", item["message"])

    def test_small_overlap_vertex_hints(self):
        from app.services.overlap_review import vertex_hints
        other = box(-51.0, 0.0, -50.999, 0.001)
        par = {"vertices": [{"sigef_vertex_code": "X-M-0001", "longitude": -50.9995, "latitude": 0.0005, "sigef_method": "PG1"},
                            {"sigef_vertex_code": "X-M-0002", "longitude": -50.9, "latitude": 0.5}]}
        [h] = vertex_hints(par, other)
        self.assertEqual(h["vertex"], "X-M-0001")
        self.assertTrue(h["inside"])
        self.assertAlmostEqual(h["to_boundary_m"], 55.3, delta=1.0)
        self.assertGreater(h["nearest_vertex_m"], h["to_boundary_m"])

    def test_spu_partial_no_duplicate_gleba_warning(self):
        gleba = Feature("G2", "Gleba Estadual", box(-51.01, -0.01, -51.0 + D / 2, 0.01))
        spu = Feature("S5", "Marinha", box(-51.0 + D / 2, -0.01, -50.99, 0.01))
        result = review_overlaps([parcel()], full_bases(layer("SPU", spu), layer("GLEBA", gleba)))
        self.assertEqual(self.severities(result, "SPU"), [SEVERE])
        self.assertNotIn(SEVERE, self.severities(result, "GLEBA"))

    def test_spu_tolerance_has_cap(self):
        from app.services.overlap_review import spu_edge_tolerance_m2
        self.assertEqual(spu_edge_tolerance_m2(100.0), 1.0)
        self.assertAlmostEqual(spu_edge_tolerance_m2(40_000.0), 40.0)
        self.assertEqual(spu_edge_tolerance_m2(10_000_000.0), 100.0)

    def test_spu_edge_tolerance(self):
        tiny = Feature("S3", "Marinha", box(-51.0 + D - D / 5000, 0.0, -51.0 + D + 0.01, D))  # ~0,02% dentro
        result = review_overlaps([parcel()], full_bases(layer("SPU", tiny), layer("GLEBA", gleba_covering())))
        self.assertEqual(self.severities(result, "SPU"), [INFO])
        almost = Feature("S4", "Marinha", box(-51.01, -0.01, -51.0 + D - D / 5000, D + 0.01))  # ~0,02% fora
        result = review_overlaps([parcel()], full_bases(layer("SPU", almost), layer("GLEBA")))
        self.assertEqual(self.severities(result, "SPU"), [INFO])
        self.assertIn("100%", [i for i in result["items"] if i["category"] == "SPU"][0]["message"])


if __name__ == "__main__":
    unittest.main()


class GlebaNotchTests(unittest.TestCase):
    """Faixa fora da gleba entre os vértices (caso Retiro del Solo): só o recorte resolve."""

    def test_notch_needs_new_vertices(self):
        x, y = -51.0, 0.0
        codes = ["ABCD-M-0001", "ABCD-M-0002", "ABCD-M-0003", "ABCD-M-0004"]
        corners = [(x, y + D), (x + D, y + D), (x + D, y), (x, y)]  # horário, começando ao norte
        verts = [{"sigef_vertex_code": c, "longitude": lo, "latitude": la, "boundary_type": "LA1", "sigef_method": "PG1"}
                 for c, (lo, la) in zip(codes, corners)]
        strip = box(x + 0.9 * D, y + 0.3 * D, x + 1.2 * D, y + 0.6 * D)
        gleba = Feature("G1", "Gleba Com Vão", box(-51.01, -0.01, -50.99, 0.01).difference(strip))
        result = review_overlaps([parcel(vertices=verts)], full_bases(layer("GLEBA", gleba)))
        item = [i for i in result["items"] if i["category"] == "GLEBA"][0]
        self.assertTrue(item["gleba_outside"])
        self.assertEqual(item["vertex_hints"], [])  # nenhum vértice fora: mover não resolve
        moved = propose_correction(verts, item["other_geometry"], strategy="PROPRIO", margin_m=0.1)
        clip = propose_correction(verts, item["other_geometry"], strategy="RECORTAR", margin_m=0.1)
        self.assertTrue(clip["valid"])
        self.assertLess(clip["overlap_after_m2"], 0.01)
        self.assertEqual(clip["removed"], [])
        self.assertEqual(len(clip["inserted"]), 4)
        self.assertTrue(all(n["after"] == "ABCD-M-0002" for n in clip["inserted"]))
        self.assertEqual([r["vertex"] for r in clip["ring"] if not r["new"]], codes)
        # Recuar o lado inteiro também zera, mas perde bem mais área que o recorte.
        self.assertGreater(clip["area_after_m2"] - moved["area_after_m2"], 500)


class GlebaGapTests(unittest.TestCase):
    """Decisão do RT (07/12/2026): faixa sem gleba entre duas glebas só avisa."""

    def run_case(self, west_edge, east_start, east=True):
        west = Feature("GA", "Gleba Oeste", box(-51.01, -0.01, west_edge, 0.01))
        layers = [west] + ([Feature("GB", "Gleba Leste", box(east_start, -0.01, -50.99, 0.01))] if east else [])
        result = review_overlaps([parcel()], full_bases(layer("GLEBA", *layers)))
        return [i for i in result["items"] if i["category"] == "GLEBA"]

    def test_narrow_strip_between_two_glebas_is_warning(self):
        gap = 10 / 111320  # ~10 m, como a Retiro del Solo
        items = self.run_case(-51.0 + D / 2, -51.0 + D / 2 + gap)
        gap_item = [i for i in items if i.get("gleba_gap")][0]
        self.assertIn("faixa entre glebas", gap_item["message"])
        self.assertAlmostEqual(gap_item["gap_width_m"], 10.0, delta=0.5)
        self.assertFalse(any(needs_adjustment(i) for i in items))
        self.assertEqual(gap_item["severity"], SEVERE)

    def test_wide_strip_needs_adjustment(self):
        gap = 40 / 111320
        items = self.run_case(-51.0 + D / 2, -51.0 + D / 2 + gap)
        self.assertTrue(any(i.get("gleba_outside") for i in items))
        self.assertFalse(any(i.get("gleba_gap") for i in items))

    def test_leaving_a_single_gleba_needs_adjustment(self):
        items = self.run_case(-51.0 + D / 2, None, east=False)
        self.assertTrue(any(needs_adjustment(i) for i in items))

"""Análise de sobreposição avançada da parcela antes da ODS final.

Classifica cada achado em três níveis:

- BLOQUEIA: impede a ODS final (sobreposição com parcela SIGEF certificada,
  sobreposição entre parcelas do lote, código de vértice já certificado com
  divergência acima da tolerância do MTGIR 1.4.4).
- AVISO_GRAVE: não impede o lançamento, mas pode levar ao indeferimento da
  análise (fora de gleba, SPU, terra indígena, UC, quilombola, assentamento,
  embargo, imóvel certificado no SNCI).
- INFORMATIVO: dado de apoio (CAR, confrontante próximo sem tocar, vértice
  certificado coincidente).

Uma base ausente, desatualizada, truncada ou fora do ar gera NAO_VERIFICADO;
nunca é tratada como "sem sobreposição".

Fundamentos: MTGIR 2ª ed. 1.3.3 (código único do vértice), 1.4.4 (tolerância
de até três vezes a precisão do tipo de limite entre a parcela certificada e
outro credenciado) e 2.3.1 (concordância: adotar coordenadas e códigos do
lindeiro; divergência acima da tolerância: não criar novo vértice no limite).
Nenhuma coordenada é alterada por esta análise.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from pyproj import Geod
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform, unary_union

GEOD = Geod(ellps="GRS80")

BLOCKS = "BLOQUEIA"
SEVERE = "AVISO_GRAVE"
INFO = "INFORMATIVO"
UNVERIFIED = "NAO_VERIFICADO"
SEVERITY_ORDER = {BLOCKS: 0, SEVERE: 1, UNVERIFIED: 2, INFO: 3}

# Papel de cada fonte na análise. Uma fonte pode sobrescrever pelo campo
# metadata_json["overlap_role"].
ROLE_BY_SLUG = {
    "incra-sigef-particular": "SIGEF_CERTIFIED",
    "incra-sigef-publico": "SIGEF_CERTIFIED",
    # Base mensal interna (dados sensíveis, atualizada pela empresa): só consulta.
    # A referência da sobreposição é o SIGEF Brasil (decisão do RT, 01/12/2026).
    "sigef-interno": "SIGEF_INTERNAL",
    "incra-fundiario": "GEOREFERENCED",
    "incra-sigef-privado": "SIGEF_CERTIFIED",
    "incra-imoveis-certificados-privados": "SNCI_CERTIFIED",
    "incra-snci-certificados-privados": "SNCI_CERTIFIED",
    # No Amapá as glebas públicas estão nesta camada (ex.: "GLEBA MATAPI - AD01").
    "incra-imoveis-certificados-publicos": "GLEBA",
    "incra-snci-certificados-publicos": "GLEBA",
    "spu-imoveis-uniao": "SPU",
    "funai-terras-indigenas": "PROTECTED",
    "icmbio-ucs": "PROTECTED",
    "incra-quilombolas": "PROTECTED",
    "incra-assentamentos": "PROTECTED",
    "incra-reconhecimento": "PROTECTED",
    "ibama-embargos": "EMBARGO",
    "sicar-imoveis-rurais": "CAR",
}
ROLES = {"SIGEF_INTERNAL", "SIGEF_CERTIFIED", "GEOREFERENCED", "SNCI_CERTIFIED", "SPU", "PROTECTED",
         "EMBARGO", "CAR", "GLEBA", "SIGEF_VERTEX"}

# Camadas de imóveis públicos em que só as feições chamadas "GLEBA" são glebas.
MIXED_GLEBA_SLUGS = {"incra-imoveis-certificados-publicos", "incra-snci-certificados-publicos"}
ROLE_BY_SLUG_PREFIX = (("incra-assentamentos", "PROTECTED"), ("incra-quilombolas", "PROTECTED"),
                       ("incra-sigef-", "SIGEF_CERTIFIED"))

NATURE_KEYS = ("natureza", "natureza_area", "natureza_a")
# Situação da PARCELA (CERTIFICADA, REGISTRADA, em titulação...). "situacao_i" é a situação
# do imóvel (NAO_TITULADA, TITULADA_NAO_REGISTRADA) e não serve para isto.
STATUS_KEYS = ("status", "situacao_parcela", "situacao_p", "situacao")
CERTIFIED_STATUSES = {"CERTIFICADA", "REGISTRADA", "CERTIFICADO", "REGISTRADO"}


def _plain(value: Any) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    return " ".join(text.upper().split())


def _prop(feature, keys: tuple[str, ...]) -> str | None:
    lowered = {str(k).lower(): v for k, v in (feature.properties or {}).items()}
    for key in keys:
        if lowered.get(key) not in (None, ""):
            return _plain(lowered[key])
    return None


def is_gleba(feature, *, name_fallback: bool = False) -> bool:
    """Gleba pela natureza da área; o nome só vale nas camadas de imóveis públicos (SNCI)."""
    nature = _prop(feature, NATURE_KEYS)
    if nature is not None:
        return nature == "GLEBA PUBLICA"
    return name_fallback and "GLEBA" in _plain(feature.name)


# Só código da parcela: codigo_imo é do imóvel e se repete entre parcelas.
PARCEL_CODE_KEYS = ("parcela_co", "parcela_codigo", "codigo_parcela", "cod_parcela")


def _is_replaced(feature, replaced: set[str]) -> bool:
    """Só o código da parcela SIGEF vale: nome da área se repete e id é interno."""
    if not replaced:
        return False
    lowered = {str(k).lower(): v for k, v in (feature.properties or {}).items()}
    candidates = {_plain(lowered[k]) for k in PARCEL_CODE_KEYS if lowered.get(k) not in (None, "")}
    return bool(candidates & replaced)


APA_KEYS = ("categoria", "categoria_uc", "cat_uc", "sigla_cate", "sigla_categoria", "categ", "tipo")


def is_apa(feature) -> bool:
    """Área de Proteção Ambiental (UC de uso sustentável que admite área privada)."""
    values = [_prop(feature, (key,)) for key in APA_KEYS] + [_plain(feature.name)]
    for value in values:
        if not value:
            continue
        if value == "APA" or "AREA DE PROTECAO AMBIENTAL" in value or value.startswith("APA "):
            return True
    return False


QUILOMBO_PHASE_KEYS = ("fase", "fase_proce", "fase_proc", "fase_proces", "etapa", "st_fase", "situacao", "status")


def quilombo_pending_phase(layer, feature) -> str | None:
    """Fase do território quilombola quando ainda não titulado nem decretado (RTID, portaria...).

    Decisão do Plinio (11/12/2026): quilombola em RTID/não titulado é aviso grave (o INCRA avalia);
    titulado ou decretado impede. Sem campo de fase, continua impedindo.
    """
    where = _plain(f"{getattr(layer, 'slug', '')} {getattr(layer, 'source_name', '')}")
    if "QUILOMB" not in where:
        return None
    phase = _prop(feature, QUILOMBO_PHASE_KEYS)
    if not phase:
        return None
    # Camada INCRA: fase RTID/PORTARIA/INCRA = em andamento; TITULADO, TITULO PARCIAL, DECRETO e CCDRU impedem.
    # Datas de decreto/titulação preenchidas também impedem (st_titulad não é confiável). Título anulado = sem título.
    for key in ("dt_decreto", "dt_titulac"):
        value = _prop(feature, (key,))
        if value and value not in ("-", "NULL", "NONE", "0"):
            return None
    if "ANULAD" in phase:
        return phase
    if "TITUL" in phase or "DECRET" in phase or "CCDRU" in phase or "CONCESS" in phase:
        return None
    return phase


def is_certified(feature) -> bool:
    """Sem campo de situação, a camada é tratada como certificada."""
    status = _prop(feature, STATUS_KEYS)
    return status is None or status in CERTIFIED_STATUSES


REQUIRED_ROLES = {"SIGEF_CERTIFIED", "GLEBA", "SPU", "SIGEF_VERTEX"}

ROLE_LABEL = {
    "SIGEF_CERTIFIED": "parcela SIGEF certificada",
    "SIGEF_INTERNAL": "parcela da base SIGEF mensal interna (só consulta)",
    "GEOREFERENCED": "imóvel de base fundiária",
    "SNCI_CERTIFIED": "imóvel certificado no SNCI",
    "PUBLIC_CERTIFIED": "imóvel público certificado (conferir)",
    "SPU": "área da União (SPU)",
    "PROTECTED": "área protegida ou de destinação específica",
    "EMBARGO": "área embargada",
    "CAR": "imóvel no CAR",
    "GLEBA": "gleba",
}

# MTGIR 1.4.4: precisão por tipo de limite (m); tolerância = 3 x precisão.
LIMIT_PRECISION_M = {"LA": 0.50, "LN": 3.00, "LI": 7.50}
# Limites das Tabelas 6/7 do MTGIR: LA1–LA7 artificiais, LN1–LN6 naturais.
INACCESSIBLE_HINTS = ("INACESS",)

MIN_OVERLAP_M2 = 0.01          # abaixo disso é ruído numérico (toque)
MIN_OUTSIDE_GLEBA_M2 = 1.0     # área fora de gleba considerada relevante
SLIVER_WIDTH_M = 0.02          # lasca mais estreita que isso = arredondamento de coordenadas (ODS: 0,001" ≈ 3 cm)
GLEBA_SURROUNDING_DEG = 0.003  # entorno (~330 m) usado como "área fora da gleba" no desenho e na correção
# SPU: diferença na divisa até este limite não faz a parcela virar "parcial".
SPU_EDGE_MIN_M2 = 1.0
SPU_EDGE_FRACTION = 0.001      # 0,1% da área da parcela
SPU_EDGE_MAX_M2 = 100.0        # teto: parcela grande não esconde sobreposição real


def spu_edge_tolerance_m2(parcel_area: float) -> float:
    return max(SPU_EDGE_MIN_M2, min(SPU_EDGE_FRACTION * parcel_area, SPU_EDGE_MAX_M2))
COINCIDENT_VERTEX_M = 0.001


# Categoria escolhida ao importar uma camada adicional (.zip shapefile, GPKG etc.).
ROLE_BY_CUSTOM_CATEGORY = {
    "GLEBA_ESTADUAL": "GLEBA",
    "GLEBA_FEDERAL": "GLEBA",
    "SIGEF_PARCELAS": "SIGEF_CERTIFIED",
    "SIGEF_VERTICES": "SIGEF_VERTEX",
    "SPU": "SPU",
    "CAR_SICAR": "CAR",
    "ASSENTAMENTO_ESTADUAL": "PROTECTED",
    "ASSENTAMENTO_MUNICIPAL": "PROTECTED",
    "UC_ESTADUAL": "PROTECTED",
    "UC_MUNICIPAL": "PROTECTED",
    "FUNDIARIO_ESTADUAL": "GEOREFERENCED",
}


def role_for(slug: str, metadata: dict | None) -> str | None:
    role = (metadata or {}).get("overlap_role")
    if role in ROLES:
        return role
    category = str((metadata or {}).get("custom_category") or "").upper()
    if category in ROLE_BY_CUSTOM_CATEGORY:
        return ROLE_BY_CUSTOM_CATEGORY[category]
    if slug in ROLE_BY_SLUG:
        return ROLE_BY_SLUG[slug]
    for prefix, prefixed_role in ROLE_BY_SLUG_PREFIX:
        if slug.startswith(prefix):
            return prefixed_role
    lowered = slug.lower()
    if "gleba" in lowered:
        return "GLEBA"
    if "vertice" in lowered or "vertex" in lowered:
        return "SIGEF_VERTEX"
    return None


def max_width_m(geometry: BaseGeometry) -> float:
    """Maior largura (diâmetro do maior círculo inscrito, em metros) entre as partes da geometria."""
    import shapely
    from shapely.ops import transform as _tr
    parts = [g for g in getattr(geometry, "geoms", [geometry]) if g.geom_type == "Polygon" and not g.is_empty]
    if not parts:
        return 0.0
    lat = parts[0].centroid.y
    kx, ky = 111320.0 * math.cos(math.radians(lat)), 110540.0
    widest = 0.0
    for g in parts:
        metric = _tr(lambda x, y, z=None: (x * kx, y * ky), g)
        widest = max(widest, 2 * shapely.maximum_inscribed_circle(metric, tolerance=0.001).length)
    return widest


def is_sliver(geometry: BaseGeometry) -> bool:
    """Sobreposição só de arredondamento: mais estreita que SLIVER_WIDTH_M em toda a extensão."""
    try:
        return max_width_m(geometry) < SLIVER_WIDTH_M
    except Exception:  # noqa: BLE001
        return False


def area_m2(geometry: BaseGeometry) -> float:
    if geometry.is_empty:
        return 0.0
    polygons = [g for g in getattr(geometry, "geoms", [geometry]) if g.geom_type in ("Polygon", "MultiPolygon")]
    return sum(abs(GEOD.geometry_area_perimeter(g)[0]) for g in polygons)


def distance_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    return GEOD.inv(lon1, lat1, lon2, lat2)[2]


def boundary_distance_m(a: BaseGeometry, b: BaseGeometry) -> float:
    """Distância geodésica aproximada entre duas geometrias que não se tocam."""
    from shapely.ops import nearest_points
    p, q = nearest_points(a, b)
    return distance_m(p.x, p.y, q.x, q.y)


def vertex_tolerance_m(boundary_type: str | None, boundary_detail: str | None = None) -> float:
    code = str(boundary_type or "").upper()
    if any(hint in str(boundary_detail or "").upper() for hint in INACCESSIBLE_HINTS):
        return 3 * LIMIT_PRECISION_M["LI"]
    if code.startswith("LN"):
        return 3 * LIMIT_PRECISION_M["LN"]
    if code.startswith("LA"):
        return 3 * LIMIT_PRECISION_M["LA"]
    # Sem tipo de limite, adota o critério mais restritivo.
    return 3 * LIMIT_PRECISION_M["LA"]


@dataclass
class Feature:
    id: str
    name: str
    geometry: BaseGeometry
    properties: dict = field(default_factory=dict)


@dataclass
class Layer:
    role: str
    source_name: str
    slug: str = ""
    status: str = "CONSULTADO"     # CONSULTADO | TRUNCADO | DESATUALIZADO | SEM_BASE | FALHOU
    reference_date: str | None = None
    message: str | None = None
    features: list[Feature] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.status in ("CONSULTADO", "TRUNCADO", "DESATUALIZADO")


def _parcel_code(feature) -> str:
    lowered = {str(k).lower(): v for k, v in (feature.properties or {}).items()}
    return next((str(lowered[k]).strip() for k in PARCEL_CODE_KEYS if lowered.get(k) not in (None, "")), "")


def _feature_ref(feature: Feature) -> dict:
    ref = {"id": feature.id, "name": feature.name}
    code = _parcel_code(feature)
    if code:
        ref["parcel_code"] = code
    return ref


def overlap_extent(percent_of_parcel: float) -> str:
    """Tamanho da sobreposição em relação à parcela analisada (faixas propostas em 02/12/2026)."""
    if percent_of_parcel >= 90:
        return "QUASE_TOTAL"
    if percent_of_parcel >= 10:
        return "GRANDE"
    return "PEQUENA"


EXTENT_LABEL = {"QUASE_TOTAL": "quase total", "GRANDE": "grande parte", "PEQUENA": "pequena parte"}


def _overlap_geojson(geometry) -> dict | None:
    """Área sobreposta para o mapa (coordenadas com 7 casas, ~1 cm)."""
    try:
        from shapely.geometry import mapping
        from shapely import set_precision
        geo = set_precision(geometry, 1e-7)
        if geo.is_empty:
            # Lasca estreita demais para 7 casas: devolve a original (o desenho precisa abrir).
            return None if geometry.is_empty else mapping(geometry)
        return mapping(geo)
    except Exception:
        return None


def vertex_hints(parcel: dict, other: BaseGeometry, *, near_m: float = 3.0) -> list[dict]:
    """Vértices desta parcela dentro (ou a até near_m) da outra área, para corrigir sobreposição pequena.

    Para cada um: distância até a divisa da outra área e até o vértice mais próximo dela.
    Só informa: mover M/P medido em GNSS exige remedição ou adoção do vértice vizinho (MTGIR 2.3.1).
    """
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    corners = [c for g in getattr(other, "geoms", [other]) if g.geom_type == "Polygon"
               for ring in (g.exterior, *g.interiors) for c in list(ring.coords)[:-1]]
    hints = []
    for v in parcel.get("vertices") or []:
        try:
            lon, lat = float(v["longitude"]), float(v["latitude"])
        except (KeyError, TypeError, ValueError):
            continue
        pt = Point(lon, lat)
        inside = other.contains(pt)
        q = nearest_points(pt, other.boundary)[1]
        to_boundary = distance_m(lon, lat, q.x, q.y)
        if not inside and to_boundary > near_m:
            continue
        nearest = min(corners, key=lambda c: (c[0] - lon) ** 2 + (c[1] - lat) ** 2) if corners else None
        hints.append({
            "vertex": str(v.get("sigef_vertex_code") or v.get("name") or ""),
            "method": str(v.get("sigef_method") or ""),
            "boundary_type": str(v.get("boundary_type") or ""),
            "inside": inside,
            "to_boundary_m": round(to_boundary, 3),
            "boundary_point": [round(q.x, 9), round(q.y, 9)],
            "nearest_vertex_m": round(distance_m(lon, lat, nearest[0], nearest[1]), 3) if nearest else None,
            "nearest_vertex": [round(nearest[0], 9), round(nearest[1], 9)] if nearest else None,
            "tolerance_m": vertex_tolerance_m(v.get("boundary_type"), v.get("boundary_detail")),
        })
    return hints


def _item(severity: str, category: str, message: str, **extra: Any) -> dict:
    return {"severity": severity, "category": category, "message": message, **extra}


def _fmt_area(m2: float) -> str:
    if m2 >= 10000:
        return f"{m2 / 10000:.4f} ha".replace(".", ",")
    return f"{m2:.2f} m²".replace(".", ",")


def _br(value: float, decimals: int) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def _parcel_geometry(parcel: dict) -> BaseGeometry:
    geometry = shape(parcel["geometry"])
    if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty or not geometry.is_valid:
        raise ValueError(f"Parcela {parcel.get('number')}: perímetro inválido.")
    return geometry


def review_overlaps(parcels: list[dict], layers: Iterable[Layer], *,
                    near_m: float = 3.0,
                    uncertified_severity: str = BLOCKS,
                    replaced_parcel_ids: Iterable[str] = (),
                    replacement_note: dict | None = None,
                    gleba_rule: str = "UNIAO") -> dict:
    """Classifica as relações de cada parcela com as bases fornecidas.

    gleba_rule: UNIAO = basta a parcela ficar dentro do conjunto das glebas que ela toca;
    UNICA = precisa caber inteira na gleba onde está a maior parte dela.
    """
    if gleba_rule not in ("UNIAO", "UNICA"):
        raise ValueError("Regra de gleba inválida.")
    if not parcels:
        raise ValueError("Informe ao menos uma parcela.")
    if uncertified_severity not in (BLOCKS, SEVERE, INFO):
        raise ValueError("Severidade inválida.")
    layers = list(layers)
    replaced = {_plain(code) for code in replaced_parcel_ids if str(code).strip()}
    items: list[dict] = []
    parsed = []
    for index, parcel in enumerate(parcels, 1):
        number = str(parcel.get("number") or index)
        geometry = _parcel_geometry(parcel)
        parsed.append((number, geometry, parcel))

    # Sobreposição entre parcelas do próprio lote.
    for i, (num_a, geom_a, _) in enumerate(parsed):
        for num_b, geom_b, _ in parsed[i + 1:]:
            overlap = area_m2(geom_a.intersection(geom_b))
            if overlap > MIN_OVERLAP_M2:
                items.append(_item(BLOCKS, "LOTE", f"Parcelas {num_a} e {num_b} se sobrepõem em {_fmt_area(overlap)}.",
                                   parcel=num_a, other_parcel=num_b, overlap_m2=round(overlap, 2)))

    by_role: dict[str, list[Layer]] = {}
    for layer in layers:
        by_role.setdefault(layer.role, []).append(layer)

    # Glebas públicas aparecem em camadas de imóveis certificados (SNCI público,
    # SIGEF público). Estar dentro da gleba é o esperado na regularização, então
    # essas feições entram na conferência de gleba e não como sobreposição.
    gleba_pool: list[tuple[Layer, Feature]] = []
    effective: dict[str, list[tuple[Layer, Feature]]] = {}
    for layer in layers:
        if not layer.usable or layer.role == "SIGEF_VERTEX":
            continue
        dedicated = layer.role == "GLEBA" and layer.slug not in MIXED_GLEBA_SLUGS
        for feature in layer.features:
            if feature.geometry.is_empty:
                continue
            mixed = layer.slug in MIXED_GLEBA_SLUGS
            if dedicated or (layer.role in ("GLEBA", "SIGEF_CERTIFIED", "SIGEF_INTERNAL", "SNCI_CERTIFIED")
                             and is_gleba(feature, name_fallback=mixed)):
                gleba_pool.append((layer, feature))
            elif layer.role == "GLEBA":
                effective.setdefault("PUBLIC_CERTIFIED", []).append((layer, feature))
            else:
                effective.setdefault(layer.role, []).append((layer, feature))
    gleba_layers = [l for l in layers if l.usable and (l.role == "GLEBA" or any(g[0] is l for g in gleba_pool))]

    # Bases que não puderam ser consultadas por completo.
    for layer in layers:
        if layer.status != "CONSULTADO":
            detail = {
                "TRUNCADO": "a consulta trouxe o limite de feições; pode haver outras",
                "DESATUALIZADO": "a versão carregada está desatualizada; a conferência vale só até a data da base",
                "SEM_BASE": "nenhuma versão vetorial carregada",
                "VAZIA": "a versão carregada não tem feições",
                "FALHOU": "a consulta falhou",
            }.get(layer.status, layer.status)
            items.append(_item(UNVERIFIED, "BASE", f"{layer.source_name}: {detail}"
                               + (f" ({layer.message})" if layer.message else "") + ".",
                               source=layer.source_name, reference_date=layer.reference_date))
    for role, label in (("SIGEF_CERTIFIED", "parcelas SIGEF certificadas"), ("GLEBA", "glebas"),
                        ("SPU", "áreas da União (SPU)"), ("SIGEF_VERTEX", "vértices SIGEF certificados")):
        if role not in by_role:
            items.append(_item(UNVERIFIED, "BASE", f"Nenhuma base de {label} cadastrada: verificação não realizada."))

    for number, geometry, parcel in parsed:
        parcel_area = area_m2(geometry)
        fully_in_spu = False
        spu_union = None
        # SPU (decisão do RT em 01/12/2026): a parcela fica 100% em terras da União
        # ou 100% fora delas; só a sobreposição parcial gera aviso. Nunca bloqueia.
        spu_hits = []
        for layer, feature in effective.get("SPU", []):
            overlap = area_m2(geometry.intersection(feature.geometry))
            if overlap > MIN_OVERLAP_M2:
                spu_hits.append((layer, feature, overlap))
        spu_union = unary_union([f.geometry for _, f, _ in spu_hits]) if spu_hits else None
        spu_inside = area_m2(geometry.intersection(spu_union)) if spu_union is not None else 0.0
        spu_outside = max(parcel_area - spu_inside, 0.0)
        spu_tolerance = spu_edge_tolerance_m2(parcel_area)
        if spu_hits and spu_inside <= spu_tolerance:
            items.append(_item(INFO, "SPU", f"Parcela {number} toca área da União (SPU) só na divisa "
                               f"({_fmt_area(spu_inside)}, dentro da tolerância de {_fmt_area(spu_tolerance)}).",
                               parcel=number, inside_m2=round(spu_inside, 2), tolerance_m2=round(spu_tolerance, 2)))
        elif spu_hits:
            listing = "; ".join(f"{f.name or f.id} ({_fmt_area(o)})" for _, f, o in spu_hits)
            sources = "; ".join(sorted({l.source_name for l, _, _ in spu_hits}))
            areas = [{"id": f.id, "name": f.name, "overlap_m2": round(o, 2)} for _, f, o in spu_hits]
            common = {"parcel": number, "source": sources, "inside_m2": round(spu_inside, 2),
                      "outside_m2": round(spu_outside, 2), "spu_areas": areas,
                      "tolerance_m2": round(spu_tolerance, 2)}
            if spu_outside <= spu_tolerance:
                fully_in_spu = True
                items.append(_item(INFO, "SPU", f"Parcela {number} está 100% em área da União (SPU): {listing}. "
                                   "Não impede o lançamento.", **common))
            else:
                pct = 100 * spu_inside / parcel_area if parcel_area else 0.0
                items.append(_item(SEVERE, "SPU",
                                   f"Parcela {number} está parcialmente em área da União (SPU): {_fmt_area(spu_inside)} "
                                   f"({_br(pct, 2)}%) dentro e {_fmt_area(spu_outside)} fora ({listing}). Refaça a peça "
                                   "para ficar 100% em terras da União ou 100% fora delas (gleba estadual).",
                                   overlap_m2=round(spu_inside, 2), overlap_percent=round(pct, 4), **common))
        for role, pairs in effective.items():
            if role == "SPU":
                continue
            for layer, feature in pairs:
                intersection = geometry.intersection(feature.geometry)
                overlap = area_m2(intersection)
                if role == "SIGEF_CERTIFIED" and overlap > MIN_OVERLAP_M2 and _is_replaced(feature, replaced):
                    pct = 100 * overlap / parcel_area if parcel_area else 0.0
                    note = replacement_note or {}
                    kinds = {_plain(k): v for k, v in (note.get("kinds") or {}).items()}
                    cancel = kinds.get(_plain(_parcel_code(feature)), note.get("kind")) == "CANCELAMENTO"
                    items.append(_item(INFO, "PARCELA_CANCELAMENTO" if cancel else "PARCELA_SUBSTITUIDA",
                                       f"Parcela {number} sobrepõe a parcela SIGEF {feature.name or feature.id} "
                                       f"em {_fmt_area(overlap)} ({_br(pct, 2)}% da parcela, {EXTENT_LABEL[overlap_extent(pct)]}), "
                                       + ("objeto do pedido de cancelamento informado pelo RT (parcela inserida irregularmente). "
                                          if cancel else
                                          "informada pelo RT como substituída por esta peça (retificação ou reenvio). ")
                                       + "Não impede; fica registrado no relatório."
                                       + (f" Justificativa: {replacement_note['justification']}"
                                          if replacement_note and replacement_note.get("justification") else ""),
                                       replacement=replacement_note or {}, parcel=number, source=layer.source_name, reference_date=layer.reference_date,
                                       feature=_feature_ref(feature), overlap_m2=round(overlap, 2),
                                       overlap_percent=round(pct, 4), extent=overlap_extent(pct),
                                       overlap_geometry=_overlap_geojson(intersection)))
                    continue
                common = {"parcel": number, "source": layer.source_name,
                          "reference_date": layer.reference_date, "feature": _feature_ref(feature)}
                sliver = overlap > MIN_OVERLAP_M2 and role in ("SIGEF_CERTIFIED", "SNCI_CERTIFIED") and is_sliver(intersection)
                if sliver:
                    # Divisa comum com os mesmos vértices: sobra uma lasca de arredondamento entre a base e a lista
                    # de vértices (Fazenda Raquel, 11/12/2026: 0,02 m²). Não é sobreposição; fica registrado.
                    items.append(_item(
                        INFO, role,
                        f"Parcela {number} toca {ROLE_LABEL.get(role, role)} {feature.name or feature.id}: lasca de "
                        f"{_fmt_area(overlap)} com largura máxima de {_br(100 * max_width_m(intersection), 1)} cm, abaixo de "
                        f"{_br(100 * SLIVER_WIDTH_M, 0)} cm (arredondamento de coordenadas; a ODS usa 0,001\" ≈ 3 cm). Não impede.",
                        overlap_m2=round(overlap, 2), sliver=True, overlap_geometry=_overlap_geojson(intersection), **common))
                elif overlap > MIN_OVERLAP_M2:
                    pct = 100 * overlap / parcel_area if parcel_area else 0.0
                    # Decisão do RT (01/12/2026): áreas particulares certificadas, quilombos,
                    # assentamentos, UCs e terras indígenas impedem a ODS oficial.
                    # APA admite área privada: só aviso. Embargo IBAMA: só aviso.
                    severity = {"SIGEF_CERTIFIED": BLOCKS if is_certified(feature) else uncertified_severity,
                                "SNCI_CERTIFIED": BLOCKS, "SIGEF_INTERNAL": INFO,
                                "PROTECTED": SEVERE if is_apa(feature) or quilombo_pending_phase(layer, feature) else BLOCKS,
                                "CAR": INFO}.get(role, SEVERE)
                    label = ROLE_LABEL.get(role, role)
                    if role == "SIGEF_CERTIFIED" and not is_certified(feature):
                        label = f"parcela SIGEF ainda não certificada ({_prop(feature, STATUS_KEYS).lower()})"
                    pending = quilombo_pending_phase(layer, feature) if role == "PROTECTED" else None
                    if pending:
                        label = f"território quilombola ainda não titulado (fase: {pending.lower()}; aviso grave, o INCRA avalia)"
                    extent = overlap_extent(pct)
                    other_area = area_m2(feature.geometry)
                    other_pct = 100 * overlap / other_area if other_area else 0.0
                    items.append(_item(
                        severity, role,
                        f"Parcela {number} sobrepõe {label} "
                        f"{feature.name or feature.id} em {_fmt_area(overlap)} ({_br(pct, 2)}% da parcela, "
                        f"{EXTENT_LABEL[extent]}; {_br(other_pct, 2)}% da outra área).",
                        overlap_m2=round(overlap, 2), overlap_percent=round(pct, 4), extent=extent,
                        other_percent=round(other_pct, 4), overlap_geometry=_overlap_geojson(intersection),
                        other_geometry=_overlap_geojson(feature.geometry) if extent == "PEQUENA" else None,
                        vertex_hints=vertex_hints(parcel, feature.geometry, near_m=max(near_m, 3.0)) if extent == "PEQUENA" else [],
                        # MTGIR 2.3.1 trata diferente parcela certificada e apenas georreferenciada.
                        other_certified=bool(role in ("SIGEF_CERTIFIED", "SNCI_CERTIFIED") and is_certified(feature)),
                        **common))
                elif role in ("SIGEF_CERTIFIED", "SNCI_CERTIFIED") and near_m > 0:
                    gap = 0.0 if not intersection.is_empty else boundary_distance_m(geometry, feature.geometry)
                    if gap <= near_m:
                        relation = "toca" if gap == 0.0 else f"está a {_br(gap, 2)} m"
                        items.append(_item(
                            INFO, role,
                            f"Parcela {number} {relation} de {ROLE_LABEL[role]} {feature.name or feature.id}"
                            + ("" if gap == 0.0 else " sem tocar: confira se a divisa comum usa os mesmos vértices")
                            + ".", distance_m=round(gap, 3), **common))

        # Gleba: fora, parcialmente fora, quais glebas (todas as bases juntas).
        if gleba_layers:
            consulted = "; ".join(f"{l.source_name}" + (f" ({l.reference_date})" if l.reference_date else "")
                                  for l in gleba_layers)
            touched = []
            for layer, feature in gleba_pool:
                overlap = area_m2(geometry.intersection(feature.geometry))
                if overlap > MIN_OVERLAP_M2:
                    touched.append((layer, feature, overlap))
            common = {"parcel": number, "source": consulted}
            if not touched and fully_in_spu:
                items.append(_item(INFO, "GLEBA", f"Parcela {number} não está em gleba, mas está 100% em área da "
                                   f"União (SPU) ({consulted}).", outside_m2=round(parcel_area, 2), glebas=[], **common))
            elif not touched:
                items.append(_item(SEVERE, "GLEBA", f"Parcela {number} não está dentro de gleba nas bases consultadas "
                                   f"({consulted}): não impede o lançamento, mas a análise tende a ser indeferida.",
                                   outside_m2=round(parcel_area, 2), glebas=[], **common))
            else:
                # A mesma gleba pode vir de duas bases (SNCI e SIGEF público).
                unique: dict[str, tuple] = {}
                for layer, feature, overlap in touched:
                    key = (feature.name or feature.id).strip().upper()
                    if key not in unique or overlap > unique[key][2]:
                        unique[key] = (layer, feature, overlap)
                pool = list(unique.values())
                if gleba_rule == "UNICA":
                    pool = [max(pool, key=lambda t: t[2])]
                inside = area_m2(geometry.intersection(unary_union([f.geometry for _, f, _ in pool])))
                outside = max(parcel_area - inside, 0.0)
                names = [{"id": f.id, "name": f.name, "source": l.source_name,
                          "overlap_m2": round(o, 2),
                          "overlap_percent": round(100 * o / parcel_area, 4) if parcel_area else 0.0}
                         for l, f, o in unique.values()]
                listing = "; ".join(f"{g['name'] or g['id']} ({_fmt_area(g['overlap_m2'])}, {_br(g['overlap_percent'], 2)}%)"
                                    for g in names)
                gleba_union = unary_union([f.geometry for _, f, _ in pool])
                # A parte em SPU já tem o próprio aviso; só conta como fora de gleba o que sobra.
                outside_free = (area_m2(geometry.difference(unary_union([gleba_union, spu_union])))
                                if spu_union is not None and outside > MIN_OUTSIDE_GLEBA_M2 else outside)
                if outside > MIN_OUTSIDE_GLEBA_M2 and outside_free <= MIN_OUTSIDE_GLEBA_M2:
                    items.append(_item(INFO, "GLEBA",
                                       f"Parcela {number}: a parte fora de gleba ({_fmt_area(outside)}) está em área "
                                       f"da União (SPU); veja o aviso de SPU. Glebas: {listing}.",
                                       outside_m2=round(outside, 2), inside_m2=round(inside, 2), glebas=names, **common))
                elif outside > MIN_OUTSIDE_GLEBA_M2:
                    outside = outside_free
                    pct = 100 * outside / parcel_area if parcel_area else 0.0
                    # A gleba funciona como a "parcela vizinha": a área a evitar é o entorno fora dela
                    # (e fora da SPU), para o desenho e a correção levarem os vértices para dentro.
                    allowed = gleba_union if spu_union is None else unary_union([gleba_union, spu_union])
                    surroundings = geometry.envelope.buffer(GLEBA_SURROUNDING_DEG, join_style=2).difference(allowed)
                    outside_part = geometry.difference(allowed)
                    gap_width = (_gap_between_glebas(outside_part, [f.geometry for _, f, _ in pool])
                                 if gleba_rule == "UNIAO" else None)
                    if gap_width is not None:
                        # Decisão do RT (07/12/2026): faixa sem gleba entre duas glebas só avisa; quem
                        # decide é o órgão estadual ou federal. Não trava a ODS nem pede ajuste.
                        items.append(_item(SEVERE, "GLEBA",
                                             f"Aviso de intersecção de faixa entre glebas: a parcela {number} intersecta "
                                             f"faixa sem gleba de {_fmt_area(outside)} ({_br(pct, 2)}%, até "
                                             f"{_br(gap_width, 1)} m de largura) entre as glebas {listing}. Não impede a "
                                             "ODS: a destinação dessa faixa cabe ao órgão estadual ou federal competente; "
                                             "verifique antes do protocolo.",
                                             outside_m2=round(outside, 2), inside_m2=round(inside, 2), glebas=names,
                                             gleba_gap=True, gap_width_m=round(gap_width, 2), overlap_m2=round(outside, 2), overlap_percent=round(pct, 4),
                                             extent=overlap_extent(pct), overlap_geometry=_overlap_geojson(outside_part),
                                             **common))
                        outside_part = None
                    if outside_part is not None:
                      items.append(_item(SEVERE, "GLEBA",
                                       f"Parcela {number} está parcialmente fora de gleba: {_fmt_area(outside)} "
                                       f"({_br(pct, 2)}%) fora"
                                       + (f" da gleba {pool[0][1].name or pool[0][1].id}" if gleba_rule == "UNICA" else "")
                                       + f". Glebas: {listing}. Ajuste os vértices para a parcela ficar inteira dentro "
                                       + ("dela." if gleba_rule == "UNICA" else "da gleba."),
                                       outside_m2=round(outside, 2), inside_m2=round(inside, 2), glebas=names,
                                       gleba_outside=True, overlap_m2=round(outside, 2), overlap_percent=round(pct, 4),
                                       extent=overlap_extent(pct), overlap_geometry=_overlap_geojson(outside_part),
                                       other_geometry=_overlap_geojson(surroundings), other_certified=False,
                                       vertex_hints=vertex_hints(parcel, surroundings, near_m=max(near_m, 3.0)),
                                       **common))
                if len(unique) > 1:
                    items.append(_item(SEVERE, "GLEBA", f"Parcela {number} se estende por {len(unique)} glebas: {listing}.",
                                       glebas=names, **common))
                elif outside <= MIN_OUTSIDE_GLEBA_M2:
                    items.append(_item(INFO, "GLEBA", f"Parcela {number} está inteira dentro da gleba {listing}.",
                                       glebas=names, **common))

        # Vértices: mesmo código já certificado com outra coordenada.
        for layer in by_role.get("SIGEF_VERTEX", []):
            if not layer.usable:
                continue
            certified: dict[str, Feature] = {}
            for feature in layer.features:
                code = str(feature.properties.get("code") or feature.name or feature.id).strip().upper()
                if code:
                    certified[code] = feature
            for vertex in parcel.get("vertices") or []:
                code = str(vertex.get("sigef_vertex_code") or "").strip().upper()
                if not code or code not in certified:
                    continue
                feature = certified[code]
                point = feature.geometry if feature.geometry.geom_type == "Point" else feature.geometry.centroid
                gap = distance_m(float(vertex["longitude"]), float(vertex["latitude"]), point.x, point.y)
                tolerance = vertex_tolerance_m(vertex.get("boundary_type"), vertex.get("boundary_detail"))
                common = {"parcel": number, "vertex": code, "source": layer.source_name,
                          "reference_date": layer.reference_date, "distance_m": round(gap, 3),
                          "tolerance_m": tolerance,
                          "certified": {"longitude": point.x, "latitude": point.y,
                                        "parcel": feature.properties.get("parcel")}}
                if gap <= COINCIDENT_VERTEX_M:
                    items.append(_item(INFO, "VERTICE", f"Vértice {code} coincide com o vértice certificado.", **common))
                elif gap <= tolerance:
                    items.append(_item(SEVERE, "VERTICE",
                                       f"Vértice {code} já existe no SIGEF a {_br(gap, 3)} m da coordenada da peça "
                                       f"(tolerância {_br(tolerance, 2)} m, MTGIR 1.4.4): adote a coordenada certificada "
                                       "(MTGIR 2.3.1).", **common))
                else:
                    items.append(_item(BLOCKS, "VERTICE",
                                       f"Vértice {code} já existe no SIGEF com coordenada a {_br(gap, 3)} m, acima da "
                                       f"tolerância de {_br(tolerance, 2)} m (MTGIR 1.4.4). Não crie vértice novo no mesmo "
                                       "limite; resolva a divergência com o responsável pela parcela certificada (MTGIR 2.3.1).",
                                       **common))

    items.sort(key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), str(item.get("parcel") or "")))
    counts = {level: sum(1 for item in items if item["severity"] == level)
              for level in (BLOCKS, SEVERE, UNVERIFIED, INFO)}
    complete = counts[UNVERIFIED] == 0
    status = ("BLOQUEADO" if counts[BLOCKS] else
              "COM_AVISOS" if counts[SEVERE] else
              "SEM_PENDENCIAS" if complete else "INCOMPLETO")
    return {
        "status": status,
        "blocks_final_ods": counts[BLOCKS] > 0,
        "complete": complete,
        "counts": counts,
        "items": items,
        "layers": [{"source": layer.source_name, "slug": layer.slug, "role": layer.role,
                    "status": layer.status, "reference_date": layer.reference_date,
                    "feature_count": len(layer.features), "message": layer.message} for layer in layers],
        "coordinates_modified": False,
        "note": ("Conferência local nas bases carregadas; não substitui a validação do SIGEF. "
                 "Base não verificada não significa ausência de sobreposição."),
    }


# ---------------------------------------------------------------------------
# Leitura das bases no PostGIS
# ---------------------------------------------------------------------------
MAX_FEATURES_PER_LAYER = 1000
VERTEX_CODE_KEYS = ("code", "codigo", "cod_vertice", "codigo_vertice", "vertice", "cod_vert")
VERTEX_PARCEL_KEYS = ("parcela", "parcela_codigo", "parcela_co", "cod_parcela", "codigo_parcela")
NAME_KEYS = ("nome_imove", "nome_imovel", "nome_area", "denominacao", "nome", "name", "nm_gleba", "gleba", "codigo_imo", "parcela_co")


def _first(properties: dict, keys: tuple[str, ...]) -> str:
    lowered = {str(k).lower(): v for k, v in (properties or {}).items()}
    for key in keys:
        value = lowered.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


# Parcelas SIGEF mudam todo mês: sem prazo cadastrado, mais de 65 dias é desatualizada.
DEFAULT_STALE_DAYS = {"SIGEF_CERTIFIED": 65}


def _is_stale(source, version, role: str | None = None) -> bool:
    from datetime import date, timedelta
    days = (source.metadata_json or {}).get("stale_after_days") or DEFAULT_STALE_DAYS.get(role or "")
    if not days:
        return False
    reference = version.reference_date or (version.imported_at.date() if version.imported_at else None)
    return reference is None or reference < date.today() - timedelta(days=int(days))


SIGEF_BRASIL_SLUG = "incra-sigef-brasil"


def _live_sigef_layer(layer: Layer, uf: str | None, bounds, on_demand: bool, fetch=None) -> Layer:
    """SIGEF Brasil ao vivo; falha ou consulta incompleta vira "não verificado"."""
    from datetime import date
    if not on_demand:
        layer.status, layer.message = "SEM_BASE", "consulta ao vivo desligada"
        return layer
    if fetch is None:
        from app.services.sigef_geonode import fetch_bbox as fetch
    try:
        features = fetch(uf or "", bounds)
    except Exception as exc:  # serviço do INCRA fora do ar não derruba a análise
        layer.status, layer.message = "FALHOU", str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        return layer
    layer.reference_date = date.today().isoformat()
    for item in features:
        try:
            geometry = shape(item["geometry"])
        except Exception:
            continue
        properties = item.get("properties") or {}
        name = properties.get("nome_area") or properties.get("parcela_codigo") or item["id"]
        layer.features.append(Feature(id=item["id"], name=str(name), geometry=geometry, properties=properties))
    return layer


def load_layers(db, parcels: list[dict], *, uf: str | None, near_m: float = 3.0,
                on_demand: bool = True) -> list[Layer]:
    """Monta as camadas com as feições próximas das parcelas, por papel da fonte."""
    import hashlib
    import json as _json
    from shapely import wkb
    from sqlalchemy import select, text
    from app.models.catalog import Source, SourceVersion

    geometries = [_parcel_geometry(p) for p in parcels]
    minx = min(g.bounds[0] for g in geometries)
    miny = min(g.bounds[1] for g in geometries)
    maxx = max(g.bounds[2] for g in geometries)
    maxy = max(g.bounds[3] for g in geometries)
    pad = max(near_m, 50.0) / 100000.0
    bounds = (minx - pad, miny - pad, maxx + pad, maxy + pad)
    codes = sorted({str(v.get("sigef_vertex_code") or "").strip().upper()
                    for p in parcels for v in (p.get("vertices") or []) if v.get("sigef_vertex_code")})

    layers: list[Layer] = []
    for source in db.scalars(select(Source)).all():
        metadata = dict(source.metadata_json or {})
        role = role_for(source.slug, metadata)
        if role is None:
            continue
        # SIGEF, gleba, SPU e vértices são sempre conferidos, mesmo com a camada
        # desligada no catálogo; as demais seguem a escolha do catálogo.
        if not source.is_active and role not in REQUIRED_ROLES:
            continue
        layer = Layer(role=role, source_name=source.name, slug=source.slug)
        if source.slug == SIGEF_BRASIL_SLUG:
            # Referência oficial: consulta ao vivo no GeoNode do INCRA, só em memória.
            # A cópia vetorial antiga desta fonte nunca é usada.
            layers.append(_live_sigef_layer(layer, uf, bounds, on_demand))
            continue
        version = None
        try:
            if on_demand and ((metadata.get("wfs_on_demand") and uf) or metadata.get("arcgis_on_demand")):
                from app.services.importer import sync_arcgis_bbox, sync_incra_wfs_bbox, sync_sicar_wfs_bbox
                key = hashlib.sha256(_json.dumps({"uf": (uf or "").lower(), "bounds": [round(v, 6) for v in bounds]},
                                                 sort_keys=True).encode()).hexdigest()[:24]
                if metadata.get("arcgis_on_demand"):
                    version = sync_arcgis_bbox(db, source, bounds, key)
                elif source.institution == "SICAR":
                    version = sync_sicar_wfs_bbox(db, source, uf, bounds, key)
                else:
                    version = sync_incra_wfs_bbox(db, source, uf, bounds, key)
            if version is None:
                version = db.scalar(select(SourceVersion).where(
                    SourceVersion.source_id == source.id, SourceVersion.is_current.is_(True),
                    SourceVersion.status == "READY").order_by(SourceVersion.imported_at.desc()).limit(1))
        except Exception as exc:  # fonte remota fora do ar não derruba a análise
            db.rollback()
            layer.status, layer.message = "FALHOU", str(exc)[:200]
            layers.append(layer)
            continue
        if version is None:
            layer.status = "SEM_BASE"
            layers.append(layer)
            continue
        layer.reference_date = (version.reference_date.isoformat() if version.reference_date else None)
        # Versão marcada como pronta, mas sem nenhuma feição gravada, não é "sem sobreposição".
        has_any = db.scalar(text("SELECT EXISTS (SELECT 1 FROM geo_features WHERE version_id = :v)"),
                            {"v": version.id})
        if not has_any:
            layer.status = "VAZIA"
            layer.message = f"cadastro declara {version.feature_count or 0} feições, mas nenhuma está gravada"
            layers.append(layer)
            continue
        try:
            with db.begin_nested():
                db.execute(text("SET LOCAL statement_timeout = '20s'"))
                if role == "SIGEF_VERTEX":
                    rows = db.execute(text("""
                        SELECT f.external_id, f.name, CAST(f.properties AS TEXT) AS props, ST_AsBinary(f.geom) AS wkb
                          FROM geo_features f
                         WHERE f.version_id = :version_id
                           AND (upper(f.name) = ANY(:codes) OR upper(f.external_id) = ANY(:codes)
                                OR upper(f.properties->>'codigo') = ANY(:codes)
                                OR upper(f.properties->>'cod_vertice') = ANY(:codes)
                                OR upper(f.properties->>'vertice') = ANY(:codes)
                                OR upper(f.properties->>'code') = ANY(:codes))
                         LIMIT :limit
                    """), {"version_id": version.id, "codes": codes or [""],
                           "limit": MAX_FEATURES_PER_LAYER + 1}).mappings().all()
                else:
                    rows = db.execute(text("""
                        SELECT f.external_id, f.name, CAST(f.properties AS TEXT) AS props, ST_AsBinary(f.geom) AS wkb
                          FROM geo_features f
                         WHERE f.version_id = :version_id
                           AND f.geom && ST_MakeEnvelope(:minx, :miny, :maxx, :maxy, 4674)
                         LIMIT :limit
                    """), {"version_id": version.id, "minx": bounds[0], "miny": bounds[1],
                           "maxx": bounds[2], "maxy": bounds[3],
                           "limit": MAX_FEATURES_PER_LAYER + 1}).mappings().all()
        except Exception as exc:
            layer.status, layer.message = "FALHOU", str(exc).splitlines()[0][:200]
            layers.append(layer)
            continue
        if len(rows) > MAX_FEATURES_PER_LAYER:
            layer.status = "TRUNCADO"
            rows = rows[:MAX_FEATURES_PER_LAYER]
        elif _is_stale(source, version, role):
            layer.status = "DESATUALIZADO"
        for row in rows:
            properties = _json.loads(row["props"] or "{}") or {}
            geometry = wkb.loads(bytes(row["wkb"]))
            if role == "SIGEF_VERTEX":
                code = (_first(properties, VERTEX_CODE_KEYS) or row["name"] or row["external_id"] or "").upper()
                properties = {**properties, "code": code, "parcel": _first(properties, VERTEX_PARCEL_KEYS) or None}
            name = row["name"] or _first(properties, NAME_KEYS) or str(row["external_id"] or "")
            layer.features.append(Feature(id=str(row["external_id"] or name), name=name,
                                          geometry=geometry, properties=properties))
        layers.append(layer)
    return layers


def parcels_with_geometry(parcels: list[dict]) -> list[dict]:
    """Completa a geometria a partir dos vértices quando a requisição só traz vértices."""
    output = []
    for index, parcel in enumerate(parcels or [], 1):
        if not isinstance(parcel, dict):
            continue
        item = dict(parcel)
        if not item.get("geometry"):
            ring = [[float(v["longitude"]), float(v["latitude"])] for v in (item.get("vertices") or [])
                    if isinstance(v, dict) and v.get("longitude") is not None and v.get("latitude") is not None]
            if len(ring) < 3:
                continue
            item["geometry"] = {"type": "Polygon", "coordinates": [ring + [ring[0]]]}
        item.setdefault("number", str(index))
        output.append(item)
    return output


def final_ods_check(db, parcels: list[dict], *, uf: str | None,
                    replaced_parcel_ids: Iterable[str] = (), gleba_rule: str = "UNIAO") -> dict:
    """Bloqueios da ODS final e se o SIGEF Brasil (referência oficial) foi consultado.

    Base indisponível não bloqueia sozinha; quando é o SIGEF Brasil que não
    respondeu por completo, a rota exige a justificativa do RT (decisão de 01/12/2026).
    """
    prepared = parcels_with_geometry(parcels)
    if not prepared:
        return {"blockers": [], "pending": [], "sigef_unverified": None}
    try:
        layers = load_layers(db, prepared, uf=uf)
        result = review_overlaps(prepared, layers, replaced_parcel_ids=replaced_parcel_ids, gleba_rule=gleba_rule)
    except ValueError:
        # geometria inválida é reprovada pela própria validação da ODS
        return {"blockers": [], "pending": [], "sigef_unverified": None}
    sigef = [layer for layer in layers if layer.slug == SIGEF_BRASIL_SLUG]
    if not sigef:
        unverified = "SIGEF Brasil não está cadastrado como fonte"
    elif sigef[0].status != "CONSULTADO":
        unverified = f"SIGEF Brasil: {sigef[0].status}" + (f" ({sigef[0].message})" if sigef[0].message else "")
    else:
        unverified = None
    return {"blockers": [item["message"] for item in result["items"] if item["severity"] == BLOCKS],
            "pending": [item["message"] for item in result["items"] if needs_adjustment(item)],
            "sigef_unverified": unverified}


GLEBA_GAP_MAX_WIDTH_M = 30.0
GLEBA_GAP_TOUCH_M = 1.0


def _gap_between_glebas(outside, glebas, *, touch_m: float = GLEBA_GAP_TOUCH_M,
                        max_width_m: float = GLEBA_GAP_MAX_WIDTH_M) -> float | None:
    """Largura máxima (m) se a parte fora de gleba é só faixa estreita entre duas glebas diferentes; senão None.

    Cada pedaço precisa encostar (até touch_m) em pelo menos 2 glebas e ter largura
    máxima (2 × raio do maior círculo inscrito) de até max_width_m.
    """
    import shapely
    if len(glebas) < 2 or outside is None or outside.is_empty:
        return None
    pieces = [g for g in getattr(outside, "geoms", [outside]) if g.geom_type == "Polygon" and not g.is_empty]
    if not pieces:
        return None
    lat = pieces[0].centroid.y
    ky = 110540.0
    kx = 111320.0 * math.cos(math.radians(lat))
    widest = 0.0
    for piece in pieces:
        metric = transform(lambda x, y, z=None: (x * kx, y * ky), piece)
        near = [g for g in glebas
                if metric.distance(transform(lambda x, y, z=None: (x * kx, y * ky), g)) <= touch_m]
        if len(near) < 2:
            return None
        radius = shapely.maximum_inscribed_circle(metric, tolerance=0.05).length
        widest = max(widest, 2 * radius)
        if 2 * radius > max_width_m:
            return None
    return widest


def needs_adjustment(item: dict) -> bool:
    """Itens que o plano de ajustes precisa resolver antes da ODS simulada: bloqueios e parte fora da gleba."""
    return item.get("severity") == BLOCKS or bool(item.get("gleba_outside"))


def final_ods_blockers(db, parcels: list[dict], *, uf: str | None,
                       replaced_parcel_ids: Iterable[str] = ()) -> list[str]:
    """Mensagens que impedem a ODS final; base indisponível não bloqueia (fica não verificada)."""
    return final_ods_check(db, parcels, uf=uf, replaced_parcel_ids=replaced_parcel_ids)["blockers"]

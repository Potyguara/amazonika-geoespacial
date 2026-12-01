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
from shapely.ops import unary_union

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
    "sigef-interno": "SIGEF_CERTIFIED",
    "incra-fundiario": "GEOREFERENCED",
    "incra-imoveis-certificados-privados": "SNCI_CERTIFIED",
    # No Amapá as glebas públicas estão nesta camada (ex.: "GLEBA MATAPI - AD01").
    "incra-imoveis-certificados-publicos": "GLEBA",
    "spu-imoveis-uniao": "SPU",
    "funai-terras-indigenas": "PROTECTED",
    "icmbio-ucs": "PROTECTED",
    "incra-quilombolas": "PROTECTED",
    "incra-assentamentos": "PROTECTED",
    "incra-reconhecimento": "PROTECTED",
    "ibama-embargos": "EMBARGO",
    "sicar-imoveis-rurais": "CAR",
}
ROLES = {"SIGEF_CERTIFIED", "GEOREFERENCED", "SNCI_CERTIFIED", "SPU", "PROTECTED",
         "EMBARGO", "CAR", "GLEBA", "SIGEF_VERTEX"}

REQUIRED_ROLES = {"SIGEF_CERTIFIED", "GLEBA", "SPU", "SIGEF_VERTEX"}

ROLE_LABEL = {
    "SIGEF_CERTIFIED": "parcela SIGEF certificada",
    "GEOREFERENCED": "parcela georreferenciada (INCRA)",
    "SNCI_CERTIFIED": "imóvel certificado no SNCI",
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
COINCIDENT_VERTEX_M = 0.001


def role_for(slug: str, metadata: dict | None) -> str | None:
    role = (metadata or {}).get("overlap_role")
    if role in ROLES:
        return role
    if slug in ROLE_BY_SLUG:
        return ROLE_BY_SLUG[slug]
    lowered = slug.lower()
    if "gleba" in lowered:
        return "GLEBA"
    if "vertice" in lowered or "vertex" in lowered:
        return "SIGEF_VERTEX"
    return None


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


def _feature_ref(feature: Feature) -> dict:
    return {"id": feature.id, "name": feature.name}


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
                    near_m: float = 3.0, spu_severity: str = SEVERE) -> dict:
    """Classifica as relações de cada parcela com as bases fornecidas."""
    if not parcels:
        raise ValueError("Informe ao menos uma parcela.")
    if spu_severity not in (BLOCKS, SEVERE, INFO):
        raise ValueError("Severidade do SPU inválida.")
    layers = list(layers)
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

    # Bases que não puderam ser consultadas por completo.
    for layer in layers:
        if layer.status != "CONSULTADO":
            detail = {
                "TRUNCADO": "a consulta trouxe o limite de feições; pode haver outras",
                "DESATUALIZADO": "a versão carregada está desatualizada",
                "SEM_BASE": "nenhuma versão vetorial carregada",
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
        for role, role_layers in by_role.items():
            if role in ("GLEBA", "SIGEF_VERTEX"):
                continue
            for layer in role_layers:
                if not layer.usable:
                    continue
                for feature in layer.features:
                    if feature.geometry.is_empty:
                        continue
                    intersection = geometry.intersection(feature.geometry)
                    overlap = area_m2(intersection)
                    common = {"parcel": number, "source": layer.source_name,
                              "reference_date": layer.reference_date, "feature": _feature_ref(feature)}
                    if overlap > MIN_OVERLAP_M2:
                        pct = 100 * overlap / parcel_area if parcel_area else 0.0
                        severity = {"SIGEF_CERTIFIED": BLOCKS, "SPU": spu_severity, "CAR": INFO,
                                    "GEOREFERENCED": SEVERE}.get(role, SEVERE)
                        items.append(_item(
                            severity, role,
                            f"Parcela {number} sobrepõe {ROLE_LABEL.get(role, role)} "
                            f"{feature.name or feature.id} em {_fmt_area(overlap)} ({_br(pct, 2)}% da parcela).",
                            overlap_m2=round(overlap, 2), overlap_percent=round(pct, 4), **common))
                    elif role in ("SIGEF_CERTIFIED", "SNCI_CERTIFIED") and near_m > 0:
                        gap = 0.0 if not intersection.is_empty else boundary_distance_m(geometry, feature.geometry)
                        if gap <= near_m:
                            relation = "toca" if gap == 0.0 else f"está a {_br(gap, 2)} m"
                            items.append(_item(
                                INFO, role,
                                f"Parcela {number} {relation} de {ROLE_LABEL[role]} {feature.name or feature.id}"
                                + ("" if gap == 0.0 else " sem tocar: confira se a divisa comum usa os mesmos vértices")
                                + ".", distance_m=round(gap, 3), **common))

        # Gleba: fora, parcialmente fora, quais glebas.
        for layer in by_role.get("GLEBA", []):
            if not layer.usable:
                continue
            touched = [f for f in layer.features if area_m2(geometry.intersection(f.geometry)) > MIN_OVERLAP_M2]
            common = {"parcel": number, "source": layer.source_name, "reference_date": layer.reference_date}
            if not touched:
                items.append(_item(SEVERE, "GLEBA", f"Parcela {number} está fora de qualquer gleba da base {layer.source_name}: "
                                   "não impede o lançamento, mas a análise tende a ser indeferida.",
                                   outside_m2=round(parcel_area, 2), glebas=[], **common))
                continue
            inside = area_m2(geometry.intersection(unary_union([f.geometry for f in touched])))
            outside = max(parcel_area - inside, 0.0)
            names = [{"id": f.id, "name": f.name,
                      "overlap_m2": round(area_m2(geometry.intersection(f.geometry)), 2)} for f in touched]
            listing = ", ".join(f["name"] or f["id"] for f in names)
            if outside > MIN_OUTSIDE_GLEBA_M2:
                pct = 100 * outside / parcel_area if parcel_area else 0.0
                items.append(_item(SEVERE, "GLEBA",
                                   f"Parcela {number} está parcialmente fora da gleba: {_fmt_area(outside)} "
                                   f"({_br(pct, 2)}%) fora. Glebas tocadas: {listing}.",
                                   outside_m2=round(outside, 2), inside_m2=round(inside, 2), glebas=names, **common))
            if len(touched) > 1:
                items.append(_item(SEVERE, "GLEBA", f"Parcela {number} se estende por {len(touched)} glebas: {listing}.",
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


def _is_stale(source, version) -> bool:
    from datetime import date, timedelta
    days = (source.metadata_json or {}).get("stale_after_days")
    if not days:
        return False
    reference = version.reference_date or (version.imported_at.date() if version.imported_at else None)
    return reference is None or reference < date.today() - timedelta(days=int(days))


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
        elif _is_stale(source, version):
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


def final_ods_blockers(db, parcels: list[dict], *, uf: str | None,
                       spu_severity: str = SEVERE) -> list[str]:
    """Mensagens que impedem a ODS final; base indisponível não bloqueia (fica não verificada)."""
    prepared = parcels_with_geometry(parcels)
    if not prepared:
        return []
    try:
        layers = load_layers(db, prepared, uf=uf)
        result = review_overlaps(prepared, layers, spu_severity=spu_severity)
    except ValueError:
        return []  # geometria inválida é reprovada pela própria validação da ODS
    return [item["message"] for item in result["items"] if item["severity"] == BLOCKS]

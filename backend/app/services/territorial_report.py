from __future__ import annotations

import hashlib
import io
import json
from xml.sax.saxutils import escape as _xml_escape
import math
import secrets
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import qrcode
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image as RLImage,
    LongTable,
    PageBreak,
    CondPageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.analysis import Analysis, AnalysisResult
from app.models.auth import User
from app.models.catalog import Source, SourceVersion
from app.models.report import ReportEmission


LOCAL_TZ = ZoneInfo("America/Belem")

PALETTE = [
    "#d94841",
    "#e08a24",
    "#3f71c1",
    "#8a52b8",
    "#00897b",
    "#a15c38",
    "#c13f78",
    "#556b2f",
]


def _local_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ)


def _fmt_datetime(value: datetime | None) -> str:
    local = _local_datetime(value)
    return local.strftime("%d/%m/%Y %H:%M:%S") if local else "—"


def _fmt_number(value: float | int | None, decimals: int = 4) -> str:
    if value is None:
        return "—"

    raw = f"{float(value):,.{decimals}f}"
    return raw.replace(",", "#").replace(".", ",").replace("#", ".")


def _font(size: int, bold: bool = False):
    path = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    )
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _geometry_coordinates(geometry: dict):
    geom_type = geometry.get("type")
    coordinates = geometry.get("coordinates") or []

    if geom_type == "GeometryCollection":
        points = []
        for item in geometry.get("geometries") or []:
            points.extend(_geometry_coordinates(item))
        return points

    if geom_type == "Point":
        return [coordinates] if coordinates else []

    if geom_type == "MultiPoint":
        return list(coordinates)

    if geom_type == "LineString":
        return list(coordinates)

    if geom_type == "MultiLineString":
        return [
            point
            for line in coordinates
            for point in line
        ]

    if geom_type == "Polygon":
        return [
            point
            for ring in coordinates
            for point in ring
        ]

    if geom_type == "MultiPolygon":
        return [
            point
            for polygon in coordinates
            for ring in polygon
            for point in ring
        ]

    return []

def _bbox(geometries: list[dict]) -> tuple[float, float, float, float]:
    points = [
        point
        for geometry in geometries
        for point in _geometry_coordinates(geometry)
        if len(point) >= 2
    ]

    if not points:
        return (-52.0, 0.0, -51.0, 1.0)

    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]

    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)

    dx = maxx - minx
    dy = maxy - miny

    if dx < 0.0005:
        dx = 0.002
        minx -= dx / 2
        maxx += dx / 2

    if dy < 0.0005:
        dy = 0.002
        miny -= dy / 2
        maxy += dy / 2

    pad_x = max(dx * 0.12, 0.0002)
    pad_y = max(dy * 0.12, 0.0002)

    return (
        minx - pad_x,
        miny - pad_y,
        maxx + pad_x,
        maxy + pad_y,
    )


def _projector(
    bbox: tuple[float, float, float, float],
    left: int,
    top: int,
    right: int,
    bottom: int,
):
    minx, miny, maxx, maxy = bbox

    width = max(right - left, 1)
    height = max(bottom - top, 1)

    scale_x = width / max(maxx - minx, 1e-12)
    scale_y = height / max(maxy - miny, 1e-12)
    scale = min(scale_x, scale_y)

    render_width = (maxx - minx) * scale
    render_height = (maxy - miny) * scale

    offset_x = left + (width - render_width) / 2
    offset_y = top + (height - render_height) / 2

    def project(point):
        lon = float(point[0])
        lat = float(point[1])

        x = offset_x + (lon - minx) * scale
        y = offset_y + render_height - (lat - miny) * scale

        return (round(x), round(y))

    return project


def _draw_geometry(
    draw: ImageDraw.ImageDraw,
    geometry: dict,
    project,
    *,
    outline: str,
    fill: str | None = None,
    width: int = 4,
):
    geom_type = geometry.get("type")
    coordinates = geometry.get("coordinates") or []

    if geom_type == "Point":
        x, y = project(coordinates)
        r = 8
        draw.ellipse(
            (x - r, y - r, x + r, y + r),
            fill=fill or outline,
            outline="#ffffff",
            width=2,
        )
        return

    if geom_type == "Polygon":
        polygons = [coordinates]
    elif geom_type == "MultiPolygon":
        polygons = coordinates
    else:
        return

    for polygon in polygons:
        if not polygon:
            continue

        exterior = [project(point) for point in polygon[0]]

        if len(exterior) >= 3:
            if fill:
                draw.polygon(exterior, fill=fill)
            draw.line(exterior + [exterior[0]], fill=outline, width=width)

        for hole in polygon[1:]:
            ring = [project(point) for point in hole]
            if len(ring) >= 3:
                draw.polygon(ring, fill="#ffffff")
                draw.line(ring + [ring[0]], fill=outline, width=max(1, width - 1))


def _nice_scale(meters: float) -> float:
    if meters <= 0:
        return 1

    magnitude = 10 ** math.floor(math.log10(meters))
    normalized = meters / magnitude

    if normalized < 2:
        nice = 1
    elif normalized < 5:
        nice = 2
    else:
        nice = 5

    return nice * magnitude


def _map_scale_meters(
    bbox: tuple[float, float, float, float],
    map_width_px: int,
) -> tuple[float, int]:
    minx, miny, maxx, maxy = bbox
    center_lat = (miny + maxy) / 2

    width_degrees = maxx - minx
    width_meters = (
        width_degrees
        * 111_320
        * max(math.cos(math.radians(center_lat)), 0.05)
    )

    target_meters = width_meters * 0.20
    scale_meters = _nice_scale(target_meters)

    pixels = int(
        (scale_meters / max(width_meters, 1))
        * map_width_px
    )

    return scale_meters, max(pixels, 30)


def _subject_geojson(db: Session, analysis_id: UUID) -> dict:
    raw = db.execute(
        text(
            """
            SELECT ST_AsGeoJSON(ST_Force2D(input_geom))
            FROM analyses
            WHERE id = :analysis_id
            """
        ),
        {"analysis_id": analysis_id},
    ).scalar_one_or_none()

    if not raw:
        raise ValueError("Geometria da análise não encontrada.")

    return json.loads(raw)


def _context_buffer_m(area_hectares: float | None) -> int:
    """Distância de contexto cartográfico ao redor da geometria analisada."""
    if area_hectares is None:
        return 1000

    area = float(area_hectares)

    if area < 50:
        return 1000

    if area <= 500:
        return 2000

    return 5000


def _context_extent_geojson(
    db: Session,
    analysis_id: UUID,
    buffer_m: int,
) -> dict:
    raw = db.execute(
        text(
            """
            SELECT ST_AsGeoJSON(
                ST_Envelope(
                    ST_Buffer(
                        ST_Force2D(input_geom)::geography,
                        :buffer_m
                    )::geometry
                )
            )
            FROM analyses
            WHERE id = :analysis_id
            """
        ),
        {
            "analysis_id": analysis_id,
            "buffer_m": buffer_m,
        },
    ).scalar_one_or_none()

    if not raw:
        return _subject_geojson(db, analysis_id)

    return json.loads(raw)


def _context_geojson(
    db: Session,
    analysis_id: UUID,
    version_id: UUID,
    buffer_m: int,
    limit: int = 250,
) -> tuple[dict | None, int]:
    """
    Obtém feições da base existentes no entorno da área analisada.

    Diferentemente de _overlap_geojson(), este método não recorta
    somente a interseção com o imóvel. Ele preserva o contexto espacial
    dentro do buffer utilizado no mapa documental.
    """
    row = db.execute(
        text(
            """
            WITH area_contexto AS (
                SELECT
                    ST_Buffer(
                        ST_Force2D(input_geom)::geography,
                        :buffer_m
                    )::geometry AS geom
                FROM analyses
                WHERE id = :analysis_id
            ),
            candidatas AS (
                SELECT ST_Force2D(g.geom) AS geom
                FROM geo_features g
                CROSS JOIN area_contexto a
                WHERE g.version_id = :version_id
                  AND g.geom IS NOT NULL
                  AND g.geom && a.geom
                  AND ST_Intersects(g.geom, a.geom)
                LIMIT :feature_limit
            )
            SELECT
                COUNT(*) AS feature_count,
                ST_AsGeoJSON(
                    ST_Collect(
                        ST_Intersection(
                            c.geom,
                            a.geom
                        )
                    )
                ) AS geometry
            FROM candidatas c
            CROSS JOIN area_contexto a
            """
        ),
        {
            "analysis_id": analysis_id,
            "version_id": version_id,
            "buffer_m": buffer_m,
            "feature_limit": limit,
        },
    ).mappings().first()

    if not row:
        return None, 0

    count = int(row["feature_count"] or 0)
    raw = row["geometry"]

    if not raw:
        return None, count

    try:
        return json.loads(raw), count
    except Exception:
        return None, count


def _overlap_geojson(
    db: Session,
    analysis_id: UUID,
    version_id: UUID,
) -> dict | None:
    raw = db.execute(
        text(
            """
            SELECT ST_AsGeoJSON(
                ST_UnaryUnion(
                    ST_Collect(
                        ST_Intersection(
                            ST_Force2D(g.geom),
                            ST_Force2D(a.input_geom)
                        )
                    )
                )
            )
            FROM geo_features g
            CROSS JOIN analyses a
            WHERE a.id = :analysis_id
              AND g.version_id = :version_id
              AND g.geom IS NOT NULL
              AND ST_Intersects(g.geom, a.input_geom)
            """
        ),
        {
            "analysis_id": analysis_id,
            "version_id": version_id,
        },
    ).scalar_one_or_none()

    if not raw:
        return None

    try:
        return json.loads(raw)
    except Exception:
        return None


def _analysis_metrics(
    db: Session,
    analysis_id: UUID,
) -> dict:
    row = db.execute(
        text(
            """
            SELECT
                CASE
                    WHEN GeometryType(input_geom) IN ('POLYGON','MULTIPOLYGON')
                    THEN ST_Perimeter(
                        ST_Force2D(input_geom)::geography
                    )
                    ELSE NULL
                END AS perimeter_m,
                ST_NPoints(ST_Force2D(input_geom)) AS points
            FROM analyses
            WHERE id = :analysis_id
            """
        ),
        {"analysis_id": analysis_id},
    ).mappings().first()

    return {
        "perimeter_m": (
            float(row["perimeter_m"])
            if row and row["perimeter_m"] is not None
            else None
        ),
        "points": int(row["points"]) if row and row["points"] else None,
    }


def _result_rows(
    db: Session,
    analysis_id: UUID,
):
    return db.execute(
        select(
            AnalysisResult,
            Source,
            SourceVersion,
        )
        .join(
            Source,
            Source.id == AnalysisResult.source_id,
        )
        .join(
            SourceVersion,
            SourceVersion.id == AnalysisResult.source_version_id,
        )
        .where(
            AnalysisResult.analysis_id == analysis_id
        )
        .order_by(
            AnalysisResult.intersects.desc(),
            Source.institution,
            Source.name,
        )
    ).all()



def _territorial_feature_details(
    db: Session,
    analysis_id: UUID,
    version_id: UUID,
    area_hectares: float | None,
    expected_count: int,
    source_name: str,
) -> list[dict]:
    """Detalhamento geodésico individual, sem substituir a união por fonte."""
    max_features = 500

    if expected_count > max_features:
        raise ValueError(
            f"Detalhamento territorial possui {expected_count} feições "
            f"em uma camada, acima do limite de {max_features}. "
            "A emissão foi interrompida para evitar relatório incompleto."
        )

    query = text("""
        SELECT
            g.id::text AS feature_id,
            g.external_id,
            g.name AS feature_name,
            g.properties,
            ST_Area(
                ST_CollectionExtract(
                    ST_Force2D(g.geom), 3
                )::geography
            ) / 10000.0 AS feature_area_ha,
            ST_Area(
                ST_CollectionExtract(
                    ST_Intersection(
                        ST_Force2D(g.geom),
                        ST_Force2D(a.input_geom)
                    ), 3
                )::geography
            ) / 10000.0 AS overlap_ha
        FROM geo_features g
        JOIN analyses a ON a.id = :analysis_id
        WHERE g.version_id = :version_id
          AND g.geom IS NOT NULL
          AND ST_Intersects(g.geom, a.input_geom)
        ORDER BY
            overlap_ha DESC,
            g.external_id NULLS LAST,
            g.id
        LIMIT :row_limit
    """)

    records = db.execute(
        query,
        {
            "analysis_id": analysis_id,
            "version_id": version_id,
            "row_limit": max_features + 1,
        },
    ).mappings().all()

    if len(records) > max_features:
        raise ValueError(
            "O resultado excede 500 feições. "
            "Emissão interrompida sem truncamento."
        )

    if len(records) != expected_count:
        raise ValueError(
            "A quantidade de feições mudou desde a análise: "
            f"esperadas={expected_count}, encontradas={len(records)}. "
            "Execute novamente a análise antes da emissão."
        )

    details = []

    for item in records:
        feature_area = max(
            0.0, float(item["feature_area_ha"] or 0)
        )
        overlap = max(
            0.0, float(item["overlap_ha"] or 0)
        )

        properties = item["properties"]
        if not isinstance(properties, dict):
            properties = {}

        # GEO11_SAFE_ATTRIBUTES
        # Lista explícita de campos cadastrais para relatório público.
        # Dados pessoais e campos desconhecidos não são exportados.
        sigef_fields = {
            "codigo_imo", "parcela_co", "incra_cod_",
            "nome_area", "municipio_", "uf_id",
            "area_hecta", "data_aprov", "data_submi",
            "situacao_i", "status", "natureza",
            "tipo_envio", "orgao",
            "registro_c", "registro_d", "registro_m",
            "transcrica",
        }

        anm_fields = {
            "PROCESSO", "DSProcesso", "ANO",
            "FASE", "SUBS", "SUBSTANCIA", "USO",
            "AREA_HA", "UF", "ULT_EVENTO",
            "MUNICIPIO", "NUMERO", "SITUACAO",
        }

        generic_fields = {
            "nome", "name", "denominacao", "codigo",
            "id", "municipio", "municipio_", "uf",
            "uf_id", "area_ha", "area_hecta",
            "status", "situacao", "categoria",
            "classe", "tipo", "data",
        }

        source_lower = source_name.casefold()

        if "sigef" in source_lower:
            allowed = sigef_fields
        elif "miner" in source_lower or "anm" in source_lower:
            allowed = anm_fields
        else:
            allowed = generic_fields

        safe_attributes = {
            str(key): str(value)
            for key, value in properties.items()
            if str(key) in allowed
            and isinstance(value, (str, int, float, bool))
            and value not in (None, "")
        }

        safe_name = (
            item["feature_name"]
            or properties.get("nome_area")
            or properties.get("NOME")
            or properties.get("nome")
            or properties.get("denominacao")
            or properties.get("PROCESSO")
            or item["external_id"]
        )

        details.append({
            "feature_id": item["feature_id"],
            "external_id": item["external_id"],
            "name": str(safe_name) if safe_name is not None else None,
            "attributes": safe_attributes,
            "feature_area_hectares": round(feature_area, 6),
            "overlap_hectares": round(overlap, 6),
            "percent_of_subject": (
                round(min(100.0, overlap / area_hectares * 100), 4)
                if area_hectares and area_hectares > 0
                else None
            ),
            "percent_of_feature": (
                round(min(100.0, overlap / feature_area * 100), 4)
                if feature_area > 0
                else None
            ),
            "spatial_relation": (
                "AREA_OVERLAP" if overlap > 0 else "BOUNDARY_CONTACT"
            ),
        })

    return details


def _snapshot(
    db: Session,
    analysis: Analysis,
    issuer: User,
    tracking_code: str,
    issued_at: datetime,
) -> dict:
    executor = (
        db.get(User, analysis.created_by_user_id)
        if analysis.created_by_user_id
        else None
    )

    metrics = _analysis_metrics(db, analysis.id)
    rows = _result_rows(db, analysis.id)

    results = []
    feature_sections = []

    for result, source, version in rows:
        if result.intersects:
            feature_sections.append({
                "source_id": str(source.id),
                "source_name": source.name,
                "institution": source.institution,
                "source_version_id": str(version.id),
                "reference_date": (
                    version.reference_date.isoformat()
                    if version.reference_date else None
                ),
                "features": _territorial_feature_details(
                    db,
                    analysis.id,
                    version.id,
                    analysis.area_hectares,
                    int(result.matched_features or 0),
                    source.name,
                ),
            })
        results.append(
            {
                "source_id": str(source.id),
                "source_name": source.name,
                "institution": source.institution,
                "source_version_id": str(version.id),
                "reference_date": (
                    version.reference_date.isoformat()
                    if version.reference_date
                    else None
                ),
                "intersects": bool(result.intersects),
                "matched_features": int(result.matched_features or 0),
                "overlap_hectares": float(result.overlap_hectares or 0),
                "overlap_percent": float(result.overlap_percent or 0),
                "nearest_distance_meters": (
                    float(result.nearest_distance_meters)
                    if result.nearest_distance_meters is not None
                    else None
                ),
                "access_mode": (result.details or {}).get(
                    "access_mode",
                    "LOCAL_VECTOR",
                ),
            }
        )

    return {
        "tracking_code": tracking_code,
        "system": "Amazonika Geoespacial",
        "analysis_id": str(analysis.id),
        "analysis_name": analysis.name,
        "geometry_kind": analysis.geometry_kind,
        "area_hectares": analysis.area_hectares,
        "perimeter_meters": metrics["perimeter_m"],
        "vertices_count": metrics["points"],
        "analysis_created_at": (
            analysis.created_at.isoformat()
            if analysis.created_at
            else None
        ),
        "issued_at": issued_at.isoformat(),
        "executor": {
            "id": str(executor.id) if executor else None,
            "name": executor.full_name if executor else "Não identificado",
            "email": executor.email if executor else None,
        },
        "issuer": {
            "id": str(issuer.id),
            "name": issuer.full_name,
            "email": issuer.email,
        },
        "warnings": list(analysis.warnings_json or []),
        "source_statuses": list(analysis.source_status_json or []),
        "results": results,
        "feature_sections": feature_sections,
    }



def _map_individual_feature_labels(
    db: Session,
    analysis: Analysis,
    snapshot: dict,
    draw: ImageDraw.ImageDraw,
    project,
    map_bounds: tuple[int, int, int, int],
) -> list[dict]:
    """
    Identifica feições sobrepostas usando pontos interiores
    das geometrias de interseção obtidas no PostGIS.

    A identificação corresponde à ordem do snapshot/PDF.
    """
    sections = snapshot.get("feature_sections") or []
    left, top, right, bottom = map_bounds

    label_font = _font(19, True)
    occupied = []
    labeled = []

    # Limite exclusivamente gráfico: o PDF continua detalhando
    # todas as feições armazenadas no snapshot.
    max_labels = 12

    query = text("""
        SELECT
            g.id::text AS feature_id,
            ST_AsGeoJSON(
                ST_PointOnSurface(
                    ST_CollectionExtract(
                        ST_Intersection(
                            ST_Force2D(g.geom),
                            ST_Force2D(a.input_geom)
                        ),
                        3
                    )
                )
            ) AS label_point
        FROM geo_features g
        JOIN analyses a ON a.id = :analysis_id
        WHERE g.version_id = :version_id
          AND g.id::text = ANY(CAST(:feature_ids AS text[]))
          AND g.geom IS NOT NULL
          AND ST_Intersects(g.geom, a.input_geom)
    """)

    for source_number, section in enumerate(sections, start=1):
        features = section.get("features") or []

        if not features:
            continue

        feature_ids = [
            str(feature["feature_id"])
            for feature in features
            if feature.get("feature_id")
        ]

        if not feature_ids:
            continue

        rows = db.execute(
            query,
            {
                "analysis_id": analysis.id,
                "version_id": UUID(section["source_version_id"]),
                "feature_ids": feature_ids,
            },
        ).mappings().all()

        points = {}

        for row in rows:
            if not row["label_point"]:
                continue

            geometry = json.loads(row["label_point"])

            if geometry.get("type") != "Point":
                continue

            points[str(row["feature_id"])] = geometry["coordinates"]

        for feature_number, feature in enumerate(features, start=1):
            if len(labeled) >= max_labels:
                break

            feature_id = str(feature.get("feature_id") or "")
            coordinates = points.get(feature_id)

            if coordinates is None:
                continue

            # A nomenclatura P01, P02... corresponde ao quadro
            # individual do relatório. Para múltiplas fontes,
            # acrescenta-se o número da camada para evitar
            # identificadores cartográficos duplicados.
            code = (
                f"P{feature_number:02d}"
                if len(sections) == 1
                else f"C{source_number}-P{feature_number:02d}"
            )

            x, y = project(coordinates)

            if not (
                left + 8 <= x <= right - 8
                and top + 8 <= y <= bottom - 8
            ):
                continue

            bbox = draw.textbbox(
                (0, 0),
                code,
                font=label_font,
            )

            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]

            width = text_width + 22
            height = text_height + 16

            positions = [
                (0, 0),
                (0, -38),
                (0, 38),
                (45, 0),
                (-45, 0),
                (45, -38),
                (-45, -38),
                (45, 38),
                (-45, 38),
            ]

            placed = False

            for dx, dy in positions:
                cx = x + dx
                cy = y + dy

                rect = (
                    int(cx - width / 2),
                    int(cy - height / 2),
                    int(cx + width / 2),
                    int(cy + height / 2),
                )

                if (
                    rect[0] < left + 5
                    or rect[1] < top + 5
                    or rect[2] > right - 5
                    or rect[3] > bottom - 5
                ):
                    continue

                collision = any(
                    not (
                        rect[2] + 8 < old[0]
                        or rect[0] - 8 > old[2]
                        or rect[3] + 8 < old[1]
                        or rect[1] - 8 > old[3]
                    )
                    for old in occupied
                )

                if collision:
                    continue

                draw.rounded_rectangle(
                    rect,
                    radius=8,
                    fill="#ffffffEE",
                    outline="#173f32",
                    width=2,
                )

                draw.text(
                    (
                        rect[0] + 11,
                        rect[1] + 8 - bbox[1],
                    ),
                    code,
                    font=label_font,
                    fill="#173f32",
                )

                occupied.append(rect)

                labeled.append({
                    "code": code,
                    "name": str(
                        feature.get("name")
                        or feature.get("external_id")
                        or "Feição sem nome"
                    ),
                    "overlap_hectares": feature.get(
                        "overlap_hectares"
                    ),
                    "percent_of_subject": feature.get(
                        "percent_of_subject"
                    ),
                })

                placed = True
                break

            if not placed:
                continue

    return labeled


def build_analysis_map(
    db: Session,
    analysis: Analysis,
    snapshot: dict,
    output_path: Path,
) -> None:
    subject = _subject_geojson(db, analysis.id)

    buffer_m = _context_buffer_m(
        snapshot.get("area_hectares")
    )

    extent_geometry = _context_extent_geojson(
        db,
        analysis.id,
        buffer_m,
    )

    contexts = []
    overlaps = []

    for index, row in enumerate(snapshot["results"]):
        version_id = UUID(row["source_version_id"])
        color = PALETTE[index % len(PALETTE)]

        context_geom, context_count = _context_geojson(
            db,
            analysis.id,
            version_id,
            buffer_m,
        )

        if context_geom:
            contexts.append(
                {
                    "name": row["source_name"],
                    "institution": row["institution"],
                    "geometry": context_geom,
                    "color": color,
                    "intersects": bool(row["intersects"]),
                    "feature_count": context_count,
                }
            )

        if not row["intersects"]:
            continue

        overlap_geom = _overlap_geojson(
            db,
            analysis.id,
            version_id,
        )

        if overlap_geom:
            overlaps.append(
                {
                    "name": row["source_name"],
                    "institution": row["institution"],
                    "geometry": overlap_geom,
                    "color": color,
                }
            )

    # O enquadramento é determinado pelo buffer do imóvel, e não
    # somente pela extensão das áreas efetivamente sobrepostas.
    bbox = _bbox([extent_geometry])

    width = 1600
    height = 1050

    image = Image.new(
        "RGB",
        (width, height),
        "#f6f8f7",
    )

    draw = ImageDraw.Draw(image, "RGBA")

    title_font = _font(34, True)
    subtitle_font = _font(21, False)
    normal_font = _font(18, False)
    small_font = _font(15, False)
    bold_small_font = _font(15, True)

    draw.rectangle(
        (0, 0, width, 100),
        fill="#173f32",
    )

    draw.text(
        (45, 22),
        "AMAZONIKA GEOESPACIAL",
        font=title_font,
        fill="#ffffff",
    )

    draw.text(
        (45, 62),
        f"Mapa da análise · {snapshot['tracking_code']}",
        font=subtitle_font,
        fill="#d8e8e1",
    )

    map_left = 55
    map_top = 135
    map_right = 1545
    map_bottom = 790

    draw.rectangle(
        (map_left, map_top, map_right, map_bottom),
        fill="#ffffff",
        outline="#b8c8c1",
        width=2,
    )

    project = _projector(
        bbox,
        map_left + 30,
        map_top + 30,
        map_right - 30,
        map_bottom - 30,
    )

    minx, miny, maxx, maxy = bbox

    for step in range(1, 5):
        x = map_left + int(
            (map_right - map_left) * step / 5
        )
        y = map_top + int(
            (map_bottom - map_top) * step / 5
        )

        draw.line(
            (x, map_top, x, map_bottom),
            fill="#e7ece9",
            width=1,
        )
        draw.line(
            (map_left, y, map_right, y),
            fill="#e7ece9",
            width=1,
        )

    # Contexto territorial: feições existentes ao redor do imóvel.
    # Interferentes mantêm a cor da base; demais aparecem discretamente.
    for item in contexts:
        context_outline = (
            item["color"]
            if item["intersects"]
            else "#91a09a"
        )

        _draw_geometry(
            draw,
            item["geometry"],
            project,
            outline=context_outline,
            fill=None,
            width=2,
        )

    # Sobreposição exata: somente a parcela da feição que realmente
    # intersecta a geometria analisada recebe preenchimento forte.
    for item in overlaps:
        color = item["color"]
        fill = color + "55"

        _draw_geometry(
            draw,
            item["geometry"],
            project,
            outline=color,
            fill=fill,
            width=4,
        )

    _draw_geometry(
        draw,
        subject,
        project,
        outline="#075f3f",
        fill="#1d9a6650",
        width=7,
    )

    # GEO-19: identificação das feições individualizadas.
    map_feature_labels = _map_individual_feature_labels(
        db,
        analysis,
        snapshot,
        draw,
        project,
        (
            map_left + 5,
            map_top + 5,
            map_right - 5,
            map_bottom - 5,
        ),
    )

    # Norte
    north_x = map_right - 65
    north_y = map_top + 55

    draw.text(
        (north_x - 8, north_y - 38),
        "N",
        font=_font(22, True),
        fill="#173f32",
    )

    draw.polygon(
        [
            (north_x, north_y - 8),
            (north_x - 12, north_y + 25),
            (north_x + 12, north_y + 25),
        ],
        fill="#173f32",
    )

    # Escala gráfica aproximada
    scale_m, scale_px = _map_scale_meters(
        bbox,
        map_right - map_left,
    )

    sx = map_left + 35
    sy = map_bottom - 35

    draw.line(
        (sx, sy, sx + scale_px, sy),
        fill="#173f32",
        width=5,
    )

    draw.line(
        (sx, sy - 7, sx, sy + 7),
        fill="#173f32",
        width=3,
    )

    draw.line(
        (
            sx + scale_px,
            sy - 7,
            sx + scale_px,
            sy + 7,
        ),
        fill="#173f32",
        width=3,
    )

    scale_label = (
        f"{int(scale_m / 1000)} km"
        if scale_m >= 1000
        else f"{int(scale_m)} m"
    )

    draw.text(
        (sx, sy - 29),
        scale_label,
        font=small_font,
        fill="#173f32",
    )

    legend_y = 825

    draw.text(
        (55, legend_y),
        "LEGENDA",
        font=bold_small_font,
        fill="#173f32",
    )

    legend_y += 35

    draw.rectangle(
        (55, legend_y, 78, legend_y + 18),
        fill="#1d9a6650",
        outline="#075f3f",
        width=3,
    )

    draw.text(
        (90, legend_y - 2),
        "Área analisada",
        font=normal_font,
        fill="#213c32",
    )

    legend_y += 34

    for item in overlaps[:5]:
        draw.rectangle(
            (55, legend_y, 78, legend_y + 18),
            fill=item["color"] + "55",
            outline=item["color"],
            width=3,
        )

        label = f"{item['institution']} · {item['name']}"

        draw.text(
            (90, legend_y - 2),
            label[:95],
            font=normal_font,
            fill="#213c32",
        )

        legend_y += 30

    # Correspondência entre os rótulos do mapa e o PDF.
    if map_feature_labels:
        label_y = max(legend_y + 4, 920)

        for item in map_feature_labels[:3]:
            if label_y > 990:
                break

            name = item["name"]

            if len(name) > 57:
                name = name[:54].rstrip() + "..."

            text_label = f'{item["code"]} — {name}'

            draw.text(
                (55, label_y),
                text_label,
                font=small_font,
                fill="#173f32",
            )

            label_y += 24

        if len(map_feature_labels) > 3:
            draw.text(
                (55, min(label_y, 1012)),
                "Demais feições: consultar as tabelas do relatório.",
                font=small_font,
                fill="#60736b",
            )

    result_count = sum(
        1
        for row in snapshot["results"]
        if row["intersects"]
    )

    result_text = (
        f"{result_count} fonte(s) apresentaram interferência espacial."
        if result_count
        else (
            "Nenhuma sobreposição espacial identificada nas "
            "bases efetivamente consultadas."
        )
    )

    draw.text(
        (850, 830),
        "RESULTADO CARTOGRÁFICO",
        font=bold_small_font,
        fill="#173f32",
    )

    draw.multiline_text(
        (850, 865),
        result_text,
        font=normal_font,
        fill="#213c32",
        spacing=7,
    )

    draw.text(
        (850, 940),
        (
            f"Área: {_fmt_number(snapshot.get('area_hectares'))} ha  ·  "
            "SRC: SIRGAS 2000 / EPSG:4674"
        ),
        font=small_font,
        fill="#566d64",
    )

    draw.text(
        (850, 970),
        f"Análise: {_fmt_datetime(analysis.created_at)}",
        font=small_font,
        fill="#566d64",
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    image.save(
        output_path,
        format="PNG",
        optimize=True,
    )


def _qr_png(url: str) -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)

    image = qr.make_image(
        fill_color="black",
        back_color="white",
    )

    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()



def _register_pdf_fonts() -> None:
    fonts = {
        "AmazonikaSans": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "AmazonikaSansBold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "AmazonikaSerif": "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "AmazonikaSerifBold": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    }

    registered = set(pdfmetrics.getRegisteredFontNames())

    for name, path in fonts.items():
        if name in registered:
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path))
        except Exception:
            pass


def _pdf_font(name: str, fallback: str) -> str:
    return name if name in pdfmetrics.getRegisteredFontNames() else fallback


def _company_logo_path() -> Path:
    assets = Path(__file__).resolve().parents[1] / "assets"
    specific = assets / "amazonika-logo-dossie.png"
    return specific if specific.is_file() else assets / "amazonika-logo.png"


def _sanitize_report_warning(value: str) -> str:
    raw = (value or "").strip()

    if not raw:
        return "Ocorrência registrada durante a consulta da fonte."

    source_name = raw.split(":", 1)[0].strip()

    lowered = raw.lower()

    if (
        "curl" in lowered
        or "/tmp/" in lowered
        or "http://" in lowered
        or "https://" in lowered
        or "--connect-timeout" in lowered
        or "--max-time" in lowered
        or "command '['" in lowered
    ):
        if "cadastro ambiental rural" in lowered or "sicar" in lowered:
            return (
                "Cadastro Ambiental Rural (CAR): o serviço de consulta "
                "do SICAR não respondeu adequadamente durante esta análise."
            )

        return (
            f"{source_name}: a fonte não respondeu adequadamente "
            "durante a execução da análise."
        )

    if len(raw) > 280:
        raw = raw[:277].rstrip() + "..."

    return raw


def _execution_rows_for_report(snapshot: dict) -> list[dict]:
    rows = list(snapshot.get("source_statuses") or [])

    if rows:
        return rows

    return [
        {
            "source_id": row.get("source_id"),
            "source_name": row.get("source_name"),
            "institution": row.get("institution"),
            "status": "ANALYZED",
            "message": None,
            "access_mode": row.get("access_mode"),
            "source_version_id": row.get("source_version_id"),
            "reference_date": row.get("reference_date"),
            "intersects": row.get("intersects"),
            "matched_features": row.get("matched_features"),
            "overlap_hectares": row.get("overlap_hectares"),
            "overlap_percent": row.get("overlap_percent"),
            "nearest_distance_meters": row.get("nearest_distance_meters"),
        }
        for row in snapshot.get("results", [])
    ]


def _pdf_styles():
    _register_pdf_fonts()

    sans = _pdf_font("AmazonikaSans", "Helvetica")
    sans_bold = _pdf_font("AmazonikaSansBold", "Helvetica-Bold")
    serif = _pdf_font("AmazonikaSerif", "Times-Roman")
    serif_bold = _pdf_font("AmazonikaSerifBold", "Times-Bold")

    styles = getSampleStyleSheet()

    styles.add(
        ParagraphStyle(
            name="AmazonikaCoverTitle",
            parent=styles["Title"],
            fontName=serif_bold,
            fontSize=21,
            leading=25,
            textColor=colors.HexColor("#173f32"),
            spaceAfter=3,
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaSubtitle",
            parent=styles["BodyText"],
            fontName=sans,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#5b6f66"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaSection",
            parent=styles["Heading2"],
            fontName=sans_bold,
            fontSize=10.5,
            leading=13,
            textColor=colors.HexColor("#173f32"),
            spaceBefore=7,
            spaceAfter=5,
            keepWithNext=True,
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaBody",
            parent=styles["BodyText"],
            fontName=sans,
            fontSize=8,
            leading=11.3,
            alignment=TA_JUSTIFY,
            textColor=colors.HexColor("#263c33"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaSmall",
            parent=styles["BodyText"],
            fontName=sans,
            fontSize=6.7,
            leading=8.8,
            textColor=colors.HexColor("#60736b"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaSmallCenter",
            parent=styles["BodyText"],
            fontName=sans,
            fontSize=6.5,
            leading=8.3,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#60736b"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaCardLabel",
            parent=styles["BodyText"],
            fontName=sans_bold,
            fontSize=6.2,
            leading=8,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#60736b"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaCardValue",
            parent=styles["BodyText"],
            fontName=serif_bold,
            fontSize=13,
            leading=16,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#173f32"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaTable",
            parent=styles["BodyText"],
            fontName=sans,
            fontSize=5.7,
            leading=7.2,
            textColor=colors.HexColor("#263c33"),
        )
    )

    styles.add(
        ParagraphStyle(
            name="AmazonikaTableBold",
            parent=styles["BodyText"],
            fontName=sans_bold,
            fontSize=5.7,
            leading=7.2,
            textColor=colors.HexColor("#173f32"),
        )
    )

    return styles




def _report_attribute_label(key: str) -> str:
    """Rótulo legível, sem alterar o atributo original."""

    labels = {
        "area_hecta": "Área declarada na base (ha)",
        "codigo_imo": "Código do imóvel",
        "parcela_co": "Código cadastral da parcela",
        "incra_cod_": "Referência INCRA",
        "nome_area": "Denominação da área",
        "municipio_": "Município (código IBGE)",
        "uf_id": "UF (código IBGE)",
        "data_aprov": "Data de aprovação",
        "data_submi": "Data de submissão",
        "natureza": "Natureza cadastral",
        "situacao_i": "Situação do imóvel na base",
        "status": "Status cadastral",
        "tipo_envio": "Tipo de envio",
        "orgao": "Órgão informado na base",
        "registro_c": "Registro cadastral C",
        "registro_d": "Registro cadastral D",
        "registro_m": "Registro cadastral M",
        "transcrica": "Transcrição",
        "PROCESSO": "Processo ANM",
        "DSProcesso": "Identificação do processo ANM",
        "ANO": "Ano do processo",
        "FASE": "Fase do processo",
        "SUBS": "Substância mineral",
        "SUBSTANCIA": "Substância mineral",
        "USO": "Uso informado",
        "AREA_HA": "Área declarada na base (ha)",
        "UF": "Unidade da Federação",
        "ULT_EVENTO": "Último evento registrado",
    }

    return labels.get(key, key.replace("_", " ").strip().capitalize())


def _report_attribute_value(key: str, value: object) -> str:
    """Formata datas conhecidas, preservando os demais valores."""

    raw = str(value)

    if key in {"data_aprov", "data_submi"}:
        try:
            return datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            ).strftime("%d/%m/%Y")
        except ValueError:
            return raw

    return raw


def _append_individual_feature_sections(
    story: list,
    snapshot: dict,
    styles: dict,
) -> None:
    """Capítulos individuais preservados no snapshot da emissão."""

    sections = snapshot.get("feature_sections") or []

    if not sections:
        return

    def safe(value, limit=450):
        if value is None or value == "":
            return "Não informado"
        value = str(value).replace("\\n", " ").replace("\\r", " ")
        return _xml_escape(value[:limit])

    def number(value, decimals=4):
        return _fmt_number(value, decimals) if value is not None else "—"

    # Capítulo próprio: evita título órfão no fim da página.
    story.append(PageBreak())

    story.append(
        Paragraph(
            "5.1. DETALHAMENTO INDIVIDUAL DAS FEIÇÕES",
            styles["AmazonikaSection"],
        )
    )

    story.append(
        Paragraph(
            "As áreas de cada feição representam a interseção "
            "individual com o imóvel. Quando houver coincidência "
            "entre duas ou mais feições, a soma dessas áreas poderá "
            "superar a área territorial única da fonte, apresentada "
            "no resumo consolidado.",
            styles["AmazonikaBody"],
        )
    )

    for source_index, section in enumerate(sections, start=1):
        features = section.get("features") or []

        story.append(Spacer(1, 5 * mm))

        story.append(
            Paragraph(
                f"5.1.{source_index}. "
                f"{safe(section.get('source_name'), 180)}",
                styles["AmazonikaSection"],
            )
        )

        story.append(
            Paragraph(
                f"<b>Órgão/fonte:</b> "
                f"{safe(section.get('institution'), 180)}"
                f"<br/><b>Referência da base:</b> "
                f"{safe(section.get('reference_date'))}"
                f"<br/><b>Feições identificadas:</b> "
                f"{len(features)}",
                styles["AmazonikaBody"],
            )
        )

        summary_rows = [[
            "Feição",
            "Área total (ha)",
            "Interseção (ha)",
            "% imóvel",
            "% feição",
        ]]

        for feature_number, feature in enumerate(features, 1):
            label = (
                feature.get("name")
                or feature.get("external_id")
                or feature.get("feature_id")
                or "Não informado"
            )

            summary_rows.append([
                Paragraph(
                    f"<b>P{feature_number:02d}</b> — {safe(label, 180)}",
                    styles["AmazonikaTable"],
                ),
                number(feature.get("feature_area_hectares")),
                number(feature.get("overlap_hectares")),
                number(feature.get("percent_of_subject"), 2),
                number(feature.get("percent_of_feature"), 2),
            ])

        summary = LongTable(
            summary_rows,
            repeatRows=1,
            colWidths=[
                48 * mm,
                31 * mm,
                31 * mm,
                31 * mm,
                31 * mm,
            ],
            hAlign="LEFT",
        )

        summary.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0),
             colors.HexColor("#126145")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 6.5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#f1f6f3")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.2,
             colors.HexColor("#d5e2db")),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))

        story.append(Spacer(1, 3 * mm))
        story.append(summary)

        feature_title_style = ParagraphStyle(
            "AmazonikaFeatureTitleGeo24",
            parent=styles["AmazonikaBody"],
            keepWithNext=True,
            spaceAfter=3,
        )

        for index, feature in enumerate(features, start=1):
            label = (
                feature.get("name")
                or feature.get("external_id")
                or feature.get("feature_id")
                or "Feição sem identificação"
            )

            # GEO-24: reserva de espaço para título e primeiras linhas.
            # Não impede divisão de tabelas extensas.
            story.append(CondPageBreak(68 * mm))
            story.append(Spacer(1, 3 * mm))
            story.append(
                Paragraph(
                    f"P{index:02d} — {safe(label, 180)}",
                    feature_title_style,
                )
            )

            relation = (
                "Sobreposição de área"
                if feature.get("spatial_relation") == "AREA_OVERLAP"
                else "Contato geométrico sem área mensurável"
            )

            rows = [
                ["INFORMAÇÃO", "VALOR"],
                ["Identificador interno",
                 safe(feature.get("feature_id"))],
                ["Identificador na fonte",
                 safe(feature.get("external_id"))],
                ["Relação espacial", relation],
                ["Área total da feição",
                 f"{number(feature.get('feature_area_hectares'))} ha"],
                ["Área sobreposta",
                 f"{number(feature.get('overlap_hectares'))} ha"],
                ["Percentual do imóvel",
                 f"{number(feature.get('percent_of_subject'), 2)}%"],
                ["Percentual da feição",
                 f"{number(feature.get('percent_of_feature'), 2)}%"],
            ]

            for key, value in sorted(
                (feature.get("attributes") or {}).items(),
                key=lambda pair: str(pair[0]).casefold(),
            ):
                rows.append([
                    safe(_report_attribute_label(str(key)), 100),
                    safe(_report_attribute_value(str(key), value), 450),
                ])

            printable_rows = [
                [
                    Paragraph(str(row[0]), styles["AmazonikaTable"]),
                    Paragraph(str(row[1]), styles["AmazonikaTable"]),
                ]
                for row in rows
            ]

            attributes_table = LongTable(
                printable_rows,
                repeatRows=1,
                colWidths=[55 * mm, 117 * mm],
                hAlign="LEFT",
            )

            attributes_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0),
                 colors.HexColor("#e8f1eb")),
                ("FONTNAME", (0, 0), (-1, 0),
                 "Helvetica-Bold"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.2,
                 colors.HexColor("#d9e2dc")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))

            story.append(attributes_table)

def build_report_pdf(
    snapshot: dict,
    map_path: Path,
    pdf_path: Path,
    verification_url: str,
) -> None:
    """Dossiê territorial (modelo editorial Amazonika).

    Renderiza a identidade visual sem alterar snapshot, cálculo espacial,
    registro de emissão ou arquivos emitidos pela camada de serviço.
    """
    from reportlab.pdfgen import canvas as pdf_canvas
    from reportlab.lib.utils import ImageReader

    _register_pdf_fonts()
    # Fontes do PDF de referência: Carlito Regular/Bold e Caladea Bold.
    # DejaVu permanece fallback para ambientes sem Crosextra.
    dossier_fonts = {
        "DossierCarlito": "/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf",
        "DossierCarlitoBold": "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf",
        "DossierCarlitoItalic": "/usr/share/fonts/truetype/crosextra/Carlito-Italic.ttf",
        "DossierCaladeaBold": "/usr/share/fonts/truetype/crosextra/Caladea-Bold.ttf",
    }
    for font_id, font_path in dossier_fonts.items():
        if font_id not in pdfmetrics.getRegisteredFontNames() and Path(font_path).is_file():
            pdfmetrics.registerFont(TTFont(font_id, font_path))
    sans = _pdf_font("DossierCarlito", _pdf_font("AmazonikaSans", "Helvetica"))
    bold = _pdf_font("DossierCarlitoBold", _pdf_font("AmazonikaSansBold", "Helvetica-Bold"))
    italic = _pdf_font("DossierCarlitoItalic", sans)
    serif = _pdf_font("DossierCaladeaBold", _pdf_font("AmazonikaSerifBold", "Times-Bold"))
    W, H = A4
    M = 15 * mm
    RIGHT = W - M
    CW = W - 2 * M
    BASE = 20 * mm
    GREEN = colors.HexColor("#154B3B")
    DARK = colors.HexColor("#123F34")
    GOLD = colors.HexColor("#BE993C")
    PALE = colors.HexColor("#F3F7F4")
    LINE = colors.HexColor("#D9E2DC")
    MUTED = colors.HexColor("#63776B")
    INK = colors.HexColor("#23392F")
    RED = colors.HexColor("#B52E2A")
    RED_BG = colors.HexColor("#FBE9E8")
    WARN = colors.HexColor("#FFF4D9")
    WARN_INK = colors.HexColor("#886819")
    WHITE = colors.white
    track = str(snapshot.get("tracking_code") or "—")
    is_test = track.upper().startswith("HOMOLOGACAO")
    issuer = snapshot.get("issuer") or {}
    executor = snapshot.get("executor") or {}
    reports = snapshot.get("results") or []
    execution = _execution_rows_for_report(snapshot)
    analyzed = sum(r.get("status") == "ANALYZED" for r in execution)
    hits = sum(r.get("status") == "ANALYZED" and r.get("intersects") is True for r in execution)
    alerts = sum(r.get("status") in ("FAILED", "UNAVAILABLE") for r in execution)
    clear = sum(r.get("status") == "ANALYZED" and r.get("intersects") is False for r in execution)
    issued = datetime.fromisoformat(snapshot["issued_at"]) if snapshot.get("issued_at") else None
    created = datetime.fromisoformat(snapshot["analysis_created_at"]) if snapshot.get("analysis_created_at") else None
    title = str(snapshot.get("analysis_name") or "Análise territorial")
    area = "Ponto" if snapshot.get("area_hectares") is None else f"{_fmt_number(snapshot.get('area_hectares'))} ha"
    output = Path(pdf_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    c = pdf_canvas.Canvas(str(output), pagesize=A4, pageCompression=1)
    c.setTitle(f"Relatório técnico · Dossiê — {track}")
    c.setAuthor("Amazonika Engenharia Ltda")
    page_number = 0
    y = 0.0

    def box(x, top, width, height, bg=WHITE, stroke=LINE, radius=5, line_width=.65):
        c.setLineWidth(line_width)
        c.setStrokeColor(stroke)
        c.setFillColor(bg)
        c.roundRect(x, top - height, width, height, radius, stroke=1, fill=1)

    def txt(value, x, top, size=8, face=None, color=INK, align="left"):
        value = str(value if value is not None else "—")
        c.setFillColor(color)
        c.setFont(face or sans, size)
        if align == "right":
            c.drawRightString(x, top - size, value)
        elif align == "center":
            c.drawCentredString(x, top - size, value)
        else:
            c.drawString(x, top - size, value)

    def para(value, x, top, width, size=8, leading=None, face=None, color=INK, align=TA_LEFT, max_height=None):
        face = face or sans
        leading = leading or size * 1.44
        p = Paragraph(
            _xml_escape(str(value if value is not None else "—")).replace("\n", "<br/>"),
            ParagraphStyle("DossierInternal", fontName=face, fontSize=size,
                           leading=leading, textColor=color, alignment=align,
                           spaceAfter=0, spaceBefore=0),
        )
        _, h = p.wrap(width, H)
        if max_height is not None and h > max_height:
            return h
        p.drawOn(c, x, top - h)
        return h

    def elided(value, width, size, face=None):
        value = str(value if value is not None else "—")
        face = face or sans
        if pdfmetrics.stringWidth(value, face, size) <= width:
            return value
        while value and pdfmetrics.stringWidth(value + "…", face, size) > width:
            value = value[:-1]
        return value.rstrip() + "…"

    def label(value, x, top, size=6.4, color=GOLD):
        t = c.beginText(x, top-size)
        t.setFont(bold, size)
        t.setFillColor(color)
        t.setCharSpace(.85)
        t.textOut(str(value).upper())
        # PDF text-state tracking (Tc) persists across BT/ET in some viewers.
        # Reset explicitly to avoid spacing leaking into later paragraphs/footer.
        t.setCharSpace(0)
        c.drawText(t)

    def page_footer():
        c.setStrokeColor(LINE)
        c.setLineWidth(.65)
        c.line(M, 13 * mm, RIGHT, 13 * mm)
        # Limit the code to the left third; never overlap CNPJ/page number.
        footer_text = elided(f"Amazonika Geoespacial · {track}", 77 * mm, 5.8, sans)
        txt(footer_text, M, 12.7 * mm, 5.8, sans, MUTED)
        txt("CNPJ 49.158.834/0001-19", W/2, 12.7 * mm, 5.8, sans, MUTED, "center")
        txt(f"Página {page_number}", RIGHT, 12.7 * mm, 6.2, bold, DARK, "right")

    def small_header():
        draw_logo(M, H - 5.4*mm, 13.5*mm, 13.5*mm)
        label("A M A Z O N I K A   E N G E N H A R I A", M + 16*mm, H-11*mm, 6.3, GREEN)
        txt("RELATÓRIO DE ANÁLISE TERRITORIAL", RIGHT, H-12.6*mm, 5.9, sans, MUTED, "right")
        c.setStrokeColor(LINE)
        c.line(M, H - 21.0*mm, RIGHT, H - 21.0*mm)

    def next_page(heading=None):
        nonlocal page_number, y
        if page_number:
            page_footer()
            c.showPage()
        page_number += 1
        small_header()
        y = H - 29 * mm
        if heading:
            heading_bar(heading)

    def ensure(height, heading=None):
        nonlocal y
        if y - height < BASE:
            next_page(heading)

    def heading_bar(value, index=None, color=GREEN):
        nonlocal y
        ensure(21 * mm)
        if index is not None:
            box(M, y, 9 * mm, 9 * mm, color, color, radius=2)
            txt(str(index), M+4.5*mm, y-1.1*mm, 9, bold, WHITE, "center")
            x = M+13*mm
        else:
            x = M
        txt(str(value).upper(), x, y-1*mm, 9.5, bold, DARK)
        c.setStrokeColor(LINE)
        c.line(x, y - 12 * mm, RIGHT, y - 12 * mm)
        y -= 17 * mm

    def metric_card(x, top, width, height, name, value, accent=GREEN):
        box(x, top, width, height, WHITE, LINE, radius=5)
        c.setFillColor(accent)
        c.roundRect(x+1, top-2.8, width-2, 2.8, 1.2, stroke=0, fill=1)
        label(name, x+9, top-10, 6.1, GOLD)
        val = elided(value, width-18, 15.2, serif)
        txt(val, x+9, top-24, 15.2, serif, accent)

    def draw_logo(x, top, width=20*mm, height=16*mm, bg=WHITE):
        path = _company_logo_path()
        if path.exists():
            try:
                c.drawImage(str(path), x, top-height, width, height,
                            preserveAspectRatio=True, anchor="c", mask="auto")
                return
            except Exception:
                pass
        box(x, top, width, height, bg, bg, radius=4)
        txt("A", x+width/2, top-2, 20, serif, GREEN, "center")

    def draw_map(x, top, width, height):
        box(x, top, width, height, WHITE, LINE, radius=2)
        try:
            c.drawImage(ImageReader(str(map_path)), x+2, top-height+2,
                        width-4, height-4, preserveAspectRatio=True,
                        anchor="c", mask="auto")
        except Exception:
            para("Mapa não disponível neste documento.", x+8, top-15, width-16, 8)

    def note_block(top, text_value, *, danger=False, width=CW, x=M):
        sz=7.4
        measure = Paragraph(_xml_escape(str(text_value)), ParagraphStyle(
            "DossierNoteMeasured", fontName=sans, fontSize=sz, leading=10.6,
            textColor=INK))
        _, height = measure.wrap(width-29, H)
        h = max(29*mm, height+30)
        box(x, top, width, h, RED_BG if danger else PALE, RED if danger else LINE)
        c.setFillColor(RED if danger else GREEN)
        c.rect(x+1, top-h+3, 3.3, h-6, fill=1, stroke=0)
        txt("INTERFERÊNCIAS IDENTIFICADAS" if danger else "RESULTADO DA ANÁLISE", x+15, top-8, 7, bold, RED if danger else DARK)
        para(text_value, x+15, top-20, width-29, sz, leading=10.6, color=INK)
        return h

    def qr_box(x, top, width, height):
        box(x, top, width, height, WHITE, LINE)
        box(x, top, width, 12*mm, GREEN, GREEN, radius=4)
        label("VERIFICAÇÃO", x+8, top-3.3*mm, 7, WHITE)
        if is_test:
            para("DOCUMENTO DE TESTE\nSEM VALIDADE OFICIAL\nSEM QR CODE", x+10, top-21*mm, width-20, 7, 11, bold, RED, TA_CENTER)
        else:
            try:
                qr = ImageReader(io.BytesIO(_qr_png(verification_url)))
                side = min(width-23, 42*mm)
                c.drawImage(qr, x+(width-side)/2, top-14*mm-side,
                            side, side, preserveAspectRatio=True, mask="auto")
            except Exception:
                para("Verificação: " + verification_url, x+8, top-21*mm, width-16, 6)
        label("CÓDIGO", x+10, top-height+21*mm, 6, GOLD)
        txt(elided(track, width-18, 8.1, bold), x+10, top-height+16*mm, 8.1, bold, DARK)
        para("Consulte a autenticidade pelo QR Code." if not is_test else
             "Documento não registrado como emissão oficial.",
             x+10, top-height+12*mm, width-20, 6.2, 8, color=MUTED)

    # PÁGINA 1 · CAPA TÉCNICA (referência: relatorio-2-dossie.pdf)
    page_number=1
    c.setFillColor(GREEN)
    c.rect(0, H-81*mm, W, 81*mm, fill=1, stroke=0)
    c.setFillColor(GOLD)
    c.rect(0, H-81*mm, W, 1.5*mm, fill=1, stroke=0)
    c.rect(0, H-2.0*mm, 48*mm, 2*mm, fill=1, stroke=0)
    # Topografia minimalista: curvas de nível gráficas originais, sem mapas externos.
    c.saveState()
    c.setStrokeColor(colors.HexColor("#356A56"))
    c.setLineWidth(.35)
    for k in range(11):
        p=c.beginPath()
        base_x=71*mm+(k%3)*4*mm
        base_y=H-(12+k*5.3)*mm
        p.moveTo(base_x,base_y)
        p.curveTo(base_x+24*mm,base_y+13*mm,base_x+35*mm,base_y-13*mm,base_x+63*mm,base_y+4*mm)
        c.drawPath(p,stroke=1,fill=0)
    c.restoreState()
    # Selo branco da capa com a logomarca fornecida pelo cliente.
    box(M, H-11*mm, 19*mm, 19*mm, WHITE, WHITE, radius=5)
    draw_logo(M+1.5*mm, H-12.5*mm, 16*mm, 16*mm)
    txt("AMAZONIKA ENGENHARIA LTDA", M+24*mm, H-17.0*mm, 8.4, bold, WHITE)
    label("T O P O G R A F I A  E  M E I O  A M B I E N T E", M+24*mm, H-24.2*mm, 4.6, colors.HexColor("#DAE8DE"))
    txt("CNPJ 49.158.834/0001-19", RIGHT, H-17.0*mm, 6.1, sans, WHITE, "right")
    txt("www.amazonikaengenharia.com.br", RIGHT, H-24.2*mm, 6.1, sans, WHITE, "right")
    label("R E L A T Ó R I O   T É C N I C O   ·   D O S S I Ê", M, H-39*mm, 7.2, GOLD)
    txt("Análise Territorial", M, H-45*mm, 26, serif, WHITE)
    para(title, M, H-64*mm, 102*mm, 10.3, 13, color=colors.HexColor("#E4EDE7"))
    label("ÁREA ANALISADA", RIGHT-46*mm, H-53*mm, 6.2, GOLD)
    txt(elided(area, 46*mm, 13, serif), RIGHT, H-61*mm, 13, serif, GOLD, "right")
    txt(elided(str(snapshot.get("geometry_kind") or "—"), 23*mm, 6.2, bold), RIGHT-47*mm, H-72*mm, 6.2, bold, WHITE)
    txt("SIRGAS 2000 · EPSG:4674", RIGHT, H-72*mm, 5.7, sans, WHITE, "right")

    y=H-88*mm
    left_w=55*mm
    gap=6*mm
    right_x=M+left_w+gap
    right_w=RIGHT-right_x
    # Ficha de identificação na coluna esquerda.
    id_h=92*mm
    box(M,y,left_w,id_h,WHITE,LINE)
    box(M,y,left_w,12*mm,GREEN,GREEN)
    label("IDENTIFICAÇÃO",M+7,y-3*mm,7,WHITE)
    identification=[
        ("SISTEMA EMISSOR",snapshot.get("system") or "Amazonika Geoespacial"),
        ("RESPONSÁVEL PELA ANÁLISE",executor.get("name") or "Não identificado"),
        ("USUÁRIO EMISSOR",issuer.get("name") or "Não identificado"),
        ("DATA/HORA DA ANÁLISE",_fmt_datetime(created)),
        ("DATA/HORA DA EMISSÃO",_fmt_datetime(issued)),
        ("GEOMETRIA",snapshot.get("geometry_kind") or "—"),
        ("SRC","SIRGAS 2000 · EPSG:4674"),
        ("PERÍMETRO",f"{_fmt_number(snapshot.get('perimeter_meters'),2)} m" if snapshot.get("perimeter_meters") is not None else "—"),
    ]
    cursor=y-15*mm
    for k,v in identification:
        label(k,M+7,cursor,5.3,GOLD)
        cursor-=6.0*mm
        h=para(v,M+7,cursor,left_w-14*mm,6.2,7.5,bold,INK)
        cursor-=max(h,8)+4.7
        if cursor<y-id_h+5*mm:
            break
    qr_top=y-id_h-5*mm
    qr_h=78*mm
    qr_box(M,qr_top,left_w,qr_h)
    # Card de indicadores 2x2.
    card_gap=3.4*mm
    card_w=(right_w-card_gap)/2
    card_h=25*mm
    metric_card(right_x,y,card_w,card_h,"ÁREA ANALISADA",area,GREEN)
    metric_card(right_x+card_w+card_gap,y,card_w,card_h,"BASES ANALISADAS",f"{analyzed}/{len(execution)}",GREEN)
    metric_card(right_x,y-card_h-card_gap,card_w,card_h,"INTERFERÊNCIAS",str(hits),RED if hits else GREEN)
    metric_card(right_x+card_w+card_gap,y-card_h-card_gap,card_w,card_h,"ALERTAS",str(alerts),GREEN if alerts==0 else WARN_INK)
    verdict_top=y-2*card_h-card_gap-4*mm
    verdict_h=19*mm
    box(right_x,verdict_top,right_w,verdict_h,RED_BG if hits else PALE,RED if hits else LINE)
    c.setFillColor(RED if hits else GREEN)
    c.rect(right_x+.7,verdict_top-verdict_h+2,2.6,verdict_h-4,stroke=0,fill=1)
    label("VEREDITO DA ANÁLISE",right_x+9,verdict_top-4.2*mm,6.3,RED if hits else GREEN)
    txt(f"{hits} interferência(s) identificada(s)" if hits else "Sem interferência identificada",
        right_x+9,verdict_top-10.0*mm,11,serif,RED if hits else GREEN)
    map_top=verdict_top-verdict_h-4*mm
    map_h=61*mm
    draw_map(right_x,map_top,right_w,map_h)
    c.setFillColor(GOLD)
    c.rect(right_x,map_top-map_h-3.5*mm,1.2*mm,5.3*mm,stroke=0,fill=1)
    para("Figura 1 — Contexto territorial e interferências identificadas.",right_x+4*mm,
         map_top-map_h-3.7*mm,right_w-4*mm,6.1,8,color=MUTED)
    summary_top=map_top-map_h-12*mm
    if summary_top-26*mm>BASE:
        desc=(f"Foram identificadas interferências em {hits} fonte(s) territorial(is). "
              "A interpretação deve considerar as bases e suas datas de referência."
              if hits else "Não foram identificadas interferências nas bases efetivamente consultadas.")
        note_block(summary_top,desc,danger=bool(hits),width=right_w,x=right_x)
    # PÁGINA 2 · RESULTADOS CONSOLIDADOS E FICHAS DE INTERFERÊNCIA
    next_page()
    heading_bar("BASES TERRITORIAIS CONSULTADAS",1)
    widths=[(CW-4*3.1*mm)/5]*5
    for i,(k,v) in enumerate([
        ("PREVISTAS",len(execution)),("ANALISADAS",analyzed),
        ("INTERFEREM",hits),("SEM INTERFERÊNCIA",clear),("INDISPONÍVEIS",alerts),
    ]):
        x=M+i*(widths[0]+3.1*mm)
        metric_card(x,y,widths[0],20*mm,k,str(v),RED if i==2 and hits else GREEN)
    y-=25*mm

    # Quadro de fontes: linhas proporcionais com quebra automática.
    col=[52*mm,24*mm,30*mm,18*mm,24*mm]
    col.append(CW-sum(col))
    headers=["FONTE / INSTITUIÇÃO","SITUAÇÃO","FEIÇÕES","ÁREA (ha)","% DA ÁREA","REFERÊNCIA"]
    def source_table_header():
        nonlocal y
        c.setFillColor(GREEN)
        c.rect(M,y-10*mm,CW,10*mm,stroke=0,fill=1)
        left=M
        for label_value,w in zip(headers,col):
            txt(label_value,left+3,y-3*mm,5.45,bold,WHITE)
            left+=w
        y-=10*mm
    source_table_header()
    for row in execution:
        ensure(17*mm,"BASES TERRITORIAIS CONSULTADAS — CONTINUAÇÃO")
        if y==H-46*mm:
            source_table_header()
        h=14*mm
        c.setFillColor(WHITE if int((H-y)//h)%2 else PALE)
        c.rect(M,y-h,CW,h,fill=1,stroke=0)
        name=f"{row.get('source_name') or '—'}\n{row.get('institution') or '—'}"
        para(name,M+3,y-3*mm,col[0]-6,5.8,7.6)
        status=("INTERFERE" if row.get("intersects") is True else
                "SEM INTERFERÊNCIA" if row.get("status")=="ANALYZED" else str(row.get("status") or "—"))
        txt(elided(status,col[1]-5,5.3,bold),M+col[0]+3,y-4*mm,5.3,bold,RED if status=="INTERFERE" else GREEN)
        x=M+col[0]+col[1]
        vals=[str(row.get("matched_features") or 0),_fmt_number(row.get("overlap_hectares") or 0),
              _fmt_number(row.get("overlap_percent") or 0,2),str(row.get("reference_date") or "—")]
        for v,w in zip(vals,col[2:]):
            txt(elided(v,w-5,5.9),x+3,y-4*mm,5.9,sans,INK)
            x+=w
        c.setStrokeColor(LINE)
        c.line(M,y-h,RIGHT,y-h)
        y-=h
    y-=8*mm

    # Resultado executivo.
    desc=(f"Foram identificadas interferências espaciais em {hits} fonte(s) territorial(is). "
          "Os percentuais de fontes distintas não devem ser somados como área única; "
          "cada ato cadastral deve ser confirmado junto ao órgão competente."
          if hits else "Não foram identificadas sobreposições nas bases efetivamente consultadas. "
          "A ausência de resultado não equivale a certidão negativa.")
    ensure(40*mm)
    nh=note_block(y,desc,danger=bool(hits))
    y-=nh+9*mm

    if hits:
        heading_bar("FICHA DAS INTERFERÊNCIAS",2)
        for row in reports:
            if not row.get("intersects"):
                continue
            ensure(41*mm,"FICHA DAS INTERFERÊNCIAS — CONTINUAÇÃO")
            h=34*mm
            box(M,y,CW,h,WHITE,LINE)
            c.setFillColor(RED)
            c.rect(M+1,y-h+3,3,h-6,stroke=0,fill=1)
            txt(elided(row.get("source_name") or "Fonte",CW-42*mm,10,serif),M+10,y-7*mm,10,serif,GREEN)
            label(f"{row.get('institution') or '—'} · Referência {row.get('reference_date') or '—'}",
                  M+10,y-15*mm,5.8,MUTED)
            data=[("FEIÇÕES",str(row.get("matched_features") or 0)),
                  ("ÁREA (ha)",_fmt_number(row.get("overlap_hectares") or 0)),
                  ("% DA ÁREA",_fmt_number(row.get("overlap_percent") or 0,2))]
            for i,(k,v) in enumerate(data):
                x=M+10*mm+i*52*mm
                label(k,x,y-22*mm,5.3,GOLD)
                txt(v,x,y-26*mm,7.9,bold,INK)
            y-=h+5*mm
    sanitized=[]
    for warning in snapshot.get("warnings") or []:
        msg=_sanitize_report_warning(str(warning))
        if msg and msg not in sanitized:
            sanitized.append(msg)
    if sanitized:
        ensure(24*mm,"ADVERTÊNCIAS DA EXECUÇÃO")
        heading_bar("ADVERTÊNCIAS DA EXECUÇÃO")
        for item in sanitized:
            ph=Paragraph(_xml_escape(item),ParagraphStyle("warn",fontName=sans,fontSize=7,leading=10))
            _,h=ph.wrap(CW-18,H)
            ensure(h+18)
            box(M,y,CW,h+15,WARN,LINE)
            para(item,M+9,y-7,CW-18,7,10,color=WARN_INK)
            y-=h+20
    ensure(29*mm)
    box(M,y,CW,26*mm,WARN,colors.HexColor("#DCC78C"))
    label("LIMITAÇÕES E RESPONSABILIDADE TÉCNICA",M+9,y-5*mm,6.6,WARN_INK)
    para("Resultados limitados às bases, versões e geometrias efetivamente processadas. "
         "A ausência de interferência não constitui certidão negativa e não substitui "
         "atos, anuências ou manifestações dos órgãos competentes.",
         M+9,y-12*mm,CW-18,7.1,10,color=INK)
    y-=31*mm

    # DETALHAMENTO INDIVIDUAL DAS FEIÇÕES · FICHAS EDITORIAIS
    sections=snapshot.get("feature_sections") or []
    if sections:
        next_page()
        heading_bar("DETALHAMENTO INDIVIDUAL DAS FEIÇÕES",3)
        para("As áreas de interseção são individuais. Havendo feições coincidentes, a soma pode "
             "superar a área territorial única informada no resumo por fonte.",M,y,CW,7.1,10,color=MUTED)
        y-=16*mm
        for source_idx, section in enumerate(sections,1):
            features=section.get("features") or []
            ensure(25*mm,"DETALHAMENTO DAS FEIÇÕES — CONTINUAÇÃO")
            box(M,y,CW,20*mm,GREEN,GREEN)
            txt(elided(section.get("source_name") or "Fonte territorial",CW-20,11,bold),
                M+9,y-4*mm,11,bold,WHITE)
            txt(f"{section.get('institution') or '—'} · Base {section.get('reference_date') or '—'} · {len(features)} feição(ões)",
                M+9,y-12*mm,6.4,sans,colors.HexColor("#DCE9E1"))
            y-=27*mm
            for feature_idx, feature in enumerate(features,1):
                # Uma ficha por página em conjuntos reduzidos evita
                # continuação de poucas linhas e facilita impressão.
                if feature_idx > 1 and len(features) <= 12:
                    next_page("DETALHAMENTO INDIVIDUAL DAS FEIÇÕES")
                identifier=(f"P{feature_idx:02d}" if len(sections)==1 else f"C{source_idx}-P{feature_idx:02d}")
                feature_name=str(feature.get("name") or feature.get("external_id") or feature.get("feature_id") or "Sem identificação")
                attrs=sorted((feature.get("attributes") or {}).items(),key=lambda v:str(v[0]).casefold())
                relations="Sobreposição de área" if feature.get("spatial_relation")=="AREA_OVERLAP" else "Contato geométrico sem área mensurável"
                pairs=[("Identificador na fonte",feature.get("external_id") or "—"),
                       ("Relação espacial",relations),
                       ("Identificador interno",feature.get("feature_id") or "—")]
                pairs += [(_report_attribute_label(str(k)),_report_attribute_value(str(k),v)) for k,v in attrs]
                ensure(50*mm,"DETALHAMENTO DAS FEIÇÕES — CONTINUAÇÃO")
                title_h=16*mm
                box(M,y,CW,title_h,PALE,LINE)
                box(M+4,y-3*mm,17*mm,10*mm,GREEN,GREEN,radius=2)
                txt(identifier,M+12.5*mm,y-4.2*mm,7.4,bold,WHITE,"center")
                para(elided(feature_name,CW-34*mm,9,bold),M+25*mm,y-4.5*mm,CW-33*mm,9,11,bold,GREEN)
                y-=title_h+4*mm
                metrics=[("ÁREA TOTAL",f"{_fmt_number(feature.get('feature_area_hectares'))} ha"),
                         ("SOBREPOSIÇÃO",f"{_fmt_number(feature.get('overlap_hectares'))} ha"),
                         ("% DO IMÓVEL",f"{_fmt_number(feature.get('percent_of_subject'),2)}%"),
                         ("% DA FEIÇÃO",f"{_fmt_number(feature.get('percent_of_feature'),2)}%")]
                g=2.6*mm
                w=(CW-3*g)/4
                for i,(k,v) in enumerate(metrics):
                    x=M+i*(w+g)
                    box(x,y,w,18*mm,WHITE,LINE)
                    label(k,x+6,y-4*mm,5.6,GOLD)
                    txt(elided(v,w-12,8.5,bold),x+6,y-9*mm,8.5,bold,GREEN)
                y-=23*mm
                # Atributos originais: paginação por registro, sem truncar informação.
                for k,v in pairs:
                    k=str(k)
                    v=str(v if v not in (None,"") else "Não informado")
                    max_label_w=62*mm
                    value_w=CW-max_label_w-18
                    key_p=Paragraph(_xml_escape(k),ParagraphStyle("k",fontName=bold,fontSize=6.5,leading=9,textColor=MUTED))
                    val_p=Paragraph(_xml_escape(v),ParagraphStyle("v",fontName=sans,fontSize=6.7,leading=9.2,textColor=INK))
                    _,kh=key_p.wrap(max_label_w,H)
                    _,vh=val_p.wrap(value_w,H)
                    # Compact editorial attributes: retain readable text and
                    # preserve room for the mandatory end-of-report certificate.
                    row_h=max(6.35*mm,max(kh,vh)+4.2)
                    if y-row_h<BASE:
                        next_page("FICHA DE FEIÇÃO — CONTINUAÇÃO")
                        box(M,y,CW,13*mm,PALE,LINE)
                        txt(elided(identifier+" — "+feature_name,CW-18,8,bold),M+7,y-3*mm,8,bold,GREEN)
                        y-=17*mm
                    c.setFillColor(WHITE)
                    c.rect(M,y-row_h,CW,row_h,fill=1,stroke=0)
                    c.setStrokeColor(LINE)
                    c.line(M,y-row_h,RIGHT,y-row_h)
                    key_p.drawOn(c,M+7,y-2.1-kh)
                    val_p.drawOn(c,M+max_label_w+10,y-2.1-vh)
                    y-=row_h
                y-=5*mm

    if not sections:
        ensure(22*mm)
        label("DETALHAMENTO INDIVIDUAL",M,y,7,GREEN)
        para("Nenhuma feição individualizada foi registrada para as fontes consultadas.",
             M,y-10,CW,8)
        y-=22*mm

    # Fechamento obrigatório do dossiê. A ficha de rastreabilidade pertence
    # ao FINAL do relatório, após todas as feições, mesmo com muitas páginas.
    def final_verification():
        nonlocal y
        required = 62 * mm
        if y - required < BASE:
            next_page()
        top = y
        height = 61 * mm
        box(M, top, CW, height, WHITE, LINE, radius=5)
        c.setFillColor(GREEN)
        c.roundRect(M, top-12*mm, CW, 12*mm, 4, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.rect(M+0.8, top-12*mm+0.8, 2.8, 11*mm, fill=1, stroke=0)
        label("VERIFICAÇÃO E RASTREABILIDADE", M+9*mm, top-4.1*mm, 7.2, WHITE)

        content_top=top-15*mm
        qr_side=37*mm
        qr_x=M+8*mm
        qr_bottom=top-55*mm
        box(qr_x, content_top, qr_side, qr_side, WHITE, LINE, radius=4)
        if is_test:
            para("DOCUMENTO DE TESTE\nSEM VALIDADE OFICIAL\nSEM QR CODE", qr_x+3*mm,
                 content_top-12*mm, qr_side-6*mm, 6.8, 10, bold, RED, TA_CENTER)
        else:
            try:
                c.drawImage(ImageReader(io.BytesIO(_qr_png(verification_url))),
                            qr_x+2*mm, content_top-qr_side+2*mm,
                            qr_side-4*mm, qr_side-4*mm,
                            preserveAspectRatio=True, mask="auto")
            except Exception:
                para("Consulte a autenticidade pelo código de rastreio.",
                     qr_x+3*mm, content_top-11*mm, qr_side-6*mm, 6.4)

        mid_x=M+51*mm
        mid_w=69*mm
        label("CÓDIGO",mid_x, content_top-1*mm, 6.4, GOLD)
        txt(elided(track, mid_w, 12, serif),mid_x,content_top-6*mm,12,serif,GREEN)
        data=[("Sistema",snapshot.get("system") or "Amazonika Geoespacial"),
              ("Emissor",issuer.get("name") or "Não identificado"),
              ("Emissão",_fmt_datetime(issued))]
        cur=content_top-16*mm
        for field,value in data:
            txt(field,mid_x,cur,6.4,sans,MUTED)
            para(value,mid_x+17*mm,cur,mid_w-18*mm,6.5,8.2,bold,INK)
            cur-=7*mm
        para("Documento não oficial; não registrado como emissão." if is_test else
             "Aponte a câmera para consultar a emissão registrada.",
             mid_x,content_top-39*mm,mid_w,6.3,8.5,italic,MUTED)
        c.setStrokeColor(LINE)
        c.line(M+123*mm,top-14*mm,M+123*mm,top-56*mm)
        company_x=M+126*mm
        company_w=CW-130*mm
        para("AMAZONIKA ENGENHARIA LTDA",company_x,content_top-1*mm,company_w,6.4,8.3,bold,GREEN)
        para("Av. Almirante Barroso 620-B\nCEP 68900-401\nBairro Central · Macapá/AP\n"
             "CNPJ 49.158.834/0001-19\n96 98803-6439 / 96 9141-0943\n"
             "www.amazonikaengenharia.com.br\namazonika@amazonikaengenharia.com.br",
             company_x,content_top-9*mm,company_w,5.35,7.2,sans,MUTED)
        y-=height+5*mm

    final_verification()
    page_footer()
    c.save()


def issue_territorial_report(
    db: Session,
    analysis: Analysis,
    issuer: User,
) -> ReportEmission:
    if analysis.status != "COMPLETED":
        raise ValueError(
            "A análise precisa estar concluída antes da emissão do relatório."
        )

    settings = get_settings()

    issued_at = datetime.now(timezone.utc)

    tracking_code = (
        f"AG-{issued_at.astimezone(LOCAL_TZ).year}-"
        f"{uuid4().hex[:8].upper()}"
    )

    public_token = secrets.token_urlsafe(32)

    report_dir = (
        Path(settings.storage_dir)
        / "reports"
        / tracking_code
    )

    report_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    map_path = report_dir / "mapa-analise.png"
    pdf_path = report_dir / "relatorio.pdf"
    metadata_path = report_dir / "metadata.json"

    snapshot = _snapshot(
        db,
        analysis,
        issuer,
        tracking_code,
        issued_at,
    )

    emission = ReportEmission(
        analysis_id=analysis.id,
        issued_by_user_id=issuer.id,
        tracking_code=tracking_code,
        public_token=public_token,
        issued_at=issued_at,
        status="GENERATING",
        analysis_name=analysis.name,
        analysis_snapshot=snapshot,
    )

    db.add(emission)
    db.commit()
    db.refresh(emission)

    try:
        verification_url = (
            f"{settings.public_base_url.rstrip('/')}"
            f"/api/v1/reports/verify/{public_token}"
        )

        build_analysis_map(
            db,
            analysis,
            snapshot,
            map_path,
        )

        build_report_pdf(
            snapshot,
            map_path,
            pdf_path,
            verification_url,
        )

        digest = hashlib.sha256(
            pdf_path.read_bytes()
        ).hexdigest()

        metadata = {
            "tracking_code": tracking_code,
            "public_token": public_token,
            "pdf_sha256": digest,
            "analysis_snapshot": snapshot,
        }

        metadata_path.write_text(
            json.dumps(
                metadata,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        emission.status = "READY"
        emission.pdf_path = str(pdf_path)
        emission.map_path = str(map_path)
        emission.pdf_sha256 = digest
        emission.error_message = None

        db.commit()
        db.refresh(emission)

        return emission

    except Exception as exc:
        emission.status = "FAILED"
        emission.error_message = str(exc)[:2000]
        db.commit()
        raise

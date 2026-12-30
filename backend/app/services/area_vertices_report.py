"""Cálculo analítico da área e Relatório de vértices M, P e V.

Formato dos modelos enviados pelo Plinio (30/12/2026): Times, título azul, tabelas
pretas com cabeçalho cinza e o bloco do responsável técnico centralizado.
Os números saem de prepare_parcels(), os mesmos da planta e do memorial.
"""
from __future__ import annotations

import io
import math
import re
from xml.sax.saxutils import escape

from pyproj import CRS, Transformer
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.plant_memorial_v2 import Parcel, _br_number, _dms

BLUE = colors.HexColor("#0000FF")
HEAD = colors.HexColor("#C0C0C0")
MARGIN = 72
FOOTER = "Documento técnico gerado pelo sistema."
FOOTER_NAME = "Amazônika Geoespacial"
_CODE = re.compile(r"(?:^|-)([MPV])-[^-]+$", re.IGNORECASE)


def _style(size, *, bold=False, color=colors.black, leading=None):
    return ParagraphStyle(
        f"r{size}{bold}", fontName="Times-Bold" if bold else "Times-Roman", fontSize=size,
        leading=leading or size * 1.15, alignment=1, textColor=color)


def _p(text, size=10, **kw):
    return Paragraph(escape(str(text)), _style(size, **kw))


def _azimuth_dms(degrees: float) -> str:
    """Grau, minuto e segundo inteiro (pedido do Plinio, 30/12/2026)."""
    total = round((degrees % 360) * 3600) % (360 * 3600)
    return f"{total // 3600:02d}°{total % 3600 // 60:02d}'{total % 60:02d}\""


def _municipality(value: str | None) -> str:
    """"Macapá-AP; Porto Grande-AP" (cadastro da peça) vira "MACAPÁ - AP / PORTO GRANDE - AP"."""
    names = [re.sub(r"\s*[-/]\s*([A-Za-z]{2})$", r" - \1", name.strip())
             for name in re.split(r"[;,]", value or "") if name.strip()]
    return " / ".join(names).upper() or "NÃO INFORMADO"


def _utm(parcels: list[Parcel]):
    """Mesmo fuso da planta: média de todos os vértices, SIRGAS 2000 (GRS80)."""
    points = [pt for parcel in parcels for pt in parcel.points]
    lon = sum(p[0] for p in points) / len(points)
    lat = sum(p[1] for p in points) / len(points)
    zone = max(1, min(60, int((lon + 180) // 6) + 1))
    south = lat < 0
    crs = CRS.from_proj4(f"+proj=utm +zone={zone} {'+south' if south else ''} "
                         "+ellps=GRS80 +units=m +no_defs")
    return Transformer.from_crs("EPSG:4674", crs, always_xy=True), f"{zone}{'S' if south else 'N'}"


def _professional_block(professional: dict) -> KeepTogether:
    def get(key):
        return str(professional.get(key) or "").strip()

    lines = [get("full_name").upper(), get("profession").upper()]
    lines += [part.strip().upper() for part in re.split(r"[;\n]", get("specialization"))]
    documents = [f"{label}: {get(key)}" for key, label in (("cpf", "CPF"), ("rg", "RG")) if get(key)]
    lines.append(" ".join(documents))
    crea = get("crea")
    if crea:
        lines.append(crea if crea.upper().startswith("CREA") else "CREA: " + crea)
    if get("visto"):
        visto = "VISTO " + re.sub(r"^VISTO\s*:?\s*", "", get("visto"), flags=re.IGNORECASE)
        if crea:
            lines[-1] += " " + visto
        else:
            lines.append(visto)
    if get("incra_code"):
        lines.append("CÓD. CREDENCIADO: " + get("incra_code"))
    if get("art"):
        lines.append("ART: " + get("art"))
    return KeepTogether([Spacer(1, 48), _p("_" * 39, 12)] + [_p(line, 12) for line in lines if line])


def _build(story, *, title: str, pagesize) -> bytes:
    buffer = io.BytesIO()

    def footer(pdf, doc):
        pdf.saveState()
        pdf.setFillColor(BLUE)
        pdf.setFont("Times-BoldItalic", 8)
        pdf.drawString(MARGIN, 40, FOOTER_NAME)
        x = MARGIN + pdf.stringWidth(FOOTER_NAME, "Times-BoldItalic", 8)
        pdf.setFillColor(colors.black)
        pdf.setFont("Times-Roman", 7)
        pdf.drawString(x, 40, f" - {FOOTER} Pág: {doc.page}")
        pdf.restoreState()

    SimpleDocTemplate(
        buffer, pagesize=pagesize, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6,
        topMargin=64, bottomMargin=58, title=title,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def _table(rows, widths, header_rows=1):
    table = Table(rows, colWidths=widths, repeatRows=header_rows)
    style = [("GRID", (0, 0), (-1, -1), .6, colors.black),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
             ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    if header_rows:
        style.append(("BACKGROUND", (0, 0), (-1, header_rows - 1), HEAD))
    table.setStyle(TableStyle(style))
    return table


def build_area_report(parcels: list[Parcel], *, title: str, municipality: str | None,
                      professional: dict) -> bytes:
    """Área no SGL, azimute de Puissant e distância horizontal (MTGIR 3ª edição, 3.8)."""
    missing = [p.names[i] for p in parcels for i, h in enumerate(p.altitudes)
               if h is None or not math.isfinite(h)]
    if missing:
        listed = ", ".join(missing[:8]) + (f" e mais {len(missing) - 8}" if len(missing) > 8 else "")
        raise ValueError(f"A área no SGL exige a altitude geométrica (h) de todos os vértices. Falta em: {listed}.")
    transformer, _ = _utm(parcels)
    widths = [68, 66, 68, 44, 68, 56, 54, 158, 62, 66]
    total = sum(widths)
    left = ParagraphStyle("left", parent=_style(10), alignment=0)
    head = ["De", "Latitude", "Longitude", "Altitude", "Para", "Azim. 3ªEd.", "Dist. 3ªEd.",
            "Confrontante", "Coord. N(Y)", "Coord. E(X)"]
    story = [_p("Cálculo analítico de Área (SGL), Azimutes, Distâncias e Coordenadas Geográficas",
                14, bold=True, color=BLUE), Spacer(1, 28)]
    for index, parcel in enumerate(parcels):
        if index:
            story.append(Spacer(1, 26))
        name = title if len(parcels) == 1 else f"{title} - {parcel.name}"
        story += [_table([[Paragraph(escape("Imóvel: " + name.upper()), left),
                           Paragraph(escape("Município: " + _municipality(municipality)), left)]],
                         [total / 2] * 2, header_rows=0), Spacer(1, 14)]
        rows = [[_p(cell, bold=True) for cell in head]]
        for i, segment in enumerate(parcel.segments):
            east, north = transformer.transform(*parcel.points[i])
            rows.append([
                _p(segment["start"]),
                _dms(segment["lat"], "lat").replace(",", "."),
                _dms(segment["lon"], "lon").replace(",", "."),
                f"{parcel.altitudes[i]:.2f}", _p(segment["end"]),
                _azimuth_dms(segment["azimuth"]), f"{segment['distance']:.2f} m",
                _p(parcel.confrontants[i] or "—"), f"{north:.4f}", f"{east:.4f}",
            ])
        table = _table(rows, widths)
        table.setStyle(TableStyle([("FONT", (0, 1), (-1, -1), "Times-Roman", 10),
                                   ("ALIGN", (0, 1), (-1, -1), "CENTER")]))
        square_meters = parcel.area_ha * 10000
        story += [table, Spacer(1, 14), _table([
            [_p(f"Perímetro (Cart.): {_br_number(parcel.perimeter, 2)} m")],
            [_p(f"Área (SGL): {_br_number(square_meters, 3)} m²\u00a0\u00a0\u00a0\u00a0"
                f"Área (SGL): {_br_number(parcel.area_ha, 4)} ha")],
        ], [total], header_rows=0)]
    story.append(_professional_block(professional))
    return _build(story, title=f"Cálculo analítico da área - {title}", pagesize=landscape(A4))


def vertex_type(name: str) -> str:
    """M, P ou V pelo código do SIGEF (CRED-M-0001); vazio quando não há código."""
    match = _CODE.search(name.strip())
    return match.group(1).upper() if match else ""


def build_vertices_report(parcels: list[Parcel], sigmas: list[list[tuple]], *, title: str,
                          professional: dict) -> bytes:
    """Coordenadas, altitude (h) e precisões dos vértices, separados por tipo.

    sigmas: por parcela, uma tupla (E, N, h) por vértice; None quando não informado.
    """
    transformer, _ = _utm(parcels)
    groups: dict[str, list] = {"M": [], "P": [], "V": [], "": []}
    seen: set = set()
    for parcel, parcel_sigmas in zip(parcels, sigmas):
        for i, name in enumerate(parcel.names):
            # Vértice comum a duas parcelas da peça aparece uma vez só.
            key = (name, round(parcel.points[i][0], 8), round(parcel.points[i][1], 8))
            if key in seen:
                continue
            seen.add(key)
            east, north = transformer.transform(*parcel.points[i])
            values = [east, north, parcel.altitudes[i], *parcel_sigmas[i]]
            groups[vertex_type(name)].append(
                [_p(name)] + ["—" if v is None else f"{v:.2f}".replace(".", ",") for v in values])
    widths = [90, 80, 80, 70, 47, 47, 47]
    head = [_p(cell, bold=True) for cell in
            ("Nome", "Coord. X", "Coord. Y", "Altitude", "Sigma X", "Sigma Y", "Sigma Z")]
    story = [_p("Relatório de Vértices M, P e V", 18, bold=True, color=BLUE)]
    for kind, rows in groups.items():
        if not rows:
            continue
        table = _table([head] + rows, widths)
        table.setStyle(TableStyle([("FONT", (0, 1), (-1, -1), "Times-Roman", 10),
                                   ("ALIGN", (0, 1), (-1, -1), "CENTER")]))
        heading = _p(f"Vértices {kind}" if kind else "Vértices sem código M, P ou V", 14, bold=True)
        heading.keepWithNext = 1
        story += [Spacer(1, 16), heading, Spacer(1, 10), table]
    story.append(_professional_block(professional))
    return _build(story, title=f"Relatório de vértices M, P e V - {title}", pagesize=A4)

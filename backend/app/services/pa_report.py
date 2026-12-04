"""Relatório técnico de cálculo dos vértices V por paralela (PA1).

Refaz o cálculo de cada cadeia salva na peça com a mesma rotina que gerou os
vértices (offset_polyline) e mostra de onde sai cada número: pontos de apoio
GNSS, Sistema Geodésico Local, vetores normais, fórmula do vértice, verificação
do afastamento, altitude adotada e a propagação dos desvios-padrão.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re
from xml.sax.saxutils import escape

from pyproj import Transformer
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak, KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle,
)

from app.services.pa_offset_intersection import PRECISION_LIMITS_M, offset_polyline

GREEN = colors.HexColor("#2f5d50")
LIGHT = colors.HexColor("#e6f0ec")
RED = colors.HexColor("#8d4437")
GREY = colors.HexColor("#5b6670")
MATCH_TOLERANCE_M = 0.001

_FONT_FILES = {
    "PaSans": ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "Vera.ttf"],
    "PaSansBold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "VeraBd.ttf"],
    "PaMono": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "VeraMono.ttf", "Vera.ttf"],
}


def _fonts() -> tuple[str, str, str]:
    registered = set(pdfmetrics.getRegisteredFontNames())
    for name, files in _FONT_FILES.items():
        if name in registered:
            continue
        for path in files:
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                break
            except Exception:
                continue
    registered = set(pdfmetrics.getRegisteredFontNames())
    pick = lambda n, fb: n if n in registered else fb  # noqa: E731
    return pick("PaSans", "Helvetica"), pick("PaSansBold", "Helvetica-Bold"), pick("PaMono", "Courier")


# ---------------------------------------------------------------------------
# Formatação
# ---------------------------------------------------------------------------

def _n(x, nd: int = 3) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    x = float(x)
    if abs(x) < 0.5 * 10 ** -nd:
        x = 0.0
    return f"{x:.{nd}f}".replace(".", ",")


def _dms(value, pos: str, neg: str, nd: int = 4) -> str:
    if value is None:
        return "—"
    hemi = pos if value >= 0 else neg
    v = abs(float(value))
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60, nd)
    if s >= 60:
        s -= 60
        m += 1
    if m >= 60:
        m -= 60
        d += 1
    return f"{d:02d}°{m:02d}'{s:0{3 + nd}.{nd}f}\" {hemi}".replace(".", ",")


def _az(de: float, dn: float) -> str:
    az = math.degrees(math.atan2(de, dn)) % 360
    d = int(az)
    m = int((az - d) * 60)
    s = round(((az - d) * 60 - m) * 60)
    if s >= 60:
        s, m = 0, m + 1
    if m >= 60:
        m, d = 0, d + 1
    return f"{d % 360:03d}°{m:02d}'{s:02d}\""


def _pre(text: str) -> str:
    """Escapa e preserva espaços repetidos (alinhamento das linhas de fórmula)."""
    return re.sub(r" {2,}", lambda m: "&nbsp;" * len(m.group()), escape(text))


def _num(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _code(point: dict) -> str:
    return str(point.get("sigef_vertex_code") or point.get("name") or "—")


def _limit_for(boundary_type: str | None) -> tuple[float, str]:
    kind = str(boundary_type or "").upper()
    if kind.startswith("LN"):
        return PRECISION_LIMITS_M["NATURAL"], "limite natural (NTGIR 4.4 b)"
    return PRECISION_LIMITS_M["ARTIFICIAL"], "limite artificial (NTGIR 4.4 a)"


# ---------------------------------------------------------------------------
# Dados da peça
# ---------------------------------------------------------------------------

def _support_input(name: str, preview_points: dict, boundary: dict) -> dict:
    """Mesmo ponto de apoio que a tela envia ao cálculo da paralela."""
    p = preview_points.get(name)
    if p is None:
        raise ValueError(f"Ponto de apoio {name} não está no relatório GNSS importado.")
    b = boundary.get(name) or {}
    h = b.get("ellipsoidal_height_m")
    if h is None:
        h = p.get("ellipsoidal_height_reported_m")
    sh = b.get("sigma_h_m")
    if sh is None:
        sh = p.get("sigma_u_m")
    return {
        "name": p.get("name"), "easting_m": p.get("easting_m"), "northing_m": p.get("northing_m"),
        "latitude": p.get("latitude"), "longitude": p.get("longitude"),
        "sigma_e_m": p.get("sigma_e_m"), "sigma_n_m": p.get("sigma_n_m"),
        "ellipsoidal_height_m": h, "sigma_h_m": sh,
        "sigma_source": p.get("sigma_source"),
    }


def _chain_params(calc: dict) -> dict:
    chain = list(calc.get("chain_points") or [])
    params: dict = {
        "method": calc.get("method") or "PA1",
        "end_mode": calc.get("end_mode") or "PERPENDICULAR",
        "anchor_start": bool(calc.get("anchor_start")),
        "anchor_end": bool(calc.get("anchor_end")),
    }
    mark = calc.get("offset_from_mark")
    if isinstance(mark, dict) and mark.get("mark"):
        params["offset_from"] = "START" if chain and mark["mark"] == chain[0] else "END"
    elif calc.get("offsets_m") is not None:
        params.update(side=calc.get("side"), offsets_m=calc.get("offsets_m"),
                      offset_sigmas_m=calc.get("offset_sigmas_m"), offset_sigma_m=calc.get("offset_sigma_m"))
    else:
        params.update(side=calc.get("side"), offset_m=calc.get("offset_m"), offset_sigma_m=calc.get("offset_sigma_m"))
    return params


def collect_chains(snapshot: dict) -> list[dict]:
    """Agrupa os V da peça pela cadeia que os gerou e refaz cada cálculo."""
    top = snapshot.get("topcon") or {}
    preview = top.get("preview") or {}
    project = preview.get("project") or {}
    preview_points = {str(p.get("name")): p for p in preview.get("points") or [] if isinstance(p, dict)}
    boundary_list = [p for p in top.get("boundary") or [] if isinstance(p, dict)]
    boundary = {str(p.get("name")): p for p in boundary_list}
    chain_ui = ((top.get("construction") or {}).get("pa_chains")) or []

    groups: dict[tuple, dict] = {}
    for point in boundary_list:
        calc = point.get("derived_calculation")
        if not isinstance(calc, dict) or calc.get("operation") != "OFFSET_POLYLINE":
            continue
        key = (calc.get("generated_at"), tuple(calc.get("chain_points") or []))
        group = groups.setdefault(key, {"calc": calc, "stored": []})
        group["stored"].append(point)
    if not groups:
        raise ValueError("Nenhum vértice V calculado por paralela (PA1) foi inserido nesta peça.")

    zone = project.get("utm_zone")
    try:
        zone = int(zone) if zone not in (None, "") else None
    except (TypeError, ValueError):
        zone = None
    hemisphere = project.get("hemisphere")
    chains = []
    for index, ((_, chain_names), group) in enumerate(groups.items(), start=1):
        calc = group["calc"]
        ui = next((c for c in chain_ui if isinstance(c, dict) and list(c.get("points") or []) == list(chain_names)), {})
        source = ui.get("offsetSource") or ("DOC" if str(ui.get("offsetSigma") or "").strip() == "0" else
                                             "MEDIDO" if str(ui.get("offsetSigma") or "").strip() else "")
        item = {"index": index, "calc": calc, "chain": list(chain_names), "stored": group["stored"],
                "offset_source": source, "utm_zone": zone, "hemisphere": hemisphere, "error": None,
                "result": None, "inputs": []}
        try:
            inputs = [_support_input(n, preview_points, boundary) for n in chain_names]
            item["inputs"] = inputs
            item["result"] = offset_polyline(
                [{k: v for k, v in p.items() if k != "sigma_source"} for p in inputs],
                utm_zone=zone, hemisphere=hemisphere, sirgas2000_confirmed=True, explain=True,
                **_chain_params(calc),
            )
        except ValueError as exc:
            item["error"] = str(exc)
        chains.append(item)
    return chains


# ---------------------------------------------------------------------------
# Relatório
# ---------------------------------------------------------------------------

class _Doc:
    def __init__(self):
        self.font, self.bold, self.mono = _fonts()
        base = dict(fontName=self.font, fontSize=8.6, leading=12, textColor=colors.HexColor("#1d2428"))
        self.body = ParagraphStyle("pa-body", **base)
        self.small = ParagraphStyle("pa-small", **{**base, "fontSize": 7.4, "leading": 9.6})
        self.cell = ParagraphStyle("pa-cell", **{**base, "fontSize": 7.4, "leading": 9.2})
        self.cellb = ParagraphStyle("pa-cellb", **{**base, "fontName": self.bold, "fontSize": 7.4, "leading": 9.2})
        self.formula_style = ParagraphStyle("pa-formula", **{**base, "fontName": self.mono, "fontSize": 8.2,
                                                       "leading": 11.5, "leftIndent": 10,
                                                       "backColor": colors.HexColor("#f4f7f6"),
                                                       "borderPadding": (3, 4, 3, 4)})
        self.h1 = ParagraphStyle("pa-h1", **{**base, "fontName": self.bold, "fontSize": 15, "leading": 19,
                                             "textColor": GREEN, "spaceAfter": 2})
        self.h2 = ParagraphStyle("pa-h2", **{**base, "fontName": self.bold, "fontSize": 11, "leading": 14,
                                             "textColor": GREEN, "spaceBefore": 8, "spaceAfter": 4})
        self.h3 = ParagraphStyle("pa-h3", **{**base, "fontName": self.bold, "fontSize": 9.4, "leading": 12,
                                             "spaceBefore": 6, "spaceAfter": 2})
        self.center = ParagraphStyle("pa-center", **{**base, "alignment": TA_CENTER})
        self.story: list = []

    def p(self, text: str, style=None, raw: bool = False):
        self.story.append(Paragraph(text if raw else escape(text), style or self.body))

    def gap(self, h: float = 4):
        self.story.append(Spacer(1, h))

    def formula(self, *lines: str):
        self.story.append(Paragraph("<br/>".join(_pre(x) for x in lines), self.formula_style))
        self.gap(5)

    def table(self, rows: list[list], widths: list[float], header_rows: int = 1, keep: bool = False,
              highlight: list[int] | None = None, add: bool = True):
        data = []
        for r, row in enumerate(rows):
            style = self.cellb if r < header_rows else self.cell
            data.append([c if not isinstance(c, str) else Paragraph(escape(c), style) for c in row])
        t = LongTable(data, colWidths=widths, repeatRows=header_rows)
        cmds = [
            ("BACKGROUND", (0, 0), (-1, header_rows - 1), LIGHT),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9d4d0")),
            ("LINEBELOW", (0, header_rows - 1), (-1, header_rows - 1), 0.6, GREEN),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]
        for r in highlight or []:
            cmds.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f4f7f6")))
        t.setStyle(TableStyle(cmds))
        if not add:
            return t
        self.story.append(KeepTogether([t]) if keep else t)
        self.gap(6)
        return t


def _sketch(chain: dict, doc: _Doc) -> Drawing | None:
    detail = (chain.get("result") or {}).get("_detail")
    if not detail:
        return None
    pts = [(p[0], p[1]) for p in detail["local"]]
    vs = [(b[1], b[2]) for b in detail["base"]]
    names = chain["chain"]
    stored = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): _code(p)
              for p in chain["stored"]}
    allp = pts + vs
    minx, maxx = min(x for x, _ in allp), max(x for x, _ in allp)
    miny, maxy = min(y for _, y in allp), max(y for _, y in allp)
    w, h = 170 * mm, 85 * mm
    pad = 14 * mm
    span = max(maxx - minx, maxy - miny, 1.0)
    scale = min((w - 2 * pad) / max(maxx - minx, span * 0.05), (h - 2 * pad) / max(maxy - miny, span * 0.05))
    ox = pad + ((w - 2 * pad) - (maxx - minx) * scale) / 2
    oy = pad + ((h - 2 * pad) - (maxy - miny) * scale) / 2
    tx = lambda x: ox + (x - minx) * scale  # noqa: E731
    ty = lambda y: oy + (y - miny) * scale  # noqa: E731
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, strokeColor=colors.HexColor("#c9d4d0"), fillColor=None, strokeWidth=0.5))
    d.add(PolyLine([c for x, y in pts for c in (tx(x), ty(y))], strokeColor=GREY, strokeWidth=1))
    v_line = [c for x, y in vs for c in (tx(x), ty(y))]
    if detail["start_mode"] == "NONE":
        v_line = [tx(pts[0][0]), ty(pts[0][1])] + v_line
    if detail["last_mode"] == "NONE":
        v_line += [tx(pts[-1][0]), ty(pts[-1][1])]
    if len(v_line) >= 4:
        d.add(PolyLine(v_line, strokeColor=GREEN, strokeWidth=1.2, strokeDashArray=[4, 2]))
    for (x, y), b in zip(vs, detail["base"]):
        px, py = pts[b[0]]
        d.add(Line(tx(px), ty(py), tx(x), ty(y), strokeColor=colors.HexColor("#9fb5ad"), strokeWidth=0.4,
                   strokeDashArray=[1, 1.5]))
    for (x, y), name in zip(pts, names):
        d.add(Circle(tx(x), ty(y), 2.2, fillColor=colors.white, strokeColor=GREY, strokeWidth=0.8))
        d.add(String(tx(x) + 3, ty(y) - 8, name, fontName=doc.font, fontSize=6.2, fillColor=GREY))
    for (x, y), b in zip(vs, detail["base"]):
        d.add(Rect(tx(x) - 2, ty(y) - 2, 4, 4, fillColor=GREEN, strokeColor=GREEN))
        d.add(String(tx(x) + 3, ty(y) + 3, stored.get(names[b[0]], "V"), fontName=doc.font, fontSize=6.2,
                     fillColor=GREEN))
    # Norte do SGL
    nx, ny = w - 9 * mm, h - 16 * mm
    d.add(Line(nx, ny, nx, ny + 9 * mm, strokeColor=colors.black, strokeWidth=0.8))
    d.add(String(nx - 2, ny + 10 * mm, "N", fontName=doc.bold, fontSize=7))
    d.add(String(4, 4, "Cadeia medida (P) em cinza · paralela calculada (V) em verde tracejado · eixos do SGL",
                 fontName=doc.font, fontSize=6, fillColor=GREY))
    return d


def build_pa_report(title: str, piece_id: str, snapshot: dict) -> bytes:
    chains = collect_chains(snapshot)
    data = snapshot.get("data") or {}
    prof = snapshot.get("professional") or {}
    top = snapshot.get("topcon") or {}
    preview = top.get("preview") or {}
    project = preview.get("project") or {}
    methods = sorted({str(c["calc"].get("method") or "PA1") for c in chains})
    method_label = "/".join(methods)
    doc = _Doc()
    now = datetime.now(timezone(timedelta(hours=-3)))

    # Cabeçalho ------------------------------------------------------------
    doc.p(f"Relatório técnico de cálculo · vértices V por paralela ({method_label})", doc.h1)
    doc.p("Memória de cálculo por geometria analítica no Sistema Geodésico Local", doc.small)
    doc.gap(6)
    ident = [
        ["Imóvel", str(data.get("title") or title or "—")],
        ["Proprietário", str(data.get("owner") or "—")],
        ["Endereço / localização", str(data.get("address") or "—")],
        ["Município(s)", ", ".join(str(m.get("name") if isinstance(m, dict) else m)
                                   for m in (top.get("municipalities") or [])) or "—"],
        ["Responsável técnico", " · ".join(x for x in [str(prof.get("full_name") or ""), str(prof.get("profession") or ""),
                                                      ("CREA/CAU " + str(prof["crea"])) if prof.get("crea") else "",
                                                      ("Credenciamento INCRA " + str(prof["incra_code"])) if prof.get("incra_code") else "",
                                                      ("ART " + str(prof["art"])) if prof.get("art") else ""] if x) or "—"],
        ["Levantamento GNSS", " · ".join(x for x in [str(preview.get("filename") or ""),
                                                     ("data " + str(snapshot.get("survey_date"))) if snapshot.get("survey_date") else ""] if x) or "—"],
        ["Referencial", f"SIRGAS2000 · UTM fuso {project.get('utm_zone') or '—'}{project.get('hemisphere') or ''} · "
                        "alturas elipsoidais (h)"],
        ["Emissão", now.strftime("%d/%m/%Y %H:%M") + " (horário de Brasília) · peça " + str(piece_id)[:8]],
    ]
    doc.table([["Identificação", ""]] + ident, [45 * mm, 125 * mm])

    # 1. Método --------------------------------------------------------------
    doc.p("1. Método", doc.h2)
    doc.p("Os vértices virtuais (V) deste relatório não foram ocupados em campo. Cada um foi determinado por "
          "geometria analítica a partir de pontos P medidos por GNSS ao longo do limite, deslocando-se a cadeia "
          "P de um afastamento conhecido (paralela, MTGIR 2ª ed., 3.3.1). A sequência de cálculo é:")
    for line in [
        "a) Coordenadas geodésicas (φ, λ, h) dos pontos P, extraídas do relatório GNSS processado.",
        "b) Conversão para geocêntricas (X, Y, Z) e destas para o Sistema Geodésico Local (e, n, u), com origem na "
        "média geocêntrica dos pontos da cadeia (MTGIR 3.8 b, 3.8.1 e 3.8.2). O cálculo plano é feito em (e, n), "
        "sem as deformações da projeção UTM.",
        "c) Para cada segmento P→P calcula-se o vetor normal unitário ν, que aponta para o lado da paralela.",
        "d) Nos pontos internos, V fica à distância d dos dois segmentos que chegam ao ponto (interseção das duas "
        "paralelas, fórmula da esquadria). Nas pontas livres, V é deslocado perpendicularmente ao segmento extremo; "
        "uma ponta em marco M fica fixa e liga-se à paralela por segmento reto.",
        "e) O V volta do SGL para geodésicas pela mesma origem, na altitude adotada, e daí para UTM.",
        "f) Altitude elipsoidal do V = média das altitudes dos pontos que o definem (MTGIR 3.3 e 3.3.2).",
        "g) Precisões propagadas em primeira ordem a partir dos desvios-padrão dos pontos P e do afastamento, "
        "observações supostas não correlacionadas (NTGIR 3ª ed., 2.8); σP = √(σE² + σN²) (NTGIR 4.3).",
    ]:
        doc.p(line)
    doc.gap(2)
    doc.formula(
        "ν = s · (−Δn, Δe) / L        s = +1 paralela à esquerda, −1 à direita (sentido da cadeia)",
        "V = P + d · (ν₁ + ν₂) / (1 + ν₁·ν₂)       (ponto interno)",
        "V = P + d · ν                              (ponta livre)",
        "δ = arccos(ν₁·ν₂)    |V − P| = d / cos(δ/2)",
        "h_V = (Σ h_i) / m        σh_V = √(Σ σh_i²) / m",
        "σE² = Σ (∂e_V/∂x_j · σ_j)²   σN² = Σ (∂n_V/∂x_j · σ_j)²   σP = √(σE² + σN²)",
    )
    doc.p("As derivadas parciais ∂e_V/∂x_j e ∂n_V/∂x_j são obtidas numericamente (diferenças centrais, passo de "
          "0,1 mm) sobre a mesma rotina que calculou o vértice; x_j são as coordenadas e e n de cada ponto P e o "
          "afastamento d.", doc.small)

    # 2..n Cadeias -------------------------------------------------------------
    summary: list[list[str]] = []
    issues: list[str] = []
    section = 2
    for chain in chains:
        calc, res = chain["calc"], chain["result"]
        doc.story.append(CondPageBreak(60 * mm))
        doc.p(f"{section}. Cadeia {chain['index']} · {' → '.join(chain['chain'])}", doc.h2)
        if chain["error"] or not res:
            doc.p("Não foi possível refazer o cálculo desta cadeia com os dados atuais da peça: "
                  + str(chain["error"]), ParagraphStyle("err", parent=doc.body, textColor=RED))
            issues.append(f"Cadeia {chain['index']}: {chain['error']}")
            for p in chain["stored"]:
                summary.append([_code(p), str(((p.get('derived_calculation') or {}).get('vertex') or {}).get('support_point') or '—'),
                                _n(_num(p.get("easting_m"))), _n(_num(p.get("northing_m"))),
                                _n(_num(p.get("ellipsoidal_height_m"))), _n(_num(p.get("sigma_lon_m"))),
                                _n(_num(p.get("sigma_lat_m"))), _n(_num(p.get("sigma_h_m"))), "—", "não refeito"])
            section += 1
            continue
        det = res["_detail"]
        refs, local, labels = det["references"], det["local"], det["labels"]
        side_txt = {"LEFT": "esquerda", "RIGHT": "direita"}.get(res.get("side") or "", "—")
        mark = res.get("offset_from_mark")
        src = {"DOC": "documento (σ = 0)", "MEDIDO": "medição em campo"}.get(chain["offset_source"], "não informado")
        if mark:
            offset_txt = (f"{_n(mark['offset_m'])} m, distância perpendicular do marco {mark['mark']} ao alinhamento "
                          f"{mark['line'][0]}–{mark['line'][1]} (σ = {_n(mark.get('offset_sigma_m'))} m)")
        elif res.get("offsets_m"):
            offset_txt = "por ponto: " + ", ".join(
                f"{n} {_n(v)} m" for n, v in zip(chain["chain"], res["offsets_m"]) if v)
        else:
            offset_txt = f"{_n(res.get('offset_m'))} m (σ = {_n(res.get('offset_sigma_m'))} m) · origem: {src}"
        ends = []
        if res.get("anchor_start"):
            ends.append(f"início fixo no marco {res['anchor_start']}")
        if res.get("anchor_end"):
            ends.append(f"fim fixo no marco {res['anchor_end']}")
        free = res.get("end_mode") == "PERPENDICULAR"
        if not res.get("anchor_start") or not res.get("anchor_end"):
            ends.append("pontas livres com V perpendicular ao segmento extremo" if free else "pontas livres sem V")
        doc.table([["Parâmetros da paralela", ""],
                   ["Código de posicionamento", str(res.get("method"))],
                   ["Lado", side_txt + " (no sentido " + chain["chain"][0] + " → " + chain["chain"][-1] + ")"],
                   ["Afastamento d", offset_txt],
                   ["Pontas", "; ".join(ends)],
                   ["Calculado em", str(calc.get("generated_at") or "—")[:19].replace("T", " ") + " UTC"]],
                  [45 * mm, 125 * mm])

        doc.p(f"{section}.1 Pontos de apoio (GNSS)", doc.h3)
        rows = [["Ponto", "Latitude", "Longitude", "h (m)", "σE (m)", "σN (m)", "σh (m)", "Origem do σ"]]
        for r, inp in zip(refs, chain["inputs"]):
            rows.append([r["name"], _dms(r["lat"], "N", "S"), _dms(r["lon"], "E", "W"), _n(r["h"]),
                         _n(r["sigma_e"]), _n(r["sigma_n"]), _n(r["sigma_h"]),
                         str(inp.get("sigma_source") or "relatório GNSS")])
        doc.table(rows, [20 * mm, 30 * mm, 30 * mm, 17 * mm, 15 * mm, 15 * mm, 15 * mm, 28 * mm])

        doc.p(f"{section}.2 Sistema Geodésico Local", doc.h3)
        o = res["calculation_frame"]
        X0, Y0, Z0 = det["origin_xyz"]
        R = det["rotation"]
        doc.formula(
            f"Origem (média geocêntrica de {len(refs)} pontos): X0 = {_n(X0)}  Y0 = {_n(Y0)}  Z0 = {_n(Z0)} m",
            f"φ0 = {_dms(o['origin_latitude'], 'N', 'S')}   λ0 = {_dms(o['origin_longitude'], 'E', 'W')}   "
            f"h0 = {_n(o['origin_height_m'])} m",
            "[e n u]ᵀ = R · [X−X0  Y−Y0  Z−Z0]ᵀ",
            *(f"   {lab} | {_n(row[0], 9):>13} {_n(row[1], 9):>13} {_n(row[2], 9):>13} |"
              for lab, row in zip(("R =", "   ", "   "), R)),
        )
        rows = [["Ponto", "e (m)", "n (m)", "u (m)"]]
        for r, l in zip(refs, local):
            rows.append([r["name"], _n(l[0], 4), _n(l[1], 4), _n(l[2], 4)])
        doc.table(rows, [30 * mm, 35 * mm, 35 * mm, 30 * mm])

        doc.p(f"{section}.3 Segmentos da cadeia e vetores normais (s = {'+1' if det['sign'] > 0 else '−1'})", doc.h3)
        normals = []
        rows = [["Segmento", "Δe (m)", "Δn (m)", "L (m)", "Azimute (SGL)", "νe", "νn"]]
        for i in range(len(local) - 1):
            de, dn = local[i + 1][0] - local[i][0], local[i + 1][1] - local[i][1]
            length = math.hypot(de, dn)
            nv = (-dn / length * det["sign"], de / length * det["sign"])
            normals.append(nv)
            rows.append([f"{refs[i]['name']} → {refs[i + 1]['name']}", _n(de, 4), _n(dn, 4), _n(length, 4),
                         _az(de, dn), _n(nv[0], 6), _n(nv[1], 6)])
        doc.table(rows, [38 * mm, 22 * mm, 22 * mm, 20 * mm, 24 * mm, 20 * mm, 20 * mm])

        sk = _sketch(chain, doc)
        if sk is not None:
            doc.story.append(KeepTogether([Paragraph(escape(f"{section}.4 Croqui da cadeia"), doc.h3), sk]))
            doc.gap(6)

        stored_by_support = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): p
                             for p in chain["stored"]}
        utm = None
        if chain["utm_zone"]:
            try:
                from app.services.pa_offset_intersection import _epsg
                utm = Transformer.from_crs("EPSG:4674", f"EPSG:{_epsg(chain['utm_zone'], chain['hemisphere'])}",
                                           always_xy=True)
            except ValueError:
                utm = None
        jac = det["jacobian"]
        sig = det["sigmas"]
        values = det["values"]
        n_pts = len(local)
        per_point = len(values) - 2 * n_pts == n_pts and n_pts > 1
        for vi, (vert, base) in enumerate(zip(res["vertices"], det["base"])):
            k, x, y, turn, factor, ref_idx = base
            P = refs[k]["name"]
            stored = stored_by_support.get(P)
            code = _code(stored) if stored else f"V (apoio {P})"
            d_used = values[2 * n_pts + k] if per_point else values[2 * n_pts]
            block: list = []
            block.append(Paragraph(escape(f"{section}.{5 + vi} Vértice {code} · apoio {P}"), doc.h3))
            lines = [f"P = {P}:  e = {_n(local[k][0], 4)}   n = {_n(local[k][1], 4)}   d = {_n(d_used, 4)} m"]
            if 0 < k < n_pts - 1:
                n1, n2 = normals[k - 1], normals[k]
                dot = n1[0] * n2[0] + n1[1] * n2[1]
                lines += [
                    f"ν₁ ({refs[k - 1]['name']}→{P}) = ({_n(n1[0], 6)}; {_n(n1[1], 6)})",
                    f"ν₂ ({P}→{refs[k + 1]['name']}) = ({_n(n2[0], 6)}; {_n(n2[1], 6)})",
                    f"ν₁·ν₂ = {_n(dot, 6)}   δ = {_n(turn, 4)}°   fator 1/cos(δ/2) = {_n(factor, 6)}",
                    f"e_V = {_n(local[k][0], 4)} + {_n(d_used, 4)} × ({_n(n1[0], 6)} + {_n(n2[0], 6)}) / (1 + {_n(dot, 6)}) = {_n(x, 4)}",
                    f"n_V = {_n(local[k][1], 4)} + {_n(d_used, 4)} × ({_n(n1[1], 6)} + {_n(n2[1], 6)}) / (1 + {_n(dot, 6)}) = {_n(y, 4)}",
                ]
                checks = [(f"{refs[k - 1]['name']}–{P}", n1), (f"{P}–{refs[k + 1]['name']}", n2)]
            else:
                nv = normals[0] if k == 0 else normals[-1]
                seg = (f"{P}–{refs[1]['name']}" if k == 0 else f"{refs[k - 1]['name']}–{P}")
                lines += [
                    f"ν ({seg}) = ({_n(nv[0], 6)}; {_n(nv[1], 6)})",
                    f"e_V = {_n(local[k][0], 4)} + {_n(d_used, 4)} × {_n(nv[0], 6)} = {_n(x, 4)}",
                    f"n_V = {_n(local[k][1], 4)} + {_n(d_used, 4)} × {_n(nv[1], 6)} = {_n(y, 4)}",
                ]
                checks = [(seg, nv)]
            for seg, nv in checks:
                dist = (x - local[k][0]) * nv[0] + (y - local[k][1]) * nv[1]
                lines.append(f"Conferência: distância de V à reta {seg} = {_n(dist, 4)} m "
                             f"(resíduo {_n(dist - d_used, 4)} m)")
            block.append(Paragraph("<br/>".join(_pre(s) for s in lines), doc.formula_style))
            block.append(Spacer(1, 4))

            used = [refs[j] for j in ref_idx]
            hv = vert["height_m"]
            h_terms = " + ".join(_n(r["h"]) for r in used)
            alt_lines = [f"h_V = ({h_terms}) / {len(used)} = {_n(hv)} m   (pontos {', '.join(r['name'] for r in used)})"]
            if vert.get("sigma_h_m") is not None:
                sh_terms = " + ".join(_n(r["sigma_h"]) + "²" for r in used)
                alt_lines.append(f"σh_V = √({sh_terms}) / {len(used)} = {_n(vert['sigma_h_m'])} m")
            alt_lines.append(f"Geodésicas na altitude h_V: φ = {_dms(vert['latitude'], 'N', 'S')}   "
                             f"λ = {_dms(vert['longitude'], 'E', 'W')}")
            if vert.get("easting_m") is not None:
                alt_lines.append(f"UTM: E = {_n(vert['easting_m'])} m   N = {_n(vert['northing_m'])} m")
            if stored and _num(stored.get("derived_physical_altitude_m")) is not None:
                alt_lines.append(f"Altitude física adotada na peça ({stored.get('derived_physical_model') or 'HN'}): "
                                 f"{_n(_num(stored['derived_physical_altitude_m']))} m (etapa de conversão altimétrica)")
            block.append(Paragraph("<br/>".join(_pre(s) for s in alt_lines), doc.formula_style))
            block.append(Spacer(1, 4))

            limit, limit_txt = _limit_for(stored.get("boundary_type") if stored else None)
            se, sn, sp = vert.get("sigma_e_m"), vert.get("sigma_n_m"), vert.get("sigma_horizontal_m")
            if jac is not None:
                rows = [["Variável x_j", "σ_j (m)", "∂e_V/∂x_j", "∂n_V/∂x_j", "(∂e·σ)² (m²)", "(∂n·σ)² (m²)"]]
                for j, s in enumerate(sig):
                    je, jn = jac[vi][j]
                    if not s or (abs(je) < 1e-6 and abs(jn) < 1e-6):
                        continue
                    rows.append([labels[j], _n(s), _n(je, 6), _n(jn, 6),
                                 _n((je * s) ** 2, 6), _n((jn * s) ** 2, 6)])
                rows.append(["Soma", "", "", "", _n(se ** 2, 6), _n(sn ** 2, 6)])
                block.append(doc.table(rows, [34 * mm, 20 * mm, 27 * mm, 27 * mm, 31 * mm, 31 * mm],
                                       highlight=[len(rows) - 1], add=False))
                block.append(Spacer(1, 3))
                ok = sp <= limit
                block.append(Paragraph(f"σE = {_n(se)} m · σN = {_n(sn)} m · <b>σP = √(σE² + σN²) = {_n(sp)} m</b> · "
                      f"limite {_n(limit, 2)} m, {escape(limit_txt)}: "
                      + (f"<font color='#2f5d50'><b>atende</b></font>" if ok else
                         f"<font color='#8d4437'><b>não atende</b></font>"), doc.body))
                if not ok:
                    issues.append(f"{code}: σP {_n(sp)} m acima do limite de {_n(limit, 2)} m.")
            else:
                block.append(Paragraph("Precisão não propagada: falta o desvio-padrão de algum ponto P ou do afastamento.",
                                       ParagraphStyle("err2", parent=doc.body, textColor=RED)))
                issues.append(f"{code}: sem σ propagado.")
            doc.story.append(KeepTogether(block))
            status = "conferido"
            if stored:
                diffs = []
                if utm is not None and _num(stored.get("easting_m")) is not None and vert.get("easting_m") is not None:
                    dh = math.hypot(float(stored["easting_m"]) - vert["easting_m"],
                                    float(stored["northing_m"]) - vert["northing_m"])
                    if dh > MATCH_TOLERANCE_M:
                        diffs.append(f"posição difere {_n(dh, 4)} m")
                sh_store = _num(stored.get("ellipsoidal_height_m"))
                if sh_store is not None and abs(sh_store - hv) > MATCH_TOLERANCE_M:
                    diffs.append(f"h na peça {_n(sh_store)} m (editado depois do cálculo)")
                if diffs:
                    status = "difere da peça (ver vértice)"
                    issues.append(f"{code}: valores da peça diferem do recálculo ({'; '.join(diffs)}).")
                    doc.p("Atenção: " + "; ".join(diffs) + ". O recálculo usa os pontos P atuais da peça.",
                          ParagraphStyle("warn", parent=doc.body, textColor=RED))
            doc.gap(6)
            summary.append([code, P, _n(vert.get("easting_m")), _n(vert.get("northing_m")), _n(hv),
                            _n(se), _n(sn), _n(vert.get("sigma_h_m")), _n(sp), status])
        section += 1

    # Resumo --------------------------------------------------------------------
    doc.story.append(CondPageBreak(50 * mm))
    doc.p(f"{section}. Resumo dos vértices V", doc.h2)
    doc.table([["Vértice", "Apoio", "E (m)", "N (m)", "h (m)", "σE", "σN", "σh", "σP", "Situação"]] + summary,
              [27 * mm, 17 * mm, 21 * mm, 23 * mm, 15 * mm, 12 * mm, 12 * mm, 12 * mm, 12 * mm, 19 * mm])
    doc.p("Coordenadas UTM e altitudes em metros, SIRGAS2000. Valores do recálculo; a coluna Situação indica se "
          "coincidem (até 1 mm) com os gravados na peça e levados à ODS.", doc.small)
    if issues:
        doc.p("Pendências encontradas", doc.h3)
        for msg in issues:
            doc.p("• " + msg, ParagraphStyle("iss", parent=doc.body, textColor=RED))
    section += 1

    doc.story.append(CondPageBreak(75 * mm))
    doc.p(f"{section}. Fundamentação", doc.h2)
    for ref in [
        "INCRA. Manual Técnico para Georreferenciamento de Imóveis Rurais, 2ª ed.: 3.3, 3.3.1 e 3.3.2 (vértices "
        "por geometria analítica, paralela e altitude); 3.8 b, 3.8.1 e 3.8.2 (cálculo no Sistema Geodésico Local).",
        "INCRA. Norma Técnica para Georreferenciamento de Imóveis Rurais, 3ª ed.: 2.8 (precisão posicional por "
        "propagação de covariâncias), 4.3 (σP = √(σφ² + σλ²)) e 4.4 (limites de 0,50, 3,00 e 7,50 m).",
        "O enquadramento do código de posicionamento (PA1/PA2) é declaração do responsável técnico.",
    ]:
        doc.p("• " + ref)
    doc.gap(24)
    sign = [Paragraph("_" * 52, doc.center),
            Paragraph(escape(str(prof.get("full_name") or "Responsável técnico")), doc.center)]
    extra = " · ".join(x for x in [str(prof.get("profession") or ""),
                                   ("CREA/CAU " + str(prof["crea"])) if prof.get("crea") else "",
                                   ("INCRA " + str(prof["incra_code"])) if prof.get("incra_code") else ""] if x)
    if extra:
        sign.append(Paragraph(escape(extra), doc.center))
    doc.story.append(KeepTogether(sign))

    # Página --------------------------------------------------------------------
    logo = None
    try:
        from app.services.plant_memorial import _logo_path, load_document_template
        config = load_document_template()
        logo = _logo_path(config)
        company = str(config.get("company_name") or "")
    except Exception:
        company = ""

    def on_page(canvas, document):
        canvas.saveState()
        w, h = A4
        if logo is not None and Path(logo).exists():
            try:
                canvas.drawImage(str(logo), 15 * mm, h - 17 * mm, width=24 * mm, height=10 * mm,
                                 preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
        canvas.setFont(doc.font, 7.5)
        canvas.setFillColor(GREY)
        canvas.drawRightString(w - 15 * mm, h - 11 * mm, company)
        canvas.drawRightString(w - 15 * mm, h - 14.5 * mm, f"Relatório de cálculo {method_label} · {str(data.get('title') or title or '')[:70]}")
        canvas.setStrokeColor(GREEN)
        canvas.setLineWidth(0.6)
        canvas.line(15 * mm, h - 19 * mm, w - 15 * mm, h - 19 * mm)
        canvas.line(15 * mm, 13 * mm, w - 15 * mm, 13 * mm)
        canvas.drawString(15 * mm, 9 * mm, "Pré-cálculo para revisão e assinatura do responsável técnico. "
                                           "Não substitui a validação do SIGEF.")
        canvas.drawRightString(w - 15 * mm, 9 * mm, f"Página {document.page}")
        canvas.restoreState()

    out = BytesIO()
    pdf = SimpleDocTemplate(out, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=24 * mm,
                            bottomMargin=18 * mm, title=f"Relatório de cálculo {method_label}",
                            author=company or "Amazônika Geoespacial")
    pdf.build(doc.story, onFirstPage=on_page, onLaterPages=on_page)
    return out.getvalue()

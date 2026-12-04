"""Estilo visual dos relatórios técnicos da Amazonika Engenharia.

Reproduz o padrão do dossiê de Análise Territorial: capa com faixa verde e
filete dourado, cartões de indicadores, seções numeradas em selo verde,
quadros de aviso, tabelas com cabeçalho verde e rodapé com código e CNPJ.
Use HouseReport para montar qualquer relatório e chame build() no final.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Frame, KeepTogether, LongTable, NextPageTemplate, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)

GREEN = colors.HexColor("#154b3b")
GREEN_DARK = colors.HexColor("#163e31")
GREEN_SOFT = colors.HexColor("#1d5a47")
GOLD = colors.HexColor("#be993c")
RED = colors.HexColor("#b52e2a")
RED_LIGHT = colors.HexColor("#fbe9e8")
AMBER = colors.HexColor("#8a5a12")
AMBER_LIGHT = colors.HexColor("#fff4dd")
AMBER_LINE = colors.HexColor("#e6c681")
CARD_BG = colors.HexColor("#f5f7f6")
LINE = colors.HexColor("#d9e2dc")
TEXT = colors.HexColor("#23392f")
MUTED = colors.HexColor("#61736b")

COMPANY = "AMAZONIKA ENGENHARIA LTDA"
COMPANY_SHORT = "AMAZONIKA ENGENHARIA"
TAGLINE = "TOPOGRAFIA E MEIO AMBIENTE"
CNPJ = "CNPJ 49.158.834/0001-19"
SITE = "www.amazonikaengenharia.com.br"
SYSTEM = "Amazonika Geoespacial"

PAGE_W, PAGE_H = A4
MARGIN = 15 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
BAND_H = 80 * mm

_FONTS = {
    "AmazonikaSans": ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "Vera.ttf"],
    "AmazonikaSansBold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "VeraBd.ttf"],
    "AmazonikaSerif": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "Vera.ttf"],
    "AmazonikaSerifBold": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "VeraBd.ttf"],
    "AmazonikaMono": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "VeraMono.ttf", "Vera.ttf"],
}


def fonts() -> dict[str, str]:
    registered = set(pdfmetrics.getRegisteredFontNames())
    for name, files in _FONTS.items():
        if name in registered:
            continue
        for path in files:
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                break
            except Exception:
                continue
    registered = set(pdfmetrics.getRegisteredFontNames())
    fb = {"AmazonikaSans": "Helvetica", "AmazonikaSansBold": "Helvetica-Bold", "AmazonikaSerif": "Times-Roman",
          "AmazonikaSerifBold": "Times-Bold", "AmazonikaMono": "Courier"}
    return {k: (k if k in registered else v) for k, v in fb.items()}


def upper(text: str) -> str:
    """Maiúsculas sem tocar nas letras gregas (σ, ν, φ, λ)."""
    return "".join(ch if "\u0370" <= ch <= "\u03ff" else ch.upper() for ch in str(text))


def spaced(text: str) -> str:
    """Texto com letras espaçadas, como nos rótulos do dossiê (para o canvas)."""
    return "   ".join(" ".join(word) for word in upper(text).split())


def spaced_html(text: str) -> str:
    """Mesmo espaçamento, para Paragraph (que junta espaços repetidos)."""
    return "&nbsp;&nbsp;&nbsp;".join(" ".join(escape(ch) for ch in word) for word in upper(text).split())


def logo_path() -> Path | None:
    candidates = [Path(__file__).resolve().parents[1] / "assets" / "amazonika-logo.png"]
    try:
        from app.services.plant_memorial import _logo_path, load_document_template
        found = _logo_path(load_document_template())
        if found:
            candidates.insert(0, Path(found))
    except Exception:
        pass
    return next((p for p in candidates if p.exists()), None)


class HouseReport:
    """Relatório no padrão visual da empresa."""

    def __init__(self, *, kicker: str, title: str, subtitle: str, header_title: str, code: str,
                 highlight_label: str | None = None, highlight_value: str | None = None,
                 highlight_meta: tuple[str, str] | None = None, pdf_title: str | None = None):
        self.f = fonts()
        self.kicker, self.title, self.subtitle = kicker, title, subtitle
        self.header_title, self.code = header_title, code
        self.highlight_label, self.highlight_value, self.highlight_meta = highlight_label, highlight_value, highlight_meta
        self.pdf_title = pdf_title or title
        self.section_no = 0
        self.logo = logo_path()
        s, b, sb, mono = self.f["AmazonikaSans"], self.f["AmazonikaSansBold"], self.f["AmazonikaSerifBold"], self.f["AmazonikaMono"]
        base = dict(fontName=s, fontSize=8.4, leading=12, textColor=TEXT)
        self.body = ParagraphStyle("hr-body", **base, alignment=TA_JUSTIFY)
        self.body_left = ParagraphStyle("hr-body-left", **base)
        self.small = ParagraphStyle("hr-small", **{**base, "fontSize": 7, "leading": 9.4, "textColor": MUTED})
        self.cell = ParagraphStyle("hr-cell", **{**base, "fontSize": 7.2, "leading": 9})
        self.cell_head = ParagraphStyle("hr-cell-head", **{**base, "fontName": b, "fontSize": 6.4, "leading": 8,
                                                          "textColor": colors.white})
        self.label = ParagraphStyle("hr-label", **{**base, "fontName": b, "fontSize": 5.8, "leading": 7.5,
                                                   "textColor": GOLD})
        self.value = ParagraphStyle("hr-value", **{**base, "fontName": sb, "fontSize": 15, "leading": 18,
                                                   "textColor": GREEN})
        self.kv_value = ParagraphStyle("hr-kv", **{**base, "fontName": b, "fontSize": 7.6, "leading": 9.6,
                                                   "textColor": GREEN_DARK})
        self.section_style = ParagraphStyle("hr-section", **{**base, "fontName": b, "fontSize": 10.5, "leading": 13,
                                                             "textColor": GREEN_DARK})
        self.badge = ParagraphStyle("hr-badge", **{**base, "fontName": b, "fontSize": 9, "leading": 11,
                                                   "textColor": colors.white, "alignment": TA_CENTER})
        self.sub = ParagraphStyle("hr-sub", **{**base, "fontName": b, "fontSize": 9, "leading": 12,
                                               "textColor": GREEN_DARK, "spaceBefore": 6, "spaceAfter": 3})
        self.formula_style = ParagraphStyle("hr-formula", **{**base, "fontName": mono, "fontSize": 7.8,
                                                             "leading": 11, "leftIndent": 6, "rightIndent": 2,
                                                             "backColor": CARD_BG, "borderPadding": (4, 5, 4, 5)})
        self.center = ParagraphStyle("hr-center", **{**base, "alignment": TA_CENTER})
        self.story: list = [NextPageTemplate("later")]

    # ---- blocos ------------------------------------------------------------
    def para(self, text: str, raw: bool = False, style=None):
        self.story.append(Paragraph(text if raw else escape(text), style or self.body))
        self.story.append(Spacer(1, 4))

    def small_text(self, text: str, raw: bool = False):
        self.para(text, raw, self.small)

    def gap(self, h: float = 6):
        self.story.append(Spacer(1, h))

    def section(self, title: str, min_space: float = 45 * mm):
        self.section_no += 1
        badge = Table([[Paragraph(str(self.section_no), self.badge)]], colWidths=[8 * mm], rowHeights=[8 * mm])
        badge.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), GREEN), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("ROUNDEDCORNERS", [2, 2, 2, 2])]))
        t = Table([[badge, Paragraph(escape(upper(title)), self.section_style)]],
                  colWidths=[13 * mm, CONTENT_W - 13 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("LINEBELOW", (1, 0), (1, 0), 0.5, LINE), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        self.story += [CondPageBreak(min_space), Spacer(1, 4), t, Spacer(1, 7)]

    def subsection(self, title: str):
        self.story.append(Paragraph(escape(title), self.sub))

    def card_flowables(self, items: list[tuple[str, str, str]], cols: int | None = None, width: float = CONTENT_W):
        cols = cols or len(items)
        gap = 3 * mm
        w = (width - gap * (cols - 1)) / cols
        cells = []
        for label, value, tone in items:
            c = Table([[Paragraph(spaced_html(label), self.label)],
                       [Paragraph(escape(value), ParagraphStyle("v", parent=self.value,
                                                                textColor=RED if tone == "red" else GREEN))]],
                      colWidths=[w])
            c.setStyle(TableStyle([
                ("LINEABOVE", (0, 0), (-1, 0), 2.2, RED if tone == "red" else GREEN),
                ("BOX", (0, 0), (-1, -1), 0.4, LINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, 0), 7),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 8), ("ROUNDEDCORNERS", [3, 3, 3, 3]),
            ]))
            cells.append(c)
        rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
        for r in rows:
            r += [""] * (cols - len(r))
        grid = Table([[x for pair in zip(r, [""] * cols) for x in pair][:-1] for r in rows],
                     colWidths=[x for _ in range(cols) for x in (w, gap)][:-1])
        grid.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm)]))
        return grid

    def cards(self, items: list[tuple[str, str, str]], cols: int | None = None):
        self.story.append(self.card_flowables(items, cols))
        self.gap(2)

    def notice(self, title: str, text: str, tone: str = "red", raw: bool = False):
        bg, bar, fg = {"red": (RED_LIGHT, RED, RED), "amber": (AMBER_LIGHT, GOLD, AMBER),
                       "green": (CARD_BG, GREEN, GREEN)}[tone]
        head = ParagraphStyle("nh", parent=self.label, textColor=fg, fontSize=6.6, leading=9)
        t = Table([[Paragraph(spaced_html(title) if tone == "amber" else escape(upper(title)), head)],
                   [Paragraph(text if raw else escape(text), self.body_left)]], colWidths=[CONTENT_W])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3.5, bar),
            ("BOX", (0, 0), (-1, -1), 0.5, AMBER_LINE if tone == "amber" else bar),
            ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, 0), 7),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 9), ("ROUNDEDCORNERS", [3, 3, 3, 3]),
        ]))
        self.story += [KeepTogether([t]), Spacer(1, 8)]

    def kv(self, rows: list[tuple[str, str]], label_w: float = 58 * mm):
        data = [[Paragraph(spaced_html(k), self.label), Paragraph(escape(v), self.kv_value)] for k, v in rows]
        t = Table(data, colWidths=[label_w, CONTENT_W - label_w])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 2)]))
        self.story += [t, Spacer(1, 8)]

    def table_flowable(self, rows: list[list], widths: list[float], highlight: list[int] | None = None,
                       status_col: int | None = None):
        data = []
        for r, row in enumerate(rows):
            style = self.cell_head if r == 0 else self.cell
            data.append([c if not isinstance(c, str) else Paragraph(escape(upper(c) if r == 0 else c), style)
                         for c in row])
        t = LongTable(data, colWidths=widths, repeatRows=1)
        cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), GREEN), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        for r in highlight or []:
            cmds.append(("BACKGROUND", (0, r), (-1, r), CARD_BG))
        t.setStyle(TableStyle(cmds))
        return t

    def table(self, rows: list[list], widths: list[float], highlight: list[int] | None = None, keep: bool = False):
        t = self.table_flowable(rows, widths, highlight)
        self.story += [KeepTogether([t]) if keep else t, Spacer(1, 8)]

    def formula_flowable(self, lines: list[str]):
        import re
        pre = lambda s: re.sub(r" {2,}", lambda m: "&nbsp;" * len(m.group()), escape(s))  # noqa: E731
        return Paragraph("<br/>".join(pre(x) for x in lines), self.formula_style)

    def formula(self, *lines: str):
        self.story += [self.formula_flowable(list(lines)), Spacer(1, 7)]

    def signature(self, name: str, details: str = ""):
        rows = [Spacer(1, 18), Paragraph("_" * 50, self.center), Paragraph(escape(name), self.center)]
        if details:
            rows.append(Paragraph(escape(details), ParagraphStyle("sd", parent=self.center, textColor=MUTED,
                                                                  fontSize=7.4)))
        self.story.append(KeepTogether(rows))

    # ---- páginas -----------------------------------------------------------
    def _cover(self, c, doc):
        f = self.f
        c.saveState()
        top = PAGE_H
        c.setFillColor(GREEN)
        c.rect(0, top - BAND_H, PAGE_W, BAND_H, stroke=0, fill=1)
        # ondas discretas
        c.setStrokeColor(GREEN_SOFT)
        c.setLineWidth(0.5)
        for i in range(5):
            y = top - 22 * mm - i * 9 * mm
            c.bezier(70 * mm, y, 105 * mm, y + 10 * mm, 140 * mm, y - 10 * mm, PAGE_W, y + 4 * mm)
        c.setFillColor(GOLD)
        c.rect(0, top - 1.6 * mm, 48 * mm, 1.6 * mm, stroke=0, fill=1)
        c.rect(0, top - BAND_H - 1.5 * mm, PAGE_W, 1.5 * mm, stroke=0, fill=1)
        # marca
        c.setFillColor(colors.white)
        c.roundRect(MARGIN, top - 37 * mm, 23 * mm, 23 * mm, 2.5 * mm, stroke=0, fill=1)
        if self.logo:
            try:
                c.drawImage(str(self.logo), MARGIN + 2 * mm, top - 35 * mm, 19 * mm, 19 * mm,
                            preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
        c.setFont(f["AmazonikaSansBold"], 8.6)
        c.drawString(MARGIN + 29 * mm, top - 22 * mm, COMPANY)
        c.setFont(f["AmazonikaSansBold"], 4.6)
        c.drawString(MARGIN + 29 * mm, top - 28 * mm, spaced(TAGLINE))
        c.setFont(f["AmazonikaSans"], 6.1)
        c.drawRightString(PAGE_W - MARGIN, top - 21.5 * mm, CNPJ)
        c.drawRightString(PAGE_W - MARGIN, top - 30.5 * mm, SITE)
        # título
        c.setFillColor(GOLD)
        c.setFont(f["AmazonikaSansBold"], 7.2)
        c.drawString(MARGIN, top - 51 * mm, spaced(self.kicker))
        tw = 118 * mm
        size = 24
        while size > 15 and pdfmetrics.stringWidth(self.title, f["AmazonikaSerifBold"], size) > tw:
            size -= 1
        title = Paragraph(escape(self.title), ParagraphStyle("ct", fontName=f["AmazonikaSerifBold"], fontSize=size,
                                                             leading=size * 1.12, textColor=colors.white))
        _, th = title.wrap(tw, 40 * mm)
        title.drawOn(c, MARGIN, top - 55 * mm - th)
        sub = Paragraph(escape(self.subtitle), ParagraphStyle("cs", fontName=f["AmazonikaSans"], fontSize=9.5,
                                                              leading=12, textColor=colors.white))
        _, sh = sub.wrap(tw, 20 * mm)
        sub.drawOn(c, MARGIN, top - 59 * mm - th - sh)
        if self.highlight_value:
            c.setFillColor(GOLD)
            c.setFont(f["AmazonikaSansBold"], 5.6)
            c.drawRightString(PAGE_W - MARGIN, top - 56 * mm, spaced(self.highlight_label or ""))
            c.setFont(f["AmazonikaSerifBold"], 14)
            c.drawRightString(PAGE_W - MARGIN, top - 65 * mm, self.highlight_value)
            if self.highlight_meta:
                c.setFillColor(colors.white)
                c.setFont(f["AmazonikaSans"], 5.8)
                c.drawRightString(PAGE_W - MARGIN, top - 73 * mm, self.highlight_meta[1])
                c.setFont(f["AmazonikaSansBold"], 5.8)
                w = pdfmetrics.stringWidth(self.highlight_meta[1], f["AmazonikaSans"], 5.8)
                c.drawRightString(PAGE_W - MARGIN - w - 10 * mm, top - 73 * mm, self.highlight_meta[0])
        c.restoreState()
        self._footer(c, doc)

    def _header(self, c, doc):
        f = self.f
        c.saveState()
        top = PAGE_H - 10 * mm
        if self.logo:
            try:
                c.drawImage(str(self.logo), MARGIN, top - 11 * mm, 12 * mm, 12 * mm, preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
        c.setFillColor(GREEN_DARK)
        c.setFont(f["AmazonikaSansBold"], 5.6)
        c.drawString(MARGIN + 15 * mm, top - 4 * mm, spaced(COMPANY_SHORT))
        c.setFillColor(MUTED)
        c.setFont(f["AmazonikaSans"], 5.4)
        c.drawRightString(PAGE_W - MARGIN, top - 7.5 * mm, self.header_title.upper())
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(MARGIN, top - 14 * mm, PAGE_W - MARGIN, top - 14 * mm)
        c.restoreState()
        self._footer(c, doc)

    def _footer(self, c, doc):
        f = self.f
        c.saveState()
        y = 10 * mm
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(MARGIN, y + 4 * mm, PAGE_W - MARGIN, y + 4 * mm)
        c.setFillColor(MUTED)
        c.setFont(f["AmazonikaSans"], 5.4)
        c.drawString(MARGIN, y, f"{SYSTEM} · {self.code}")
        c.drawString(MARGIN + 62 * mm, y, CNPJ)
        c.setFillColor(GREEN_DARK)
        c.setFont(f["AmazonikaSansBold"], 5.8)
        c.drawRightString(PAGE_W - MARGIN, y, f"Página {doc.page}")
        c.restoreState()

    def build(self) -> bytes:
        out = BytesIO()
        doc = BaseDocTemplate(out, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=30 * mm,
                              bottomMargin=20 * mm, title=self.pdf_title, author=COMPANY, subject=self.kicker)
        first = Frame(MARGIN, 20 * mm, CONTENT_W, PAGE_H - BAND_H - 28 * mm, id="first")
        later = Frame(MARGIN, 20 * mm, CONTENT_W, PAGE_H - 50 * mm, id="later")
        doc.addPageTemplates([PageTemplate("cover", [first], onPage=self._cover),
                              PageTemplate("later", [later], onPage=self._header)])
        doc.build(self.story)
        return out.getvalue()

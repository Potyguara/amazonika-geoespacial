"""Layout sóbrio de memória de cálculo, identificado só pelo responsável técnico.

Sem marca de empresa: bloco de título na primeira folha, cabeçalho e rodapé
com o nome e os registros do RT, seções numeradas (1, 1.1), tabelas com filetes
horizontais e texto em fonte serifada, como os documentos técnicos usuais.
"""
from __future__ import annotations

import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    CondPageBreak, KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.services.report_style import fonts

INK = colors.HexColor("#1b1b1b")
SOFT = colors.HexColor("#4a4a4a")
RULE = colors.HexColor("#2b2b2b")
HAIR = colors.HexColor("#c8c8c8")
FLAG = colors.HexColor("#9a2a22")

PAGE_W, PAGE_H = A4
MARGIN_L, MARGIN_R = 22 * mm, 18 * mm
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R


def rt_line(rt: dict) -> str:
    return " · ".join(x for x in [
        str(rt.get("full_name") or ""),
        str(rt.get("profession") or ""),
        ("CREA/CAU " + str(rt["crea"])) if rt.get("crea") else "",
        ("Credenciado INCRA " + str(rt["incra_code"])) if rt.get("incra_code") else "",
    ] if x)


class TechnicalReport:
    def __init__(self, *, doc_type: str, title: str, subtitle: str, running_title: str, reference: str,
                 issued: str, rt: dict, pdf_title: str | None = None):
        self.f = fonts()
        self.doc_type, self.title, self.subtitle = doc_type, title, subtitle
        self.running_title, self.reference, self.issued = running_title, reference, issued
        self.rt = rt or {}
        self.pdf_title = pdf_title or title
        self.n_section = 0
        self.n_sub = 0
        sans, sansb = self.f["AmazonikaSans"], self.f["AmazonikaSansBold"]
        serif, mono = self.f["AmazonikaSerif"], self.f["AmazonikaMono"]
        base = dict(fontName=serif, fontSize=9, leading=13, textColor=INK)
        self.body = ParagraphStyle("t-body", **base, alignment=TA_JUSTIFY)
        self.body_left = ParagraphStyle("t-left", **base)
        self.small = ParagraphStyle("t-small", **{**base, "fontSize": 7.6, "leading": 10, "textColor": SOFT})
        self.cell = ParagraphStyle("t-cell", **{**base, "fontName": sans, "fontSize": 7.2, "leading": 9})
        self.cell_head = ParagraphStyle("t-head", **{**base, "fontName": sansb, "fontSize": 7.2, "leading": 9})
        self.kv_label = ParagraphStyle("t-kvl", **{**base, "fontName": sans, "fontSize": 7.8, "leading": 10,
                                                   "textColor": SOFT})
        self.kv_value = ParagraphStyle("t-kvv", **{**base, "fontSize": 8.6, "leading": 11})
        self.h1 = ParagraphStyle("t-h1", **{**base, "fontName": sansb, "fontSize": 10, "leading": 13,
                                            "spaceBefore": 10, "spaceAfter": 5})
        self.sub = ParagraphStyle("t-h2", **{**base, "fontName": sansb, "fontSize": 8.8, "leading": 12,
                                             "spaceBefore": 7, "spaceAfter": 3})
        self.formula_style = ParagraphStyle("t-formula", **{**base, "fontName": mono, "fontSize": 7.7,
                                                            "leading": 10.8, "leftIndent": 8})
        self.center = ParagraphStyle("t-center", **{**base, "alignment": TA_CENTER})
        self.story: list = []
        self._title_block()

    # ---- blocos ------------------------------------------------------------
    def _title_block(self):
        sansb, serifb = self.f["AmazonikaSansBold"], self.f["AmazonikaSerifBold"]
        kind = ParagraphStyle("k", fontName=sansb, fontSize=8, leading=10, textColor=SOFT)
        ttl = ParagraphStyle("tt", fontName=serifb, fontSize=15, leading=19, textColor=INK)
        sub = ParagraphStyle("ts", fontName=self.f["AmazonikaSerif"], fontSize=10.5, leading=14, textColor=INK)
        right = ParagraphStyle("r", fontName=self.f["AmazonikaSans"], fontSize=7.6, leading=10.5, textColor=SOFT,
                               alignment=TA_RIGHT)
        left = [Paragraph(escape(self.doc_type.upper()), kind), Spacer(1, 3),
                Paragraph(escape(self.title), ttl), Spacer(1, 2), Paragraph(escape(self.subtitle), sub)]
        meta = Paragraph(f"Ref. {escape(self.reference)}<br/>{escape(self.issued)}", right)
        t = Table([[left, meta]], colWidths=[CONTENT_W * 0.72, CONTENT_W * 0.28])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                               ("LINEBELOW", (0, 0), (-1, 0), 1.0, RULE)]))
        self.story += [t, Spacer(1, 8)]

    def para(self, text: str, raw: bool = False, style=None):
        self.story += [Paragraph(text if raw else escape(text), style or self.body), Spacer(1, 4)]

    def small_text(self, text: str, raw: bool = False):
        self.para(text, raw, self.small)

    def gap(self, h: float = 6):
        self.story.append(Spacer(1, h))

    def section(self, title: str, min_space: float = 40 * mm):
        self.n_section += 1
        self.n_sub = 0
        self.story += [CondPageBreak(min_space), Paragraph(f"{self.n_section}&nbsp;&nbsp;{escape(title)}", self.h1)]

    def subsection(self, title: str):
        self.story.append(Paragraph(escape(self.next_sub(title)), self.sub))

    def next_sub(self, title: str) -> str:
        self.n_sub += 1
        return f"{self.n_section}.{self.n_sub}  {title}"

    def kv(self, rows: list[tuple[str, str]], label_w: float = 42 * mm):
        data = [[Paragraph(escape(k), self.kv_label), Paragraph(escape(v), self.kv_value)] for k, v in rows]
        t = Table(data, colWidths=[label_w, CONTENT_W - label_w])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, HAIR),
                               ("BOX", (0, 0), (-1, -1), 0.6, RULE),
                               ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                               ("LEFTPADDING", (0, 0), (-1, -1), 4)]))
        self.story += [t, Spacer(1, 8)]

    def table_flowable(self, rows: list[list], widths: list[float], highlight: list[int] | None = None):
        k = CONTENT_W / sum(widths) if sum(widths) > CONTENT_W else 1.0
        data = [[c if not isinstance(c, str) else Paragraph(escape(c), self.cell_head if r == 0 else self.cell)
                 for c in row] for r, row in enumerate(rows)]
        t = LongTable(data, colWidths=[w * k for w in widths], repeatRows=1)
        cmds = [("LINEABOVE", (0, 0), (-1, 0), 0.9, RULE), ("LINEBELOW", (0, 0), (-1, 0), 0.5, RULE),
                ("LINEBELOW", (0, -1), (-1, -1), 0.9, RULE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
        for r in highlight or []:
            cmds.append(("LINEABOVE", (0, r), (-1, r), 0.5, RULE))
        t.setStyle(TableStyle(cmds))
        return t

    def table(self, rows: list[list], widths: list[float], highlight: list[int] | None = None, keep: bool = False):
        t = self.table_flowable(rows, widths, highlight)
        self.story += [KeepTogether([t]) if keep else t, Spacer(1, 8)]

    def formula_flowable(self, lines: list[str]):
        pre = lambda s: re.sub(r" {2,}", lambda m: "&nbsp;" * len(m.group()), escape(s))  # noqa: E731
        return Paragraph("<br/>".join(pre(x) for x in lines), self.formula_style)

    def formula(self, *lines: str):
        self.story += [Spacer(1, 2), self.formula_flowable(list(lines)), Spacer(1, 8)]

    def note(self, title: str, text: str, flag: bool = False):
        head = ParagraphStyle("nt", parent=self.body_left, fontName=self.f["AmazonikaSansBold"], fontSize=8,
                              textColor=FLAG if flag else INK)
        t = Table([[Paragraph(escape(title), head)], [Paragraph(escape(text), self.body_left)]], colWidths=[CONTENT_W])
        t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, FLAG if flag else RULE),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                               ("TOPPADDING", (0, 0), (-1, 0), 5), ("BOTTOMPADDING", (0, -1), (-1, -1), 6)]))
        self.story += [KeepTogether([t]), Spacer(1, 8)]

    def signature(self, place_date: str = ""):
        rows = [Spacer(1, 10)]
        if place_date:
            rows += [Paragraph(escape(place_date), self.body_left), Spacer(1, 26)]
        else:
            rows.append(Spacer(1, 26))
        rows += [Paragraph("_" * 46, self.center),
                 Paragraph(escape(str(self.rt.get("full_name") or "Responsável técnico")), self.center)]
        for line in [str(self.rt.get("profession") or ""),
                     ("CREA/CAU " + str(self.rt["crea"])) if self.rt.get("crea") else "",
                     ("Código de credenciamento INCRA " + str(self.rt["incra_code"])) if self.rt.get("incra_code") else "",
                     ("ART " + str(self.rt["art"])) if self.rt.get("art") else ""]:
            if line:
                rows.append(Paragraph(escape(line), ParagraphStyle("sd", parent=self.center, fontSize=8, leading=10.5,
                                                                   textColor=SOFT)))
        self.story.append(KeepTogether(rows))

    # ---- páginas -----------------------------------------------------------
    def _decorate(self, c, page: int, total: int):
        sans = self.f["AmazonikaSans"]
        c.saveState()
        c.setFillColor(SOFT)
        c.setStrokeColor(HAIR)
        c.setLineWidth(0.4)
        if page > 1:
            y = PAGE_H - 13 * mm
            c.setFont(sans, 7)
            c.drawString(MARGIN_L, y, self.running_title)
            c.drawRightString(PAGE_W - MARGIN_R, y, self.issued)
            c.line(MARGIN_L, y - 2.5 * mm, PAGE_W - MARGIN_R, y - 2.5 * mm)
        y = 11 * mm
        c.line(MARGIN_L, y + 3.5 * mm, PAGE_W - MARGIN_R, y + 3.5 * mm)
        c.setFont(sans, 6.8)
        # Linha do RT não pode invadir o "Página x de y" (Raquel, 11/12/2026): reduz a fonte se preciso.
        text = "Responsável técnico: " + (rt_line(self.rt) or "não informado")
        room = PAGE_W - MARGIN_R - MARGIN_L - c.stringWidth(f"Página {page} de {total}", sans, 6.8) - 4 * mm
        size = 6.8
        while size > 5.0 and c.stringWidth(text, sans, size) > room:
            size -= 0.2
        c.setFont(sans, size)
        while c.stringWidth(text, sans, size) > room and len(text) > 20:
            text = text[:-2].rstrip() + "…"
        c.drawString(MARGIN_L, y, text)
        c.setFont(sans, 6.8)
        c.setFont(sans, 5.8)
        c.drawString(MARGIN_L, y - 3.2 * mm, f"Ref. {self.reference}")
        c.drawRightString(PAGE_W - MARGIN_R, y, f"Página {page} de {total}")
        c.restoreState()

    def build(self) -> bytes:
        report = self

        class _Canvas(rl_canvas.Canvas):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._pages = []

            def showPage(self):
                self._pages.append(dict(self.__dict__))
                self._startPage()

            def save(self):
                total = len(self._pages)
                for state in self._pages:
                    self.__dict__.update(state)
                    report._decorate(self, self._pageNumber, total)
                    super().showPage()
                super().save()

        out = BytesIO()
        SimpleDocTemplate(out, pagesize=A4, leftMargin=MARGIN_L, rightMargin=MARGIN_R, topMargin=20 * mm,
                          bottomMargin=20 * mm, title=self.pdf_title,
                          author=str(self.rt.get("full_name") or ""), subject=self.doc_type).build(
            self.story, canvasmaker=_Canvas)
        return out.getvalue()

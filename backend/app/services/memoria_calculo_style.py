"""Layout "memória de cálculo" no modelo aprovado pelo responsável técnico.

Reproduz o modelo MEMORIA-CALCULO-PA1 enviado em 05/12/2026: fontes padrão do
PDF (Times, Courier, Symbol para letras gregas, ZapfDingbats para ✓), faixa
azul-marinho no topo, cabeçalho com o imóvel e a referência em todas as folhas,
filete duplo, seções em caixa-alta azul, tabelas com grade cinza-azulada,
cabeçalho claro e linhas alternadas, quadros dos vértices com faixa azul e
rodapé com referência, "Página x de y" e o responsável técnico abreviado.
"""
from __future__ import annotations

import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.Color(0.121569, 0.227451, 0.372549)
INK = colors.Color(0.066667, 0.066667, 0.066667)
MONO_INK = colors.Color(0.133333, 0.133333, 0.133333)
SUB_INK = colors.Color(0.2, 0.2, 0.2)
GREY = colors.Color(0.333333, 0.333333, 0.333333)
GRID = colors.Color(0.603922, 0.654902, 0.705882)
HEAD_FILL = colors.Color(0.909804, 0.92549, 0.945098)
ZEBRA = colors.Color(0.960784, 0.968627, 0.980392)
FLAG = colors.HexColor("#9a2a22")

PAGE_W, PAGE_H = A4
MARGIN = 51.0
CONTENT_W = PAGE_W - 2 * MARGIN
TOP = 98.0
BOTTOM = 60.0

SERIF, SERIF_B, SERIF_I, MONO = "Times-Roman", "Times-Bold", "Times-Italic", "Courier"

_SYMBOL = set("αβγδεζηθικλμνξπρστυφχψωΔΣΦΛΩΠ√∂−→∑≤≥≈±∞")
_SUB = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "ᵢ": "i", "ⱼ": "j"}


def rich(text: str, raw: bool = False) -> str:
    """Texto -> marcação do Paragraph com gregos em Symbol e índices em <sub>."""
    s = text if raw else escape(text)
    out = []
    for ch in s:
        if ch in _SYMBOL:
            out.append(f'<font name="Symbol">{ch}</font>')
        elif ch in _SUB:
            out.append(f"<sub>{_SUB[ch]}</sub>")
        elif ch == "ᵀ":
            out.append("<super>T</super>")
        elif ch == "✓":
            out.append('<font name="ZapfDingbats">3</font>')
        elif ch == "✗":
            out.append('<font name="ZapfDingbats">7</font>')
        else:
            out.append(ch)
    return "".join(out).replace('</font><font name="Symbol">', "")


def mono(text: str) -> str:
    """Linha de fórmula em Courier preservando espaços repetidos."""
    return re.sub(r"(?:&nbsp;| ){2,}", lambda m: "&nbsp;" * len(m.group().replace("&nbsp;", " ")), rich(text))


class MemoriaCalculo:
    def __init__(self, *, band_title: str, band_right: str, header_title: str, header_sub: str, reference: str,
                 place_date: str, footer_left: str, footer_right: str, pdf_title: str, author: str = "",
                 subject: str = "Memória de cálculo"):
        self.band_title, self.band_right = band_title, band_right
        self.header_title, self.header_sub = header_title, header_sub
        self.reference, self.place_date = reference, place_date
        self.footer_left, self.footer_right = footer_left, footer_right
        self.pdf_title, self.author, self.subject = pdf_title, author, subject
        self.n_section = 0
        self.n_sub = 0
        self.story: list = []
        base = dict(fontName=SERIF, fontSize=9.5, leading=12.5, textColor=INK)
        self.body = ParagraphStyle("m-body", **base, alignment=TA_JUSTIFY, leftIndent=6, spaceAfter=3)
        self.item_style = ParagraphStyle("m-item", **base, alignment=TA_JUSTIFY, leftIndent=20, firstLineIndent=-12,
                                   spaceAfter=3)
        self.body_left = ParagraphStyle("m-left", **base, leftIndent=6)
        self.h1 = ParagraphStyle("m-h1", fontName=SERIF_B, fontSize=11.5, leading=14, textColor=NAVY, leftIndent=6,
                                 spaceBefore=10, spaceAfter=5)
        self.h2 = ParagraphStyle("m-h2", fontName=SERIF_B, fontSize=10, leading=12.5, textColor=INK, leftIndent=6,
                                 spaceBefore=6, spaceAfter=4)
        self.note_style = ParagraphStyle("m-note", fontName=SERIF_I, fontSize=8.5, leading=11, textColor=GREY,
                                         leftIndent=6, spaceBefore=1, spaceAfter=6)
        self.flag_style = ParagraphStyle("m-flag", **{**base, "fontSize": 8.6, "leading": 10.6, "textColor": FLAG})
        self.label = ParagraphStyle("m-lab", fontName=SERIF_B, fontSize=8.2, leading=10, textColor=NAVY,
                                    alignment=TA_CENTER)
        self.cell = ParagraphStyle("m-cell", fontName=SERIF, fontSize=8.2, leading=10, textColor=INK,
                                   alignment=TA_CENTER)
        self.cell_left = ParagraphStyle("m-cell-l", parent=self.cell, alignment=TA_LEFT)
        self.row_text = ParagraphStyle("m-row", fontName=SERIF, fontSize=8.6, leading=10.6, textColor=INK)
        self.row_mono = ParagraphStyle("m-mono", fontName=MONO, fontSize=7.8, leading=9.6, textColor=MONO_INK)
        self.box_head = ParagraphStyle("m-bh", fontName=SERIF_B, fontSize=9, leading=11, textColor=colors.white)

    # ---- títulos e textos -------------------------------------------------------
    def section(self, title: str, min_space: float = 110):
        self.n_section += 1
        self.n_sub = 0
        self.story += [CondPageBreak(min_space),
                       Paragraph(f"{self.n_section}&nbsp;&nbsp;{rich(title.upper())}", self.h1)]

    def sub_heading(self, title: str) -> Paragraph:
        self.n_sub += 1
        return Paragraph(f"{self.n_section}.{self.n_sub}&nbsp;&nbsp;{rich(title)}", self.h2)

    def subsection(self, title: str, min_space: float = 70):
        self.story += [CondPageBreak(min_space), self.sub_heading(title)]

    def para(self, text: str, raw: bool = False, left: bool = False):
        self.story.append(Paragraph(rich(text, raw), self.body_left if left else self.body))

    def item(self, text: str, raw: bool = False):
        self.story.append(Paragraph(rich(text, raw), self.item_style))

    def note(self, text: str, raw: bool = False):
        self.story.append(Paragraph(rich(text, raw), self.note_style))

    def flag(self, text: str):
        self.story += [Paragraph(rich(text), ParagraphStyle("m-flag-l", parent=self.flag_style, leftIndent=6)),
                       Spacer(1, 4)]

    def gap(self, h: float = 6):
        self.story.append(Spacer(1, h))

    # ---- tabelas ------------------------------------------------------------
    @staticmethod
    def _scale(widths: list[float]) -> list[float]:
        k = CONTENT_W / sum(widths)
        return [w * k for w in widths]

    def kv4(self, rows: list[tuple[str, str, str, str]], widths: list[float], center_values: bool = False):
        """Quadro de identificação: rótulo | valor | rótulo | valor (valores aceitam <br/>)."""
        vs = self.cell if center_values else self.cell_left
        data = [[Paragraph(rich(a), self.label), Paragraph(rich(b, True), vs),
                 Paragraph(rich(c), self.label), Paragraph(rich(d, True), vs)] for a, b, c, d in rows]
        t = Table(data, colWidths=self._scale(widths))
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        self.story += [t, Spacer(1, 8)]

    def data_table(self, header: list[str], rows: list[list[str]], widths: list[float], left_cols=(),
                   flowable: bool = False):
        data = [[Paragraph(rich(h), self.label) for h in header]]
        for row in rows:
            data.append([Paragraph(rich(str(v)), self.cell_left if j in left_cols else self.cell)
                         for j, v in enumerate(row)])
        t = Table(data, colWidths=self._scale(widths), repeatRows=1)
        cmds = [("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD_FILL),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
        for r in range(2, len(data), 2):
            cmds.append(("BACKGROUND", (0, r), (-1, r), ZEBRA))
        t.setStyle(TableStyle(cmds))
        if flowable:
            return t
        self.story += [t, Spacer(1, 3)]

    def panel(self, title: str, blocks: list[tuple[str, list[str]]], *, flowable: bool = False):
        """Quadro com faixa clara de título e linhas de texto ("text"), fórmula ("mono") ou nota ("note")."""
        data = [[Paragraph(rich(title), self.label)]]
        styles = {"text": self.row_text, "mono": self.row_mono, "note": ParagraphStyle(
            "m-pn", parent=self.note_style, leftIndent=0, spaceBefore=0, spaceAfter=0)}
        for kind, lines in blocks:
            markup = "<br/>".join(mono(x) if kind == "mono" else rich(x, kind == "raw") for x in lines)
            data.append([Paragraph(markup, styles.get(kind, self.row_text))])
        t = Table(data, colWidths=[CONTENT_W])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD_FILL),
                               ("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        if flowable:
            return t
        self.story += [t, Spacer(1, 6)]

    def vertex_box(self, title: str, rows: list[tuple[str, str]]):
        """Quadro de um vértice: faixa azul com o título e linhas (kind, texto).

        kind: "head" (subtítulo claro), "head2" (subtítulo sem fundo), "mono", "text", "raw" (marcação pronta),
        "flag" (texto em vermelho).
        """
        data = [[Paragraph(rich(title), self.box_head)]]
        cmds = [("BOX", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, 0), (-1, 0), 3.2),
                ("TOPPADDING", (0, 1), (-1, -1), 2), ("BOTTOMPADDING", (0, 1), (-1, -1), 2)]
        for i, (kind, text) in enumerate(rows, start=1):
            if kind in ("head", "head2"):
                data.append([Paragraph(rich(text), self.label)])
                if kind == "head":
                    cmds.append(("BACKGROUND", (0, i), (-1, i), HEAD_FILL))
            elif kind == "mono":
                data.append([Paragraph(mono(text), self.row_mono)])
                cmds += [("TOPPADDING", (0, i), (-1, i), 1.8), ("BOTTOMPADDING", (0, i), (-1, i), 1.8)]
            elif kind == "flag":
                data.append([Paragraph(rich(text), self.flag_style)])
            else:
                data.append([Paragraph(rich(text, kind == "raw"), self.row_text)])
            cmds.append(("LINEABOVE", (0, i), (-1, i), 0.4, GRID))
        t = Table(data, colWidths=[CONTENT_W])
        t.setStyle(TableStyle(cmds))
        return t

    def signature(self, name: str, lines: list[str]):
        center = ParagraphStyle("m-sig", fontName=SERIF, fontSize=9.5, leading=12.5, textColor=INK,
                                alignment=TA_CENTER)
        bold = ParagraphStyle("m-sigb", parent=center, fontName=SERIF_B)
        rule = Table([[""]], colWidths=[265], rowHeights=[2])
        rule.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.7, INK)]))
        items = [Spacer(1, 26), rule, Paragraph(rich(name.upper()), bold)]
        items += [Paragraph(rich(x), center) for x in lines if x]
        self.story.append(KeepTogether(items))

    # ---- folhas ---------------------------------------------------------------
    def _decorate(self, c, page: int, total: int):
        c.saveState()
        c.setFillColor(NAVY)
        c.rect(0, PAGE_H - 34, PAGE_W, 34, stroke=0, fill=1)
        c.setFillColor(colors.white)
        right_w = stringWidth(self.band_right, SERIF, 8)
        size = 9.5
        while size > 7 and stringWidth(self.band_title, SERIF_B, size) > CONTENT_W - right_w - 14:
            size -= 0.25
        c.setFont(SERIF_B, size)
        c.drawString(MARGIN, PAGE_H - 22.3, self.band_title)
        c.setFont(SERIF, 8)
        c.drawRightString(PAGE_W - MARGIN, PAGE_H - 22.3, self.band_right)

        c.setFillColor(INK)
        c.setFont(SERIF_B, 12.5)
        c.drawString(MARGIN, PAGE_H - 59, self.header_title.upper())
        c.setFillColor(SUB_INK)
        c.setFont(SERIF, 9)
        c.drawString(MARGIN, PAGE_H - 75.2, self.header_sub)
        c.setFont(SERIF, 8)
        c.drawRightString(PAGE_W - MARGIN, PAGE_H - 59.6, f"Ref. {self.reference}")
        c.drawRightString(PAGE_W - MARGIN, PAGE_H - 75.2, self.place_date)
        c.setStrokeColor(INK)
        c.setLineWidth(1.1)
        c.line(MARGIN, PAGE_H - 82.2, PAGE_W - MARGIN, PAGE_H - 82.2)
        c.setLineWidth(0.4)
        c.line(MARGIN, PAGE_H - 84.5, PAGE_W - MARGIN, PAGE_H - 84.5)

        c.setStrokeColor(GRID)
        c.setLineWidth(0.5)
        c.line(MARGIN, PAGE_H - 802.2, PAGE_W - MARGIN, PAGE_H - 802.2)
        c.setFillColor(GREY)
        c.setFont(SERIF, 7.5)
        y = PAGE_H - 815
        c.drawString(MARGIN, y, self.footer_left)
        c.drawCentredString(PAGE_W / 2, y, f"Página {page} de {total}")
        c.drawRightString(PAGE_W - MARGIN, y, self.footer_right)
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
        SimpleDocTemplate(out, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=TOP,
                          bottomMargin=BOTTOM, title=self.pdf_title, author=self.author,
                          subject=self.subject).build(self.story, canvasmaker=_Canvas)
        return out.getvalue()

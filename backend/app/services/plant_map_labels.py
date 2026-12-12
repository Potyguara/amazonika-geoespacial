"""Rótulos da planta: vértices, azimute/distância de cada lado e confrontantes.

Diferenças em relação ao LabelLayout antigo:
- colisão pelo retângulo GIRADO real (shapely), não pela caixa alinhada aos
  eixos, que em rótulos inclinados ocupava o dobro do espaço e derrubava
  vários azimutes/distâncias;
- a linha do perímetro e os pontos dos vértices são obstáculos: nenhum texto
  fica por cima da divisa;
- texto sempre legível (nunca de cabeça para baixo), acompanhando o lado;
- cada lado recebe azimute e distância. Se não couber junto do lado, o
  rótulo vai para uma chamada com linha de chamada (leader) perto do lado;
- nome do vértice abreviado (P-044) quando o nome completo não cabe, e
  chamada com leader como último recurso;
- confrontante com mais de um lado seguido: rótulo centrado na extensão da
  lateral (pelo comprimento, não pelo índice do lado) e repetido ao longo
  dela quando é comprida, seguindo a direção média do trecho.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import LineString, Point, Polygon, box as shape_box
from shapely.prepared import prep

GREEN = colors.HexColor("#245B44")
DARK = colors.HexColor("#23342A")
LEADER = colors.HexColor("#516E60")


def legible_angle(angle: float) -> float:
    """Ângulo em (-90, 90]: o texto nunca fica de cabeça para baixo."""
    a = (angle + 180.0) % 360.0 - 180.0
    if a > 90.0:
        a -= 180.0
    elif a <= -90.0:
        a += 180.0
    return a


def short_vertex_name(name: str) -> str:
    """CPBR-P-044 -> P-044 (prefixo do credenciado fora)."""
    match = re.match(r"^[A-Z0-9]{3,5}-([MPVX]-\S+)$", str(name or "").strip())
    return match.group(1) if match else str(name or "").strip()


def _rot_rect(cx, cy, w, h, angle):
    t = math.radians(angle)
    c, s = math.cos(t), math.sin(t)
    pts = []
    for dx, dy in ((-w/2, -h/2), (w/2, -h/2), (w/2, h/2), (-w/2, h/2)):
        pts.append((cx + dx*c - dy*s, cy + dx*s + dy*c))
    return Polygon(pts)


@dataclass
class MapLabeler:
    viewport: tuple[float, float, float, float]
    reserved_boxes: list = field(default_factory=list)   # Box do LabelLayout (móveis)
    font: str = "Helvetica-Bold"
    shapes: list = field(default_factory=list)
    obstacles: list = field(default_factory=list)
    skipped_segments: int = 0
    labels: list = field(default_factory=list)       # só os textos desenhados

    def __post_init__(self):
        x, y, w, h = self.viewport
        self.frame = prep(shape_box(x + 3, y + 3, x + w - 3, y + h - 3))
        for b in self.reserved_boxes:
            self.shapes.append(shape_box(b.x, b.y, b.x + b.w, b.y + b.h))

    # ------------------------------------------------------------------ base
    def free(self, geom) -> bool:
        if not self.frame.contains(geom):
            return False
        return not any(geom.intersects(o) for o in self.shapes) and \
            not any(geom.intersects(o) for o in self.obstacles)

    def add_obstacle(self, geom):
        self.obstacles.append(geom)

    def _draw(self, pdf, lines, cx, cy, angle, size, color, line_h):
        pdf.saveState()
        pdf.translate(cx, cy)
        pdf.rotate(angle)
        pdf.setFillColor(color)
        pdf.setFont(self.font, size)
        total = len(lines) * line_h
        for n, value in enumerate(lines):
            pdf.drawCentredString(0, total/2 - size*0.82 - n*line_h, value)
        pdf.restoreState()

    def measure(self, lines, size):
        line_h = size + 1.6
        w = max(stringWidth(t, self.font, size) for t in lines) + 3
        h = len(lines) * line_h + 1.5
        return w, h, line_h

    def try_place(self, pdf, lines, centers, angle, sizes, color=DARK):
        """Tenta cada tamanho e cada centro; desenha no primeiro livre."""
        for size in sizes:
            w, h, line_h = self.measure(lines, size)
            for cx, cy in centers:
                geom = _rot_rect(cx, cy, w, h, angle)
                if self.free(geom):
                    self.shapes.append(geom)
                    self.labels.append(geom)
                    self._draw(pdf, lines, cx, cy, angle, size, color, line_h)
                    return geom
        return None

    def callout(self, pdf, lines, anchor, outward, size, color=DARK,
                radii=(26, 38, 52, 70, 92, 120, 155, 200, 250, 310, 380, 460, 560)):
        """Chamada com linha até o ponto, procurando espaço perto do ponto.

        Prefere a direção para fora da parcela; gira em 24 direções.
        """
        ax, ay = anchor
        w, h, line_h = self.measure(lines, size)
        base = math.atan2(outward[1], outward[0]) if outward != (0, 0) else 0.0
        steps = sorted(range(36), key=lambda k: min(k, 36 - k))
        for strict in (True, False):
          for r in radii:
            for k in steps:
                t = base + (k if k <= 18 else k - 36) * math.pi / 18
                cx, cy = ax + r*math.cos(t), ay + r*math.sin(t)
                rect = shape_box(cx - w/2 - 1.5, cy - h/2 - 1, cx + w/2 + 1.5, cy + h/2 + 1)
                if not self.free(rect):
                    continue
                ex = min(max(ax, cx - w/2 - 1.5), cx + w/2 + 1.5)
                ey = min(max(ay, cy - h/2 - 1), cy + h/2 + 1)
                leader = LineString([(ax, ay), (ex, ey)])
                # A linha pode cruzar outra linha de chamada, mas nunca um texto.
                # Segunda passada: se não há outro jeito, a linha cruza um texto.
                if strict and leader.length > 3 and any(leader.intersects(o) for o in self.labels):
                    continue
                self.shapes.append(rect)
                self.labels.append(rect)
                # A linha da chamada também passa a ocupar espaço.
                if leader.length > 3:
                    self.shapes.append(leader.buffer(0.6))
                pdf.saveState()
                pdf.setStrokeColor(LEADER)
                pdf.setLineWidth(.4)
                pdf.line(ax, ay, ex, ey)
                pdf.setFillColor(colors.white)
                pdf.rect(cx - w/2 - 1.5, cy - h/2 - 1, w + 3, h + 2, stroke=1, fill=1)
                pdf.restoreState()
                self._draw(pdf, lines, cx, cy, 0.0, size, color, line_h)
                return rect
        return None


def _outward(poly: Polygon, x, y, nx, ny):
    """Normal (nx, ny) apontando para fora da parcela no ponto (x, y)."""
    probe = Point(x + nx*4, y + ny*4)
    return (-nx, -ny) if poly.contains(probe) else (nx, ny)


def _chains(names: list[str]):
    """Sequências contíguas de lados com o mesmo confrontante (fecha o anel)."""
    n = len(names)
    keys = [str(v or "").strip().casefold() for v in names]
    if n == 0:
        return []
    if len(set(keys)) == 1:
        return [list(range(n))] if keys[0] else []
    start = next(i for i in range(n) if keys[i] != keys[i-1])
    order = [(start + k) % n for k in range(n)]
    chains, current = [], [order[0]]
    for idx in order[1:]:
        if keys[idx] == keys[current[-1]]:
            current.append(idx)
        else:
            chains.append(current); current = [idx]
    chains.append(current)
    return [c for c in chains if keys[c[0]]]


def _point_along(pts, cum, s):
    s = max(0.0, min(cum[-1], s))
    for i in range(len(pts) - 1):
        if cum[i+1] >= s:
            seg = cum[i+1] - cum[i] or 1.0
            t = (s - cum[i]) / seg
            return (pts[i][0] + t*(pts[i+1][0]-pts[i][0]),
                    pts[i][1] + t*(pts[i+1][1]-pts[i][1])), i
    return pts[-1], len(pts) - 2


def label_parcel(pdf, labeler: MapLabeler, coords, names, segments, confrontants,
                 *, show_vertices=True, show_azimuth=True, show_distance=True,
                 show_confrontants=True, azimuth_text=None, distance_text=None):
    """Rotula uma parcela. coords em pontos do PDF, na ordem dos vértices."""
    n = len(coords)
    poly = Polygon(coords)
    if not poly.is_valid:
        poly = poly.buffer(0)
    ring = LineString(list(coords) + [coords[0]])
    labeler.add_obstacle(ring.buffer(0.9))
    for x, y in coords:
        labeler.add_obstacle(Point(x, y).buffer(3.0))

    # 1) Nomes dos vértices (completo; abreviado; chamada no fim).
    pending_vertices = []
    if show_vertices:
        for i, (x, y) in enumerate(coords):
            ax, ay = coords[i-1]; bx, by = coords[(i+1) % n]
            u1 = (x-ax, y-ay); u2 = (bx-x, by-y)
            l1 = math.hypot(*u1) or 1; l2 = math.hypot(*u2) or 1
            # bissetriz externa
            bx_, by_ = (-u1[1]/l1 - u2[1]/l2), (u1[0]/l1 + u2[0]/l2)
            if math.hypot(bx_, by_) < 1e-6:
                bx_, by_ = -u1[1]/l1, u1[0]/l1
            lb = math.hypot(bx_, by_)
            ox, oy = _outward(poly, x, y, bx_/lb, by_/lb)
            centers = []
            for r in (9, 13, 18):
                for rot in (0, 35, -35, 70, -70, 110, -110, 180):
                    t = math.atan2(oy, ox) + math.radians(rot)
                    centers.append((x + r*math.cos(t), y + r*math.sin(t)))
            full = str(names[i])
            short = short_vertex_name(full)
            placed = labeler.try_place(pdf, [full], centers, 0.0, (6.3, 5.8, 5.3), DARK)
            if placed is None and short != full:
                placed = labeler.try_place(pdf, [short], centers, 0.0, (6.0, 5.4, 5.0), DARK)
            if placed is None:
                pending_vertices.append((i, short, (ox, oy)))

    # 2) Confrontantes: centrado na lateral e repetido ao longo dela.
    if show_confrontants:
        for chain in _chains(confrontants):
            name = str(confrontants[chain[0]]).strip()
            pts = [coords[chain[0]]] + [coords[(k+1) % n] for k in chain]
            cum = [0.0]
            for a, b in zip(pts, pts[1:]):
                cum.append(cum[-1] + math.dist(a, b))
            total = cum[-1]
            if total < 1:
                continue
            width = stringWidth(name, labeler.font, 7.6) + 6
            copies = 1
            if len(chain) > 1:
                copies = max(1, min(4, int(total // max(5.0*width, 330.0))))
            for k in range(copies):
                target = (k + 0.5) * total / copies
                placed = None
                shifts = (0.0, 0.08, -0.08, 0.16, -0.16, 0.25, -0.25)
                for shift in shifts:
                    s = target + shift * total / copies
                    if s < 0 or s > total:
                        continue
                    (px, py), _ = _point_along(pts, cum, s)
                    half = min(width / 2, total / 2)
                    (p0x, p0y), _ = _point_along(pts, cum, s - half)
                    (p1x, p1y), _ = _point_along(pts, cum, s + half)
                    dx, dy = p1x - p0x, p1y - p0y
                    if math.hypot(dx, dy) < 1e-6:
                        continue
                    angle = legible_angle(math.degrees(math.atan2(dy, dx)))
                    ln = math.hypot(dx, dy)
                    ox, oy = _outward(poly, px, py, -dy/ln, dx/ln)
                    centers = [(px + ox*d, py + oy*d) for d in (16, 22, 30, 40, 54)]
                    centers += [(px - ox*d, py - oy*d) for d in (16, 22, 30, 40)]
                    placed = labeler.try_place(pdf, [name], centers, angle,
                                               (7.8, 7.2, 6.6, 6.1), GREEN)
                    if placed is not None:
                        break
                if placed is None and k == 0:
                    (px, py), seg = _point_along(pts, cum, target)
                    a, b = pts[seg], pts[seg+1]
                    ln = math.dist(a, b) or 1
                    ox, oy = _outward(poly, px, py, -(b[1]-a[1])/ln, (b[0]-a[0])/ln)
                    labeler.callout(pdf, [name], (px, py), (ox, oy), 6.6, GREEN)

    # 3) Azimute e distância de cada lado.
    pending_segments = []
    if show_azimuth or show_distance:
        for i in range(n):
            a = coords[i]; b = coords[(i+1) % n]
            dx, dy = b[0]-a[0], b[1]-a[1]
            ln = math.hypot(dx, dy)
            if ln < 0.5:
                continue
            az = azimuth_text(segments[i]) if show_azimuth else None
            dist = distance_text(segments[i]) if show_distance else None
            two = [t for t in (("Az. " + az) if az else None,
                               ("Dist. " + dist) if dist else None) if t]
            one = [" · ".join(t for t in (az, dist) if t)]
            angle = legible_angle(math.degrees(math.atan2(dy, dx)))
            placed = None
            for frac in (0.5, 0.38, 0.62, 0.28, 0.72):
                px, py = a[0] + dx*frac, a[1] + dy*frac
                ox, oy = _outward(poly, px, py, -dy/ln, dx/ln)
                for lines in (two, one):
                    for size in (6.2, 5.7, 5.2):
                        w, h, _ = labeler.measure(lines, size)
                        if w > ln * 0.98:
                            continue
                        centers = [(px + ox*(h/2 + g), py + oy*(h/2 + g)) for g in (2.2, 4.5)]
                        centers += [(px - ox*(h/2 + g), py - oy*(h/2 + g)) for g in (2.2, 4.5)]
                        placed = labeler.try_place(pdf, lines, centers, angle, (size,), DARK)
                        if placed is not None:
                            break
                    if placed is not None:
                        break
                if placed is not None:
                    break
            if placed is None:
                mx, my = a[0] + dx/2, a[1] + dy/2
                pending_segments.append((two, (mx, my), _outward(poly, mx, my, -dy/ln, dx/ln)))

    # 4) O que não coube junto: chamadas com linha, perto do próprio ponto/lado.
    for lines, anchor, out in pending_segments:
        if labeler.callout(pdf, lines, anchor, out, 5.4) is None:
            labeler.skipped_segments += 1
        else:
            pdf.saveState()
            pdf.setFillColor(LEADER)
            pdf.circle(anchor[0], anchor[1], 0.9, stroke=0, fill=1)
            pdf.restoreState()
    for i, short, out in pending_vertices:
        labeler.callout(pdf, [short], coords[i], out, 5.4)
    return labeler

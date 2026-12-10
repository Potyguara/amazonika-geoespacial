"""Seguir a divisa de uma parcela certificada (decisão do Plinio, 10/12/2026).

MTGIR 2.3.1: no limite comum com parcela certificada, havendo concordância em campo, o
credenciado adota os vértices dela (código, coordenadas, precisões e método do SIGEF), com
responsabilidade solidária, sem novo rastreio.

Entrada: o anel da nossa parcela (com o plano de ajustes aplicado) e a lista de vértices da
parcela certificada copiada do SIGEF. Saída: quais vértices nossos viram vértices do vizinho
(dentro da tolerância do tipo de limite), quais vértices do vizinho entram entre eles e quais
vértices nossos saem porque ficam sobre a divisa certificada ou dentro dela.
"""
from __future__ import annotations

import math
import re

from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import transform

from app.services.overlap_review import vertex_tolerance_m

CODE_RE = re.compile(r"\b([A-Z0-9]{3,6}-[MPVO]-[A-Z0-9]{1,6})\b")
DMS_RE = re.compile(r"([+-]?\d{1,3})\s*[°º]\s*(\d{1,2})\s*['′’]\s*(\d{1,2}(?:[.,]\d+)?)\s*(?:\"|″|''|”)?\s*([NSEWOL](?![a-z]))?")
NUM_RE = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
METHOD_RE = re.compile(r"\b(P[AGTBS]\d)\b")
LIST_TOLERANCE_M = 0.5  # vértice da lista tem de estar na divisa da parcela certificada da análise


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def parse_certified_vertices(text: str) -> list[dict]:
    """Lê a lista de vértices colada do SIGEF (tabela da parcela, CSV ou planilha copiada).

    Cada linha com um código SIGEF vira um vértice. Coordenadas em graus-minutos-segundos
    (com S/W/O ou sinal) ou em graus decimais; a longitude é a de maior módulo (Brasil).
    Depois de cada coordenada vem o σ dela; depois das duas, altitude e σ da altitude.
    """
    out: list[dict] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        line = raw.strip().upper().replace(" ", " ")
        m = CODE_RE.search(line)
        if not m:
            continue
        code = m.group(1)
        rest = line[:m.start()] + " " * len(code) + line[m.end():]
        tokens: list[tuple[int, str, float]] = []
        taken: list[tuple[int, int]] = []
        for d in DMS_RE.finditer(rest):
            deg, mins, secs, hemi = d.group(1), d.group(2), d.group(3), d.group(4)
            value = abs(int(deg)) + int(mins) / 60 + _num(secs) / 3600
            if deg.startswith("-") or hemi in ("S", "W", "O"):
                value = -value
            tokens.append((d.start(), "ANG", value))
            taken.append((d.start(), d.end()))
        method = METHOD_RE.search(rest)
        if method:
            taken.append((method.start(), method.end()))
        for n in NUM_RE.finditer(rest):
            if any(a <= n.start() < b for a, b in taken):
                continue
            value = _num(n.group())
            # Grau decimal (sem DMS na linha): muitos decimais e dentro do Brasil.
            decimals = len(re.split(r"[.,]", n.group())[1]) if re.search(r"[.,]", n.group()) else 0
            kind = "DEC" if decimals >= 6 and 0 < abs(value) <= 75 else "NUM"
            tokens.append((n.start(), kind, value))
        tokens.sort()
        angles = [t for t in tokens if t[1] == "ANG"] or [t for t in tokens if t[1] == "DEC"]
        if len(angles) < 2:
            continue
        a1, a2 = angles[0], angles[1]
        lon_t, lat_t = (a1, a2) if abs(a1[2]) >= abs(a2[2]) else (a2, a1)
        lon, lat = lon_t[2], lat_t[2]
        if not (-75 <= lon <= -28 and -35 <= lat <= 6):
            continue
        nums = [t for t in tokens if t[1] in ("NUM", "DEC") and t not in (a1, a2)]

        def sigma_after(pos):
            nxt = next((t for t in nums if t[0] > pos), None)
            if nxt and 0 <= nxt[2] < 100 and not any(a[0] > pos and a[0] < nxt[0] for a in (a1, a2)):
                return nxt
            return None

        s_lon, s_lat = sigma_after(lon_t[0]), sigma_after(lat_t[0])
        after = [t for t in nums if t[0] > max(a1[0], a2[0]) and t not in (s_lon, s_lat)]
        h = after[0][2] if after else None
        s_h = after[1][2] if len(after) > 1 and 0 <= after[1][2] < 100 else None
        if code in seen:
            continue
        seen.add(code)
        out.append({"code": code, "longitude": lon, "latitude": lat, "ellipsoidal_height_m": h,
                    "sigma_lon_m": s_lon[2] if s_lon else None, "sigma_lat_m": s_lat[2] if s_lat else None,
                    "sigma_h_m": s_h, "sigef_method": method.group(1) if method else None})
    return out


def _proj(lon: float, lat: float):
    zone = int((lon + 180) // 6) + 1
    epsg = (31960 if lat < 0 else 31954) + zone
    fwd = Transformer.from_crs(4674, epsg, always_xy=True)
    return fwd


def _code(v: dict) -> str:
    return str(v.get("sigef_vertex_code") or v.get("name") or "")


def follow_certified(ring: list[dict], certified: list[dict], other_geometry: dict | None,
                     max_gap_m: float = 30.0) -> dict:
    """Propõe seguir a divisa certificada. Não altera nada: o front aplica na peça depois do OK."""
    if len(ring) < 3:
        raise ValueError("A parcela precisa de ao menos três vértices.")
    if len(certified) < 3:
        raise ValueError("Cole a lista de vértices da parcela certificada (código, longitude, latitude...).")
    fwd = _proj(float(ring[0]["longitude"]), float(ring[0]["latitude"]))
    xy = lambda lon, lat: fwd.transform(float(lon), float(lat))  # noqa: E731
    ours = [xy(v["longitude"], v["latitude"]) for v in ring]
    certs = [dict(c, xy=xy(c["longitude"], c["latitude"])) for c in certified]

    # A lista tem de ser da parcela da análise: cada vértice sobre a divisa dela. A ordem
    # vem da própria divisa (posição ao longo do contorno), não da ordem colada.
    if other_geometry:
        other = transform(lambda x, y, z=None: fwd.transform(x, y), shape(other_geometry))
        poly = max(getattr(other, "geoms", [other]), key=lambda g: g.area)
        boundary = poly.exterior
        far = [c["code"] for c in certs if boundary.distance(Point(c["xy"])) > LIST_TOLERANCE_M]
        if len(far) > len(certs) // 5:
            raise ValueError("A lista colada não confere com a parcela certificada desta sobreposição "
                             f"({len(far)} de {len(certs)} vértices fora da divisa dela, ex.: {', '.join(far[:3])}).")
        certs = [c for c in certs if c["code"] not in far]
        certs.sort(key=lambda c: boundary.project(Point(c["xy"])))
        cpoly = poly
    else:
        cpoly = Polygon([c["xy"] for c in certs])
    n = len(certs)
    cline = LineString([c["xy"] for c in certs] + [certs[0]["xy"]])

    # 1) Âncoras: vértice nosso a até a tolerância do tipo de limite de um vértice certificado.
    best: dict[int, tuple[float, int]] = {}
    for i, p in enumerate(ours):
        tol = vertex_tolerance_m(ring[i].get("boundary_type"), ring[i].get("boundary_detail"))
        j, d = min(((j, math.dist(p, c["xy"])) for j, c in enumerate(certs)), key=lambda t: t[1])
        if d <= tol and (j not in best or d < best[j][0]):
            best[j] = (d, i)
    anchor_of = {i: (j, d) for j, (d, i) in best.items()}
    anchors = sorted(anchor_of)
    if not anchors:
        raise ValueError("Nenhum vértice desta parcela está dentro da tolerância de um vértice certificado. "
                         "Confira a lista colada ou ajuste o desenho antes.")

    # 2) Entre âncoras seguidas, troca o nosso trecho pelo da divisa certificada quando os nossos
    #    vértices do meio estão sobre ela (tolerância) ou dentro dela, e os vértices certificados do
    #    meio ficam a até max_gap_m da nossa linha. O sentido é o que deixa menos sobreposição.
    m = len(ring)
    inserts: dict[int, list[int]] = {}
    removes: set[int] = set()
    skipped: list[str] = []
    for k, ia in enumerate(anchors):
        ib = anchors[(k + 1) % len(anchors)]
        if len(anchors) == 1 or ib == ia:
            break
        mid = [(ia + s) % m for s in range(1, (ib - ia) % m)]
        ja, jb = anchor_of[ia][0], anchor_of[ib][0]
        chain = LineString([ours[ia], *[ours[i] for i in mid], ours[ib]])
        ok_mid = all(cpoly.buffer(1e-6).contains(Point(ours[i])) or cline.distance(Point(ours[i])) <=
                     vertex_tolerance_m(ring[i].get("boundary_type"), ring[i].get("boundary_detail")) for i in mid)
        if not ok_mid:
            if mid:
                skipped.append(f"{_code(ring[ia])}–{_code(ring[ib])}")
            continue
        options = []
        for step in (1, -1):
            path = []
            j = (ja + step) % n
            while j != jb and len(path) <= n:
                path.append(j)
                j = (j + step) % n
            if len(path) > n - 2:
                continue
            gap = max((chain.distance(Point(certs[j]["xy"])) for j in path), default=0.0)
            length = sum(math.dist(a, b) for a, b in zip([certs[ja]["xy"], *[certs[j]["xy"] for j in path]],
                                                          [*[certs[j]["xy"] for j in path], certs[jb]["xy"]]))
            options.append((gap, length, path))
        options = [o for o in options if o[0] <= max_gap_m]
        if not options:
            if mid:
                skipped.append(f"{_code(ring[ia])}–{_code(ring[ib])}")
            continue
        gap, _, path = min(options, key=lambda o: (o[1], o[0]))
        if not path and not mid:
            continue
        removes.update(mid)
        if path:
            inserts[ia] = path

    # 3) Novo anel e conferência.
    new_xy: list[tuple[float, float]] = []
    for i in range(m):
        if i in removes:
            continue
        new_xy.append(certs[anchor_of[i][0]]["xy"] if i in anchor_of else ours[i])
        new_xy.extend(certs[j]["xy"] for j in inserts.get(i, []))
    before, after = Polygon(ours), Polygon(new_xy) if len(new_xy) >= 3 else None
    valid = bool(after is not None and after.is_valid)
    overlap_before = before.intersection(cpoly).area if before.is_valid else None
    overlap_after = after.intersection(cpoly).area if valid else None
    pub = lambda c: {k: c.get(k) for k in ("code", "longitude", "latitude", "ellipsoidal_height_m",  # noqa: E731
                                           "sigma_lon_m", "sigma_lat_m", "sigma_h_m", "sigef_method")}
    return {
        "adopt": [{"vertex": _code(ring[i]), "neighbor": pub(certs[anchor_of[i][0]]),
                   "distance_m": round(anchor_of[i][1], 3)} for i in anchors if i not in removes],
        "insert": [{"after": _code(ring[i]), "vertices": [pub(certs[j]) for j in js]} for i, js in inserts.items()],
        "remove": [_code(ring[i]) for i in sorted(removes)],
        "skipped": skipped,
        "certified_count": n,
        "valid": valid,
        "overlap_before_m2": None if overlap_before is None else round(overlap_before, 2),
        "overlap_after_m2": None if overlap_after is None else round(overlap_after, 2),
        "area_before_m2": round(before.area, 2),
        "area_after_m2": round(after.area, 2) if after is not None else None,
        "missing_sigma": sorted({c["code"] for c in certs if c.get("sigma_lon_m") is None or c.get("sigma_lat_m") is None}),
    }

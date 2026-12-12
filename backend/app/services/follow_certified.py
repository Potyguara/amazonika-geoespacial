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
LIST_TOLERANCE_M = 0.5


class NoCrossing(ValueError):
    pass  # vértice da lista tem de estar na divisa da parcela certificada da análise


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def _norm(h: str) -> str:
    import unicodedata
    h = unicodedata.normalize("NFKD", h).encode("ascii", "ignore").decode().upper().strip().strip('"')
    return re.sub(r"[^A-Z0-9]+", "_", h).strip("_")


HEADER_ALIASES = {
    "code": ("CODIGO", "CODIGO_VERTICE", "VERTICE", "COD_VERTICE"),
    "method": ("METODO_POSICIONAMENTO", "METODO", "METODO_POS"),
    "sx": ("SIGMA_X", "SIGMA_LONG", "SIGMA_LONGITUDE", "SIGMA_LON"),
    "sy": ("SIGMA_Y", "SIGMA_LAT", "SIGMA_LATITUDE"),
    "sz": ("SIGMA_Z", "SIGMA_ALTITUDE", "SIGMA_H", "SIGMA_ALT"),
    "x": ("X", "LONGITUDE", "LONG", "LON"),
    "y": ("Y", "LATITUDE", "LAT"),
    "z": ("Z", "ALTITUDE", "H", "ALT"),
    "wkt": ("GEOMETRIA_WKT", "WKT", "GEOMETRIA", "GEOM"),
    "side": ("LADO",),
}
WKT_POINT_RE = re.compile(r"POINT\s*Z?\s*\(\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)(?:\s+([+-]?\d+(?:\.\d+)?))?")


def _parse_csv(text: str) -> list[dict] | None:
    """CSV de vértices baixado do SIGEF (cabeçalho PARCELA;CODIGO;METODO_POSICIONAMENTO;...;GEOMETRIA_WKT)."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    for k, line in enumerate(lines):
        delim = max((";", "\t", ","), key=line.count)
        heads = [_norm(h) for h in line.split(delim)]
        col = {key: next((heads.index(a) for a in aliases if a in heads), None) for key, aliases in HEADER_ALIASES.items()}
        if col["code"] is None or (col["wkt"] is None and (col["x"] is None or col["y"] is None)):
            continue
        out, seen = [], set()
        rows = lines[k + 1:]
        for raw in rows:
            cells = [c.strip().strip('"') for c in raw.split(delim)]
            get = lambda key: cells[col[key]] if col[key] is not None and col[key] < len(cells) else ""  # noqa: E731
            code = get("code").upper()
            if not CODE_RE.fullmatch(code) or code in seen:
                continue
            if get("side") and get("side").upper().startswith("INT"):
                continue  # vértice de limite interno (furo) não é da divisa externa
            num = lambda v: _num(v) if re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", v or "") else None  # noqa: E731
            lon = lat = None
            m = WKT_POINT_RE.search(get("wkt").upper()) if col["wkt"] is not None else None
            if m:
                lon, lat = float(m.group(1)), float(m.group(2))
            else:
                x, y = num(get("x")), num(get("y"))
                if x is not None and y is not None and abs(x) <= 180 and abs(y) <= 90:
                    lon, lat = x, y
            if lon is None or not (-75 <= lon <= -28 and -35 <= lat <= 6):
                continue
            z = num(get("z"))
            seen.add(code)
            method = get("method").upper()
            out.append({"code": code, "longitude": lon, "latitude": lat, "ellipsoidal_height_m": z,
                        "sigma_lon_m": num(get("sx")), "sigma_lat_m": num(get("sy")), "sigma_h_m": num(get("sz")),
                        "sigef_method": method if METHOD_RE.fullmatch(method) else None})
        return out
    return None


def parse_certified_vertices(text: str) -> list[dict]:
    """Lê a lista de vértices colada do SIGEF (CSV baixado, tabela da parcela ou planilha copiada).

    Cada linha com um código SIGEF vira um vértice. Coordenadas em graus-minutos-segundos
    (com S/W/O ou sinal) ou em graus decimais; a longitude é a de maior módulo (Brasil).
    Depois de cada coordenada vem o σ dela; depois das duas, altitude e σ da altitude.
    """
    from_csv = _parse_csv(text)
    if from_csv:
        return from_csv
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
    return Transformer.from_crs(4674, epsg, always_xy=True), Transformer.from_crs(epsg, 4674, always_xy=True)


def _code(v: dict) -> str:
    return str(v.get("sigef_vertex_code") or v.get("name") or "")


def follow_certified(ring: list[dict], certified: list[dict], other_geometry: dict | None,
                     max_gap_m: float = 30.0, mode: str = "COINCIDENT", extend_start: int = 0,
                     extend_end: int = 0, full_from: str | None = None, full_to: str | None = None) -> dict:
    """Propõe seguir a divisa certificada. Não altera nada: o front aplica na peça depois do OK.

    mode COINCIDENT: só onde vértices nossos caem na tolerância de vértices certificados.
    mode CONTOUR: onde a nossa linha entra na parcela certificada, contorna toda a lateral
    dela e assume os vértices certificados desse lado (pedido do Plinio, 10/12/2026).
    mode FULL: contorna a lateral inteira do confrontante certificado voltada para a nossa parcela,
    assumindo todos os vértices dela (de full_from até full_to; sem eles, a lateral é detectada).
    """
    if len(ring) < 3:
        raise ValueError("A parcela precisa de ao menos três vértices.")
    if len(certified) < 3:
        raise ValueError("Cole a lista de vértices da parcela certificada (código, longitude, latitude...).")
    fwd, inv = _proj(float(ring[0]["longitude"]), float(ring[0]["latitude"]))
    to_ll = lambda pts: [[round(c, 10) for c in inv.transform(x, y)] for x, y in pts]  # noqa: E731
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

    if mode == "FULL":
        out = _full_side(ring, ours, certs, cpoly, n, full_from, full_to)
        out["ring"] = to_ll(out.pop("_xy"))
        return out
    if mode == "CONTOUR":
        try:
            out = _contour(ring, ours, certs, cpoly, n, extend_start, extend_end)
            out["ring"] = to_ll(out.pop("_xy"))
            return out
        except NoCrossing:
            pass  # já contornada (ou só encosta): segue trocando os vértices que coincidem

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
        "mode": "COINCIDENT",
        "ring": to_ll(new_xy),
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


def _pub(c: dict) -> dict:
    return {k: c.get(k) for k in ("code", "longitude", "latitude", "ellipsoidal_height_m",
                                  "sigma_lon_m", "sigma_lat_m", "sigma_h_m", "sigef_method")}


def _contour(ring: list[dict], ours: list, certs: list[dict], cpoly: Polygon, n: int,
             extend_start: int = 0, extend_end: int = 0) -> dict:
    """Contorna a lateral da parcela certificada em cada trecho onde a nossa linha entra nela."""
    m = len(ours)
    inner = cpoly.buffer(-0.01)
    tol = [vertex_tolerance_m(v.get("boundary_type"), v.get("boundary_detail")) for v in ring]
    # Só o que está dentro da certificada (com folga de 1 cm) força o contorno; quem já está na divisa fica.
    bad = [inner.contains(Point(p)) for p in ours]
    if all(bad):
        raise ValueError("Todos os vértices desta parcela estão sobre a parcela certificada.")

    def affected(i: int) -> bool:
        seg = LineString([ours[i], ours[(i + 1) % m]])
        return bad[i] or bad[(i + 1) % m] or seg.intersection(inner).length > 0.01

    if not any(affected(i) for i in range(m)):
        raise NoCrossing("A nossa linha não entra na parcela certificada: não há lateral a contornar.")
    # Trechos: sequências de lados afetados, começando e terminando em vértice nosso fora dela.
    start = next(i for i in range(m) if not affected(i))
    runs: list[tuple[int, int]] = []
    i = (start + 1) % m
    steps = 0
    while steps < m:
        if affected(i):
            ia = i
            while affected(i) and steps < m:
                i = (i + 1) % m
                steps += 1
            runs.append((ia, i))
        else:
            i = (i + 1) % m
            steps += 1
    inserts: dict[int, list[int]] = {}
    removes: set[int] = set()
    boundary = cpoly.exterior
    cert_pos = [boundary.project(Point(c["xy"])) for c in certs]

    def edge_of(pt: Point) -> tuple[int, int]:
        d = boundary.project(pt)
        for k in range(n):
            a, b = cert_pos[k], cert_pos[(k + 1) % n] if k + 1 < n else boundary.length
            if a <= d <= b:
                return k, (k + 1) % n
        return n - 1, 0

    def build(extra_ins: dict, extra_rem: set) -> list:
        out = []
        for i in range(m):
            if i in removes or i in extra_rem:
                continue
            out.append(ours[i])
            out.extend(certs[j]["xy"] for j in inserts.get(i, extra_ins.get(i, [])))
        return out

    for ia, ib in runs:
        mid = [(ia + s) % m for s in range(1, (ib - ia) % m)]
        path = LineString([ours[ia], *[ours[k] for k in mid], ours[ib]])
        hits = path.intersection(boundary)
        pts = [g for g in getattr(hits, "geoms", [hits]) if not g.is_empty]
        pts = [p for g in pts for p in ([g] if g.geom_type == "Point" else [Point(c) for c in g.coords])]
        if not pts:
            pts = [Point(boundary.interpolate(boundary.project(Point(ours[k])))) for k in mid] or [Point(ours[ia])]
        entry = min(pts, key=lambda p: path.project(p))
        exit_ = max(pts, key=lambda p: path.project(p))
        best = None
        for je in set(edge_of(entry)):
            for jx in set(edge_of(exit_)):
                for step in (1, -1):
                    seq, j = [je], je
                    while j != jx and len(seq) <= n:
                        j = (j + step) % n
                        seq.append(j)
                    if len(seq) > n:
                        continue
                    cand = build({ia: seq}, set(mid))
                    if len(cand) < 3:
                        continue
                    poly = Polygon(cand)
                    if not poly.is_valid:
                        continue
                    # Sem sobreposição primeiro; depois as pontas mais perto de onde a nossa linha
                    # cruza a divisa (contorna a lateral sem avançar sobre o vizinho do lado).
                    near = Point(certs[je]["xy"]).distance(entry) + Point(certs[jx]["xy"]).distance(exit_)
                    key = (round(poly.intersection(cpoly).area, 1), round(near, 2), len(seq))
                    if best is None or key < best[0]:
                        best = (key, seq, step)
        if best is None:
            continue
        seq, step = best[1], best[2]
        # Pedido do usuário: estender o contorno além das pontas, enquanto não criar sobreposição.
        for _ in range(max(0, extend_start)):
            j = (seq[0] - step) % n
            if j in seq:
                break
            cand = build({ia: [j, *seq]}, set(mid))
            if len(cand) < 3 or not Polygon(cand).is_valid or Polygon(cand).intersection(cpoly).area > best[0][0] + 0.01:
                break
            seq = [j, *seq]
        for _ in range(max(0, extend_end)):
            j = (seq[-1] + step) % n
            if j in seq:
                break
            cand = build({ia: [*seq, j]}, set(mid))
            if len(cand) < 3 or not Polygon(cand).is_valid or Polygon(cand).intersection(cpoly).area > best[0][0] + 0.01:
                break
            seq = [*seq, j]
        removes.update(mid)
        inserts[ia] = seq

    # Ponta do trecho que já está no vértice certificado: adota em vez de repetir o ponto.
    adopt: list[dict] = []
    for ia, js in list(inserts.items()):
        if js and math.dist(ours[ia], certs[js[0]]["xy"]) <= tol[ia]:
            adopt.append({"vertex": _code(ring[ia]), "neighbor": _pub(certs[js[0]]),
                          "distance_m": round(math.dist(ours[ia], certs[js[0]]["xy"]), 3)})
            inserts[ia] = js[1:]
    for ia, ib in runs:
        js = inserts.get(ia)
        if js and ib not in removes and math.dist(ours[ib], certs[js[-1]]["xy"]) <= tol[ib]:
            adopt.append({"vertex": _code(ring[ib]), "neighbor": _pub(certs[js[-1]]),
                          "distance_m": round(math.dist(ours[ib], certs[js[-1]]["xy"]), 3)})
            inserts[ia] = js[:-1]
    adopted_xy = {a["vertex"]: a for a in adopt}
    new_xy = []
    for i in range(m):
        if i in removes:
            continue
        a = adopted_xy.get(_code(ring[i]))
        new_xy.append(next(c["xy"] for c in certs if c["code"] == a["neighbor"]["code"]) if a else ours[i])
        new_xy.extend(certs[j]["xy"] for j in inserts.get(i, []))
    before = Polygon(ours)
    after = Polygon(new_xy) if len(new_xy) >= 3 else None
    valid = bool(after is not None and after.is_valid)
    return {
        "_xy": new_xy,
        "mode": "CONTOUR",
        "adopt": adopt,
        "insert": [{"after": _code(ring[i]), "vertices": [_pub(certs[j]) for j in js]} for i, js in inserts.items() if js],
        "remove": [_code(ring[i]) for i in sorted(removes)],
        "skipped": [],
        "certified_count": n,
        "valid": valid,
        "overlap_before_m2": round(before.intersection(cpoly).area, 2) if before.is_valid else None,
        "overlap_after_m2": round(after.intersection(cpoly).area, 2) if valid else None,
        "area_before_m2": round(before.area, 2),
        "area_after_m2": round(after.area, 2) if after is not None else None,
        "missing_sigma": sorted({c["code"] for c in certs if c.get("sigma_lon_m") is None or c.get("sigma_lat_m") is None}),
    }


LATERAL_TURN_DEG = 45.0


def _turn(a, b, c) -> float:
    """Deflexão (graus) em b ao ir de a para c."""
    h1 = math.atan2(b[1] - a[1], b[0] - a[0])
    h2 = math.atan2(c[1] - b[1], c[0] - b[0])
    return abs(math.degrees((h2 - h1 + math.pi) % (2 * math.pi) - math.pi))


def _lateral(ours: list, certs: list[dict], cpoly: Polygon, n: int, tol: list[float]) -> list[int]:
    """Lateral da certificada voltada para nós: parte dos vértices certificados que tocam a nossa linha
    (ou do mais perto dela) e segue a divisa nos dois sentidos enquanto a deflexão for < 45°."""
    ring_line = LineString([*ours, ours[0]])
    t = max(tol)
    near = {j for j, c in enumerate(certs) if ring_line.distance(Point(c["xy"])) <= t}
    # Lados certificados que a nossa linha cruza ou acompanha (pedido do Plinio, 11/12/2026: assumir todos os
    # vértices dos segmentos interceptados, inclusive passando pelo canto).
    try:
        own = Polygon(ours).buffer(t)
    except Exception:  # noqa: BLE001
        own = ring_line.buffer(t)
    for j in range(n):
        edge = LineString([certs[j]["xy"], certs[(j + 1) % n]["xy"]])
        if edge.intersection(own).length > 2 * t + 0.5:
            near.update((j, (j + 1) % n))
    if not near:
        near = {min(range(n), key=lambda j: ring_line.distance(Point(certs[j]["xy"])))}
    # Menor trecho contínuo da divisa certificada que contém todos esses vértices.
    srt = sorted(near)
    if len(srt) == 1:
        seq = srt
    else:
        gaps = [((srt[(k + 1) % len(srt)] - srt[k]) % n, k) for k in range(len(srt))]
        _, k = max(gaps)
        start = srt[(k + 1) % len(srt)]
        seq = [start]
        while seq[-1] != srt[k] and len(seq) < n:
            seq.append((seq[-1] + 1) % n)
    if len(seq) == 1:
        # Um só vértice encostando: começa pelo lado certificado mais perto da nossa linha.
        j = seq[0]
        a, b = (j - 1) % n, (j + 1) % n
        da = ring_line.distance(LineString([certs[a]["xy"], certs[j]["xy"]]).interpolate(0.5, normalized=True))
        db = ring_line.distance(LineString([certs[j]["xy"], certs[b]["xy"]]).interpolate(0.5, normalized=True))
        seq = [a, j] if da < db else [j, b]
    while len(seq) < n - 1:
        nxt = (seq[-1] + 1) % n
        if nxt in seq or _turn(certs[seq[-2]]["xy"], certs[seq[-1]]["xy"], certs[nxt]["xy"]) >= LATERAL_TURN_DEG:
            break
        seq.append(nxt)
    while len(seq) < n - 1:
        prv = (seq[0] - 1) % n
        if prv in seq or _turn(certs[prv]["xy"], certs[seq[0]]["xy"], certs[seq[1]]["xy"]) >= LATERAL_TURN_DEG:
            break
        seq.insert(0, prv)
    return seq


def _full_side(ring: list[dict], ours: list, certs: list[dict], cpoly: Polygon, n: int,
               full_from: str | None = None, full_to: str | None = None) -> dict:
    """Contorna a lateral inteira do confrontante certificado e assume todos os vértices dela
    (pedido do Plinio, 10/12/2026: além da opção de só onde a linha cruza)."""
    m = len(ours)
    tol = [vertex_tolerance_m(v.get("boundary_type"), v.get("boundary_detail")) for v in ring]
    codes = [c["code"] for c in certs]
    if full_from or full_to:
        if full_from not in codes or full_to not in codes or full_from == full_to:
            raise ValueError("Escolha dois vértices diferentes da lista certificada para o início e o fim da lateral.")
        ja, jb = codes.index(full_from), codes.index(full_to)
        paths = []
        for step in (1, -1):
            seq, j = [ja], ja
            while j != jb:
                j = (j + step) % n
                seq.append(j)
            paths.append(seq)
    else:
        lat = _lateral(ours, certs, cpoly, n, tol)
        paths = [lat]
    before = Polygon(ours)
    best = None
    for path in paths:
        if len(path) < 2:
            continue
        for S in (path, path[::-1]):
            s0, sk = Point(certs[S[0]]["xy"]), Point(certs[S[-1]]["xy"])
            near_a = sorted(range(m), key=lambda i: s0.distance(Point(ours[i])))[:6]
            near_b = sorted(range(m), key=lambda i: sk.distance(Point(ours[i])))[:6]
            for a in near_a:
                for b in near_b:
                    gap = (b - a) % m
                    if gap == 0:
                        continue
                    mid = [(a + s) % m for s in range(1, gap)]
                    keep_a = math.dist(ours[a], certs[S[0]]["xy"]) > tol[a]
                    keep_b = math.dist(ours[b], certs[S[-1]]["xy"]) > tol[b]
                    rest = [(b + s) % m for s in range(1, m - gap)]
                    xy = ([ours[a]] if keep_a else []) + [certs[j]["xy"] for j in S] + ([ours[b]] if keep_b else []) \
                        + [ours[i] for i in rest]
                    if len(xy) < 3:
                        continue
                    poly = Polygon(xy)
                    if not poly.is_valid:
                        continue
                    # Nossos vértices que saem sem coincidir com vértice certificado: penaliza pela distância à divisa.
                    pen = 0.0
                    for i in mid:
                        d = min(math.dist(ours[i], certs[j]["xy"]) for j in S)
                        if d > tol[i]:
                            pen += cpoly.exterior.distance(Point(ours[i]))
                    key = (round(poly.intersection(cpoly).area, 1), round(pen, 1), round(abs(poly.area - before.area), 1))
                    if best is None or key < best[0]:
                        best = (key, S, a, b, mid, keep_a, keep_b, path)
    if best is None:
        raise ValueError("Não foi possível contornar essa lateral sem cruzar a nossa própria divisa. "
                         "Escolha outro início/fim da lateral.")
    _, S, a, b, mid, keep_a, keep_b, path = best
    adopt: list[dict] = []
    inserts: dict[int, list[int]] = {}
    removes: set[int] = set()

    def adopt_rec(i: int, j: int) -> dict:
        return {"vertex": _code(ring[i]), "neighbor": _pub(certs[j]), "distance_m": round(math.dist(ours[i], certs[j]["xy"]), 3)}

    k0 = 0
    anchor = a
    if not keep_a:
        adopt.append(adopt_rec(a, S[0]))
        k0 = 1
    last = len(S) if keep_b else len(S) - 1
    pending: list[int] = []
    pos = k0
    for i in mid:
        hit = next((k for k in range(pos, last) if math.dist(ours[i], certs[S[k]]["xy"]) <= tol[i]), None)
        if hit is None:
            removes.add(i)
            continue
        inserts[anchor] = [*inserts.get(anchor, []), *S[pos:hit]]
        adopt.append(adopt_rec(i, S[hit]))
        anchor, pos = i, hit + 1
    inserts[anchor] = [*inserts.get(anchor, []), *S[pos:last]]
    if not keep_b:
        adopt.append(adopt_rec(b, S[-1]))
    adopted = {a_["vertex"]: a_["neighbor"]["code"] for a_ in adopt}
    xy_of = {c["code"]: c["xy"] for c in certs}
    new_xy = []
    for i in range(m):
        if i in removes:
            continue
        code = adopted.get(_code(ring[i]))
        new_xy.append(xy_of[code] if code else ours[i])
        new_xy.extend(certs[j]["xy"] for j in inserts.get(i, []))
    after = Polygon(new_xy) if len(new_xy) >= 3 else None
    valid = bool(after is not None and after.is_valid)
    return {
        "_xy": new_xy,
        "mode": "FULL",
        "full_from": certs[path[0]]["code"],
        "full_to": certs[path[-1]]["code"],
        "lateral": [certs[j]["code"] for j in path],
        "certified_order": codes,
        "adopt": adopt,
        "insert": [{"after": _code(ring[i]), "vertices": [_pub(certs[j]) for j in js]} for i, js in inserts.items() if js],
        "remove": [_code(ring[i]) for i in sorted(removes)],
        "skipped": [],
        "certified_count": n,
        "valid": valid,
        "overlap_before_m2": round(before.intersection(cpoly).area, 2) if before.is_valid else None,
        "overlap_after_m2": round(after.intersection(cpoly).area, 2) if valid else None,
        "area_before_m2": round(before.area, 2),
        "area_after_m2": round(after.area, 2) if after is not None else None,
        "missing_sigma": sorted({c["code"] for c in certs if c.get("sigma_lon_m") is None or c.get("sigma_lat_m") is None}),
    }

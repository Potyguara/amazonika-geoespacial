"""Proposta de correção de sobreposição pequena: novas coordenadas para relocar marcos em campo.

Não altera a peça. Para cada vértice desta parcela que está dentro da outra área
(ou a até `near_m` da divisa dela), propõe:
- ADOTAR_VIZINHO: o vértice mais próximo da outra parcela, se estiver dentro da
  tolerância do tipo de limite (MTGIR 2.3.1: na certificada, com concordância e
  responsabilidade solidária; na apenas georreferenciada, se concordar em campo);
- PROPRIO: o ponto mais próximo da divisa da outra parcela, afastado `margin_m`
  para fora dela (vértice próprio, a ser materializado e medido em campo).
- RECORTAR: a parcela é recortada pela divisa da outra área (com o afastamento):
  entram vértices novos onde a divisa cruza os lados e nos cantos dela, e saem os
  que ficam do lado de dentro. Serve quando a sobreposição é uma faixa entre os
  vértices (ex.: parte fora da gleba), que mover vértice não resolve.
O cálculo é feito em UTM (SIRGAS 2000, GRS80) e devolve deslocamento, azimute,
área antes/depois e a sobreposição que ainda restar.
"""
from __future__ import annotations

import math

from pyproj import Transformer
from shapely.geometry import Point, Polygon, shape
from shapely.ops import nearest_points, transform

from app.services.overlap_review import vertex_tolerance_m


def _utm(lon: float, lat: float):
    zone = int((lon + 180) // 6) + 1
    proj = f"+proj=utm +zone={zone} {'+south ' if lat < 0 else ''}+ellps=GRS80 +towgs84=0,0,0 +units=m +no_defs"
    fwd = Transformer.from_crs("EPSG:4674", proj, always_xy=True)
    inv = Transformer.from_crs(proj, "EPSG:4674", always_xy=True)
    return zone, ("S" if lat < 0 else "N"), fwd, inv


def _azimuth(dx: float, dy: float) -> float:
    return (math.degrees(math.atan2(dx, dy)) + 360) % 360


def _line_intersection(p1, p2, p3, p4):
    """Interseção das retas p1-p2 e p3-p4 (None se quase paralelas, < ~10°)."""
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (p4[0] - p3[0], p4[1] - p3[1])
    cross = d1[0] * d2[1] - d1[1] * d2[0]
    n1, n2 = math.hypot(*d1), math.hypot(*d2)
    if n1 < 1e-9 or n2 < 1e-9 or abs(cross) / (n1 * n2) < math.sin(math.radians(10)):
        return None
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / cross
    return (p1[0] + t * d1[0], p1[1] + t * d1[1])


def _retreat_sides(coords, other, margin_m, rules, max_iter=12):
    """Recua, paralelamente, os lados da parcela invadidos pela outra área até zerar a sobreposição."""
    from shapely.geometry import LineString
    coords = list(coords)
    n = len(coords)
    for _ in range(max_iter):
        poly = Polygon(coords)
        if not poly.is_valid:
            break
        inter = poly.intersection(other)
        if inter.area <= 0.01:
            break
        pieces = [g for g in getattr(inter, "geoms", [inter]) if g.geom_type == "Polygon" and g.area > 0.01]
        changed = False
        for piece in sorted(pieces, key=lambda g: -g.area):
            # Lado desta parcela que delimita a área sobreposta.
            best, best_len = None, 0.0
            for k in range(n):
                a, b = coords[k], coords[(k + 1) % n]
                seg = LineString([a, b])
                shared = piece.exterior.intersection(seg.buffer(0.01)).length
                if shared > best_len:
                    best, best_len = k, shared
            if best is None:
                continue
            a, b = coords[best], coords[(best + 1) % n]
            ex, ey = b[0] - a[0], b[1] - a[1]
            L = math.hypot(ex, ey)
            if L < 1e-6:
                continue
            nx, ny = -ey / L, ex / L
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not poly.contains(Point(mid[0] + nx * 0.01, mid[1] + ny * 0.01)):
                nx, ny = -nx, -ny  # normal para dentro desta parcela
            depth = max(((x - a[0]) * nx + (y - a[1]) * ny) for x, y in piece.exterior.coords)
            d = depth + max(margin_m, 0.01)
            a2 = (a[0] + nx * d, a[1] + ny * d)
            b2 = (b[0] + nx * d, b[1] + ny * d)
            ia, ib = (best - 1) % n, (best + 1) % n
            prev, nxt = coords[ia], coords[(best + 2) % n]
            new_a = _line_intersection(prev, a, a2, b2) or a2
            new_b = _line_intersection(b, nxt, a2, b2) or b2
            coords[best], coords[ib] = new_a, new_b
            rules[best] = rules[ib] = "PROPRIO"
            changed = True
            break  # recalcula a sobreposição a cada lado recuado
        if not changed:
            break
    return coords


def _drop_collinear(ring, fixed, tol=0.05):
    """Tira vértices novos quase alinhados com os vizinhos (divisa digitalizada com muitos pontos)."""
    ring = list(ring)
    changed = True
    while changed and len(ring) > 3:
        changed = False
        for k in range(len(ring)):
            if fixed[k]:
                continue
            a, p, b = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
            L = math.dist(a, b)
            dev = abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / L if L > 1e-9 else 0.0
            if dev < tol:
                del ring[k], fixed[k]
                changed = True
                break
    return ring, fixed


def _clip_proposal(pts, xy, other, before, overlap_before, margin_m, zone, hemi, inv):
    from shapely.geometry.polygon import orient
    cut = other.buffer(margin_m, join_style=2) if margin_m > 0 else other
    after = before.difference(cut)
    lost_parts = 0.0
    if after.geom_type == "MultiPolygon":
        parts = sorted(after.geoms, key=lambda g: -g.area)
        lost_parts = sum(g.area for g in parts[1:])
        after = parts[0]
    if after.is_empty or after.geom_type != "Polygon":
        raise ValueError("O recorte eliminaria a parcela inteira: confira a área vizinha.")
    after = orient(after, sign=-1.0)  # horário, como a ODS
    coords = list(after.exterior.coords)[:-1]
    original = {(round(x, 3), round(y, 3)): i for i, (x, y) in enumerate(xy)}
    fixed = [(round(x, 3), round(y, 3)) in original for x, y in coords]
    slim, _ = _drop_collinear(coords, list(fixed))
    if Polygon(slim).is_valid and Polygon(slim).intersection(cut).area <= max(after.intersection(cut).area, 0.01):
        coords = slim  # sem pontos quase alinhados da divisa, se continuar fora da outra área
    keyed = [original.get((round(x, 3), round(y, 3))) for x, y in coords]
    poly = Polygon(coords)
    ring, inserted = [], []
    for (x, y), k in zip(coords, keyed):
        lon, lat = inv.transform(x, y)
        row = {"vertex": pts[k][0] if k is not None else None, "new": k is None,
               "longitude": round(lon, 9), "latitude": round(lat, 9),
               "easting_m": round(x, 3), "northing_m": round(y, 3)}
        ring.append(row)
    # Mantém a ordem da peça: o anel começa no primeiro vértice original que ficou.
    first = min((n for n, r in enumerate(ring) if not r["new"]),
                key=lambda n: [p[0] for p in pts].index(ring[n]["vertex"]), default=0)
    ring = ring[first:] + ring[:first]
    # Vértice novo entra depois do último vértice original que o precede no anel.
    last = None
    start = next((n for n, r in enumerate(ring) if not r["new"]), None)
    if start is None:
        raise ValueError("O recorte não manteve nenhum vértice original: confira a área vizinha.")
    for n in range(len(ring)):
        r = ring[(start + n) % len(ring)]
        if r["new"]:
            inserted.append({"after": last, "longitude": r["longitude"], "latitude": r["latitude"],
                             "easting_m": r["easting_m"], "northing_m": r["northing_m"]})
        else:
            last = r["vertex"]
    kept = {r["vertex"] for r in ring if not r["new"]}
    removed = [p[0] for p in pts if p[0] not in kept]
    valid = poly.is_valid
    overlap_after = poly.intersection(other).area if valid else None
    notes = [
        "Proposta para campo: a peça não foi alterada. Os vértices novos ficam sobre a divisa da outra área "
        "(mais o afastamento); materialize e meça antes de usá-los.",
    ]
    if inserted:
        notes.append(f"{len(inserted)} vértice(s) novo(s) entram onde a divisa cruza os lados da parcela.")
    if removed:
        notes.append("Saem da parcela, porque ficam do lado de dentro da outra área: " + ", ".join(removed) + ".")
    if lost_parts > 0.01:
        notes.append(f"O recorte separa {lost_parts:.2f} m² da parcela, que ficam de fora da proposta.")
    if overlap_after and overlap_after > 0.01:
        notes.append(f"Ainda restam {overlap_after:.2f} m² sobrepostos: aumente o afastamento.")
    return {
        "utm_zone": zone, "hemisphere": hemi, "strategy": "RECORTAR", "margin_m": margin_m,
        "vertices": [], "ring": ring, "inserted": inserted, "removed": removed,
        "area_before_m2": round(before.area, 2), "area_after_m2": round(poly.area, 2) if valid else None,
        "overlap_before_m2": round(overlap_before, 3),
        "overlap_after_m2": None if overlap_after is None else round(overlap_after, 3),
        "valid": valid, "notes": notes, "applied_to_piece": False,
    }


def propose_correction(vertices: list[dict], other_geometry: dict, *, strategy: str = "PROPRIO",
                       margin_m: float = 0.0, near_m: float = 0.5, other_certified: bool = False,
                       manual: dict | None = None) -> dict:
    """MANUAL: o RT arrastou vértices no desenho; `manual` = {código: [lon, lat]} (só avalia, não decide)."""
    if strategy not in ("ADOTAR_VIZINHO", "PROPRIO", "MANUAL", "RECORTAR"):
        raise ValueError("Estratégia inválida.")
    if not (0 <= float(margin_m) <= 5):
        raise ValueError("Afastamento de segurança deve ficar entre 0 e 5 m.")
    pts = []
    for v in vertices or []:
        try:
            pts.append((str(v.get("sigef_vertex_code") or v.get("name") or ""), float(v["longitude"]), float(v["latitude"]),
                        v.get("boundary_type"), v.get("boundary_detail"), str(v.get("sigef_method") or "")))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Vértice sem coordenadas.")
    if len(pts) < 3:
        raise ValueError("A parcela precisa de pelo menos três vértices.")
    other_ll = shape(other_geometry)
    if other_ll.is_empty or other_ll.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Área vizinha inválida.")
    lon0 = sum(p[1] for p in pts) / len(pts)
    lat0 = sum(p[2] for p in pts) / len(pts)
    zone, hemi, fwd, inv = _utm(lon0, lat0)
    xy = [fwd.transform(p[1], p[2]) for p in pts]
    other = transform(lambda x, y, z=None: fwd.transform(x, y), other_ll)
    if not other.is_valid:
        other = other.buffer(0)
    corners = [c for g in getattr(other, "geoms", [other]) for c in list(g.exterior.coords)[:-1]]
    before = Polygon(xy)
    overlap_before = before.intersection(other).area

    if strategy == "RECORTAR":
        return _clip_proposal(pts, xy, other, before, overlap_before, float(margin_m), zone, hemi, inv)
    new_xy = list(xy)
    rules: dict[int, str] = {}
    meta: dict[int, dict] = {}
    if strategy == "MANUAL":
        manual = manual or {}
        if not manual:
            raise ValueError("Nenhum vértice ajustado no desenho.")
        known = {p[0] for p in pts}
        unknown = [c for c in manual if c not in known]
        if unknown:
            raise ValueError("Vértice ajustado não pertence à parcela: " + ", ".join(unknown[:5]) + ".")
    for i, (code, lon, lat, btype, bdetail, method) in enumerate(pts):
        p = Point(xy[i])
        inside = other.contains(p)
        to_div = other.boundary.distance(p)
        tol = vertex_tolerance_m(btype, bdetail)
        corner = min(corners, key=lambda c: (c[0] - p.x) ** 2 + (c[1] - p.y) ** 2) if corners else None
        corner_d = math.dist(corner, (p.x, p.y)) if corner else None
        meta[i] = {"inside": inside, "tolerance_m": tol, "corner_d": corner_d}
        if strategy == "MANUAL":
            if code in manual:
                mlon, mlat = (float(manual[code][0]), float(manual[code][1]))
                if math.dist(fwd.transform(mlon, mlat), xy[i]) > 50:
                    raise ValueError(f"Vértice {code} arrastado mais de 50 m: confira.")
                new_xy[i], rules[i] = fwd.transform(mlon, mlat), "MANUAL"
            continue
        if not inside and to_div > near_m:
            continue
        if strategy == "ADOTAR_VIZINHO" and corner is not None and corner_d <= tol:
            new_xy[i], rules[i] = corner, "ADOTAR_VIZINHO"
            continue
        if not inside and margin_m <= to_div:
            continue  # já fora e com folga suficiente
        q = nearest_points(p, other.boundary)[1]
        dx, dy = q.x - p.x, q.y - p.y
        length = math.hypot(dx, dy)
        if length < 1e-6:
            # Sobre a divisa: afasta para fora pela normal aproximada (do centroide da outra área).
            cx, cy = other.centroid.x, other.centroid.y
            length = math.hypot(p.x - cx, p.y - cy)
            ux, uy = (p.x - cx) / length, (p.y - cy) / length
        else:
            sign = 1.0 if inside else -1.0  # de dentro para a divisa; de fora, para longe dela
            ux, uy = sign * dx / length, sign * dy / length
        new_xy[i], rules[i] = (q.x + ux * margin_m, q.y + uy * margin_m), "PROPRIO"

    if strategy == "PROPRIO":
        # A divisa vizinha pode entrar na parcela ENTRE dois marcos (curva/vértice dela).
        # Recua o lado inteiro, paralelo a si mesmo, até sair da outra área: os dois
        # marcos deslizam sobre os lados vizinhos (que mantêm a direção).
        new_xy = _retreat_sides(new_xy, other, margin_m, rules)

    moved = []
    for i, (code, lon, lat, btype, bdetail, method) in enumerate(pts):
        target = new_xy[i]
        ddx, ddy = target[0] - xy[i][0], target[1] - xy[i][1]
        if math.hypot(ddx, ddy) < 1e-4:
            continue
        dlon, dlat = inv.transform(*target)
        m = meta[i]
        moved.append({
            "vertex": code, "method": method, "rule": rules.get(i, "PROPRIO"), "inside": m["inside"],
            "original": {"longitude": lon, "latitude": lat, "easting_m": round(xy[i][0], 3), "northing_m": round(xy[i][1], 3)},
            "proposed": {"longitude": round(dlon, 9), "latitude": round(dlat, 9),
                         "easting_m": round(target[0], 3), "northing_m": round(target[1], 3)},
            "displacement_m": round(math.hypot(ddx, ddy), 3),
            "azimuth_deg": round(_azimuth(ddx, ddy), 4),
            "tolerance_m": m["tolerance_m"],
            "neighbor_vertex_m": None if m["corner_d"] is None else round(m["corner_d"], 3),
        })
    after = Polygon(new_xy)
    valid = after.is_valid
    overlap_after = after.intersection(other).area if valid else None
    notes = [
        "Proposta para relocação em campo: a peça não foi alterada. Materialize e meça os novos pontos antes de usá-los.",
    ]
    if any(m["rule"] == "ADOTAR_VIZINHO" for m in moved):
        notes.append("Adoção do vértice vizinho (MTGIR 2.3.1): " + (
            "parcela certificada — havendo concordância, adote coordenadas e código, com responsabilidade solidária."
            if other_certified else
            "parcela apenas georreferenciada — adote se houver concordância em campo; havendo divergência, pode usar vértice próprio."))
    if any(m["method"].startswith("PG") or "-M-" in m["vertex"] or "-P-" in m["vertex"] for m in moved):
        notes.append("Marcos M/P medidos em GNSS: as novas coordenadas só valem depois de nova medição no local.")
    if overlap_after and overlap_after > 0.01:
        notes.append(f"Ainda restam {overlap_after:.2f} m² sobrepostos (a divisa vizinha não é reta entre os vértices movidos): "
                     "aumente o afastamento de segurança ou inclua vértices intermediários.")
    if not valid:
        notes.append("A geometria proposta ficou inválida (cruzamento): revise os vértices.")
    return {
        "utm_zone": zone, "hemisphere": hemi,
        "strategy": strategy, "margin_m": float(margin_m),
        "vertices": moved,
        "area_before_m2": round(before.area, 2), "area_after_m2": round(after.area, 2) if valid else None,
        "overlap_before_m2": round(overlap_before, 3),
        "overlap_after_m2": None if overlap_after is None else round(overlap_after, 3),
        "valid": valid, "notes": notes, "applied_to_piece": False,
    }

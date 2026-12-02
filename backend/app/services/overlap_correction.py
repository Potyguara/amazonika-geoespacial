"""Proposta de correção de sobreposição pequena: novas coordenadas para relocar marcos em campo.

Não altera a peça. Para cada vértice desta parcela que está dentro da outra área
(ou a até `near_m` da divisa dela), propõe:
- ADOTAR_VIZINHO: o vértice mais próximo da outra parcela, se estiver dentro da
  tolerância do tipo de limite (MTGIR 2.3.1: na certificada, com concordância e
  responsabilidade solidária; na apenas georreferenciada, se concordar em campo);
- PROPRIO: o ponto mais próximo da divisa da outra parcela, afastado `margin_m`
  para fora dela (vértice próprio, a ser materializado e medido em campo).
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


def propose_correction(vertices: list[dict], other_geometry: dict, *, strategy: str = "PROPRIO",
                       margin_m: float = 0.0, near_m: float = 0.5, other_certified: bool = False) -> dict:
    if strategy not in ("ADOTAR_VIZINHO", "PROPRIO"):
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

    moved = []
    new_xy = list(xy)
    for i, (code, lon, lat, btype, bdetail, method) in enumerate(pts):
        p = Point(xy[i])
        inside = other.contains(p)
        to_div = other.boundary.distance(p)
        if not inside and to_div > near_m:
            continue
        tol = vertex_tolerance_m(btype, bdetail)
        corner = min(corners, key=lambda c: (c[0] - p.x) ** 2 + (c[1] - p.y) ** 2) if corners else None
        corner_d = math.dist(corner, (p.x, p.y)) if corner else None
        if strategy == "ADOTAR_VIZINHO" and corner is not None and corner_d <= tol:
            target, rule = corner, "ADOTAR_VIZINHO"
        else:
            if not inside and margin_m <= to_div:
                continue  # já fora e com folga suficiente
            q = nearest_points(p, other.boundary)[1]
            dx, dy = q.x - p.x, q.y - p.y
            length = math.hypot(dx, dy)
            if length < 1e-6:
                # Sobre a divisa: afasta para fora pela normal aproximada (do centroide da outra área).
                cx, cy = other.centroid.x, other.centroid.y
                dx, dy, length = p.x - cx, p.y - cy, math.hypot(p.x - cx, p.y - cy)
                ux, uy = dx / length, dy / length
            else:
                sign = 1.0 if inside else -1.0  # de dentro para a divisa; de fora, para longe dela
                ux, uy = sign * dx / length, sign * dy / length
            target = (q.x + ux * margin_m, q.y + uy * margin_m)
            rule = "PROPRIO"
        new_xy[i] = target
        dlon, dlat = inv.transform(*target)
        ddx, ddy = target[0] - p.x, target[1] - p.y
        moved.append({
            "vertex": code, "method": method, "rule": rule, "inside": inside,
            "original": {"longitude": lon, "latitude": lat, "easting_m": round(p.x, 3), "northing_m": round(p.y, 3)},
            "proposed": {"longitude": round(dlon, 9), "latitude": round(dlat, 9),
                         "easting_m": round(target[0], 3), "northing_m": round(target[1], 3)},
            "displacement_m": round(math.hypot(ddx, ddy), 3),
            "azimuth_deg": round(_azimuth(ddx, ddy), 4),
            "tolerance_m": tol,
            "neighbor_vertex_m": None if corner_d is None else round(corner_d, 3),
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

"""Plano de ajustes de sobreposição: todas as correções da peça juntas.

O plano reúne, para a peça inteira, o que o RT decidiu em cada sobreposição
(SIGEF, gleba...): vértices deslocados, vértices novos (recorte na divisa),
vértices retirados e códigos de vizinho adotados. As coordenadas medidas da
peça não mudam: o plano só serve para conferir a geometria resultante e gerar
a ODS simulada (validar no SIGEF sem protocolar).
"""
from __future__ import annotations

import re

from shapely.geometry import Polygon

from app.services.overlap_review import distance_m

MAX_SHIFT_M = 50.0
CODE_RE = re.compile(r"^(?P<prefix>.+)-(?P<kind>[MPV])-(?P<num>\d+)$")
ADOPTED_RE = re.compile(r"[A-Z0-9]{3,6}-[MPV]-[A-Z0-9]{4,5}")


def _code(v: dict) -> str:
    return str(v.get("sigef_vertex_code") or v.get("name") or "")


def _next_codes(parcels: list[dict], template: str, count: int) -> list[str]:
    """Próximos códigos M livres com o prefixo do credenciado (ex.: CPBR-M-578)."""
    m = CODE_RE.match(template.upper())
    prefix = m.group("prefix") if m else "NOVO"
    width = len(m.group("num")) if m else 4
    # Códigos antigos de vértices que viraram o do vizinho certificado também ficam reservados
    # (o credenciado pode ter o marco físico com esse nome em campo).
    codes = [c for p in parcels for v in p.get("vertices") or []
             for c in (_code(v), str((v.get("adopted_from_certified") or {}).get("original_code") or ""))]
    used = [int(x.group("num")) for c in codes
            if (x := CODE_RE.match(c.upper())) and x.group("prefix") == prefix and x.group("kind") == "M"]
    start = max(used, default=0) + 1
    return [f"{prefix}-M-{str(start + k).zfill(width)}" for k in range(count)]


def _new_vertex(code: str, lon: float, lat: float, prev: dict, nxt: dict, source: dict) -> dict:
    """Vértice novo (marco a implantar): atributos do lado que ele divide, precisão do GNSS da peça."""
    h_prev, h_next = prev.get("ellipsoidal_height_m"), nxt.get("ellipsoidal_height_m")
    height = ((float(h_prev) + float(h_next)) / 2
              if isinstance(h_prev, (int, float)) and isinstance(h_next, (int, float)) else h_prev)
    out = {key: prev.get(key) for key in ("boundary_type", "boundary_detail", "confrontant", "confrontant_cns",
                                          "confrontant_registration", "parcel_number")}
    out.update({
        "name": code, "sigef_vertex_code": code, "point_role": "BOUNDARY",
        "sigef_method": source.get("sigef_method") or "PG1",
        "longitude": lon, "latitude": lat, "ellipsoidal_height_m": height,
        "height_reference_confirmed": prev.get("height_reference_confirmed") is True
        and nxt.get("height_reference_confirmed") is True,
        "sigma_lon_m": source.get("sigma_lon_m"), "sigma_lat_m": source.get("sigma_lat_m"),
        "sigma_h_m": source.get("sigma_h_m"), "sigma_hz_m": source.get("sigma_hz_m"),
        "adjustment_new": True,
    })
    return {k: v for k, v in out.items() if v is not None}


def apply_plan(parcels: list[dict], plan: dict) -> tuple[list[dict], dict]:
    """Aplica o plano em todas as parcelas. Devolve as parcelas novas e o resumo (para auditoria)."""
    moves = {str(k): v for k, v in (plan.get("moves") or {}).items()}
    inserts = {str(k): v for k, v in (plan.get("inserts") or {}).items()}
    removed = {str(c) for c in plan.get("removed") or []}
    adopted = {str(k): str(v or "").strip().upper() for k, v in (plan.get("adopted_codes") or {}).items()}
    if not (moves or inserts or removed):
        raise ValueError("O plano de ajustes está vazio.")
    known = {_code(v) for p in parcels for v in p.get("vertices") or []}
    unknown = [c for c in [*moves, *inserts, *removed, *adopted] if c not in known]
    if unknown:
        raise ValueError("Vértice do plano não pertence à peça: " + ", ".join(sorted(set(unknown))[:5]) + ".")
    for own, code in adopted.items():
        if code and not ADOPTED_RE.fullmatch(code):
            raise ValueError(f"Código do vértice vizinho inválido: {code}.")
    if sum(len(v) for v in inserts.values()) > 200:
        raise ValueError("Vértices novos demais no plano (máximo 200).")
    summary = {"moved": [], "inserted": [], "removed": sorted(removed), "adopted": {}}
    out = []
    all_parcels = list(parcels)
    for parcel in parcels:
        vertices = parcel.get("vertices") or []
        gnss = next((v for v in vertices if str(v.get("sigef_method") or "").startswith("PG")), vertices[0] if vertices else {})
        wanted = sum(len(inserts.get(_code(v), [])) for v in vertices)
        fresh = iter(_next_codes(all_parcels + out, _code(gnss), wanted)) if wanted else iter(())
        ring: list[dict] = []
        pending: list[tuple[int, list]] = []  # índices onde entram novos, resolvidos depois (precisam do próximo)
        for v in vertices:
            code = _code(v)
            if code in moves:
                lon, lat = (float(moves[code][0]), float(moves[code][1]))
                d = distance_m(float(v["longitude"]), float(v["latitude"]), lon, lat)
                if d > MAX_SHIFT_M:
                    raise ValueError(f"Vértice {code} deslocado {d:.1f} m no plano: confira.")
                if d >= 1e-4:
                    summary["moved"].append({"vertex": code, "displacement_m": round(d, 3),
                                             "proposed": {"longitude": lon, "latitude": lat}})
                v = {**v, "longitude": lon, "latitude": lat}
            if adopted.get(code):
                v = {**v, "sigef_vertex_code": adopted[code]}
                summary["adopted"][code] = adopted[code]
            if code not in removed:
                ring.append(v)
            if inserts.get(code):
                pending.append((len(ring), [(float(p[0]), float(p[1])) for p in inserts[code]]))
        if not ring:
            raise ValueError(f"Parcela {parcel.get('number')}: o plano retira todos os vértices.")
        # Insere de trás para frente para não deslocar os índices.
        for at, points in reversed(pending):
            prev = ring[at - 1] if at else ring[-1]
            nxt = ring[at % len(ring)] if ring else prev
            new = []
            for lon, lat in points:
                if min(distance_m(lon, lat, float(prev["longitude"]), float(prev["latitude"])),
                       distance_m(lon, lat, float(nxt["longitude"]), float(nxt["latitude"]))) > 5000:
                    raise ValueError("Vértice novo do plano longe demais da parcela: confira.")
                new.append(_new_vertex("", lon, lat, prev, nxt, gnss))
            ring[at:at] = new
        # Códigos em ordem de percurso.
        for v in ring:
            if v.get("adjustment_new") and not v.get("sigef_vertex_code"):
                code = next(fresh)
                v["sigef_vertex_code"] = v["name"] = code
                summary["inserted"].append({"vertex": code, "longitude": v["longitude"], "latitude": v["latitude"]})
        if len(ring) < 3:
            raise ValueError(f"Parcela {parcel.get('number')}: o plano deixa menos de três vértices.")
        coords = [(float(v["longitude"]), float(v["latitude"])) for v in ring]
        if not Polygon(coords).is_valid:
            raise ValueError(f"Parcela {parcel.get('number')}: o plano de ajustes deixa o polígono inválido (cruzamento).")
        # A ODS começa no vértice mais ao norte.
        north = max(range(len(coords)), key=lambda i: (coords[i][1], -coords[i][0]))
        ring = ring[north:] + ring[:north]
        new_parcel = {k: v for k, v in parcel.items() if k != "geometry"}
        new_parcel["vertices"] = ring
        out.append(new_parcel)
    if not (summary["moved"] or summary["inserted"] or summary["removed"]):
        raise ValueError("Nenhum vértice alterado: a simulação seria igual à ODS atual.")
    return out, summary

"""Relatório técnico de cálculo dos vértices V por paralela (PA1).

Refaz o cálculo de cada cadeia salva na peça com a mesma rotina que gerou os
vértices (offset_polyline) e mostra de onde sai cada número: pontos de apoio
GNSS, Sistema Geodésico Local, vetores normais, fórmula do vértice, verificação
do afastamento, altitude adotada e a propagação dos desvios-padrão.
Layout do modelo de memória de cálculo aprovado (app/services/memoria_calculo_style.py).
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from pyproj import Transformer
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import CondPageBreak, KeepTogether, Spacer

from app.services import memoria_calculo_style as ms
from app.services.pa_offset_intersection import PRECISION_LIMITS_M, _epsg, offset_polyline

GREY = colors.HexColor("#5b6670")
MATCH_TOLERANCE_M = 0.001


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


def _when(value) -> str:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return "—"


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


W = ms.CONTENT_W
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro"]


def _ng(x, nd: int = 3) -> str:
    """Número com milhar separado por espaço (459 007,734)."""
    txt = _n(x, nd)
    if txt == "—":
        return txt
    sign = "−" if txt.startswith("-") else ""
    whole, _, frac = txt.lstrip("-").partition(",")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return sign + " ".join(groups) + ("," + frac if frac else "")


def _m(x, nd: int = 3) -> str:
    """Número com sinal de menos tipográfico (texto e fórmulas)."""
    return _n(x, nd).replace("-", "−")


def _short(name: str) -> str:
    """EQGV-P-0175 -> P-0175 (nome curto usado nas conferências)."""
    return re.sub(r"^[A-Z0-9]+-(?=[A-Z]+-)", "", str(name))


def _sequence(names: list[str]) -> str:
    if not names:
        return "—"
    first = names[0]
    m = re.match(r"^(.*?)(\d+)$", first)
    if m and all(n.startswith(m.group(1)) and n[len(m.group(1)):].isdigit() for n in names):
        return " – ".join([first] + [n[len(m.group(1)):] for n in names[1:]])
    return " – ".join(names)


def _title_case(name: str) -> str:
    if name != name.upper():
        return name
    small = {"de", "da", "do", "das", "dos", "e"}
    return " ".join(w.lower() if w.lower() in small and k else w.capitalize() for k, w in enumerate(name.lower().split()))


def _parse_dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=-3)))
    except (TypeError, ValueError):
        return None


def _date_br(value) -> str:
    txt = str(value or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", txt)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else txt


def _location(snapshot: dict) -> tuple[str, str]:
    """('Santana', 'AP') a partir do município escolhido na peça."""
    legal = snapshot.get("legal_metadata") or {}
    top = snapshot.get("topcon") or {}
    raw = str(legal.get("municipality") or "").split(";")[0].strip()
    if not raw:
        mun = top.get("municipalities") or []
        if isinstance(mun, str):
            raw = mun.split(";")[0].strip()
        elif mun:
            first = mun[0]
            raw = str(first.get("name") if isinstance(first, dict) else first)
    if not raw:
        addr = str((snapshot.get("data") or {}).get("address") or "")
        raw = addr.split(",")[-1].strip()
    m = re.match(r"^(.*?)\s*[-/–]\s*([A-Z]{2})$", raw)
    return (m.group(1).strip(), m.group(2)) if m else (raw, "")


def _crea(prof: dict) -> str:
    crea = str(prof.get("crea") or "").strip()
    if crea and not re.match(r"^(CREA|CAU|CFT)", crea, re.I):
        crea = "CREA/CAU " + crea
    return crea


def _abbrev_rt(prof: dict) -> str:
    name = str(prof.get("full_name") or "").split()
    small = {"de", "da", "do", "das", "dos", "e"}
    if len(name) > 1:
        initials = " ".join(w[0].upper() + "." for w in name[:-1] if w.lower() not in small)
        short = f"{initials} {name[-1].capitalize()}"
    else:
        short = " ".join(name)
    prof_txt = re.sub(r"^(Engenheir[oa])\b", "Eng.", str(prof.get("profession") or "").strip())
    prof_txt = re.sub(r"^(Técnic[oa])\b", "Téc.", prof_txt)
    crea = _crea(prof).replace(" nº ", " ").replace(" n° ", " ")
    return " · ".join(x for x in [short, prof_txt, crea] if x)


def _sketch(chain: dict) -> Drawing | None:
    detail = (chain.get("result") or {}).get("_detail")
    if not detail:
        return None
    font, bold = ms.SERIF, ms.SERIF_B
    pts = [(p[0], p[1]) for p in detail["local"]]
    vs = [(b[1], b[2]) for b in detail["base"]]
    names = chain["chain"]
    stored = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): _code(p)
              for p in chain["stored"]}
    allp = pts + vs
    minx, maxx = min(x for x, _ in allp), max(x for x, _ in allp)
    miny, maxy = min(y for _, y in allp), max(y for _, y in allp)
    w, h = W, 80 * mm
    pad = 14 * mm
    span = max(maxx - minx, maxy - miny, 1.0)
    scale = min((w - 2 * pad) / max(maxx - minx, span * 0.05), (h - 2 * pad) / max(maxy - miny, span * 0.05))
    ox = pad + ((w - 2 * pad) - (maxx - minx) * scale) / 2
    oy = pad + ((h - 2 * pad) - (maxy - miny) * scale) / 2
    tx = lambda x: ox + (x - minx) * scale  # noqa: E731
    ty = lambda y: oy + (y - miny) * scale  # noqa: E731
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, strokeColor=ms.GRID, fillColor=None, strokeWidth=0.4))
    d.add(PolyLine([c for x, y in pts for c in (tx(x), ty(y))], strokeColor=ms.GREY, strokeWidth=1))
    v_line = [c for x, y in vs for c in (tx(x), ty(y))]
    if detail["start_mode"] == "NONE":
        v_line = [tx(pts[0][0]), ty(pts[0][1])] + v_line
    if detail["last_mode"] == "NONE":
        v_line += [tx(pts[-1][0]), ty(pts[-1][1])]
    if len(v_line) >= 4:
        d.add(PolyLine(v_line, strokeColor=ms.NAVY, strokeWidth=1.1, strokeDashArray=[4, 2]))
    for (x, y), b in zip(vs, detail["base"]):
        px, py = pts[b[0]]
        d.add(Line(tx(px), ty(py), tx(x), ty(y), strokeColor=ms.GRID, strokeWidth=0.5, strokeDashArray=[1, 1.5]))
    # Rótulos em lados opostos: P para fora da paralela, V para dentro (direção P→V em tela).
    dirs = {}
    for (x, y), b in zip(vs, detail["base"]):
        px, py = pts[b[0]]
        ux, uy = tx(x) - tx(px), ty(y) - ty(py)
        L = math.hypot(ux, uy) or 1.0
        dirs[b[0]] = (ux / L, uy / L)

    def label(cx, cy, u, text, fnt, color, off):
        lx, ly = cx + u[0] * off, cy + u[1] * off - 2.2
        anchor = "start" if u[0] > 0.25 else "end" if u[0] < -0.25 else "middle"
        d.add(String(lx, ly, text, fontName=fnt, fontSize=6.2, fillColor=color, textAnchor=anchor))

    for i, ((x, y), name) in enumerate(zip(pts, names)):
        d.add(Circle(tx(x), ty(y), 2.2, fillColor=colors.white, strokeColor=ms.GREY, strokeWidth=0.8))
        u = dirs.get(i, (0.0, -1.0))
        label(tx(x), ty(y), (-u[0], -u[1]), name, font, ms.GREY, 6)
    for (x, y), b in zip(vs, detail["base"]):
        d.add(Rect(tx(x) - 2, ty(y) - 2, 4, 4, fillColor=ms.NAVY, strokeColor=ms.NAVY))
        label(tx(x), ty(y), dirs[b[0]], stored.get(names[b[0]], "V"), bold, ms.INK, 6)
    nx, ny = w - 9 * mm, h - 16 * mm
    d.add(Line(nx, ny, nx, ny + 9 * mm, strokeColor=ms.INK, strokeWidth=0.8))
    d.add(String(nx - 2.5, ny + 10 * mm, "N", fontName=bold, fontSize=7.5, fillColor=ms.INK))
    return d


def _ends_text(res: dict) -> str:
    parts = []
    if res.get("anchor_start"):
        parts.append(f"início fixo no marco {res['anchor_start']}")
    if res.get("anchor_end"):
        parts.append(f"fim fixo no marco {res['anchor_end']}")
    if not res.get("anchor_start") or not res.get("anchor_end"):
        parts.append("livres, com V perpendicular ao segmento extremo" if res.get("end_mode") == "PERPENDICULAR"
                     else "livres, sem V nas pontas")
    return "; ".join(parts)


def build_pa_report(title: str, piece_id: str, snapshot: dict) -> bytes:
    chains = collect_chains(snapshot)
    data = snapshot.get("data") or {}
    prof = dict(snapshot.get("professional") or {})
    # Cadastros em caixa-alta saem como no modelo: "Diego Pessoa Santos — Engenheiro Florestal", "CREA-AP nº ...".
    for key in ("full_name", "profession"):
        if prof.get(key):
            prof[key] = _title_case(str(prof[key]).strip())
    if prof.get("crea"):
        prof["crea"] = re.sub(r"\bN[º°O]\.?\s*(?=\d)", "nº ", str(prof["crea"]).strip())
    top = snapshot.get("topcon") or {}
    preview = top.get("preview") or {}
    project = preview.get("project") or {}
    methods = sorted({str(c["calc"].get("method") or "PA1") for c in chains})
    method_label = "/".join(methods)
    property_name = str(data.get("title") or snapshot.get("project_name") or title or "Imóvel")
    owner = _title_case(str(data.get("owner") or "").strip())
    city, uf = _location(snapshot)
    calc_dates = [d for d in (_parse_dt(c["calc"].get("generated_at")) for c in chains) if d]
    when = max(calc_dates) if calc_dates else datetime.now(timezone(timedelta(hours=-3)))
    code = f"{method_label}-{when:%Y}-{str(piece_id).replace('-', '')[:8].upper()}"
    zone = f"{project.get('utm_zone') or '—'}{project.get('hemisphere') or ''}"
    n_v = sum(len(c["result"]["vertices"]) if c.get("result") else len(c["stored"]) for c in chains)
    place = f"{city}-{uf}" if city and uf else city
    place_date = ((place + ", ") if place else "") + f"{when.day} de {MONTHS[when.month - 1]} de {when.year}"

    doc = ms.MemoriaCalculo(
        band_title=f"MEMÓRIA DE CÁLCULO — VÉRTICES VIRTUAIS DETERMINADOS POR PARALELA ({method_label})",
        band_right=f"SIRGAS 2000 · UTM {zone}",
        header_title=property_name,
        header_sub=" · ".join(x for x in ["Imóvel rural", f"{city}/{uf}" if city and uf else city,
                                          f"Proprietário: {owner}" if owner else ""] if x),
        reference=code,
        place_date=place_date,
        footer_left=f"Ref. {code} · {_title_case(property_name)}",
        footer_right=_abbrev_rt(prof),
        pdf_title=f"Memória de Cálculo {method_label} — {_title_case(property_name)}",
        author=str(prof.get("full_name") or ""),
    )

    # Cálculo de cada cadeia --------------------------------------------------------
    summary: list[list[str]] = []
    issues: list[str] = []
    worst = None
    limits_used: set[tuple[float, str]] = set()
    for chain in chains:
        calc, res = chain["calc"], chain["result"]
        chain["boxes"] = []
        if chain["error"] or not res:
            issues.append(f"Cadeia {chain['index']}: {chain['error']}")
            for p in chain["stored"]:
                summary.append([_code(p), _short(str(((p.get('derived_calculation') or {}).get('vertex') or {}).get('support_point') or '—')),
                                _ng(_num(p.get("easting_m"))), _ng(_num(p.get("northing_m"))),
                                _m(_num(p.get("ellipsoidal_height_m"))), _n(_num(p.get("sigma_lon_m"))),
                                _n(_num(p.get("sigma_lat_m"))), _n(_num(p.get("sigma_h_m"))), "—", "não refeito"])
            continue
        det = res["_detail"]
        refs, local = det["references"], det["local"]
        normals = []
        seg_rows = []
        for i in range(len(local) - 1):
            de, dn = local[i + 1][0] - local[i][0], local[i + 1][1] - local[i][1]
            length = math.hypot(de, dn)
            nv = (-dn / length * det["sign"], de / length * det["sign"])
            normals.append(nv)
            seg_rows.append([f"{refs[i]['name']} → {refs[i + 1]['name']}", _n(de, 4), _n(dn, 4), _n(length, 4),
                             _az(de, dn), _n(nv[0], 6), _n(nv[1], 6)])
        chain["seg_rows"] = seg_rows

        stored_by_support = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): p
                             for p in chain["stored"]}
        utm_ok = True
        try:
            _epsg(chain["utm_zone"], chain["hemisphere"])
        except ValueError:
            utm_ok = False
        values = det["values"]
        n_pts = len(local)
        per_point = len(values) - 2 * n_pts == n_pts and n_pts > 1
        for vert, base in zip(res["vertices"], det["base"]):
            k, x, y, turn, factor, ref_idx = base
            P = refs[k]["name"]
            stored = stored_by_support.get(P)
            vcode = _code(stored) if stored else f"V (apoio {P})"
            d_used = values[2 * n_pts + k] if per_point else values[2 * n_pts]
            internal = 0 < k < n_pts - 1
            rows: list[tuple[str, str]] = [("head", f"Cálculo (SGL, d = {_n(d_used, 4)} m)")]
            e0, n0 = local[k][0], local[k][1]
            own_point = per_point and d_used == 0
            if own_point:
                rows = [("head", f"Afastamento 0: o vértice é o próprio ponto {_short(P)}"),
                        ("mono", f"e_V = e({_short(P)}) = {_m(x, 4)} · n_V = n({_short(P)}) = {_m(y, 4)}")]
                checks = []
            elif internal:
                n1, n2 = normals[k - 1], normals[k]
                dot = n1[0] * n2[0] + n1[1] * n2[1]
                pair = lambda a, b: f"{_m(a, 6)}{'−' if b < 0 else '+'}{_n(abs(b), 6)}"  # noqa: E731
                rows += [
                    ("mono", f"ν₁·ν₂ = {_m(dot, 6)} · δ = {_n(turn, 4)}° · 1/cos(δ/2) = {_n(factor, 6)}"),
                    ("mono", f"e_V = {_m(e0, 4)} + {_n(d_used, 4)} × ({pair(n1[0], n2[0])})/(1+{_m(dot, 6)}) = {_m(x, 4)}"),
                    ("mono", f"n_V = {_m(n0, 4)} + {_n(d_used, 4)} × ({pair(n1[1], n2[1])})/(1+{_m(dot, 6)}) = {_m(y, 4)}"),
                ]
                checks = [(f"{_short(refs[k - 1]['name'])}–{_short(P)}", n1), (f"{_short(P)}–{_short(refs[k + 1]['name'])}", n2)]
            else:
                nv = normals[0] if k == 0 else normals[-1]
                seg = (f"{_short(P)}–{_short(refs[1]['name'])}" if k == 0
                       else f"{_short(refs[k - 1]['name'])}–{_short(P)}")
                rows += [
                    ("mono", f"ν = ({_m(nv[0], 6)}; {_m(nv[1], 6)})"),
                    ("mono", f"e_V = {_m(e0, 4)} + {_n(d_used, 4)} × {_m(nv[0], 6)} = {_m(x, 4)}"),
                    ("mono", f"n_V = {_m(n0, 4)} + {_n(d_used, 4)} × {_m(nv[1], 6)} = {_m(y, 4)}"),
                ]
                checks = [(seg, nv)]
            if checks:
                rows.append(("head2", "Conferência das distâncias às retas de apoio"))
            for seg, nv in checks:
                dist = (x - e0) * nv[0] + (y - n0) * nv[1]
                rows.append(("text", f"• dist. à reta {seg} = {_n(dist, 4)} m (resíduo {_m(dist - d_used, 4)})"))
            used = [refs[k]] if own_point else [refs[j] for j in ref_idx]
            hv = vert["height_m"]
            sh = vert.get("sigma_h_m")
            rows.append(("text", f"h_V = {_m(hv)} m"
                         + (f" · σh = {_n(sh)} m" if sh is not None else "")
                         + (f" (do próprio ponto {_short(P)})" if own_point
                            else f" (média de {', '.join(_short(r['name']) for r in used)})")))
            rows.append(("text", f"φ = {_dms(vert['latitude'], 'N', 'S')} · λ = {_dms(vert['longitude'], 'E', 'W')}"))
            hn = _num(stored.get("derived_physical_altitude_m")) if stored else None
            if vert.get("easting_m") is not None:
                rows.append(("text", f"E = {_ng(vert['easting_m'])} m · N = {_ng(vert['northing_m'])} m"
                             + (f" · HN = {_m(hn)} m" if hn is not None else "")))
            limit, limit_txt = _limit_for(stored.get("boundary_type") if stored else None)
            limits_used.add((limit, limit_txt))
            se, sn, sp = vert.get("sigma_e_m"), vert.get("sigma_n_m"), vert.get("sigma_horizontal_m")
            if det.get("jacobian") is not None and sp is not None:
                worst = sp if worst is None else max(worst, sp)
                ok = sp <= limit
                rows.append(("raw", f"<b>Precisão:</b> σE = {_n(se)} · σN = {_n(sn)} · σP = {_n(sp)} m "
                             + (f"&lt; {_n(limit, 2)} m ✓" if ok else f"&gt; {_n(limit, 2)} m ✗")))
                if not ok:
                    issues.append(f"{vcode}: σP {_n(sp)} m acima do limite de {_n(limit, 2)} m.")
            else:
                rows.append(("flag", "Precisão não propagada: falta o desvio-padrão de algum ponto P ou do afastamento."))
                issues.append(f"{vcode}: sem σ propagado.")
            status = "conferido"
            if stored:
                diffs = []
                if utm_ok and _num(stored.get("easting_m")) is not None and vert.get("easting_m") is not None:
                    dh = math.hypot(float(stored["easting_m"]) - vert["easting_m"], float(stored["northing_m"]) - vert["northing_m"])
                    if dh > MATCH_TOLERANCE_M:
                        diffs.append(f"posição difere {_n(dh, 4)} m")
                h_store = _num(stored.get("ellipsoidal_height_m"))
                if h_store is not None and abs(h_store - hv) > MATCH_TOLERANCE_M:
                    diffs.append(f"h na peça {_m(h_store)} m (editado depois do cálculo)")
                if diffs:
                    status = "difere da peça"
                    issues.append(f"{vcode}: valores da peça diferem do recálculo ({'; '.join(diffs)}).")
                    rows.append(("flag", "Atenção: " + "; ".join(diffs) + ". O recálculo usa os pontos P atuais da peça."))
            kind = "ponto interno" if internal else "ponta livre"
            chain["boxes"].append(doc.vertex_box(f"{vcode} — apoio {P} ({kind})", rows))
            summary.append([vcode, _short(P), _ng(vert.get("easting_m")), _ng(vert.get("northing_m")), _m(hv),
                            _n(se), _n(sn), _n(sh), _n(sp), status])

    # 1 Identificação ---------------------------------------------------------------
    doc.section("Identificação", min_space=60)
    rt = [" — ".join(x for x in [str(prof.get("full_name") or ""), str(prof.get("profession") or "")] if x),
          " · ".join(x for x in [_crea(prof), f"Credenciado INCRA {prof['incra_code']}" if prof.get("incra_code") else ""] if x),
          f"ART {prof['art']}" if prof.get("art") else ""]
    survey = _date_br(snapshot.get("survey_date"))
    doc.kv4([
        ("Imóvel", ms.escape(_title_case(property_name)), "Localização", ms.escape(f"{city} – {uf}" if city and uf else (city or "—"))),
        ("Proprietário", ms.escape(owner or "—"), "Ref. do cálculo", code),
        ("Responsável técnico", "<br/>".join(ms.escape(x) for x in rt if x) or "—", "Data do cálculo", f"{when:%d/%m/%Y}"),
        ("Levantamento GNSS", "Relatório de processamento GNSS" + (f",<br/>levantamento de {survey}" if survey else ""),
         "Sistema de referência", f"SIRGAS 2000 · UTM fuso {zone}<br/>altitudes elipsoidais (h)"),
        ("Objeto", f"{n_v} vértices virtuais (V) em {len(chains)} cadeia{'s' if len(chains) != 1 else ''}<br/>"
                   + (f"maior σP = {_n(worst)} m" if worst is not None else "σP não calculado"),
         "Situação", "Recalculado e conferido — coincide, até 1 mm, com as coordenadas exportadas à planilha SIGEF"
         if not issues else "Há pendências: ver nota abaixo do quadro"),
    ], [85.1, 161.5, 85.1, 161.6])
    for text in issues:
        doc.flag(text)

    # 2 Método --------------------------------------------------------------------
    doc.section("Método de cálculo")
    doc.para("Os vértices virtuais (V) não foram ocupados em campo. Cada um foi determinado por geometria analítica a "
             "partir dos pontos P medidos por GNSS ao longo do limite, deslocando a cadeia P de um afastamento conhecido "
             "(paralela — MTGIR 2ª ed., item 3.3.1). A sequência de cálculo é:")
    for line in [
        "a) extração das coordenadas geodésicas (φ, λ, h) dos pontos P do relatório GNSS processado;",
        "b) conversão para geocêntricas (X, Y, Z) e destas para o Sistema Geodésico Local (e, n, u), com origem na "
        "média geocêntrica da cadeia (MTGIR 3.8 b, 3.8.1 e 3.8.2) — o cálculo plano é feito em (e, n), sem as "
        "deformações da projeção UTM;",
        "c) para cada segmento P→P, cálculo do vetor normal unitário ν, orientado para o lado da paralela;",
        "d) nos pontos internos, V resulta da interseção das duas paralelas (esquadria); nas pontas livres, V é "
        "deslocado perpendicularmente ao segmento extremo; a ponta em marco M permanece fixa e liga-se à paralela "
        "por segmento reto;",
        "e) retorno do SGL às geodésicas pela mesma origem, na altitude adotada, e conversão para UTM;",
        "f) altitude elipsoidal do V = média das altitudes dos pontos que o definem (MTGIR 3.3 e 3.3.2);",
        "g) precisões propagadas em 1ª ordem a partir dos desvios-padrão dos pontos P e do afastamento, observações "
        "supostas não correlacionadas (NTGIR 3ª ed., 2.8), com σP = √(σE² + σN²) (NTGIR 4.3).",
    ]:
        doc.item(line)
    doc.gap(4)
    doc.story.append(KeepTogether([doc.panel("Fórmulas empregadas", [
        ("mono", ["ν = s·(−Δn, Δe)/L   (s = +1 à esquerda, −1 à direita, no sentido da cadeia)",
                  "V = P + d·(ν₁ + ν₂)/(1 + ν₁·ν₂) — ponto interno   ·   V = P + d·ν — ponta livre",
                  "δ = arccos(ν₁·ν₂)   ·   |V − P| = d/cos(δ/2)   ·   h_V = (Σ hᵢ)/m   ·   σh_V = √(Σ σhᵢ²)/m",
                  "σE² = Σ (∂e_V/∂xⱼ·σⱼ)²   ·   σN² = Σ (∂n_V/∂xⱼ·σⱼ)²   ·   σP = √(σE² + σN²)"]),
        ("note", ["As derivadas parciais são obtidas numericamente (diferenças centrais, passo de 0,1 mm) sobre a mesma "
                  "rotina que calculou o vértice; xⱼ são as coordenadas e e n de cada ponto P e o afastamento d."]),
    ], flowable=True), Spacer(1, 6)]))

    # 3 Cadeias -------------------------------------------------------------------
    for chain in chains:
        res = chain.get("result")
        doc.section(f"Cadeia {chain['index']} — {chain['chain'][0]} → {chain['chain'][-1]}", min_space=150)
        if not res:
            doc.flag("Não foi possível refazer o cálculo desta cadeia com os dados atuais da peça: " + str(chain["error"]))
            continue
        det = res["_detail"]
        side_txt = {"LEFT": "esquerda", "RIGHT": "direita"}.get(res.get("side") or "", "—")
        mark = res.get("offset_from_mark")
        src = {"DOC": "documento, σ = 0", "MEDIDO": "medição em campo"}.get(chain["offset_source"], "origem não informada")
        if mark:
            offset_txt = (f"{_n(mark['offset_m'])} m · σ = {_n(mark.get('offset_sigma_m'))} m<br/>(marco {mark['mark']} "
                          f"ao alinhamento {mark['line'][0]}–{mark['line'][1]})")
        elif res.get("offsets_m"):
            offset_txt = "por ponto: " + ", ".join(f"{_short(n)} {_n(v)} m" for n, v in zip(chain["chain"], res["offsets_m"]) if v)
        else:
            offset_txt = f"{_n(res.get('offset_m'))} m · σ = {_n(res.get('offset_sigma_m'))} m<br/>({src})"
        dt = _parse_dt(chain["calc"].get("generated_at"))
        doc.kv4([
            ("Código de posicionamento", str(res.get("method")), "Afastamento d", offset_txt),
            ("Lado da paralela", ms.escape(f"{side_txt}, no sentido {chain['chain'][0]} → {chain['chain'][-1]}"),
             "Pontas", ms.escape(_ends_text(res))),
            ("Sequência", ms.escape(_sequence(chain["chain"])), "Cálculo", dt.strftime("%d/%m/%Y, %Hh%M") if dt else "—"),
        ], [119.1, 175.7, 85.1, 113.4], center_values=True)

        doc.subsection("Pontos de apoio (GNSS)")
        srcs = sorted({str(inp.get("sigma_source") or "") for inp in chain["inputs"]} - {""})
        rows = []
        for r, inp in zip(det["references"], chain["inputs"]):
            rows.append([r["name"], _dms(r["lat"], "N", "S"), _dms(r["lon"], "E", "W"), _n(r["h"]),
                         _n(r["sigma_e"]), _n(r["sigma_n"]), _n(r["sigma_h"]), str(inp.get("sigma_source") or "—")])
        doc.data_table(["Ponto", "Latitude", "Longitude", "h (m)", "σE (m)", "σN (m)", "σh (m)", "Origem do σ"], rows,
                       [79.4, 86, 94, 42, 36.5, 36.5, 36.5, 82.4])
        doc.note("Desvios-padrão conforme relatório de processamento GNSS"
                 + (f" ({', '.join(srcs)})." if srcs else "."))

        doc.subsection("Sistema Geodésico Local (SGL)", min_space=120)
        o = res["calculation_frame"]
        X0, Y0, Z0 = det["origin_xyz"]
        sgl_rows = [[r["name"], _n(l[0], 4), _n(l[1], 4), _n(l[2], 4)] for r, l in zip(det["references"], det["local"])]
        doc.story += [doc.panel(f"Origem — média geocêntrica dos {len(det['references'])} pontos", [
            ("text", [f"X0 = {_ng(X0)} m  ·  Y0 = {_ng(Y0)} m  ·  Z0 = {_ng(Z0)} m",
                      f"φ0 = {_dms(o['origin_latitude'], 'N', 'S')}  ·  λ0 = {_dms(o['origin_longitude'], 'E', 'W')}  ·  "
                      f"h0 = {_m(o['origin_height_m'])} m"]),
            ("mono", ["[e n u]ᵀ = R · [X−X0  Y−Y0  Z−Z0]ᵀ   ·   matriz R conforme MTGIR 3.8.2, construída com φ0 e λ0"]),
        ], flowable=True), doc.data_table(["Ponto", "e (m)", "n (m)", "u (m)"], sgl_rows, [1, 1, 1, 1], flowable=True),
            Spacer(1, 6)]

        doc.subsection(f"Segmentos e vetores normais (s = {'+1' if det['sign'] > 0 else '−1'})")
        doc.data_table(["Segmento", "Δe (m)", "Δn (m)", "L (m)", "Azimute (SGL)", "νe", "νn"], chain["seg_rows"],
                       [124.7, 51.1, 56.7, 56.7, 65.2, 69.5, 69.4])
        doc.gap(4)

        sk = _sketch(chain)
        if sk is not None:
            doc.story += [CondPageBreak(80 * mm + 60), doc.sub_heading("Croqui esquemático")]
            doc.para("Disposição em cadeia única, com os pontos P (linha contínua) e a paralela calculada com os vértices V "
                     "(linha tracejada), no plano do SGL (eixo n para o Norte), sem escala. "
                     + ("Pontas livres com V perpendicular ao segmento extremo." if res.get("end_mode") == "PERPENDICULAR"
                        and not (res.get("anchor_start") and res.get("anchor_end")) else ""))
            doc.story += [Spacer(1, 4), sk, Spacer(1, 6)]

        boxes = chain["boxes"]
        if boxes:
            doc.story.append(KeepTogether([CondPageBreak(60), doc.sub_heading("Cálculo dos vértices"), boxes[0]]))
            for b in boxes[1:]:
                doc.story += [Spacer(1, 4.5), KeepTogether([b])]
            doc.gap(3)
        if limits_used:
            txt = "; ".join(f"{_n(lim, 2)} m ({t.replace('(NTGIR 4.4 b)', '— NTGIR 4.4, letra b').replace('(NTGIR 4.4 a)', '— NTGIR 4.4, letra a')})"
                            for lim, t in sorted(limits_used))
            ok_all = not any("acima do limite" in i for i in issues)
            doc.note(f"Limite de precisão: {txt}. "
                     + ("Todas as precisões propagadas estão abaixo do limite. " if ok_all else "")
                     + "σh em metros.")

    # 4 Quadro-resumo ---------------------------------------------------------------
    doc.section("Quadro-resumo dos vértices", min_space=60 + 14 * (len(summary) + 1))
    doc.data_table(["Vértice", "Apoio", "E (m)", "N (m)", "h (m)", "σE", "σN", "σh", "σP", "Situação"], summary,
                   [79.4, 45.3, 70.9, 70.9, 45.3, 34.1, 34, 34, 34, 45.4])
    doc.note("Coordenadas UTM e altitudes em metros, SIRGAS 2000. Valores do recálculo; a coluna Situação indica se "
             "coincidem (até 1 mm) com os gravados na peça e levados à ODS do SIGEF.")

    # 5 Referências e assinatura ---------------------------------------------------------
    doc.section("Referências normativas", min_space=200)
    doc.para("<b>INCRA.</b> Manual Técnico para Georreferenciamento de Imóveis Rurais, 2ª ed.: itens 3.3, 3.3.1 e "
             "3.3.2 (vértices por geometria analítica, paralela e altitude); 3.8 b, 3.8.1 e 3.8.2 (cálculo no Sistema "
             "Geodésico Local).", raw=True)
    doc.para("<b>INCRA.</b> Norma Técnica para Georreferenciamento de Imóveis Rurais, 3ª ed.: 2.8 (precisão posicional "
             "por propagação de covariâncias), 4.3 (σP = √(σφ² + σλ²)) e 4.4 (limites de 0,50, 3,00 e 7,50 m).", raw=True)
    doc.para(f"O enquadramento dos vértices no código de posicionamento {method_label} é de responsabilidade do "
             "profissional que subscreve esta memória. A certificação do imóvel compete ao INCRA, por meio do SIGEF.")
    doc.signature(str(prof.get("full_name") or "Responsável técnico"), [
        " — ".join(x for x in [str(prof.get("profession") or ""), _crea(prof)] if x),
        " · ".join(x for x in [f"Credenciado INCRA {prof['incra_code']}" if prof.get("incra_code") else "",
                               f"ART {prof['art']}" if prof.get("art") else ""] if x),
    ])
    return doc.build()

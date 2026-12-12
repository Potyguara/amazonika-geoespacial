"""Memória de cálculo dos vértices P determinados por Irradiação (PT5) ou Interseção linear (PT6).

Refaz cada cadeia salva na peça com a mesma rotina que gerou os vértices (chain_field_vertices),
a partir das observações de campo gravadas em cada vértice, e mostra de onde sai cada número.
Mesmo layout da memória de cálculo PA1 (app/services/memoria_calculo_style.py).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import CondPageBreak, KeepTogether, Spacer

from app.services import memoria_calculo_style as ms
from app.services.field_irradiation import chain_field_vertices
from app.services.pa_offset_intersection import LocalFrame, _epsg, _reference_points
from app.services.pa_report import (
    MATCH_TOLERANCE_M, MONTHS, W, _abbrev_rt, _code, _crea, _date_br, _dms, _limit_for, _location, _m, _n, _ng,
    _num, _parse_dt, _sequence, _short, _support_input, _title_case,
)

OPERATIONS = {"RADIATION": "PT5", "LINEAR_INTERSECTION": "PT6"}
DIR_TXT = {
    "PERPENDICULAR": "90° em relação ao P vizinho (prisma ortogonal ou esquadro)",
    "ANGLE": "ângulo horário observado a partir do P vizinho (ré)",
    "AZIMUTH": "azimute observado em cada ponto",
}


def _dms_angle(deg) -> str:
    if deg is None:
        return "—"
    v = float(deg) % 360
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60)
    if s >= 60:
        s, m = 0, m + 1
    if m >= 60:
        m, d = 0, d + 1
    return f"{d % 360:03d}°{m:02d}'{s:02d}\""


def collect_field_chains(snapshot: dict) -> list[dict]:
    top = snapshot.get("topcon") or {}
    preview = top.get("preview") or {}
    project = preview.get("project") or {}
    preview_points = {str(p.get("name")): p for p in preview.get("points") or [] if isinstance(p, dict)}
    boundary_list = [p for p in top.get("boundary") or [] if isinstance(p, dict)]
    boundary = {str(p.get("name")): p for p in boundary_list}
    groups: dict[tuple, dict] = {}
    for point in boundary_list:
        calc = point.get("derived_calculation")
        if not isinstance(calc, dict) or calc.get("operation") not in OPERATIONS:
            continue
        key = (calc.get("generated_at"), tuple(calc.get("chain_points") or []))
        groups.setdefault(key, {"calc": calc, "stored": []})["stored"].append(point)
    if not groups:
        raise ValueError("Nenhum vértice determinado por irradiação (PT5) ou interseção linear (PT6) foi inserido nesta peça.")
    zone = project.get("utm_zone")
    try:
        zone = int(zone) if zone not in (None, "") else None
    except (TypeError, ValueError):
        zone = None
    hemisphere = project.get("hemisphere")
    chains = []
    for index, ((_, names), group) in enumerate(groups.items(), start=1):
        calc = group["calc"]
        names = list(names)
        obs_by = {}
        for p in group["stored"]:
            v = (p.get("derived_calculation") or {}).get("vertex") or {}
            obs_by[str(v.get("support_point"))] = v.get("observations") or {}
        ds = list(calc.get("offsets_m") or [0.0] * len(names))
        item = {"index": index, "calc": calc, "chain": names, "stored": group["stored"], "utm_zone": zone,
                "hemisphere": hemisphere, "error": None, "result": None, "inputs": [], "obs": obs_by}
        try:
            inputs = [_support_input(n, preview_points, boundary) for n in names]
            item["inputs"] = inputs
            get = lambda key: [obs_by.get(n, {}).get(key) for n in names]  # noqa: E731
            mode = calc.get("direction_mode") or "PERPENDICULAR"
            dirs = get("azimuth_deg") if mode == "AZIMUTH" else get("angle_deg")
            item["result"] = chain_field_vertices(
                [{k: v for k, v in p.items() if k != "sigma_source"} for p in inputs],
                method=OPERATIONS[calc["operation"]], side=calc.get("side"), distances_m=ds,
                distance_sigmas_m=get("distance_sigma_m"), direction_mode=mode, directions_deg=dirs,
                angle_sigma_deg=calc.get("angle_sigma_deg"), second_distances_m=get("second_distance_m"),
                second_sigmas_m=get("second_distance_sigma_m"), anchor_start=bool(calc.get("anchor_start")),
                anchor_end=bool(calc.get("anchor_end")), boundary_limit=calc.get("boundary_limit") or "NATURAL",
                utm_zone=zone, hemisphere=hemisphere, sirgas2000_confirmed=True)
            refs = _reference_points([{k: v for k, v in p.items() if k != "sigma_source"} for p in inputs], "Cadeia",
                                     utm_zone=zone, hemisphere=hemisphere, sirgas2000_confirmed=True)
            frame = LocalFrame([(r["lon"], r["lat"], r["h"]) for r in refs])
            item["refs"], item["frame"] = refs, frame
            item["local"] = [frame.to_local(r["lon"], r["lat"], r["h"]) for r in refs]
            item["vlocal"] = [frame.to_local(v["longitude"], v["latitude"], v["height_m"]) for v in item["result"]["vertices"]]
        except ValueError as exc:
            item["error"] = str(exc)
        chains.append(item)
    return chains


def _sketch(chain: dict) -> Drawing | None:
    if not chain.get("result"):
        return None
    font, bold = ms.SERIF, ms.SERIF_B
    pts = [(p[0], p[1]) for p in chain["local"]]
    vs = [(p[0], p[1]) for p in chain["vlocal"]]
    idx = {n: i for i, n in enumerate(chain["chain"])}
    stored = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): _code(p)
              for p in chain["stored"]}
    allp = pts + vs
    minx, maxx = min(x for x, _ in allp), max(x for x, _ in allp)
    miny, maxy = min(y for _, y in allp), max(y for _, y in allp)
    w, h, pad = W, 80 * mm, 14 * mm
    span = max(maxx - minx, maxy - miny, 1.0)
    scale = min((w - 2 * pad) / max(maxx - minx, span * 0.05), (h - 2 * pad) / max(maxy - miny, span * 0.05))
    ox = pad + ((w - 2 * pad) - (maxx - minx) * scale) / 2
    oy = pad + ((h - 2 * pad) - (maxy - miny) * scale) / 2
    tx = lambda x: ox + (x - minx) * scale  # noqa: E731
    ty = lambda y: oy + (y - miny) * scale  # noqa: E731
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, strokeColor=ms.GRID, fillColor=None, strokeWidth=0.4))
    d.add(PolyLine([c for x, y in pts for c in (tx(x), ty(y))], strokeColor=ms.GREY, strokeWidth=1))
    if len(vs) >= 2:
        d.add(PolyLine([c for x, y in vs for c in (tx(x), ty(y))], strokeColor=ms.NAVY, strokeWidth=1.1, strokeDashArray=[4, 2]))
    for (x, y), v in zip(vs, chain["result"]["vertices"]):
        k = idx.get(v["support_point"], 0)
        d.add(Line(tx(pts[k][0]), ty(pts[k][1]), tx(x), ty(y), strokeColor=ms.GREY, strokeWidth=0.6, strokeDashArray=[1, 1.5]))
        second = (v.get("observations") or {}).get("second_point")
        if second in idx:
            j = idx[second]
            d.add(Line(tx(pts[j][0]), ty(pts[j][1]), tx(x), ty(y), strokeColor=ms.GRID, strokeWidth=0.5, strokeDashArray=[1, 1.5]))
    for (x, y), name in zip(pts, chain["chain"]):
        d.add(Circle(tx(x), ty(y), 2.2, fillColor=colors.white, strokeColor=ms.GREY, strokeWidth=0.8))
        d.add(String(tx(x), ty(y) - 9, name, fontName=font, fontSize=6.2, fillColor=ms.GREY, textAnchor="middle"))
    for (x, y), v in zip(vs, chain["result"]["vertices"]):
        if v.get("is_support_point"):
            continue
        d.add(Rect(tx(x) - 2, ty(y) - 2, 4, 4, fillColor=ms.NAVY, strokeColor=ms.NAVY))
        d.add(String(tx(x), ty(y) + 5, stored.get(v["support_point"], "P"), fontName=bold, fontSize=6.2,
                     fillColor=ms.INK, textAnchor="middle"))
    nx, ny = w - 9 * mm, h - 16 * mm
    d.add(Line(nx, ny, nx, ny + 9 * mm, strokeColor=ms.INK, strokeWidth=0.8))
    d.add(String(nx - 2.5, ny + 10 * mm, "N", fontName=bold, fontSize=7.5, fillColor=ms.INK))
    return d


def build_pt_report(title: str, piece_id: str, snapshot: dict) -> bytes:
    chains = collect_field_chains(snapshot)
    data = snapshot.get("data") or {}
    prof = dict(snapshot.get("professional") or {})
    for key in ("full_name", "profession"):
        if prof.get(key):
            prof[key] = _title_case(str(prof[key]).strip())
    top = snapshot.get("topcon") or {}
    project = (top.get("preview") or {}).get("project") or {}
    methods = sorted({OPERATIONS[c["calc"]["operation"]] for c in chains})
    method_label = "/".join(methods)
    method_name = " e ".join({"PT5": "irradiação", "PT6": "interseção linear"}[m] for m in methods)
    property_name = str(data.get("title") or snapshot.get("project_name") or title or "Imóvel")
    owner = _title_case(str(data.get("owner") or "").strip())
    city, uf = _location(snapshot)
    dates = [d for d in (_parse_dt(c["calc"].get("generated_at")) for c in chains) if d]
    when = max(dates) if dates else datetime.now(timezone(timedelta(hours=-3)))
    code = f"{method_label.replace('/', '-')}-{when:%Y}-{str(piece_id).replace('-', '')[:8].upper()}"
    zone = f"{project.get('utm_zone') or '—'}{project.get('hemisphere') or ''}"
    place = f"{city}-{uf}" if city and uf else city
    place_date = ((place + ", ") if place else "") + f"{when.day} de {MONTHS[when.month - 1]} de {when.year}"
    doc = ms.MemoriaCalculo(
        band_title=f"MEMÓRIA DE CÁLCULO — VÉRTICES DETERMINADOS POR {method_name.upper()} ({method_label})",
        band_right=f"SIRGAS 2000 · UTM {zone}",
        header_title=property_name,
        header_sub=" · ".join(x for x in ["Imóvel rural", f"{city}/{uf}" if city and uf else city,
                                          f"Proprietário: {owner}" if owner else ""] if x),
        reference=code, place_date=place_date,
        footer_left=f"Ref. {code} · {_title_case(property_name)}", footer_right=_abbrev_rt(prof),
        pdf_title=f"Memória de Cálculo {method_label} — {_title_case(property_name)}",
        author=str(prof.get("full_name") or ""),
    )

    summary, issues, worst = [], [], None
    for chain in chains:
        chain["boxes"] = []
        res = chain.get("result")
        if not res:
            issues.append(f"Cadeia {chain['index']}: {chain['error']}")
            continue
        method = res["method"]
        stored_by = {str(((p.get("derived_calculation") or {}).get("vertex") or {}).get("support_point")): p
                     for p in chain["stored"]}
        idx = {n: i for i, n in enumerate(chain["chain"])}
        utm_ok = True
        try:
            _epsg(chain["utm_zone"], chain["hemisphere"])
        except ValueError:
            utm_ok = False
        obs_rows = []
        for v, (x, y, _) in zip(res["vertices"], chain["vlocal"]):
            P = v["support_point"]
            k = idx[P]
            e0, n0 = chain["local"][k][0], chain["local"][k][1]
            stored = stored_by.get(P)
            vcode = _code(stored) if stored else (f"{P} (o próprio ponto)" if v.get("is_support_point") else f"P (apoio {P})")
            o = v.get("observations") or {}
            rows: list[tuple[str, str]] = []
            if v.get("is_support_point"):
                rows = [("head", f"Distância 0: o vértice é o próprio ponto {_short(P)}")]
            elif method == "PT5":
                mode = res.get("direction_mode")
                back = o.get("backsight")
                az = o.get("azimuth_deg")
                rows.append(("head", f"Irradiação a partir de {_short(P)} (d = {_n(o.get('distance_m'), 3)} m)"))
                if mode != "AZIMUTH" and back in idx:
                    j = idx[back]
                    de, dn = chain["local"][j][0] - e0, chain["local"][j][1] - n0
                    az_ref = math.degrees(math.atan2(de, dn)) % 360
                    rows.append(("mono", f"Az({_short(P)}→{_short(back)}) = {_dms_angle(az_ref)} · α = {_dms_angle(o.get('angle_deg'))}"
                                 + (" (90° marcado em campo)" if mode == "PERPENDICULAR" else " (observado)")))
                    rows.append(("mono", f"Az = Az_ré + α = {_dms_angle(az)}"))
                else:
                    rows.append(("mono", f"Az observado = {_dms_angle(az)}"))
                rows += [("mono", f"e = {_m(e0, 4)} + {_n(o.get('distance_m'), 4)} × sen(Az) = {_m(x, 4)}"),
                         ("mono", f"n = {_m(n0, 4)} + {_n(o.get('distance_m'), 4)} × cos(Az) = {_m(y, 4)}")]
                chk = math.hypot(x - e0, y - n0)
                rows.append(("text", f"• conferência: distância {_short(P)}→vértice = {_n(chk, 4)} m "
                             f"(resíduo {_m(chk - float(o.get('distance_m') or 0), 4)}); azimute "
                             f"{_dms_angle(math.degrees(math.atan2(x - e0, y - n0)) % 360)}"))
                obs_rows.append([_short(P), _short(back) if back else "—", _n(o.get("distance_m")), _n(o.get("distance_sigma_m")),
                                 _dms_angle(o.get("angle_deg")) if mode != "AZIMUTH" else "—", _dms_angle(az),
                                 _n(res.get("angle_sigma_deg"), 3) + "°" if res.get("angle_sigma_deg") is not None else "—"])
            else:
                second = o.get("second_point")
                j = idx.get(second, k)
                ea, na = chain["local"][j][0], chain["local"][j][1]
                base = math.hypot(ea - e0, na - n0)
                da, db = float(o.get("distance_m") or 0), float(o.get("second_distance_m") or 0)
                a = (da * da - db * db + base * base) / (2 * base) if base else 0.0
                hh = math.sqrt(max(da * da - a * a, 0.0))
                rows += [("head", f"Interseção linear: {_short(P)} (d₁ = {_n(da, 3)} m) e {_short(second)} (d₂ = {_n(db, 3)} m)"),
                         ("mono", f"b = |{_short(P)}{_short(second)}| = {_n(base, 4)} m · a = (d₁² − d₂² + b²)/(2b) = {_n(a, 4)} m"),
                         ("mono", f"h⊥ = √(d₁² − a²) = {_n(hh, 4)} m (lado {'esquerdo' if res.get('side') == 'LEFT' else 'direito'} da cadeia)"),
                         ("mono", f"e = {_m(x, 4)} · n = {_m(y, 4)}")]
                d1, d2 = math.hypot(x - e0, y - n0), math.hypot(x - ea, y - na)
                rows.append(("text", f"• conferência: d₁ = {_n(d1, 4)} m (resíduo {_m(d1 - da, 4)}) · d₂ = {_n(d2, 4)} m "
                             f"(resíduo {_m(d2 - db, 4)}) · ângulo de interseção {_n(o.get('intersection_angle_deg'), 1)}°"))
                obs_rows.append([_short(P), _short(second), _n(da), _n(o.get("distance_sigma_m")), _n(db),
                                 _n(o.get("second_distance_sigma_m")), _n(o.get("intersection_angle_deg"), 1) + "°"])
            hv, sh = v["height_m"], v.get("sigma_h_m")
            refs_h = [r for r in v.get("reference_points") or []][: (2 if method == "PT6" and not v.get("is_support_point") else 1)]
            rows.append(("text", f"h = {_m(hv)} m" + (f" · σh = {_n(sh)} m" if sh is not None else "")
                         + (f" (média de {', '.join(_short(r) for r in refs_h)})" if len(refs_h) > 1
                            else f" (do ponto de estação {_short(P)})")))
            rows.append(("text", f"φ = {_dms(v['latitude'], 'N', 'S')} · λ = {_dms(v['longitude'], 'E', 'W')}"))
            if v.get("easting_m") is not None:
                rows.append(("text", f"E = {_ng(v['easting_m'])} m · N = {_ng(v['northing_m'])} m"))
            limit, limit_txt = _limit_for(stored.get("boundary_type") if stored else ("LN" if res.get("boundary_limit") == "NATURAL" else "LA"))
            se, sn, sp = v.get("sigma_e_m"), v.get("sigma_n_m"), v.get("sigma_horizontal_m")
            if sp is not None:
                worst = sp if worst is None else max(worst, sp)
                ok = sp <= limit
                rows.append(("raw", f"<b>Precisão:</b> σE = {_n(se)} · σN = {_n(sn)} · σP = {_n(sp)} m "
                             + (f"&lt; {_n(limit, 2)} m ✓" if ok else f"&gt; {_n(limit, 2)} m ✗") + f" ({limit_txt})"))
                if not ok:
                    issues.append(f"{vcode}: σP {_n(sp)} m acima do limite de {_n(limit, 2)} m.")
            else:
                rows.append(("flag", "Precisão não propagada: falta o desvio-padrão de algum ponto ou observação."))
                issues.append(f"{vcode}: sem σ propagado.")
            status = "conferido"
            if stored and utm_ok and _num(stored.get("easting_m")) is not None and v.get("easting_m") is not None:
                dh = math.hypot(float(stored["easting_m"]) - v["easting_m"], float(stored["northing_m"]) - v["northing_m"])
                h_store = _num(stored.get("ellipsoidal_height_m"))
                diffs = ([f"posição difere {_n(dh, 4)} m"] if dh > MATCH_TOLERANCE_M else []) + (
                    [f"h na peça {_m(h_store)} m"] if h_store is not None and abs(h_store - hv) > MATCH_TOLERANCE_M else [])
                if diffs:
                    status = "difere da peça"
                    issues.append(f"{vcode}: valores da peça diferem do recálculo ({'; '.join(diffs)}).")
                    rows.append(("flag", "Atenção: " + "; ".join(diffs) + ". O recálculo usa os pontos atuais da peça."))
            chain["boxes"].append(doc.vertex_box(f"{vcode} — estação {P}", rows))
            if not v.get("is_support_point"):
                summary.append([vcode, method, _short(P), _ng(v.get("easting_m")), _ng(v.get("northing_m")), _m(hv),
                                _n(se), _n(sn), _n(sh), _n(sp), status])
        chain["obs_rows"] = obs_rows

    # 1 Identificação
    doc.section("Identificação", min_space=60)
    rt = [" — ".join(x for x in [str(prof.get("full_name") or ""), str(prof.get("profession") or "")] if x),
          " · ".join(x for x in [_crea(prof), f"Credenciado INCRA {prof['incra_code']}" if prof.get("incra_code") else ""] if x),
          f"ART {prof['art']}" if prof.get("art") else ""]
    survey = _date_br(snapshot.get("survey_date"))
    doc.kv4([
        ("Imóvel", ms.escape(_title_case(property_name)), "Localização", ms.escape(f"{city} – {uf}" if city and uf else (city or "—"))),
        ("Proprietário", ms.escape(owner or "—"), "Ref. do cálculo", code),
        ("Responsável técnico", "<br/>".join(ms.escape(x) for x in rt if x) or "—", "Data do cálculo", f"{when:%d/%m/%Y}"),
        ("Levantamento", "Pontos de estação por GNSS (relatório de processamento)" + (f",<br/>levantamento de {survey}" if survey else "")
         + "; distâncias e direções medidas em campo",
         "Sistema de referência", f"SIRGAS 2000 · UTM fuso {zone}<br/>altitudes elipsoidais (h)"),
        ("Objeto", f"{len(summary)} vértices tipo P em {len(chains)} cadeia{'s' if len(chains) != 1 else ''}<br/>"
                   + (f"maior σP = {_n(worst)} m" if worst is not None else "σP não calculado"),
         "Situação", "Recalculado e conferido — coincide, até 1 mm, com as coordenadas da peça"
         if not issues else "Há pendências: ver nota abaixo do quadro"),
    ], [85.1, 161.5, 85.1, 161.6])
    for text in issues:
        doc.flag(text)

    # 2 Método
    doc.section("Método de cálculo")
    if "PT5" in methods:
        doc.para("<b>Irradiação (PT5, MTGIR 2ª ed. 3.2.6).</b> Cada vértice da divisa foi determinado a partir de um ponto "
                 "P rastreado por GNSS (estação), com a distância horizontal medida até o vértice e a direção observada: "
                 "ângulo horário a partir do alinhamento até o P vizinho (ré), marcado com prisma ortogonal/esquadro quando "
                 "de 90°, ou azimute observado. Pela Tabela 7 do MTGIR, a irradiação gera vértice tipo P.", raw=True)
    if "PT6" in methods:
        doc.para("<b>Interseção linear (PT6, MTGIR 2ª ed. 3.2.7).</b> Cada vértice da divisa foi determinado pelas "
                 "distâncias medidas até dois pontos P rastreados por GNSS; a altitude é a média das altitudes dos dois "
                 "pontos de referência (MTGIR 3.2.7). O vértice ocupado pela trena/baliza é tipo P (Tabela 7).", raw=True)
    for line in [
        "a) coordenadas geodésicas (φ, λ, h) dos pontos P do relatório GNSS processado;",
        "b) conversão para o Sistema Geodésico Local (e, n, u), com origem na média geocêntrica da cadeia (MTGIR 3.8 b, "
        "3.8.1 e 3.8.2); o cálculo plano é feito em (e, n);",
        "c) cálculo de cada vértice com as observações de campo (fórmulas abaixo) e retorno às geodésicas e à UTM;",
        "d) precisões propagadas em 1ª ordem a partir dos desvios-padrão dos pontos P, das distâncias"
        + (" e da direção" if "PT5" in methods else "") + ", supostos não correlacionados (NTGIR 3ª ed., 2.8), com "
        "σP = √(σE² + σN²) (NTGIR 4.3), comparado ao limite do tipo de limite (NTGIR 4.4).",
    ]:
        doc.item(line)
    formulas = []
    if "PT5" in methods:
        formulas += ["Az = Az(estação→ré) + α  (ou Az observado)",
                     "e = e₀ + d·sen(Az)   ·   n = n₀ + d·cos(Az)   ·   h = h₀ (estação)"]
    if "PT6" in methods:
        formulas += ["b = |P₁P₂|   ·   a = (d₁² − d₂² + b²)/(2b)   ·   h⊥ = √(d₁² − a²)",
                     "V = P₁ + a·û ± h⊥·û⊥ (lado da cadeia)   ·   h = (h₁ + h₂)/2"]
    formulas.append("σE² = Σ (∂e/∂xⱼ·σⱼ)²   ·   σN² = Σ (∂n/∂xⱼ·σⱼ)²   ·   σP = √(σE² + σN²)")
    doc.gap(4)
    doc.story.append(KeepTogether([doc.panel("Fórmulas empregadas", [
        ("mono", formulas),
        ("note", ["Derivadas parciais numéricas (diferenças centrais) sobre a mesma rotina que calculou o vértice; xⱼ são "
                  "as coordenadas dos pontos de referência e as observações de campo."]),
    ], flowable=True), Spacer(1, 6)]))

    # 3 Cadeias
    for chain in chains:
        res = chain.get("result")
        doc.section(f"Cadeia {chain['index']} — {chain['chain'][0]} → {chain['chain'][-1]}", min_space=150)
        if not res:
            doc.flag("Não foi possível refazer o cálculo desta cadeia com os dados atuais da peça: " + str(chain["error"]))
            continue
        side_txt = {"LEFT": "esquerda", "RIGHT": "direita"}.get(res.get("side") or "", "—")
        dt = _parse_dt(chain["calc"].get("generated_at"))
        doc.kv4([
            ("Código de posicionamento", str(res["method"]), "Tipo de vértice", "P (MTGIR Tabela 7)"),
            ("Lado da divisa", ms.escape(f"{side_txt}, no sentido {chain['chain'][0]} → {chain['chain'][-1]}"),
             "Direção" if res["method"] == "PT5" else "Referências",
             ms.escape(DIR_TXT.get(res.get("direction_mode") or "", "—") + (f"; σ = {_n(res.get('angle_sigma_deg'), 3)}°"
                                                                         if res.get("angle_sigma_deg") is not None else ""))
             if res["method"] == "PT5" else "ponto de estação e P vizinho da cadeia"),
            ("Sequência", ms.escape(_sequence(chain["chain"])), "Cálculo", dt.strftime("%d/%m/%Y, %Hh%M") if dt else "—"),
        ], [119.1, 175.7, 85.1, 113.4], center_values=True)

        doc.subsection("Pontos de estação e de referência (GNSS)")
        rows = [[r["name"], _dms(r["lat"], "N", "S"), _dms(r["lon"], "E", "W"), _n(r["h"]), _n(r["sigma_e"]), _n(r["sigma_n"]),
                 _n(r["sigma_h"]), str(inp.get("sigma_source") or "—")] for r, inp in zip(chain["refs"], chain["inputs"])]
        doc.data_table(["Ponto", "Latitude", "Longitude", "h (m)", "σE (m)", "σN (m)", "σh (m)", "Origem do σ"], rows,
                       [79.4, 86, 94, 42, 36.5, 36.5, 36.5, 82.4])

        doc.subsection("Sistema Geodésico Local (SGL)", min_space=120)
        o = chain["frame"].origin_llh
        X0, Y0, Z0 = chain["frame"].origin
        doc.story += [doc.panel(f"Origem — média geocêntrica dos {len(chain['refs'])} pontos", [
            ("text", [f"X0 = {_ng(X0)} m  ·  Y0 = {_ng(Y0)} m  ·  Z0 = {_ng(Z0)} m",
                      f"φ0 = {_dms(o[1], 'N', 'S')}  ·  λ0 = {_dms(o[0], 'E', 'W')}  ·  h0 = {_m(o[2])} m"]),
        ], flowable=True), doc.data_table(["Ponto", "e (m)", "n (m)", "u (m)"],
                                          [[r["name"], _n(l[0], 4), _n(l[1], 4), _n(l[2], 4)] for r, l in zip(chain["refs"], chain["local"])],
                                          [1, 1, 1, 1], flowable=True), Spacer(1, 6)]

        if chain["obs_rows"]:
            doc.subsection("Observações de campo")
            if res["method"] == "PT5":
                doc.data_table(["Estação", "Ré", "Distância (m)", "σ (m)", "Ângulo α", "Azimute", "σ direção"],
                               chain["obs_rows"], [70, 70, 70, 55, 75, 80, 73])
            else:
                doc.data_table(["Ponto 1", "Ponto 2", "d₁ (m)", "σ d₁", "d₂ (m)", "σ d₂", "Ângulo"],
                               chain["obs_rows"], [70, 70, 70, 55, 70, 55, 103])
        sk = _sketch(chain)
        if sk is not None:
            doc.story += [CondPageBreak(80 * mm + 60), doc.sub_heading("Croqui esquemático")]
            doc.para("Pontos P de estação (linha contínua), linhas de medição (pontilhado) e vértices determinados "
                     "(linha tracejada), no plano do SGL (eixo n para o Norte), sem escala.")
            doc.story += [Spacer(1, 4), sk, Spacer(1, 6)]
        boxes = chain["boxes"]
        if boxes:
            doc.story.append(KeepTogether([CondPageBreak(60), doc.sub_heading("Cálculo dos vértices"), boxes[0]]))
            for b in boxes[1:]:
                doc.story += [Spacer(1, 4.5), KeepTogether([b])]
            doc.gap(3)

    # 4 Quadro-resumo
    doc.section("Quadro-resumo dos vértices", min_space=60 + 14 * (len(summary) + 1))
    doc.data_table(["Vértice", "Mét.", "Estação", "E (m)", "N (m)", "h (m)", "σE", "σN", "σh", "σP", "Situação"], summary,
                   [74, 28, 40, 66, 66, 42, 32, 32, 32, 32, 49.3])
    doc.note("Coordenadas UTM e altitudes em metros, SIRGAS 2000. A coluna Situação indica se o recálculo coincide (até 1 mm) "
             "com o valor gravado na peça e levado à ODS do SIGEF.")

    # 5 Referências
    doc.section("Referências normativas", min_space=200)
    doc.para("<b>INCRA.</b> Manual Técnico para Georreferenciamento de Imóveis Rurais, 2ª ed.: "
             + ("3.2.6 (irradiação); " if "PT5" in methods else "") + ("3.2.7 (interseção linear); " if "PT6" in methods else "")
             + "Tabela 7 (métodos e tipos de vértice); 3.8 b, 3.8.1 e 3.8.2 (Sistema Geodésico Local).", raw=True)
    doc.para("<b>INCRA.</b> Norma Técnica para Georreferenciamento de Imóveis Rurais, 3ª ed.: 2.8 (propagação), 4.3 "
             "(σP = √(σφ² + σλ²)) e 4.4 (limites de 0,50, 3,00 e 7,50 m).", raw=True)
    doc.para(f"O enquadramento dos vértices no código de posicionamento {method_label} e a fidelidade das observações de "
             "campo são de responsabilidade do profissional que subscreve esta memória. A certificação do imóvel compete "
             "ao INCRA, por meio do SIGEF.")
    doc.signature(str(prof.get("full_name") or "Responsável técnico"), [
        " — ".join(x for x in [str(prof.get("profession") or ""), _crea(prof)] if x),
        " · ".join(x for x in [f"Credenciado INCRA {prof['incra_code']}" if prof.get("incra_code") else "",
                               f"ART {prof['art']}" if prof.get("art") else ""] if x),
    ])
    return doc.build()

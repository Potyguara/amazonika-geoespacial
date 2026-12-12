"""Relatório de campo: todos os vértices alterados na peça para retirar sobreposições.

Reúne, numa lista só, o que o credenciado precisa fazer em campo depois dos ajustes:
- vértices adotados de parcela certificada na própria peça (conferir o marco do vizinho);
- V da paralela (PA1) afastados da divisa (conferir a distância do P até a divisa);
- vértices movidos, criados (recorte) e retirados pelo plano de ajustes;
- vértices adotados de vizinho pelo plano.

As coordenadas "depois" são as que vão para a ODS simulada; os códigos dos vértices novos
saem da mesma rotina do plano (apply_plan), então batem com a ODS simulada.
Documento interno de campo: não faz parte do processo SIGEF nem da memória de cálculo.
"""
from __future__ import annotations

import csv
import io
import math
from datetime import datetime, timedelta, timezone

from pyproj import Transformer
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, String
from reportlab.lib import colors
from reportlab.lib.units import mm

from app.services.adjustment_plan import apply_plan

KIND_LABEL = {
    "ADOTADO_PECA": "Adotado de parcela certificada",
    "ADOTADO_PLANO": "Adotar vértice do vizinho",
    "CERT_INCLUIDO": "Vértice certificado incluído",
    "MOVIDO": "Relocar",
    "NOVO": "Implantar marco novo",
    "RETIRADO": "Retirado da parcela",
    "V_AFASTADO": "V da paralela afastado",
}
KIND_ORDER = ["NOVO", "MOVIDO", "ADOTADO_PECA", "CERT_INCLUIDO", "ADOTADO_PLANO", "V_AFASTADO", "RETIRADO"]
KIND_COLOR = {
    "NOVO": colors.HexColor("#0b6e2e"), "MOVIDO": colors.HexColor("#0b5cad"),
    "ADOTADO_PECA": colors.HexColor("#7a3fb0"), "ADOTADO_PLANO": colors.HexColor("#7a3fb0"),
    "CERT_INCLUIDO": colors.HexColor("#7a3fb0"),
    "V_AFASTADO": colors.HexColor("#b26a00"), "RETIRADO": colors.HexColor("#9a2a22"),
}


def _code(v: dict) -> str:
    return str(v.get("sigef_vertex_code") or v.get("name") or "")


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ll(obj) -> tuple[float, float] | None:
    if not isinstance(obj, dict):
        return None
    lon, lat = _f(obj.get("longitude")), _f(obj.get("latitude"))
    return (lon, lat) if lon is not None and lat is not None else None


def _utm_epsg(lon: float, lat: float) -> tuple[int, str]:
    zone = int((lon + 180) // 6) + 1
    if lat < 0:
        return 31960 + zone, f"{zone}S"
    return 31954 + zone, f"{zone}N"


def _n(x, nd: int = 3) -> str:
    if x is None:
        return "—"
    return f"{float(x):.{nd}f}".replace(".", ",")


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


def _dms(value: float, pos: str, neg: str) -> str:
    hemi = pos if value >= 0 else neg
    v = abs(value)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60, 4)
    if s >= 60:
        s, m = s - 60, m + 1
    if m >= 60:
        m, d = m - 60, d + 1
    return f"{d:02d}°{m:02d}'{s:07.4f}\" {hemi}".replace(".", ",")


def collect_changes(parcels: list[dict], plan: dict | None, support_points: dict | None = None) -> dict:
    """Lista de alterações, na ordem de percurso de cada parcela, com coordenadas antes/depois."""
    support_points = support_points or {}
    vertices = [v for p in parcels for v in p.get("vertices") or []]
    if not vertices:
        raise ValueError("A peça não tem vértices.")
    first = next((_ll(v) for v in vertices if _ll(v)), None)
    if not first:
        raise ValueError("Vértices sem coordenadas.")
    epsg, zone = _utm_epsg(*first)
    to_utm = Transformer.from_crs(4326, epsg, always_xy=True)

    def utm(ll):
        if not ll:
            return None
        e, n = to_utm.transform(ll[0], ll[1])
        return {"longitude": ll[0], "latitude": ll[1], "easting_m": e, "northing_m": n}

    items: list[dict] = []

    def add(kind, code, parcel, before, after, **extra):
        b, a = utm(before), utm(after)
        item = {"kind": kind, "code": code, "parcel": parcel, "before": b, "after": a, **extra}
        if b and a:
            de, dn = a["easting_m"] - b["easting_m"], a["northing_m"] - b["northing_m"]
            item["displacement_m"] = math.hypot(de, dn)
            item["azimuth"] = _az(de, dn) if item["displacement_m"] >= 0.0005 else "—"
        items.append(item)

    # 1) Alterações já gravadas na própria peça.
    for parcel in parcels:
        number = str(parcel.get("number") or "")
        for v in parcel.get("vertices") or []:
            code = _code(v)
            adopted = v.get("adopted_from_certified")
            if isinstance(adopted, dict) and adopted.get("inserted"):
                add("CERT_INCLUIDO", code, number, None, _ll(v), neighbor_code=str(adopted.get("neighbor_code") or code),
                    height_m=_f(v.get("ellipsoidal_height_m")))
            elif isinstance(adopted, dict):
                add("ADOTADO_PECA", code, number, _ll(adopted.get("original")), _ll(v),
                    original_code=str(adopted.get("original_code") or ""),
                    neighbor_code=str(adopted.get("neighbor_code") or code),
                    tolerance_m=_f(adopted.get("tolerance_m")), height_m=_f(v.get("ellipsoidal_height_m")))
            for old in (adopted or {}).get("replaced") or [] if isinstance(adopted, dict) else []:
                if isinstance(old, dict) and not str(old.get("code") or "").startswith("NOVO:"):
                    add("RETIRADO", str(old.get("code") or "?"), number, _ll(old), None, certified_line=True)
            calc = v.get("derived_calculation")
            if isinstance(calc, dict) and calc.get("operation") in ("OFFSET_POLYLINE", "RADIATION", "LINEAR_INTERSECTION"):
                support = str(((calc.get("vertex") or {}).get("support_point")) or "")
                adjs = [a for a in calc.get("offset_adjustments") or []
                        if isinstance(a, dict) and str(a.get("point") or "") == support
                        and (not a.get("vertex") or str(a.get("vertex")) in (code, str(v.get("name") or "")))]
                if support and adjs:
                    first_adj, last_adj = adjs[0], adjs[-1]
                    add("V_AFASTADO", code, number, _ll(first_adj.get("v_from")), _ll(v),
                        support=support, support_ll=utm(_ll(support_points.get(support))),
                        offset_from=_f(first_adj.get("from")), offset_to=_f(last_adj.get("to")),
                        height_m=_f(v.get("ellipsoidal_height_m")))

    # 2) Plano de ajustes (ainda não gravado nas coordenadas da peça).
    plan = plan or {}
    moves = {str(k): val for k, val in (plan.get("moves") or {}).items()}
    inserts = {str(k): val for k, val in (plan.get("inserts") or {}).items() if val}
    removed = {str(c) for c in plan.get("removed") or []}
    adopted_codes = {str(k): str(val or "").strip().upper() for k, val in (plan.get("adopted_codes") or {}).items()}
    if moves or inserts or removed:
        corrected, summary = apply_plan(parcels, plan)
        by_code = {_code(v): (str(p.get("number") or ""), v) for p in parcels for v in p.get("vertices") or []}
        for code, target in moves.items():
            number, v = by_code[code]
            after = (float(target[0]), float(target[1]))
            if adopted_codes.get(code):
                add("ADOTADO_PLANO", code, number, _ll(v), after, neighbor_code=adopted_codes[code],
                    height_m=_f(v.get("ellipsoidal_height_m")))
            else:
                add("MOVIDO", code, number, _ll(v), after, height_m=_f(v.get("ellipsoidal_height_m")))
        new_codes = {n["vertex"] for n in summary["inserted"]}
        for parcel in corrected:
            ring = parcel.get("vertices") or []
            for i, v in enumerate(ring):
                if _code(v) in new_codes:
                    add("NOVO", _code(v), str(parcel.get("number") or ""), None, _ll(v),
                        between=(_code(ring[i - 1]), _code(ring[(i + 1) % len(ring)])),
                        height_m=_f(v.get("ellipsoidal_height_m")))
        for code in sorted(removed):
            number, v = by_code[code]
            add("RETIRADO", code, number, _ll(v), None)
        rings = [[(float(v["longitude"]), float(v["latitude"])) for v in p.get("vertices") or []] for p in corrected]
    else:
        rings = [[_ll(v) for v in p.get("vertices") or [] if _ll(v)] for p in parcels]
    items.sort(key=lambda it: (KIND_ORDER.index(it["kind"]), it["parcel"], it["code"]))
    return {"zone": zone, "epsg": epsg, "items": items,
            "rings": [[utm(ll) for ll in ring] for ring in rings]}


def field_action(item: dict) -> str:
    k = item["kind"]
    if k == "NOVO":
        a, b = item.get("between") or ("?", "?")
        return f"Implantar marco novo entre {a} e {b} e medir com GNSS."
    if k == "MOVIDO":
        return "Relocar o marco para a coordenada indicada e medir de novo com GNSS."
    if k == "ADOTADO_PECA":
        return (f"Localizar o marco {item.get('neighbor_code')} da parcela certificada vizinha e conferir a "
                f"concordância (MTGIR 2.3.1). O vértice {item.get('original_code') or '—'} deixa de existir nessa posição.")
    if k == "ADOTADO_PLANO":
        return (f"Localizar o marco {item.get('neighbor_code')} do vizinho, conferir a concordância e "
                f"adotar o código dele no lugar de {item['code']}.")
    if k == "V_AFASTADO":
        txt = (f"Afastamento proposto de {item.get('support')} até a divisa: {_n(item.get('offset_to'))} m"
               + (f" (antes {_n(item.get('offset_from'))} m)" if item.get("offset_from") is not None else "")
               + ". Em limite natural (margem), o vértice tem de estar na margem real: medir em campo, de "
               f"{item.get('support')} até a margem, distância e direção (PT5 Irradiação) ou ocupar a margem com GNSS. "
               "Se a margem estiver mais longe que o proposto, encurtar o afastamento não resolve: a sobreposição "
               "com o vizinho continua e deve ser tratada com ele.")
        return txt
    if k == "CERT_INCLUIDO":
        if "-V-" in str(item.get("neighbor_code") or ""):
            return (f"Vértice virtual {item.get('neighbor_code')} da parcela certificada vizinha (sem marco): só assumir "
                    "código e coordenada para seguir a divisa dela. Nada a localizar nem rastrear em campo (MTGIR 2.3.1).")
        return (f"Vértice {item.get('neighbor_code')} da parcela certificada vizinha, incluído para seguir a divisa dela: "
                "localizar o marco e conferir a concordância (MTGIR 2.3.1). Não precisa ser rastreado.")
    if item.get("certified_line"):
        return "Saiu da parcela: a divisa passa a seguir os vértices da parcela certificada. Não precisa ser ocupado."
    return "Deixa de ser vértice da parcela: não precisa ser ocupado."


def build_csv(changes: dict) -> bytes:
    """Pontos para implantar/conferir no coletor: Nome,N,E,h,Código (decimal com ponto)."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Nome", "N", "E", "h", "Codigo", "Latitude", "Longitude", "Acao"])
    seen = set()
    for it in changes["items"]:
        a = it.get("after")
        if a:
            name = it.get("neighbor_code") if it["kind"] in ("ADOTADO_PECA", "ADOTADO_PLANO", "CERT_INCLUIDO") else it["code"]
            w.writerow([name, f"{a['northing_m']:.3f}", f"{a['easting_m']:.3f}",
                        "" if it.get("height_m") is None else f"{it['height_m']:.3f}", it["kind"],
                        f"{a['latitude']:.9f}", f"{a['longitude']:.9f}", field_action(it)])
        sp = it.get("support_ll")
        if sp and it.get("support") not in seen:
            seen.add(it.get("support"))
            w.writerow([it["support"], f"{sp['northing_m']:.3f}", f"{sp['easting_m']:.3f}", "", "P_APOIO",
                        f"{sp['latitude']:.9f}", f"{sp['longitude']:.9f}", "Ponto de apoio da paralela"])
    return ("﻿" + out.getvalue()).encode("utf-8")


def _sketch(changes: dict, width: float, height: float = 95 * mm) -> Drawing | None:
    pts = [p for ring in changes["rings"] for p in ring if p]
    for it in changes["items"]:
        pts += [p for p in (it.get("before"), it.get("after")) if p]
    if len(pts) < 2:
        return None
    es, ns = [p["easting_m"] for p in pts], [p["northing_m"] for p in pts]
    span = max(max(es) - min(es), max(ns) - min(ns), 1.0)
    pad = 10
    k = min((width - 2 * pad) / span, (height - 2 * pad) / span)
    cx, cy = (max(es) + min(es)) / 2, (max(ns) + min(ns)) / 2

    def xy(p):
        return width / 2 + (p["easting_m"] - cx) * k, height / 2 + (p["northing_m"] - cy) * k

    d = Drawing(width, height)
    placed: list[tuple[float, float, float, float]] = []
    for ring in changes["rings"]:
        coords = [c for p in ring if p for c in xy(p)]
        if len(coords) >= 6:
            d.add(PolyLine(coords + coords[:2], strokeColor=colors.HexColor("#333333"), strokeWidth=0.8))
    for it in changes["items"]:
        col = KIND_COLOR[it["kind"]]
        b, a = it.get("before"), it.get("after")
        if b and a:
            d.add(Line(*xy(b), *xy(a), strokeColor=col, strokeWidth=0.6, strokeDashArray=[2, 1.5]))
        if b:
            x, y = xy(b)
            d.add(Circle(x, y, 1.8, fillColor=colors.white, strokeColor=col, strokeWidth=0.6))
        if a:
            x, y = xy(a)
            d.add(Circle(x, y, 2.2, fillColor=col, strokeColor=col))
        label_at = a or b
        if label_at:
            x, y = xy(label_at)
            label = str(it.get("neighbor_code") if it["kind"] in ("ADOTADO_PECA", "ADOTADO_PLANO", "CERT_INCLUIDO") else it["code"])
            # Rótulos de vértices próximos não podem se sobrepor: desce o rótulo até achar espaço, com linha de chamada.
            lw, lh = 5.5 * 0.55 * len(label), 6.5
            lx, ly = x + 3, y + 3
            for _ in range(40):
                if not any(lx < bx + bw and bx < lx + lw and ly < by + bh and by < ly + lh for bx, by, bw, bh in placed):
                    break
                ly -= lh
            placed.append((lx, ly, lw, lh))
            if abs(ly - (y + 3)) > 0.1:
                d.add(Line(x, y, lx, ly + 2, strokeColor=col, strokeWidth=0.3))
            d.add(String(lx, ly, label, fontSize=5.5, fillColor=col))
    return d


def build_field_report(title: str, piece_id: str, snapshot: dict, changes: dict, plan_ready: bool | None) -> bytes:
    from app.services import technical_report_style as ts

    items = changes["items"]
    if not items:
        raise ValueError("Nenhum vértice foi alterado nesta peça.")
    emitted = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3)))
    data = snapshot.get("data") or {}
    rt = snapshot.get("professional") or {}
    name_ = str(data.get("title") or snapshot.get("project_name") or title or "Imóvel")
    ref = f"CAMPO-{emitted:%Y%m%d}-{str(piece_id).replace('-', '')[:8].upper()}"
    doc = ts.TechnicalReport(
        doc_type="Relatório de campo — uso interno",
        title="Vértices alterados para retirar sobreposições",
        subtitle=name_,
        running_title=f"Relatório de campo · {name_}",
        reference=ref,
        issued=emitted.strftime("%d/%m/%Y %H:%M"),
        rt=rt,
        pdf_title=f"Relatório de campo · {name_}",
    )
    doc.para("Lista de todos os vértices criados, movidos, adotados de parcelas certificadas, afastados ou retirados "
             "na análise de sobreposição. Serve para o credenciado implantar, relocar e conferir os marcos em campo. "
             "Coordenadas em SIRGAS 2000, UTM fuso " + changes["zone"] + ". Documento interno: não faz parte do "
             "processo SIGEF.")
    if plan_ready is False:
        doc.note("Atenção", "A última conferência do plano de ajustes ainda tinha sobreposição pendente. "
                            "Confira a análise antes de ir a campo.", flag=True)

    doc.section("Resumo")
    counts = {k: sum(1 for it in items if it["kind"] == k) for k in KIND_ORDER}
    doc.table([["Alteração", "Vértices"]] + [[KIND_LABEL[k], str(n)] for k, n in counts.items() if n]
              + [["Total", str(len(items))]], [110 * mm, 30 * mm])
    sketch = _sketch(changes, ts.CONTENT_W)
    if sketch:
        doc.story.append(sketch)
        doc.small_text("Croqui sem escala. Círculo vazio = posição atual; círculo cheio = posição nova; "
                       "linha tracejada = deslocamento. Contorno = parcela com os ajustes.")

    doc.section("Coordenadas para campo")
    rows = [["Vértice", "Alteração", "E novo (m)", "N novo (m)", "Desloc. (m)", "Azimute", "Antes (E / N)"]]
    for it in items:
        a, b = it.get("after"), it.get("before")
        name = it["code"]
        if it["kind"] in ("ADOTADO_PECA", "ADOTADO_PLANO", "CERT_INCLUIDO"):
            name = (f"{it.get('neighbor_code')} (era {it.get('original_code') or it['code']})"
                    if it["kind"] != "CERT_INCLUIDO" else str(it.get("neighbor_code")))
        rows.append([name, KIND_LABEL[it["kind"]],
                     _n(a["easting_m"]) if a else "—", _n(a["northing_m"]) if a else "—",
                     _n(it.get("displacement_m")), it.get("azimuth") or "—",
                     f"{_n(b['easting_m'])} / {_n(b['northing_m'])}" if b else "—"])
    doc.table(rows, [38 * mm, 30 * mm, 22 * mm, 24 * mm, 16 * mm, 18 * mm, 34 * mm])
    doc.small_text("Deslocamento e azimute (de quadrícula) da posição atual até a nova. "
                   "O arquivo CSV com os mesmos pontos pode ser importado no coletor.")

    doc.section("O que fazer em cada vértice")
    for it in items:
        a, b = it.get("after"), it.get("before")
        title_ = it.get("neighbor_code") if it["kind"] in ("ADOTADO_PECA", "ADOTADO_PLANO", "CERT_INCLUIDO") else it["code"]
        doc.subsection(f"{title_} — {KIND_LABEL[it['kind']]}")
        kv = [("Em campo", field_action(it)), ("Parcela", it.get("parcel") or "—")]
        if a:
            kv.append(("Posição nova", f"E {_n(a['easting_m'])}  N {_n(a['northing_m'])}  ·  "
                                       f"{_dms(a['latitude'], 'N', 'S')}  {_dms(a['longitude'], 'E', 'W')}"))
        if b:
            kv.append(("Posição atual" if a else "Posição", f"E {_n(b['easting_m'])}  N {_n(b['northing_m'])}"))
        if it.get("displacement_m") is not None:
            kv.append(("Deslocamento", f"{_n(it['displacement_m'])} m, azimute {it.get('azimuth')}"))
        if it.get("tolerance_m") is not None:
            kv.append(("Tolerância de concordância", f"{_n(it['tolerance_m'])} m"))
        if it.get("support_ll"):
            sp = it["support_ll"]
            kv.append((f"Ponto de apoio {it.get('support')}", f"E {_n(sp['easting_m'])}  N {_n(sp['northing_m'])}"))
        if it.get("height_m") is not None:
            kv.append(("h (elipsoidal)", f"{_n(it['height_m'])} m"))
        doc.kv(kv)
    # Rodapé conforme o que de fato precisa de campo (Plinio, 11/12/2026: a frase genérica confundia).
    measure = [it["code"] for it in items if it["kind"] in ("NOVO", "MOVIDO")]
    cert = [str(it.get("neighbor_code") or it["code"]) for it in items
            if it["kind"] in ("ADOTADO_PECA", "CERT_INCLUIDO", "ADOTADO_PLANO")]
    check = [c for c in cert if "-V-" not in c]
    assume = [c for c in cert if "-V-" in c]
    virtual = [it["code"] for it in items if it["kind"] == "V_AFASTADO"]
    doc.section("Resumo do trabalho de campo")
    if measure:
        doc.para("<b>Implantar/relocar e medir com GNSS:</b> " + ", ".join(measure)
                 + ". Depois importe a nova medição na peça.", raw=True)
    if check:
        doc.para("<b>Só localizar e conferir a concordância (sem rastreio, MTGIR 2.3.1):</b> " + ", ".join(check) + ".", raw=True)
    if assume:
        doc.para("<b>Vértices virtuais da certificada (sem marco): só assumir código e coordenada:</b> "
                 + ", ".join(assume) + ".", raw=True)
    if virtual:
        doc.para("<b>V da paralela afastados:</b> " + ", ".join(virtual) + ". Medir em campo, de cada ponto de apoio até "
                 "a margem, distância e direção (PT5 Irradiação) ou ocupar a margem com GNSS, e refazer a cadeia com os "
                 "valores medidos: a paralela PA1 exige afastamento único (MTGIR 3.3.1) e, em limite natural, o vértice "
                 "fica na margem real, não numa distância escolhida para caber.", raw=True)
    if not measure:
        doc.para("Nenhum marco precisa ser implantado ou medido de novo.")
    doc.para("Concluído o campo, gere a ODS final.")
    return doc.build()

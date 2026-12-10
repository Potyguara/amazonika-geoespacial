"""Vértices V por geometria analítica (PA1 paralela, PA2 interseção de retas).

Base normativa (INCRA):
- MTGIR 2ª ed., 3.8 b: na geometria analítica as coordenadas de referência
  obtidas por GNSS são convertidas para o Sistema Geodésico Local (SGL), com
  origem na média das coordenadas geocêntricas dos vértices de referência; o
  cálculo é feito nessas coordenadas locais e o resultado volta para
  geocêntricas/geodésicas pela mesma origem (3.8.1 e 3.8.2).
- MTGIR 2ª ed., 3.3 e 3.3.2: cada vértice obtido por geometria analítica deve
  receber altitude; na impossibilidade de obtê-la, atribui-se a altitude média
  dos vértices utilizados como referência (ou a extraída de modelo de terreno).
- NTGIR 3ª ed., 2.8 / MTGIR 1.2.8: precisão posicional absoluta com propagação
  das covariâncias a partir dos vértices de referência; 4.3 / 1.4.3:
  σP = √(σφ² + σλ²), sem σh; 4.4 / 1.4.4: limites 0,50 / 3,00 / 7,50 m.

A precisão horizontal é propagada em primeira ordem a partir dos desvios-padrão
e/n de cada vértice de referência e do desvio-padrão do afastamento, supondo
observações não correlacionadas. O σh do V é o da média adotada:
σh = √(Σσh²)/n. O resultado é pré-cálculo para revisão do responsável técnico.
"""
from __future__ import annotations

import math

from pyproj import Transformer

MIN_ANGLE_DEG = 5.0
MAX_EXTRAPOLATION = 100.0
PRECISION_LIMITS_M = {"ARTIFICIAL": 0.50, "NATURAL": 3.00, "INACCESSIBLE": 7.50}
FRAME = "SGL_GRS80"
NORMATIVE_BASIS = [
    "MTGIR 2ª ed., 3.8 b: cálculo em coordenadas cartesianas locais (SGL), origem na média geocêntrica dos vértices de referência.",
    "MTGIR 2ª ed., 3.8.1 e 3.8.2: conversões geocêntricas ↔ locais.",
    "MTGIR 2ª ed., 3.3 e 3.3.2: altitude do V = média das altitudes dos vértices de referência, quando não obtida de outra forma.",
    "NTGIR 3ª ed., 2.8 e 4.3: precisão posicional absoluta por propagação de covariâncias; σP = √(σφ²+σλ²).",
]

_TO_XYZ = Transformer.from_crs("EPSG:4989", "EPSG:4988", always_xy=True)
_TO_LLH = Transformer.from_crs("EPSG:4988", "EPSG:4989", always_xy=True)


def _finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values)


def _epsg(zone: int | None, hemisphere: str | None) -> int:
    if not isinstance(zone, int) or hemisphere not in ("N", "S"):
        raise ValueError("Informe zona UTM e hemisfério do SIRGAS2000.")
    if hemisphere == "N" and 18 <= zone <= 22:
        return 31954 + zone
    if hemisphere == "S" and 18 <= zone <= 25:
        return 31960 + zone
    raise ValueError("Zona/hemisfério fora da faixa SIRGAS2000 suportada.")


def _num(p: dict, *keys: str) -> float | None:
    for key in keys:
        value = p.get(key)
        if value is None or value == "":
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return None


def _sigma(p: dict, *keys: str) -> float | None:
    value = _num(p, *keys)
    return value if value is not None and value >= 0 else None


class LocalFrame:
    """Sistema Geodésico Local com origem na média geocêntrica dos pontos."""

    def __init__(self, llh: list[tuple[float, float, float]]):
        xyz = [_TO_XYZ.transform(lon, lat, h, errcheck=True) for lon, lat, h in llh]
        self.origin = tuple(math.fsum(p[k] for p in xyz) / len(xyz) for k in range(3))
        lon0, lat0, h0 = _TO_LLH.transform(*self.origin, errcheck=True)
        self.origin_llh = (lon0, lat0, h0)
        l, p = math.radians(lon0), math.radians(lat0)
        self.rot = (
            (-math.sin(l), math.cos(l), 0.0),
            (-math.sin(p) * math.cos(l), -math.sin(p) * math.sin(l), math.cos(p)),
            (math.cos(p) * math.cos(l), math.cos(p) * math.sin(l), math.sin(p)),
        )

    def to_local(self, lon: float, lat: float, h: float) -> tuple[float, float, float]:
        X, Y, Z = _TO_XYZ.transform(lon, lat, h, errcheck=True)
        d = (X - self.origin[0], Y - self.origin[1], Z - self.origin[2])
        return tuple(sum(r[k] * d[k] for k in range(3)) for r in self.rot)  # type: ignore[return-value]

    def to_geodetic(self, e: float, n: float, u: float) -> tuple[float, float, float]:
        local = (e, n, u)
        X = [self.origin[k] + sum(self.rot[i][k] * local[i] for i in range(3)) for k in range(3)]
        return _TO_LLH.transform(*X, errcheck=True)

    def geodetic_at_height(self, e: float, n: float, h: float) -> tuple[float, float]:
        """Latitude/longitude do ponto (e, n) do plano local na altitude h."""
        u = h - self.origin_llh[2]
        for _ in range(4):
            lon, lat, hh = self.to_geodetic(e, n, u)
            u += h - hh
        lon, lat, _ = self.to_geodetic(e, n, u)
        return lon, lat


def _reference_points(points: list[dict], label: str, *, utm_zone, hemisphere, sirgas2000_confirmed) -> list[dict]:
    if not sirgas2000_confirmed:
        raise ValueError(
            "Confirme que os pontos estão em SIRGAS2000: o cálculo é feito no SGL (MTGIR 3.8 b) a partir das coordenadas geodésicas."
        )
    utm = None
    out = []
    for i, p in enumerate(points, start=1):
        if not isinstance(p, dict):
            raise ValueError(f"{label}: ponto {i} inválido.")
        name = str(p.get("name") or "").strip()
        if not name:
            raise ValueError(f"{label}: ponto sem identificação.")
        lat, lon = _num(p, "latitude"), _num(p, "longitude")
        if lat is None or lon is None:
            e, n = _num(p, "easting_m"), _num(p, "northing_m")
            if e is None or n is None:
                raise ValueError(f"{label}: informe as coordenadas do ponto {name}.")
            if utm is None:
                utm = Transformer.from_crs(f"EPSG:{_epsg(utm_zone, hemisphere)}", "EPSG:4674", always_xy=True)
            lon, lat = utm.transform(e, n)
        if not (-90 < lat < 90 and -180 <= lon <= 180):
            raise ValueError(f"{label}: coordenadas geodésicas inválidas em {name}.")
        h = _num(p, "ellipsoidal_height_m", "height_m")
        if h is None:
            raise ValueError(
                f"{label}: o ponto {name} não tem altitude elipsoidal h; ela é necessária para o cálculo no SGL (MTGIR 3.8 b) e para a altitude do V (MTGIR 3.3)."
            )
        out.append({
            "name": name, "lon": lon, "lat": lat, "h": h,
            "sigma_e": _sigma(p, "sigma_e_m", "sigma_lon_m"),
            "sigma_n": _sigma(p, "sigma_n_m", "sigma_lat_m"),
            "sigma_h": _sigma(p, "sigma_h_m", "sigma_u_m"),
        })
    return out


def _mean_height(refs: list[dict]) -> tuple[float, float | None]:
    h = math.fsum(r["h"] for r in refs) / len(refs)
    if any(r["sigma_h"] is None for r in refs):
        return h, None
    return h, math.sqrt(math.fsum(r["sigma_h"] ** 2 for r in refs)) / len(refs)


def _output_coords(frame: LocalFrame, e: float, n: float, h: float, utm) -> dict:
    lon, lat = frame.geodetic_at_height(e, n, h)
    out = {"longitude": lon, "latitude": lat, "local_e_m": round(e, 4), "local_n_m": round(n, 4)}
    if utm is not None:
        E, N = utm.transform(lon, lat)
        out.update(easting_m=round(E, 4), northing_m=round(N, 4))
    else:
        out.update(easting_m=None, northing_m=None)
    return out


def _utm_forward(utm_zone, hemisphere):
    try:
        return Transformer.from_crs("EPSG:4674", f"EPSG:{_epsg(utm_zone, hemisphere)}", always_xy=True)
    except ValueError:
        return None


def _frame_info(frame: LocalFrame) -> dict:
    lon, lat, h = frame.origin_llh
    return {"frame": FRAME, "origin_latitude": lat, "origin_longitude": lon, "origin_height_m": round(h, 4)}


# ---------------------------------------------------------------------------
# PA2 – interseção de duas retas (paralelas ou não aos alinhamentos medidos)
# ---------------------------------------------------------------------------

def _offset_line(ax, ay, bx, by, offset, side):
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < 0.01:
        raise ValueError("Alinhamento com comprimento nulo.")
    sign = 1.0 if side == "LEFT" else -1.0
    nx, ny = -sign * dy / length, sign * dx / length
    return ax + nx * offset, ay + ny * offset, dx, dy


def _margin_line(ax, ay, bx, by, da, db, side, mode, aza=0.0, azb=0.0):
    """Reta deslocada a partir de dois pontos medidos, cada um com seu afastamento.

    PERPENDICULAR: da e db são as menores distâncias (perpendiculares) de A e de
    B até a reta procurada, do mesmo lado; a reta é a tangente comum externa aos
    círculos de raio da e db. Com da = db ela é a paralela a A–B.
    AZIMUTH: cada ponto da reta é A + da·(sen az, cos az), com azimute geodésico
    medido em campo (o eixo n do SGL aponta para o norte geodésico).
    Devolve um ponto da reta e sua direção.
    """
    if mode == "AZIMUTH":
        fax, fay = ax + da * math.sin(aza), ay + da * math.cos(aza)
        fbx, fby = bx + db * math.sin(azb), by + db * math.cos(azb)
        if math.hypot(fbx - fax, fby - fay) < 0.01:
            raise ValueError("Os dois pontos deslocados coincidem: confira afastamentos e azimutes.")
        return fax, fay, fbx - fax, fby - fay
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < 0.01:
        raise ValueError("Alinhamento com comprimento nulo.")
    ux, uy = dx / length, dy / length
    sign = 1.0 if side == "LEFT" else -1.0
    px, py = -sign * uy, sign * ux
    k = (da - db) / length
    if abs(k) >= 0.99:
        raise ValueError("A diferença entre os afastamentos dos dois pontos é quase igual à distância entre eles: reta indefinida.")
    c = math.sqrt(1 - k * k)
    mx, my = k * ux + c * px, k * uy + c * py
    return ax + da * mx, ay + da * my, (c * ux - k * px) * length, (c * uy - k * py) * length


def _solve(values: list[float], sides, modes=("PERPENDICULAR", "PERPENDICULAR")):
    """values = [A1, B1, A2, B2 (e, n)] + [dA1, dB1, dA2, dB2] + [azA1, azB1, azA2, azB2] (rad)."""
    if len(values) == 10:  # formato antigo: um afastamento por reta
        values = values[:8] + [values[8], values[8], values[9], values[9]] + [0.0] * 4
    ax, ay, bx, by, cx, cy, dx_, dy_, da1, db1, da2, db2, za1, zb1, za2, zb2 = values
    p1x, p1y, ux, uy = _margin_line(ax, ay, bx, by, da1, db1, sides[0], modes[0], za1, zb1)
    p2x, p2y, vx, vy = _margin_line(cx, cy, dx_, dy_, da2, db2, sides[1], modes[1], za2, zb2)
    cross = ux * vy - uy * vx
    if cross == 0:
        raise ValueError("Retas paralelas: sem interseção.")
    wx, wy = p2x - p1x, p2y - p1y
    t = (wx * vy - wy * vx) / cross
    u = (wx * uy - wy * ux) / cross
    return p1x + t * ux, p1y + t * uy, t, u, cross, math.hypot(ux, uy), math.hypot(vx, vy)


def _nonneg(value) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _offset_sigma(line: dict, offset: float) -> float | None:
    raw = line.get("offset_sigma_m")
    if raw in (None, ""):
        return 0.0 if offset == 0 else None
    return _nonneg(raw)


def intersect_offset_lines(
    lines: list[dict], *,
    method: str,
    utm_zone: int | None = None,
    hemisphere: str | None = None,
    sirgas2000_confirmed: bool = False,
) -> dict:
    """V pela interseção de duas retas deslocadas de pontos medidos (PA2).

    Cada reta: dois pontos, lado e afastamento único (offset_m, paralela) ou um
    afastamento por ponto (point_offsets), medido como menor distância até a
    reta (direction PERPENDICULAR) ou com azimute geodésico (direction AZIMUTH).
    """
    if method not in ("PA1", "PA2"):
        raise ValueError("Código de posicionamento: informe PA1 ou PA2, conforme o enquadramento do RT.")
    if not isinstance(lines, list) or len(lines) != 2:
        raise ValueError("Informe exatamente duas retas.")
    refs: list[dict] = []
    sides: list[str] = []
    modes: list[str] = []
    dists: list[float] = []
    azs: list[float] = []
    groups: list[tuple[list[int], float | None, str]] = []  # (índices em values, σ, descrição)
    descriptions = []
    for index, line in enumerate(lines, start=1):
        label = f"Reta {index}"
        points = line.get("points") if isinstance(line, dict) else None
        if not isinstance(points, list) or len(points) != 2:
            raise ValueError(f"{label}: informe dois pontos de apoio.")
        a, b = _reference_points(points, label, utm_zone=utm_zone, hemisphere=hemisphere,
                                 sirgas2000_confirmed=sirgas2000_confirmed)
        if a["name"] == b["name"]:
            raise ValueError(f"{label}: os dois pontos devem ser distintos.")
        mode = line.get("direction") or "PERPENDICULAR"
        if mode not in ("PERPENDICULAR", "AZIMUTH"):
            raise ValueError(f"{label}: direção do afastamento inválida.")
        per_point = line.get("point_offsets")
        base_d = 8 + 2 * (index - 1)
        base_z = 12 + 2 * (index - 1)
        if per_point is not None:
            if not isinstance(per_point, list) or len(per_point) != 2 or not all(isinstance(x, dict) for x in per_point):
                raise ValueError(f"{label}: informe o afastamento de cada um dos dois pontos.")
            pair = []
            for j, (pt, po) in enumerate(zip((a, b), per_point)):
                d = _nonneg(po.get("offset_m"))
                if d is None:
                    raise ValueError(f"{label}: afastamento inválido no ponto {pt['name']}.")
                az = None
                if mode == "AZIMUTH":
                    az = _num(po, "azimuth_deg")
                    if az is None:
                        raise ValueError(f"{label}: informe o azimute geodésico do afastamento no ponto {pt['name']}.")
                d_sigma = _nonneg(po.get("offset_sigma_m"))
                if d_sigma is None and d == 0:
                    d_sigma = 0.0
                groups.append(([base_d + j], d_sigma, f"desvio-padrão do afastamento em {pt['name']}"))
                if mode == "AZIMUTH":
                    az_sigma = _nonneg(po.get("azimuth_sigma_deg"))
                    groups.append(([base_z + j], None if az_sigma is None else math.radians(az_sigma),
                                   f"desvio-padrão do azimute em {pt['name']}"))
                pair.append({"point": pt["name"], "offset_m": d, "offset_sigma_m": d_sigma,
                             "azimuth_deg": az})
                dists.append(d)
                azs.append(math.radians(az) if az is not None else 0.0)
            offset_desc = pair
        else:
            if mode == "AZIMUTH":
                raise ValueError(f"{label}: com azimute, informe o afastamento de cada ponto.")
            try:
                offset = float(line.get("offset_m", 0) or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{label}: afastamento inválido.") from exc
            if not math.isfinite(offset) or offset < 0:
                raise ValueError(f"{label}: o afastamento deve ser zero ou positivo.")
            dists += [offset, offset]
            azs += [0.0, 0.0]
            groups.append(([base_d, base_d + 1], _offset_sigma(line, offset), f"desvio-padrão do afastamento da {label}"))
            offset_desc = offset
        side = line.get("side")
        any_offset = any(x > 0 for x in dists[-2:])
        if mode == "PERPENDICULAR" and any_offset and side not in ("LEFT", "RIGHT"):
            raise ValueError(f"{label}: indique o lado do afastamento (esquerdo/direito no sentido {a['name']}→{b['name']}).")
        side = side if side in ("LEFT", "RIGHT") else "LEFT"
        refs += [a, b]
        sides.append(side)
        modes.append(mode)
        descriptions.append({"points": [a["name"], b["name"]], "direction": mode,
                             "offset_m": offset_desc if per_point is None else None,
                             "point_offsets": offset_desc if per_point is not None else None,
                             "side": side if mode == "PERPENDICULAR" and any_offset else None,
                             "offset_sigma_m": groups[-1][1] if per_point is None else None})

    frame = LocalFrame([(r["lon"], r["lat"], r["h"]) for r in refs])
    local = [frame.to_local(r["lon"], r["lat"], r["h"]) for r in refs]
    for i, d in enumerate(descriptions):
        a, b = local[2 * i], local[2 * i + 1]
        d["length_m"] = round(math.hypot(b[0] - a[0], b[1] - a[1]), 4)
    values = [c for p in local for c in p[:2]] + dists + azs
    sd, md = (sides[0], sides[1]), (modes[0], modes[1])
    x, y, t, u, cross, lu, lv = _solve(values, sd, md)
    sin_angle = abs(cross) / (lu * lv)
    if sin_angle < math.sin(math.radians(MIN_ANGLE_DEG)):
        raise ValueError(
            f"Retas quase paralelas (ângulo menor que {MIN_ANGLE_DEG:g}°): interseção mal condicionada."
        )
    if not _finite(x, y):
        raise ValueError("Interseção numericamente inválida.")
    if abs(t) > MAX_EXTRAPOLATION or abs(u) > MAX_EXTRAPOLATION:
        raise ValueError("Interseção muito distante dos pontos de apoio.")

    for i, r in enumerate(refs):
        groups.append(([2 * i], r["sigma_e"], r["name"]))
        groups.append(([2 * i + 1], r["sigma_n"], r["name"]))
    missing_what = sorted({desc for _, sg, desc in groups if sg is None})
    missing = bool(missing_what)
    sigma_e = sigma_n = sigma_hz = None
    if not missing:
        var_e = var_n = 0.0
        step = 1e-4
        for idx, sg, _ in groups:
            if not sg:
                continue
            plus = list(values); minus = list(values)
            for i in idx:
                plus[i] += step
                minus[i] -= step
            xp, yp, *_ = _solve(plus, sd, md)
            xm, ym, *_ = _solve(minus, sd, md)
            jx, jy = (xp - xm) / (2 * step), (yp - ym) / (2 * step)
            var_e += (jx * sg) ** 2
            var_n += (jy * sg) ** 2
        sigma_e, sigma_n = math.sqrt(var_e), math.sqrt(var_n)
        sigma_hz = math.sqrt(var_e + var_n)
    t_rel, u_rel = t, u

    h, sigma_h = _mean_height(refs)
    coords = _output_coords(frame, x, y, h, _utm_forward(utm_zone, hemisphere))

    warnings = [
        "Coordenada determinada por geometria analítica no SGL (MTGIR 3.8 b), sem uso de clique no mapa.",
        "Altitude elipsoidal do V = média das altitudes dos 4 vértices de referência (MTGIR 3.3.2). Se houver medição ou modelo de terreno, prefira esse valor.",
        "O enquadramento como PA1 ou PA2 é declaração do responsável técnico e deve constar do relatório técnico.",
    ]
    if any(d.get("point_offsets") for d in descriptions):
        warnings.append(
            "Afastamentos diferentes por ponto: a reta deslocada é a que fica, de cada ponto, à distância medida "
            "(menor distância, ou na direção do azimute informado); com afastamentos iguais ela é a paralela."
        )
    if "AZIMUTH" in modes:
        warnings.append("Azimutes considerados geodésicos (norte verdadeiro). Azimute magnético precisa ser corrigido da declinação antes.")
    if missing:
        warnings.append("Sigmas não propagados. Falta: " + "; ".join(missing_what) + ".")
    else:
        warnings.append("Sigmas propagados em primeira ordem supondo observações não correlacionadas entre os pontos de apoio.")
    if sigma_h is None:
        warnings.append("σh não calculado: falta desvio-padrão da altitude de algum vértice de referência.")
    if t_rel < 0 or t_rel > 1 or u_rel < 0 or u_rel > 1:
        warnings.append("A interseção extrapola pelo menos um dos segmentos medidos.")

    return {
        "status": "DRAFT_REQUIRES_TECHNICAL_REVIEW",
        "method": method,
        "operation": "OFFSET_LINES_INTERSECTION",
        "vertex_type": "V",
        **coords,
        "height_m": round(h, 4),
        "height_source": "MEAN_OF_REFERENCE_VERTICES",
        "sigma_e_m": None if sigma_e is None else round(sigma_e, 4),
        "sigma_n_m": None if sigma_n is None else round(sigma_n, 4),
        "sigma_horizontal_m": None if sigma_hz is None else round(sigma_hz, 4),
        "sigma_h_m": None if sigma_h is None else round(sigma_h, 4),
        "sigma_model": None if missing else "FIRST_ORDER_UNCORRELATED",
        "angle_deg_acute": round(math.degrees(math.asin(min(1.0, sin_angle))), 4),
        "line_parameters": {"first_t": round(t_rel, 8), "second_t": round(u_rel, 8)},
        "lines": descriptions,
        "witnesses": [r["name"] for r in refs],
        "calculation_frame": _frame_info(frame),
        "normative_basis": NORMATIVE_BASIS,
        "warnings": warnings,
        "ready_for_sigef": False,
    }


# ---------------------------------------------------------------------------
# PA1 – paralela a uma cadeia de pontos medidos (vários segmentos)
# ---------------------------------------------------------------------------

MAX_TURN_DEG = 170.0
SPIKE_TURN_DEG = 120.0


def _chain_vertices(values: list[float], n: int, sign: float, end_mode: str, start_mode: str | None = None):
    """Vértices da paralela a uma poligonal aberta de n pontos (plano do SGL).

    values = [e0, n0, ..., e(n-1), n(n-1), d] (mesmo afastamento) ou
    [..., d0, ..., d(n-1)] (afastamento medido em cada ponto). Nos pontos
    internos o vértice fica à distância d do ponto, medida perpendicularmente
    aos dois segmentos que chegam a ele (fórmula da esquadria:
    P + d·(n1+n2)/(1+n1·n2)). Nas pontas, afastamento perpendicular ao
    segmento extremo (PERPENDICULAR) ou nenhum vértice (NONE).
    Devolve (índice do apoio, e, n, deflexão, fator, índices de referência).
    """
    dvals = values[2 * n:]
    per_point = len(dvals) == n and n > 1
    pts = [(values[2 * i], values[2 * i + 1]) for i in range(n)]
    normals = []
    for i in range(n - 1):
        dx, dy = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        length = math.hypot(dx, dy)
        if length < 0.01:
            raise ValueError(f"Segmento {i + 1} com comprimento nulo.")
        normals.append((-dy / length * sign, dx / length * sign))
    start_mode = end_mode if start_mode is None else start_mode
    out = []
    if start_mode == "PERPENDICULAR":
        d = dvals[0]
        out.append((0, pts[0][0] + normals[0][0] * d, pts[0][1] + normals[0][1] * d, 0.0, 1.0, (0, 1)))
    for k in range(1, n - 1):
        d = dvals[k] if per_point else dvals[0]
        n1, n2 = normals[k - 1], normals[k]
        dot = n1[0] * n2[0] + n1[1] * n2[1]
        denom = 1.0 + dot
        turn = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
        if turn > MAX_TURN_DEG:
            raise ValueError(
                f"Mudança de direção maior que {MAX_TURN_DEG:g}° no ponto {k + 1}: paralela indefinida (retorno)."
            )
        factor = 1.0 / math.cos(math.radians(turn) / 2)
        out.append((k, pts[k][0] + d * (n1[0] + n2[0]) / denom, pts[k][1] + d * (n1[1] + n2[1]) / denom,
                    turn, factor, (k - 1, k, k + 1)))
    if end_mode == "PERPENDICULAR":
        last = n - 1
        d = dvals[last] if per_point else dvals[0]
        out.append((last, pts[last][0] + normals[-1][0] * d, pts[last][1] + normals[-1][1] * d, 0.0, 1.0,
                    (last - 1, last)))
    return out


def _ends_text(names, anchor_start, anchor_end, end_mode):
    parts = []
    if anchor_start:
        parts.append(f"{names[0]} permanece fixo e liga-se por segmento reto ao primeiro V")
    if anchor_end:
        parts.append(f"{names[-1]} permanece fixo e liga-se por segmento reto ao último V")
    free = (not anchor_start) or (not anchor_end)
    if free:
        parts.append("pontas livres: V perpendicular ao segmento extremo" if end_mode == "PERPENDICULAR"
                     else "pontas livres sem V: ligue a paralela a outra reta por interseção")
    return "Pontas: " + "; ".join(parts) + "."


def offset_polyline(
    points: list[dict], *,
    method: str,
    offset_m: float | None = None,
    side: str | None = None,
    offset_sigma_m: float | None = None,
    end_mode: str = "PERPENDICULAR",
    offset_from: str | None = None,
    offsets_m: list | None = None,
    offset_sigmas_m: list | None = None,
    anchor_start: bool = False,
    anchor_end: bool = False,
    utm_zone: int | None = None,
    hemisphere: str | None = None,
    sirgas2000_confirmed: bool = False,
    explain: bool = False,
) -> dict:
    """Vértices V de uma paralela à cadeia de pontos medidos (MTGIR 3.3.1).

    Cada ponto: name, latitude/longitude (ou E/N UTM), ellipsoidal_height_m,
    sigma_e_m, sigma_n_m e sigma_h_m. Cálculo no SGL com origem na média
    geocêntrica dos pontos da cadeia; altitude de cada V = média das altitudes
    dos vértices de referência dos segmentos que o definem (MTGIR 3.3).
    """
    if method not in ("PA1", "PA2"):
        raise ValueError("Código de posicionamento: informe PA1 ou PA2, conforme o enquadramento do RT.")
    if end_mode not in ("PERPENDICULAR", "NONE"):
        raise ValueError("Tratamento das pontas inválido.")
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError("Selecione pelo menos dois pontos P em sequência.")
    # Ponta ancorada = marco de canto (ex.: M) que permanece fixo no perímetro;
    # a paralela liga-se a ele por um segmento reto, sem V nessa ponta.
    start_mode = "NONE" if anchor_start else end_mode
    last_mode = "NONE" if anchor_end else end_mode
    if (start_mode == "NONE" or last_mode == "NONE") and len(points) < 3:
        raise ValueError("Com uma ponta ancorada ou sem vértice, a cadeia precisa de pelo menos três pontos.")
    if offset_from not in (None, "START", "END"):
        raise ValueError("Origem do afastamento inválida.")
    per_point = offsets_m is not None
    if per_point and offset_from is not None:
        raise ValueError("Afastamento por ponto não se combina com afastamento tirado do marco.")
    if per_point:
        # Afastamento medido em cada ponto (pontas ancoradas não recebem V: valor ignorado).
        if not isinstance(offsets_m, list) or len(offsets_m) != len(points):
            raise ValueError("Informe um afastamento para cada ponto da cadeia.")
        ds = []
        for i, raw in enumerate(offsets_m):
            anchored = (i == 0 and anchor_start) or (i == len(points) - 1 and anchor_end)
            try:
                value = 0.0 if anchored and raw in (None, "") else float(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Afastamento inválido no ponto {i + 1}.") from exc
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"Informe um afastamento maior ou igual a zero no ponto {i + 1}.")
            ds.append(0.0 if anchored else value)
        if not any(v > 0 for v in ds):
            raise ValueError("Todos os afastamentos são zero: não há paralela a calcular.")
        d = max(ds)
        if side not in ("LEFT", "RIGHT"):
            raise ValueError("Indique o lado da paralela (esquerdo/direito no sentido do caminhamento).")
    elif offset_from is None:
        try:
            d = float(offset_m)
        except (TypeError, ValueError) as exc:
            raise ValueError("Afastamento inválido.") from exc
        if not math.isfinite(d) or d <= 0:
            raise ValueError("Informe um afastamento maior que zero.")
        if side not in ("LEFT", "RIGHT"):
            raise ValueError("Indique o lado da paralela (esquerdo/direito no sentido do caminhamento).")
    else:
        if len(points) < 3:
            raise ValueError("Para tirar o afastamento do marco, a cadeia precisa do marco e de pelo menos dois pontos P.")
        if (offset_from == "START" and not anchor_start) or (offset_from == "END" and not anchor_end):
            raise ValueError("O afastamento só pode vir de um marco M que esteja na ponta da cadeia.")

    refs = _reference_points(points, "Cadeia", utm_zone=utm_zone, hemisphere=hemisphere,
                             sirgas2000_confirmed=sirgas2000_confirmed)
    names = [r["name"] for r in refs]
    if len(set(names)) != len(names):
        raise ValueError("A cadeia repete um ponto: cada ponto P entra uma única vez.")
    n = len(refs)
    frame = LocalFrame([(r["lon"], r["lat"], r["h"]) for r in refs])
    local = [frame.to_local(r["lon"], r["lat"], r["h"]) for r in refs]

    coords: list[float] = [c for p in local for c in p[:2]]
    mark_info = None
    if offset_from is not None:
        m_i, a_i, b_i = (0, 1, 2) if offset_from == "START" else (n - 1, n - 3, n - 2)

        def mark_offset(c: list[float]) -> float:
            # Distância perpendicular assinada do marco à reta dos dois P vizinhos
            # (positiva à esquerda no sentido da cadeia).
            ax, ay, bx, by = c[2 * a_i], c[2 * a_i + 1], c[2 * b_i], c[2 * b_i + 1]
            mx, my = c[2 * m_i], c[2 * m_i + 1]
            length = math.hypot(bx - ax, by - ay)
            if length < 0.01:
                raise ValueError("Alinhamento de referência do marco com comprimento nulo.")
            return ((mx - ax) * -(by - ay) + (my - ay) * (bx - ax)) / length

        signed = mark_offset(coords)
        if abs(signed) < 0.01:
            raise ValueError(f"O marco {names[m_i]} está sobre o alinhamento {names[a_i]}–{names[b_i]}: afastamento nulo.")
        side = "LEFT" if signed > 0 else "RIGHT"
        sd = None
        c_sigmas = [s for r in refs for s in (r["sigma_e"], r["sigma_n"])]
        if all(s is not None for s in c_sigmas):
            var = 0.0
            for j in (2 * m_i, 2 * m_i + 1, 2 * a_i, 2 * a_i + 1, 2 * b_i, 2 * b_i + 1):
                plus = list(coords); plus[j] += 1e-4
                minus = list(coords); minus[j] -= 1e-4
                var += ((mark_offset(plus) - mark_offset(minus)) / 2e-4 * c_sigmas[j]) ** 2
            sd = math.sqrt(var)
        d = abs(signed)
        mark_info = {"mark": names[m_i], "line": [names[a_i], names[b_i]], "offset_m": round(d, 4),
                     "offset_sigma_m": None if sd is None else round(sd, 4), "side": side}
    sign = 1.0 if side == "LEFT" else -1.0
    values: list[float] = coords + (ds if per_point else [d])
    od = None
    od_list: list | None = None
    if per_point:
        # σ de cada afastamento: lista por ponto ou um único valor para todos.
        raw_sig = offset_sigmas_m if isinstance(offset_sigmas_m, list) else [offset_sigma_m] * n
        if len(raw_sig) != n:
            raise ValueError("Informe o σ do afastamento de cada ponto.")
        od_list = []
        for i, raw in enumerate(raw_sig):
            anchored = (i == 0 and anchor_start) or (i == n - 1 and anchor_end)
            try:
                # Afastamento 0 = o próprio P vira vértice: não há medição de afastamento.
                v = 0.0 if anchored or ds[i] == 0 else float(raw)
            except (TypeError, ValueError):
                v = None
            od_list.append(v if v is not None and math.isfinite(v) and v >= 0 else None)
        od = None if any(v is None for v in od_list) else max(od_list)
    elif offset_from is not None:
        od = 0.0  # o afastamento é função das coordenadas: propagado pela jacobiana completa
    elif offset_sigma_m not in (None, ""):
        try:
            od = float(offset_sigma_m)
        except (TypeError, ValueError):
            od = None
        if od is not None and (not math.isfinite(od) or od < 0):
            od = None
    sigmas = [s for r in refs for s in (r["sigma_e"], r["sigma_n"])] + (od_list if per_point else [od])

    base = _chain_vertices(values, n, sign, last_mode, start_mode)

    # A paralela não pode inverter o sentido de nenhum trecho.
    for i in range(len(base) - 1):
        a, b = base[i][0], base[i + 1][0]
        ox, oy = local[b][0] - local[a][0], local[b][1] - local[a][1]
        vx, vy = base[i + 1][1] - base[i][1], base[i + 1][2] - base[i][2]
        if ox * vx + oy * vy <= 0:
            raise ValueError(
                f"O afastamento {'informado' if per_point else f'de {d:g} m'} inverte o trecho {names[a]}→{names[b]}: reduza o afastamento ou retire pontos muito próximos."
            )

    missing = any(s is None for s in sigmas)
    missing_what = [r["name"] for r in refs if r["sigma_e"] is None or r["sigma_n"] is None]
    if od is None:
        missing_what.append("desvio-padrão do afastamento"
                            + (" em " + ", ".join(names[i] for i, v in enumerate(od_list) if v is None) if od_list else ""))
    jac: list[list[tuple[float, float]]] = [[(0.0, 0.0)] * len(values) for _ in base]
    if not missing:
        step = 1e-4
        for j, s in enumerate(sigmas):
            if s == 0:
                continue
            plus = list(values); plus[j] += step
            minus = list(values); minus[j] -= step
            if mark_info is not None and j < len(coords):
                plus[-1] = abs(mark_offset(plus[:-1]))
                minus[-1] = abs(mark_offset(minus[:-1]))
            vp = _chain_vertices(plus, n, sign, last_mode, start_mode)
            vm = _chain_vertices(minus, n, sign, last_mode, start_mode)
            for i in range(len(base)):
                jac[i][j] = ((vp[i][1] - vm[i][1]) / (2 * step), (vp[i][2] - vm[i][2]) / (2 * step))

    utm = _utm_forward(utm_zone, hemisphere)
    vertices = []
    over_limit = []
    spikes = []
    no_sigma_h = []
    for i, (k, x, y, turn, factor, ref_idx) in enumerate(base):
        if not _finite(x, y):
            raise ValueError("Vértice numericamente inválido.")
        se = sn = shz = None
        if not missing:
            var_e = math.fsum((jac[i][j][0] * s) ** 2 for j, s in enumerate(sigmas) if s)
            var_n = math.fsum((jac[i][j][1] * s) ** 2 for j, s in enumerate(sigmas) if s)
            se, sn, shz = math.sqrt(var_e), math.sqrt(var_n), math.sqrt(var_e + var_n)
            if shz > PRECISION_LIMITS_M["ARTIFICIAL"]:
                over_limit.append(names[k])
        if turn > SPIKE_TURN_DEG:
            spikes.append(names[k])
        own_point = per_point and ds[k] == 0
        # Afastamento 0: o V é o próprio P, com a altitude e o σh do P.
        used = [refs[k]] if own_point else [refs[j] for j in ref_idx]
        h, sh = _mean_height(used)
        if sh is None:
            no_sigma_h.append(names[k])
        vertices.append({
            "sequence": i + 1,
            "support_point": names[k],
            "reference_points": [r["name"] for r in used],
            "position": "START" if k == 0 else "END" if k == n - 1 else "INTERNAL",
            **_output_coords(frame, x, y, h, utm),
            "height_m": round(h, 4),
            "height_source": "SUPPORT_POINT" if own_point else "MEAN_OF_REFERENCE_VERTICES",
            "is_support_point": own_point,
            "sigma_e_m": None if se is None else round(se, 4),
            "sigma_n_m": None if sn is None else round(sn, 4),
            "sigma_horizontal_m": None if shz is None else round(shz, 4),
            "sigma_h_m": None if sh is None else round(sh, 4),
            "turn_angle_deg": round(turn, 4),
            "miter_factor": round(factor, 4),
        })

    warnings = [
        "Vértices determinados por geometria analítica no SGL (MTGIR 3.8 b): paralela à cadeia de pontos medidos (MTGIR 3.3.1), com interseção das paralelas de segmentos consecutivos.",
        _ends_text(names, anchor_start, anchor_end, end_mode),
        *([f"Afastamento = distância perpendicular do marco {mark_info['mark']} ao alinhamento {mark_info['line'][0]}–{mark_info['line'][1]}: "
           f"{mark_info['offset_m']:.3f} m"
           + (f", σ = {mark_info['offset_sigma_m']:.3f} m propagado dos σ do marco e dos dois pontos (NTGIR 2.8)." if mark_info['offset_sigma_m'] is not None else ".")
           + " A correlação entre o afastamento e os pontos entra na propagação dos V."] if mark_info else []),
        *(["Afastamento medido em cada ponto: cada V fica à distância informada do seu ponto de apoio, medida "
            "perpendicularmente aos segmentos que chegam a ele; o σ de cada afastamento entra só no seu V. Valores: "
            + ", ".join(f"{names[i]} {ds[i]:.3f} m" for i in range(n) if ds[i] > 0) + "."] if per_point else []),
        *([("Afastamento 0: o próprio ponto rastreado é o vértice da divisa em "
            + ", ".join(names[i] for i in range(n) if ds[i] == 0 and not ((i == 0 and anchor_start) or (i == n - 1 and anchor_end)))
            + " (coordenadas, altitude e σ do próprio ponto); os trechos vizinhos ligam esse ponto aos V calculados.")]
          if per_point and any(ds[i] == 0 and not ((i == 0 and anchor_start) or (i == n - 1 and anchor_end)) for i in range(n)) else []),
        *(["Afastamentos diferentes entre os pontos: a linha resultante não é paralela (MTGIR 3.3.1 define PA1 com "
           "afastamento constante entre as linhas). Com distâncias diferentes use PT5 Irradiação (distância + direção "
           "observada, MTGIR 3.2.6) ou PT6 Interseção linear (distâncias a dois P, MTGIR 3.2.7), que geram vértice tipo P."]
          if per_point and len({round(v, 3) for v in ds if v > 0}) > 1 else []),
        "Altitude elipsoidal de cada V = média das altitudes dos vértices de referência dos segmentos que o definem (MTGIR 3.3). Se houver medição ou modelo de terreno, prefira esse valor.",
        "O enquadramento como PA1 ou PA2 é declaração do responsável técnico e deve constar do relatório técnico.",
    ]
    if missing:
        warnings.append("Sigmas não propagados. Falta: " + ", ".join(missing_what) + ". Informe o desvio-padrão do afastamento (0 se definido por documento).")
    else:
        warnings.append("Sigmas propagados em primeira ordem supondo observações não correlacionadas entre os pontos.")
    if no_sigma_h:
        warnings.append("σh não calculado em " + ", ".join(no_sigma_h) + ": falta desvio-padrão da altitude de algum vértice de referência.")
    if over_limit:
        warnings.append("Precisão posicional acima de 0,50 m (limite artificial, NTGIR 4.4 a) em: " + ", ".join(over_limit) + ".")
    if spikes:
        warnings.append(f"Mudança de direção acima de {SPIKE_TURN_DEG:g}° em {', '.join(spikes)}: o vértice fica distante do ponto; confira.")

    result = {
        "status": "DRAFT_REQUIRES_TECHNICAL_REVIEW",
        "method": method,
        "operation": "OFFSET_POLYLINE",
        "vertex_type": "V",
        "offset_m": d,
        "offsets_m": ds if per_point else None,
        "side": side,
        "offset_sigma_m": od,
        "offset_sigmas_m": od_list,
        "end_mode": end_mode,
        "offset_from_mark": mark_info,
        "anchor_start": names[0] if anchor_start else None,
        "anchor_end": names[-1] if anchor_end else None,
        "support_points": names,
        "sigma_model": None if missing else "FIRST_ORDER_UNCORRELATED",
        "calculation_frame": _frame_info(frame),
        "normative_basis": NORMATIVE_BASIS,
        "vertices": vertices,
        "warnings": warnings,
        "ready_for_sigef": False,
    }
    if explain:
        # Valores intermediários para o relatório técnico (mesmos números do cálculo).
        labels = [f"{c}({nm})" for nm in names for c in ("e", "n")]
        labels += [f"d({nm})" for nm in names] if per_point else ["d (afastamento)"]
        result["_detail"] = {
            "references": refs,
            "origin_xyz": frame.origin,
            "rotation": frame.rot,
            "local": local,
            "sign": sign,
            "start_mode": start_mode,
            "last_mode": last_mode,
            "values": values,
            "sigmas": sigmas,
            "labels": labels,
            "jacobian": None if missing else jac,
            "base": base,
        }
    return result

"""Vértices da divisa medidos a partir dos pontos P rastreados: PT5 Irradiação e PT6 Interseção linear.

Decisão do Plinio (10/12/2026): PA1 só com afastamento único (MTGIR 2ª ed. 3.3.1 define a paralela
com "a distância de afastamento entre as linhas"); com distância diferente em cada P usa-se
- PT5 Irradiação (MTGIR 3.2.6): distância + direção observada (ângulo a partir de um vértice conhecido
  ou azimute) a partir do ponto P rastreado;
- PT6 Interseção linear (MTGIR 3.2.7): distâncias do vértice a dois pontos P conhecidos.
Pela Tabela 7, PT5 gera vértice M ou P; PT6 gera M, P ou V. O ponto da margem, ocupado pela trena ou
baliza, é tipo P. Cálculo no SGL (MTGIR 3.8 b) e σ propagados em primeira ordem.
"""
from __future__ import annotations

import math

from app.services.pa_offset_intersection import (
    PRECISION_LIMITS_M,
    LocalFrame,
    _frame_info,
    _mean_height,
    _output_coords,
    _reference_points,
    _utm_forward,
)

DIRECTION_MODES = ("PERPENDICULAR", "ANGLE", "AZIMUTH")
MIN_INTERSECTION_ANGLE_DEG = 15.0

NORMATIVE_BASIS = {
    "PT5": [
        "MTGIR 2ª ed. 3.2.6 – Irradiação: ângulo e distância (ou azimute e distância) a partir de vértice conhecido.",
        "MTGIR 2ª ed. Tabela 7 – PT5 gera vértice tipo M ou P.",
        "MTGIR 2ª ed. 3.8 b – cálculos no Sistema Geodésico Local.",
        "NTGIR 3ª ed. 4.4 / MTGIR 1.4.4 – precisão posicional: 0,50 m (artificial), 3,00 m (natural), 7,50 m (inacessível).",
    ],
    "PT6": [
        "MTGIR 2ª ed. 3.2.7 – Interseção linear: distâncias do vértice a dois vértices de coordenadas conhecidas; "
        "altitude = média das altitudes dos vértices de referência.",
        "MTGIR 2ª ed. Tabela 7 – PT6 gera vértice tipo M, P ou V.",
        "MTGIR 2ª ed. 3.8 b – cálculos no Sistema Geodésico Local.",
        "NTGIR 3ª ed. 4.4 / MTGIR 1.4.4 – precisão posicional: 0,50 m (artificial), 3,00 m (natural), 7,50 m (inacessível).",
    ],
}


def _azimuth(ax: float, ay: float, bx: float, by: float) -> float:
    """Azimute (rad, a partir do norte, horário) de a para b no plano local."""
    return math.atan2(bx - ax, by - ay)


def _float(raw, label: str, *, allow_none: bool = False, minimum: float | None = 0.0) -> float | None:
    if raw is None or raw == "":
        if allow_none:
            return None
        raise ValueError(f"Informe {label}.")
    try:
        value = float(str(raw).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Valor inválido: {label}.") from exc
    if not math.isfinite(value) or (minimum is not None and value < minimum):
        raise ValueError(f"Valor inválido: {label}.")
    return value


def _radiate(vals: list[float], dir_mode: str) -> tuple[float, float]:
    """vals = [e_est, n_est, e_ré, n_ré, d, obs]; obs = ângulo horário a partir da ré (ou azimute), rad."""
    e0, n0, eb, nb, d, obs = vals
    if dir_mode == "AZIMUTH":
        az = obs
    else:
        az = _azimuth(e0, n0, eb, nb) + obs
    return e0 + d * math.sin(az), n0 + d * math.cos(az)


def _intersect(vals: list[float], left: bool) -> tuple[float, float]:
    """vals = [e_a, n_a, e_b, n_b, d_a, d_b]; ponto à esquerda (ou direita) de a→b."""
    ea, na, eb, nb, da, db = vals
    base = math.hypot(eb - ea, nb - na)
    if base < 0.01:
        raise ValueError("pontos de referência coincidentes")
    a = (da * da - db * db + base * base) / (2 * base)
    h2 = da * da - a * a
    if h2 < -1e-6:
        raise ValueError("as distâncias não se cruzam")
    h = math.sqrt(max(h2, 0.0))
    ux, uy = (eb - ea) / base, (nb - na) / base
    px, py = ea + a * ux, na + a * uy
    lx, ly = -uy, ux  # perpendicular à esquerda
    s = 1.0 if left else -1.0
    return px + s * h * lx, py + s * h * ly


def _propagate(fn, vals: list[float], sigmas: list[float | None]) -> tuple[float, float] | None:
    if any(s is None for s in sigmas):
        return None
    var_e = var_n = 0.0
    step = 1e-5
    for j, s in enumerate(sigmas):
        if not s:
            continue
        plus = list(vals); plus[j] += step
        minus = list(vals); minus[j] -= step
        (ep, np_), (em, nm) = fn(plus), fn(minus)
        var_e += ((ep - em) / (2 * step) * s) ** 2
        var_n += ((np_ - nm) / (2 * step) * s) ** 2
    return math.sqrt(var_e), math.sqrt(var_n)


def chain_field_vertices(
    points: list[dict], *,
    method: str,
    side: str | None,
    distances_m: list,
    distance_sigmas_m: list | None = None,
    direction_mode: str = "PERPENDICULAR",
    directions_deg: list | None = None,
    angle_sigma_deg: float | None = None,
    second_distances_m: list | None = None,
    second_sigmas_m: list | None = None,
    anchor_start: bool = False,
    anchor_end: bool = False,
    boundary_limit: str = "NATURAL",
    utm_zone: int | None = None,
    hemisphere: str | None = None,
    sirgas2000_confirmed: bool = False,
) -> dict:
    """Um vértice por ponto P da cadeia (exceto marcos de canto nas pontas).

    PT5: do ponto P (estação), ré = P seguinte da cadeia (no último, o anterior). Direção:
    PERPENDICULAR (90° à ré, com prisma ortogonal/esquadro, para o lado indicado), ANGLE (ângulo
    horário a partir da ré, em graus) ou AZIMUTH (azimute geodésico, em graus).
    PT6: distâncias do vértice ao próprio P e ao P seguinte (no último, ao anterior).
    Distância 0 = o próprio P é o vértice.
    """
    if method not in ("PT5", "PT6"):
        raise ValueError("Método: PT5 (irradiação) ou PT6 (interseção linear).")
    if side not in ("LEFT", "RIGHT"):
        raise ValueError("Indique o lado da divisa (esquerda/direita no sentido dos cliques).")
    if method == "PT5" and direction_mode not in DIRECTION_MODES:
        raise ValueError("Indique como a direção foi observada (90° com prisma, ângulo ou azimute).")
    if boundary_limit not in PRECISION_LIMITS_M:
        boundary_limit = "NATURAL"
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError("Selecione pelo menos dois pontos P em sequência (a direção usa o P vizinho como ré).")
    n = len(points)
    if not isinstance(distances_m, list) or len(distances_m) != n:
        raise ValueError("Informe a distância medida em cada ponto.")

    refs = _reference_points(points, "Cadeia", utm_zone=utm_zone, hemisphere=hemisphere,
                             sirgas2000_confirmed=sirgas2000_confirmed)
    names = [r["name"] for r in refs]
    if len(set(names)) != n:
        raise ValueError("A cadeia repete um ponto: cada ponto P entra uma única vez.")
    frame = LocalFrame([(r["lon"], r["lat"], r["h"]) for r in refs])
    local = [frame.to_local(r["lon"], r["lat"], r["h"]) for r in refs]
    utm = _utm_forward(utm_zone, hemisphere)
    sig_list = distance_sigmas_m if isinstance(distance_sigmas_m, list) and len(distance_sigmas_m) == n else [None] * n
    dirs = directions_deg if isinstance(directions_deg, list) and len(directions_deg) == n else [None] * n
    seconds = second_distances_m if isinstance(second_distances_m, list) and len(second_distances_m) == n else [None] * n
    second_sig = second_sigmas_m if isinstance(second_sigmas_m, list) and len(second_sigmas_m) == n else [None] * n
    sa = None
    if method == "PT5" and angle_sigma_deg not in (None, ""):
        sa = _float(angle_sigma_deg, "o σ da direção (graus)")
    left = side == "LEFT"
    limit = PRECISION_LIMITS_M[boundary_limit]

    vertices, ds, over_limit, missing, weak = [], [], [], [], []
    for k in range(n):
        anchored = (k == 0 and anchor_start) or (k == n - 1 and anchor_end)
        if anchored:
            ds.append(0.0)
            continue
        name = names[k]
        d = _float(distances_m[k], f"a distância medida em {name}")
        ds.append(d)
        is_last = k == n - 1
        j = k - 1 if is_last else k + 1  # ré (PT5) ou segundo ponto de referência (PT6)
        obs: dict = {}
        if d == 0:
            x, y = local[k][0], local[k][1]
            sig = (refs[k]["sigma_e"], refs[k]["sigma_n"]) if refs[k]["sigma_e"] is not None and refs[k]["sigma_n"] is not None else None
            used = [refs[k]]
        elif method == "PT5":
            sd = _float(sig_list[k], f"o σ da distância em {name}", allow_none=True)
            # Sentido do caminhamento no ponto: para o próximo P (no último, vindo do anterior).
            if direction_mode == "PERPENDICULAR":
                # Ré = P vizinho; 90° horário a partir da ré = direita de quem olha para a ré.
                toward_left = left if not is_last else not left
                angle = -90.0 if toward_left else 90.0
            else:
                angle = _float(dirs[k], f"o {'azimute' if direction_mode == 'AZIMUTH' else 'ângulo'} observado em {name}",
                               minimum=None)
                if not 0 <= angle < 360:
                    raise ValueError(f"Ângulo/azimute em {name} deve ficar entre 0 e 360 graus.")
            vals = [local[k][0], local[k][1], local[j][0], local[j][1], d, math.radians(angle)]
            fn = lambda v: _radiate(v, direction_mode)  # noqa: E731
            x, y = fn(vals)
            sigmas = [refs[k]["sigma_e"], refs[k]["sigma_n"],
                      refs[j]["sigma_e"] if direction_mode != "AZIMUTH" else 0.0,
                      refs[j]["sigma_n"] if direction_mode != "AZIMUTH" else 0.0,
                      sd, None if sa is None else math.radians(sa)]
            sig = _propagate(fn, vals, sigmas)
            used = [refs[k]]  # altitude do ponto de estação (a trena mede no plano horizontal)
            obs = {"distance_m": d, "distance_sigma_m": sd, "direction_mode": direction_mode,
                   "backsight": names[j] if direction_mode != "AZIMUTH" else None,
                   "angle_deg": angle if direction_mode != "AZIMUTH" else None,
                   "azimuth_deg": angle if direction_mode == "AZIMUTH" else round(
                       (math.degrees(_azimuth(local[k][0], local[k][1], local[j][0], local[j][1])) + angle) % 360, 6),
                   "angle_sigma_deg": sa}
        else:
            sd = _float(sig_list[k], f"o σ da distância em {name}", allow_none=True)
            d2 = _float(seconds[k], f"a distância do vértice da margem (apoio {name}) até o ponto {names[j]}")
            sd2 = _float(second_sig[k], f"o σ da distância ao ponto {names[j]}", allow_none=True)
            # a = P do vértice, b = P vizinho; lado no sentido da cadeia.
            vals = [local[k][0], local[k][1], local[j][0], local[j][1], d, d2]
            want_left = left if not is_last else not left
            fn = lambda v: _intersect(v, want_left)  # noqa: E731
            try:
                x, y = fn(vals)
            except ValueError as exc:
                raise ValueError(f"PT6 em {name}: {exc} (distância {d:g} m até {name} e {d2:g} m até {names[j]}; "
                                 f"base {math.hypot(local[j][0]-local[k][0], local[j][1]-local[k][1]):.2f} m).") from exc
            ang = math.degrees(abs(_azimuth(x, y, local[k][0], local[k][1]) - _azimuth(x, y, local[j][0], local[j][1])))
            ang = min(ang, 360 - ang)
            if ang < MIN_INTERSECTION_ANGLE_DEG or ang > 180 - MIN_INTERSECTION_ANGLE_DEG:
                weak.append(f"{name} ({ang:.0f}°)")
            sig = _propagate(fn, vals, [refs[k]["sigma_e"], refs[k]["sigma_n"], refs[j]["sigma_e"], refs[j]["sigma_n"], sd, sd2])
            used = [refs[k], refs[j]]  # MTGIR 3.2.7: altitude média dos vértices de referência
            obs = {"distance_m": d, "distance_sigma_m": sd, "second_point": names[j], "second_distance_m": d2,
                   "second_distance_sigma_m": sd2, "intersection_angle_deg": round(ang, 2)}
        h, sh = _mean_height(used)
        if sig is None:
            missing.append(name)
            se = sn = shz = None
        else:
            se, sn = sig
            shz = math.hypot(se, sn)
            if shz > limit:
                over_limit.append(f"{name} ({shz:.2f} m)")
        vertices.append({
            "sequence": len(vertices) + 1,
            "support_point": name,
            "reference_points": [r["name"] for r in used] + ([names[j]] if method == "PT5" and d > 0 and direction_mode != "AZIMUTH" else []),
            "position": "START" if k == 0 else "END" if is_last else "INTERNAL",
            **_output_coords(frame, x, y, h, utm),
            "height_m": round(h, 4),
            "height_source": "SUPPORT_POINT" if d == 0 or method == "PT5" else "MEAN_OF_REFERENCE_VERTICES",
            "is_support_point": d == 0,
            "sigma_e_m": None if se is None else round(se, 4),
            "sigma_n_m": None if sn is None else round(sn, 4),
            "sigma_horizontal_m": None if shz is None else round(shz, 4),
            "sigma_h_m": None if sh is None else round(sh, 4),
            "turn_angle_deg": 0.0,
            "miter_factor": 1.0,
            "observations": obs,
        })
    if not vertices:
        raise ValueError("Nenhum ponto a calcular (só marcos de canto).")
    if all(v["is_support_point"] for v in vertices):
        raise ValueError("Todas as distâncias são zero: os próprios pontos já são os vértices.")

    label = "Irradiação (PT5)" if method == "PT5" else "Interseção linear (PT6)"
    warnings = [
        f"{label}: cada vértice da divisa é tipo P, determinado a partir do ponto rastreado no Sistema Geodésico Local (MTGIR 3.8 b).",
    ]
    if method == "PT5":
        warnings.append({
            "PERPENDICULAR": "Direção: 90° em relação ao alinhamento até o P vizinho (ré), marcado em campo com prisma ortogonal ou esquadro. "
                             "Informe o σ dessa marcação.",
            "ANGLE": "Direção: ângulo horário observado a partir do P vizinho (ré).",
            "AZIMUTH": "Direção: azimute geodésico observado em cada ponto.",
        }[direction_mode])
        warnings.append("Altitude de cada vértice = altitude do ponto de estação (distância medida no plano horizontal). "
                        "Se houver desnível relevante até a margem, informe a altitude medida.")
    else:
        warnings.append("Altitude de cada vértice = média das altitudes dos dois pontos de referência (MTGIR 3.2.7).")
    if any(v["is_support_point"] for v in vertices):
        warnings.append("Distância 0: o próprio ponto rastreado é o vértice da divisa em "
                        + ", ".join(v["support_point"] for v in vertices if v["is_support_point"]) + ".")
    if missing:
        warnings.append("σ não propagado em " + ", ".join(missing) + ": falta σ dos pontos, da distância"
                        + (" ou da direção." if method == "PT5" else "."))
    else:
        warnings.append("σ propagado em primeira ordem (pontos, distâncias" + (" e direção" if method == "PT5" else "")
                        + ", sem correlação).")
    if over_limit:
        warnings.append(f"Precisão posicional acima de {limit:.2f} m (limite {boundary_limit.lower()}, NTGIR 4.4) em: "
                        + ", ".join(over_limit) + ". Melhore a medição da direção/distância ou ocupe o ponto com GNSS.")
    if weak:
        warnings.append("Interseção com ângulo fraco (abaixo de 15° ou acima de 165°) em: " + ", ".join(weak)
                        + ". Prefira medir a partir de outro P.")

    return {
        "status": "DRAFT_REQUIRES_TECHNICAL_REVIEW",
        "method": method,
        "operation": "RADIATION" if method == "PT5" else "LINEAR_INTERSECTION",
        "vertex_type": "P",
        "side": side,
        "direction_mode": direction_mode if method == "PT5" else None,
        "angle_sigma_deg": sa,
        "boundary_limit": boundary_limit,
        "offset_m": max(ds) if ds else 0.0,
        "offsets_m": ds,
        "offset_sigma_m": None,
        "end_mode": "NONE",
        "anchor_start": names[0] if anchor_start else None,
        "anchor_end": names[-1] if anchor_end else None,
        "support_points": names,
        "sigma_model": None if missing else "FIRST_ORDER_UNCORRELATED",
        "calculation_frame": _frame_info(frame),
        "normative_basis": NORMATIVE_BASIS[method],
        "vertices": vertices,
        "warnings": warnings,
        "ready_for_sigef": False,
    }

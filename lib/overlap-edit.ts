/**
 * Geometria plana (metros locais) para o ajuste de sobreposição no desenho, em tempo real.
 * Só prévia: a conta oficial é a do servidor (shapely/UTM) ao soltar o vértice.
 */
export type Pt = [number, number];

export const signedArea = (r: Pt[]) => {
  let s = 0;
  for (let i = 0; i < r.length; i++) { const [x1, y1] = r[i], [x2, y2] = r[(i + 1) % r.length]; s += x1 * y2 - x2 * y1; }
  return s / 2;
};
const ccw = (r: Pt[]) => (signedArea(r) < 0 ? [...r].reverse() : r);

export function pointInRing([x, y]: Pt, r: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Parâmetro t em [0,1] do cruzamento de a-b com c-d (sem colineares). */
function crossT(a: Pt, b: Pt, c: Pt, d: Pt): number | null {
  const rx = b[0] - a[0], ry = b[1] - a[1], sx = d[0] - c[0], sy = d[1] - c[1];
  const den = rx * sy - ry * sx;
  if (Math.abs(den) < 1e-12) return null;
  const t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den;
  const u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den;
  return t > 1e-12 && t < 1 - 1e-12 && u >= 0 && u <= 1 ? t : null;
}

/** Aresta de `b` que contém m (colinear), ou null. */
function edgeOn(m: Pt, b: Pt[], eps: number): [Pt, Pt] | null {
  for (let j = 0; j < b.length; j++) { const c = b[j], d = b[(j + 1) % b.length]; if (distToSegmentLocal(m, c, d) < eps) return [c, d]; }
  return null;
}
function distToSegmentLocal([x, y]: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / l2)) : 0;
  return Math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy));
}

/** Soma (Green) das partes das arestas de `a` que ficam dentro de `b`.
 *  Trechos sobre a divisa de `b`: contam só na passada principal e só se tiverem o mesmo sentido. */
function edgeContribution(a: Pt[], b: Pt[], primary: boolean): number {
  let s = 0;
  for (let i = 0; i < a.length; i++) {
    const p = a[i], q = a[(i + 1) % a.length];
    const ts = [0, 1];
    for (let j = 0; j < b.length; j++) { const t = crossT(p, q, b[j], b[(j + 1) % b.length]); if (t !== null) ts.push(t); }
    ts.sort((x, y) => x - y);
    for (let k = 0; k + 1 < ts.length; k++) {
      const t0 = ts[k], t1 = ts[k + 1];
      if (t1 - t0 < 1e-12) continue;
      const m: Pt = [p[0] + (q[0] - p[0]) * (t0 + t1) / 2, p[1] + (q[1] - p[1]) * (t0 + t1) / 2];
      const eps = 1e-9 * (Math.abs(p[0]) + Math.abs(p[1]) + Math.hypot(q[0] - p[0], q[1] - p[1]) + 1);
      const on = edgeOn(m, b, eps);
      if (on) {
        const same = (q[0] - p[0]) * (on[1][0] - on[0][0]) + (q[1] - p[1]) * (on[1][1] - on[0][1]) > 0;
        if (!primary || !same) continue;
      } else if (!pointInRing(m, b)) continue;
      const u: Pt = [p[0] + (q[0] - p[0]) * t0, p[1] + (q[1] - p[1]) * t0];
      const v: Pt = [p[0] + (q[0] - p[0]) * t1, p[1] + (q[1] - p[1]) * t1];
      s += u[0] * v[1] - v[0] * u[1];
    }
  }
  return s;
}

/** Área de A ∩ B (polígonos simples, côncavos ou não), pelo contorno da interseção. */
export function intersectionArea(A: Pt[], B: Pt[]): number {
  if (A.length < 3 || B.length < 3) return 0;
  const a = ccw(A), b = ccw(B);
  return Math.max(0, (edgeContribution(a, b, true) + edgeContribution(b, a, false)) / 2);
}

export function selfIntersects(r: Pt[]): boolean {
  const n = r.length;
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    if (j === i + 1 || (i === 0 && j === n - 1)) continue;
    if (crossT(r[i], r[(i + 1) % n], r[j], r[(j + 1) % n]) !== null) return true;
  }
  return false;
}

export function distToSegment([x, y]: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / l2)) : 0;
  return Math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy));
}
export const distToRing = (p: Pt, r: Pt[]) => Math.min(...r.map((a, i) => distToSegment(p, a, r[(i + 1) % r.length])));

/** Lado i→i+1 toca a outra área (cruza a divisa ou tem trecho dentro). */
export function segmentTouches(r: Pt[], i: number, other: Pt[]): boolean {
  const p = r[i], q = r[(i + 1) % r.length];
  if (pointInRing(p, other) || pointInRing(q, other)) return true;
  if (pointInRing([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], other)) return true;
  return other.some((c, j) => crossT(p, q, c, other[(j + 1) % other.length]) !== null);
}

/**
 * Recua o lado i→i+1 paralelo a si mesmo pela distância `d` (sinal pela normal à esquerda do lado):
 * as pontas deslizam sobre os lados vizinhos (que mantêm a direção). Lados quase paralelos: translação.
 */
export function offsetSide(r: Pt[], i: number, d: number): [Pt, Pt] {
  const n = r.length, a = r[i], b = r[(i + 1) % n], prev = r[(i - 1 + n) % n], next = r[(i + 2) % n];
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  const nx = -(b[1] - a[1]) / len, ny = (b[0] - a[0]) / len;
  const a2: Pt = [a[0] + nx * d, a[1] + ny * d], b2: Pt = [b[0] + nx * d, b[1] + ny * d];
  const meet = (p: Pt, q: Pt, s: Pt, t: Pt, fallback: Pt): Pt => {
    const rx = q[0] - p[0], ry = q[1] - p[1], sx = t[0] - s[0], sy = t[1] - s[1];
    const den = rx * sy - ry * sx;
    const sin = Math.abs(den) / ((Math.hypot(rx, ry) || 1) * (Math.hypot(sx, sy) || 1));
    if (sin < Math.sin(10 * Math.PI / 180)) return fallback;
    const u = ((s[0] - p[0]) * sy - (s[1] - p[1]) * sx) / den;
    return [p[0] + rx * u, p[1] + ry * u];
  };
  return [meet(prev, a, a2, b2, a2), meet(next, b, a2, b2, b2)];
}

/**
 * Ponto da divisa de `others` mais próximo de p, empurrado para fora delas pela folga `gap` (m).
 * Serve para "encostar" o vértice na divisa vizinha deixando um afastamento escolhido.
 */
export function snapOutside(p: Pt, others: Pt[][], gap: number): Pt | null {
  let best: { c: Pt; d: number; a: Pt; b: Pt; ring: Pt[] } | null = null;
  for (const r of others) for (let j = 0; j < r.length; j++) {
    const a = r[j], b = r[(j + 1) % r.length];
    const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
    const t = l2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2)) : 0;
    const c: Pt = [a[0] + t * dx, a[1] + t * dy];
    const d = Math.hypot(p[0] - c[0], p[1] - c[1]);
    if (!best || d < best.d) best = { c, d, a, b, ring: r };
  }
  if (!best) return null;
  const inside = others.some((r) => pointInRing(p, r));
  let ux: number, uy: number;
  if (best.d > 1e-9) {
    ux = (inside ? best.c[0] - p[0] : p[0] - best.c[0]) / best.d;
    uy = (inside ? best.c[1] - p[1] : p[1] - best.c[1]) / best.d;
  } else {
    const len = Math.hypot(best.b[0] - best.a[0], best.b[1] - best.a[1]) || 1;
    ux = -(best.b[1] - best.a[1]) / len; uy = (best.b[0] - best.a[0]) / len;
    if (pointInRing([best.c[0] + ux * 1e-3, best.c[1] + uy * 1e-3], best.ring)) { ux = -ux; uy = -uy; }
  }
  return [best.c[0] + ux * gap, best.c[1] + uy * gap];
}

/** Blocos XYZ (Web Mercator) que cobrem a janela lon/lat, no zoom adequado a `metersPerPixel`. */
export function tilesForView(west: number, south: number, east: number, north: number,
  metersPerPixel: number, maxZoom: number, maxTiles = 80) {
  const lat = (south + north) / 2;
  let z = Math.ceil(Math.log2(156543.034 * Math.cos(lat * Math.PI / 180) / Math.max(metersPerPixel, 1e-6)));
  z = Math.max(1, Math.min(maxZoom, z));
  for (; z >= 1; z--) {
    const n = 2 ** z;
    const tx = (lon: number) => Math.floor((lon + 180) / 360 * n);
    const ty = (la: number) => Math.floor((1 - Math.asinh(Math.tan(la * Math.PI / 180)) / Math.PI) / 2 * n);
    const x0 = tx(west), x1 = tx(east), y0 = ty(north), y1 = ty(south);
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > maxTiles) continue;
    const lonOf = (x: number) => x / n * 360 - 180;
    const latOf = (y: number) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI;
    const out: Array<{ z: number; x: number; y: number; west: number; east: number; north: number; south: number }> = [];
    for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++)
      out.push({ z, x, y, west: lonOf(x), east: lonOf(x + 1), north: latOf(y), south: latOf(y + 1) });
    return out;
  }
  return [];
}

/**
 * Recuo de um V de paralela (PA1) ao longo da reta apoio→V até sair das áreas vizinhas.
 * P = ponto de apoio, V = vértice calculado (metros locais). Devolve a nova distância apoio→V
 * (t) que deixa V do lado de fora com a folga `gap` medida perpendicular à divisa cruzada,
 * ou null se V não está dentro de nenhuma área ou se seria preciso passar do apoio.
 */
export function pullBackAlongRay(P: Pt, V: Pt, rings: Pt[][], gap: number): { t: number; length: number } | null {
  const L = Math.hypot(V[0] - P[0], V[1] - P[1]);
  if (L < 1e-6 || !rings.some((r) => pointInRing(V, r))) return null;
  const ux = (V[0] - P[0]) / L, uy = (V[1] - P[1]) / L;
  let best: { t: number; sin: number } | null = null;
  for (const r of rings) {
    for (let i = 0; i < r.length; i++) {
      const c = r[i], d = r[(i + 1) % r.length];
      const k = crossT(P, V, c, d);
      if (k == null) continue;
      const ex = d[0] - c[0], ey = d[1] - c[1], el = Math.hypot(ex, ey);
      if (el < 1e-9) continue;
      const sin = Math.abs(ux * ey - uy * ex) / el;
      if (!best || k * L > best.t) best = { t: k * L, sin };
    }
  }
  if (!best) return null; // P também está dentro: recuar até o apoio não resolve
  const t = best.t - Math.max(0, gap) / Math.max(best.sin, 0.2);
  return t > 0.01 ? { t, length: L } : null;
}

/**
 * Recuo de um V de paralela também quando o V está fora mas um dos dois lados ligados a ele
 * (prev→V, V→next) cruza a área vizinha. Procura a maior distância apoio→V (≤ atual) em que
 * V fica fora com a folga `gap` e nenhum dos dois lados toca as áreas. null se não precisa
 * ou se nem recuando até o apoio resolve.
 */
export function pullBackVertex(P: Pt, V: Pt, prev: Pt | null, next: Pt | null, rings: Pt[][], gap: number): { t: number; length: number } | null {
  const L = Math.hypot(V[0] - P[0], V[1] - P[1]);
  if (L < 1e-6) return null;
  const at = (t: number): Pt => [P[0] + (V[0] - P[0]) * t / L, P[1] + (V[1] - P[1]) * t / L];
  const touches = (a: Pt, b: Pt) => rings.some((r) => segmentTouches([a, b], 0, r));
  const ok = (t: number) => { const q = at(t);
    return !rings.some((r) => pointInRing(q, r)) && rings.every((r) => distToRing(q, r) >= gap - 1e-9)
      && !(prev && touches(prev, q)) && !(next && touches(q, next)); };
  if (ok(L)) return null;
  const steps = 400;
  let lo = -1;
  for (let k = steps - 1; k >= 1; k--) { const t = L * k / steps; if (ok(t)) { lo = t; break; } }
  if (lo < 0) return null;
  let hi = lo + L / steps;
  for (let k = 0; k < 40; k++) { const mid = (lo + hi) / 2; if (ok(mid)) lo = mid; else hi = mid; }
  return lo > 0.01 ? { t: lo, length: L } : null;
}

/**
 * PA1 (MTGIR 3.3.1: afastamento único): maior afastamento d ≤ dMax, igual para a paralela inteira,
 * em que o anel não sobrepõe as áreas vizinhas (área ≤ maxArea) e cada V que anda fica a pelo menos
 * `gap` da divisa. Cada membro da paralela é o índice do V no anel, o ponto de apoio P e a direção
 * unitária apoio→V por metro de afastamento (u = (V − P)/dₖ); u = null para afastamento 0 (o próprio P).
 * Devolve null se nem com afastamento mínimo resolve.
 */
export function uniformChainOffset(ring: Pt[], members: Array<{ i: number; P: Pt; u: Pt | null }>, rings: Pt[][],
  gap: number, dMax: number, maxArea = 0.01): number | null {
  if (!members.length || !(dMax > 0)) return null;
  const ok = (d: number) => {
    const r = ring.slice();
    for (const m of members) if (m.u) r[m.i] = [m.P[0] + m.u[0] * d, m.P[1] + m.u[1] * d];
    if (rings.reduce((a, o) => a + intersectionArea(r, o), 0) > maxArea) return false;
    return members.every((m) => !m.u || rings.every((o) => !pointInRing(r[m.i], o) && distToRing(r[m.i], o) >= gap - 1e-9));
  };
  if (ok(dMax)) return dMax;
  const steps = 500;
  let lo = -1;
  for (let k = steps - 1; k >= 1; k--) { const d = dMax * k / steps; if (ok(d)) { lo = d; break; } }
  if (lo < 0) return null;
  let hi = lo + dMax / steps;
  for (let k = 0; k < 40; k++) { const mid = (lo + hi) / 2; if (ok(mid)) lo = mid; else hi = mid; }
  return lo > 0.01 ? lo : null;
}

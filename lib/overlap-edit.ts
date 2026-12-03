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

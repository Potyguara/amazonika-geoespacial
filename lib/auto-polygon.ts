/**
 * Ordenação automática da poligonal: começa no vértice mais ao norte e segue
 * no sentido horário.
 *
 * Ordenar só pelo ângulo em torno do centro erra em imóveis côncavos (ex.:
 * margem de rio com pontos P). Por isso os marcos M formam o anel pelo ângulo,
 * e as sequências de outros pontos (P, V…) com numeração consecutiva são
 * encaixadas inteiras no lado do anel que menos aumenta o perímetro.
 * O resultado é uma proposta: o RT confere no mapa e ajusta as setas.
 */
export type PolygonPoint = { name: string; latitude: number; longitude: number };
export type AutoPolygonResult = { order: string[]; warnings: string[] };

const kind = (name: string) => (name.match(/-([A-Z]+)-\d+$/i)?.[1] ?? "").toUpperCase();
const number = (name: string) => Number(name.match(/(\d+)$/)?.[1] ?? NaN);

function planar(points: PolygonPoint[]) {
  const lat0 = points.reduce((s, p) => s + p.latitude, 0) / points.length;
  const k = Math.cos((lat0 * Math.PI) / 180);
  return (p: PolygonPoint) => ({ x: p.longitude * k, y: p.latitude });
}

function signedArea(ring: { x: number; y: number }[]) {
  let a = 0;
  for (let i = 0; i < ring.length; i++) {
    const p = ring[i], q = ring[(i + 1) % ring.length];
    a += p.x * q.y - q.x * p.y;
  }
  return a / 2; // > 0 anti-horário (y para o norte)
}

function crosses(ring: { x: number; y: number }[]) {
  const n = ring.length;
  const orient = (a: any, b: any, c: any) => Math.sign((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x));
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (Math.abs(i - j) <= 1 || (i === 0 && j === n - 1)) continue;
      const a = ring[i], b = ring[(i + 1) % n], c = ring[j], d = ring[(j + 1) % n];
      if (orient(a, b, c) * orient(a, b, d) < 0 && orient(c, d, a) * orient(c, d, b) < 0) return true;
    }
  }
  return false;
}

export function autoPolygon(points: PolygonPoint[]): AutoPolygonResult {
  const warnings: string[] = [];
  const valid = points.filter(p => Number.isFinite(p.latitude) && Number.isFinite(p.longitude));
  if (valid.length < 3) return { order: points.map(p => p.name), warnings: ["Selecione ao menos 3 vértices."] };
  const xy = planar(valid);
  const byName: Record<string, { x: number; y: number }> = {};
  for (const p of valid) byName[p.name] = xy(p);
  const dist = (a: string, b: string) => Math.hypot(byName[a].x - byName[b].x, byName[a].y - byName[b].y);
  const angleSort = (names: string[]) => {
    const cx = names.reduce((s, n) => s + byName[n].x, 0) / names.length;
    const cy = names.reduce((s, n) => s + byName[n].y, 0) / names.length;
    // Ângulo decrescente = sentido horário.
    return [...names].sort((a, b) =>
      Math.atan2(byName[b].y - cy, byName[b].x - cx) - Math.atan2(byName[a].y - cy, byName[a].x - cx));
  };

  const marks = valid.filter(p => kind(p.name) === "M").map(p => p.name);
  let ring: string[];
  if (marks.length >= 3) {
    ring = angleSort(marks);
    // Sequências de numeração consecutiva do mesmo tipo.
    const others = valid.filter(p => kind(p.name) !== "M")
      .sort((a, b) => kind(a.name).localeCompare(kind(b.name)) || number(a.name) - number(b.name));
    const chains: string[][] = [];
    for (const p of others) {
      const last = chains[chains.length - 1]?.slice(-1)[0];
      if (last && kind(last) === kind(p.name) && number(p.name) - number(last) === 1) chains[chains.length - 1].push(p.name);
      else chains.push([p.name]);
    }
    for (const chain of chains) {
      let best = { cost: Infinity, at: 0, seq: chain };
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i], b = ring[(i + 1) % ring.length];
        for (const seq of [chain, [...chain].reverse()]) {
          let cost = dist(a, seq[0]) + dist(seq[seq.length - 1], b) - dist(a, b);
          for (let k = 1; k < seq.length; k++) cost += dist(seq[k - 1], seq[k]);
          if (cost < best.cost) best = { cost, at: i + 1, seq };
        }
      }
      ring.splice(best.at, 0, ...best.seq);
    }
  } else {
    ring = angleSort(valid.map(p => p.name));
    if (valid.length > 3) warnings.push("Menos de 3 marcos M: ordem só pelo ângulo; confira no mapa.");
  }
  if (signedArea(ring.map(n => byName[n])) > 0) ring.reverse();
  const north = ring.reduce((best, n) => (byName[n].y > byName[best].y ? n : best), ring[0]);
  const start = ring.indexOf(north);
  ring = [...ring.slice(start), ...ring.slice(0, start)];
  if (crosses(ring.map(n => byName[n]))) warnings.push("A poligonal proposta cruza a si mesma: ajuste a ordem manualmente.");
  return { order: ring, warnings };
}

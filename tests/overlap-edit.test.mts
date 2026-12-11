// node --experimental-strip-types --test tests/overlap-edit.test.mts
import assert from "node:assert/strict";
import test from "node:test";
import { intersectionArea, selfIntersects, offsetSide, segmentTouches, pullBackAlongRay, pullBackVertex, uniformChainOffset, type Pt } from "../lib/overlap-edit.ts";

const sq = (x0: number, y0: number, s: number): Pt[] => [[x0, y0], [x0 + s, y0], [x0 + s, y0 + s], [x0, y0 + s]];

test("área de interseção de quadrados e de polígono côncavo", () => {
  assert.ok(Math.abs(intersectionArea(sq(0, 0, 10), sq(8, 0, 10)) - 20) < 1e-9);
  assert.equal(intersectionArea(sq(0, 0, 10), sq(20, 0, 5)), 0);
  // "barriga": vizinha em forma de L entra no lado leste
  const L: Pt[] = [[9, -5], [30, -5], [30, 15], [9, 15], [9, 6], [12, 6], [12, 4], [9, 4]];
  const a = intersectionArea(sq(0, 0, 10), L);
  assert.ok(Math.abs(a - 8) < 1e-9, String(a));
  // orientação horária não muda o resultado
  assert.ok(Math.abs(intersectionArea([...sq(0, 0, 10)].reverse(), sq(8, 0, 10)) - 20) < 1e-9);
});

test("recuar o lado zera a sobreposição", () => {
  const r = sq(0, 0, 10), other = sq(8, -5, 20);
  assert.ok(segmentTouches(r, 1, other));
  const [a, b] = offsetSide(r, 1, 2.5); // lado leste (1→2) para a esquerda = para dentro (oeste)
  const r2 = [r[0], a, b, r[3]] as Pt[];
  assert.ok(Math.abs(a[0] - 7.5) < 1e-9 && Math.abs(b[0] - 7.5) < 1e-9);
  assert.equal(intersectionArea(r2, other), 0);
});

test("detecta cruzamento", () => {
  assert.equal(selfIntersects(sq(0, 0, 1)), false);
  assert.equal(selfIntersects([[0, 0], [1, 1], [1, 0], [0, 1]]), true);
});

test("encostar na divisa com folga e blocos da imagem", async () => {
  const { snapOutside, tilesForView } = await import("../lib/overlap-edit.ts");
  const other = sq(10, 0, 10);
  const p = snapOutside([12, 5], [other], 0.1)!; // dentro: sai pela divisa oeste
  assert.ok(Math.abs(p[0] - 9.9) < 1e-9 && Math.abs(p[1] - 5) < 1e-9, String(p));
  const q = snapOutside([8, 5], [other], 0.5)!; // fora: fica a 0,5 m
  assert.ok(Math.abs(q[0] - 9.5) < 1e-9, String(q));
  const t = tilesForView(-51.3745, 0.2162, -51.3740, 0.2166, 0.02, 20);
  assert.ok(t.length > 0 && t.length <= 80 && t.every(b => b.z === 20 && b.west < b.east && b.south < b.north));
  for (const b of t) assert.ok(b.east > -51.3745 && b.west < -51.3740);
});

test("V de paralela recua na reta apoio→V até sair da vizinha com folga", () => {
  const viz: Pt[] = [[-10, 5], [10, 5], [10, 20], [-10, 20]];
  const r = pullBackAlongRay([0, 0], [0, 10], [viz], 0.1)!;
  assert.ok(Math.abs(r.t - 4.9) < 1e-9);
  assert.equal(r.length, 10);
  // reta oblíqua (45°): a folga perpendicular pede recuo maior ao longo da reta
  const o = pullBackAlongRay([0, 0], [8, 8], [viz], 0.1)!;
  assert.ok(Math.abs(o.t - (5 * Math.SQRT2 - 0.1 * Math.SQRT2)) < 1e-9);
  assert.equal(pullBackAlongRay([0, 0], [0, 4], [viz], 0.1), null); // V fora: nada a fazer
  assert.equal(pullBackAlongRay([0, 6], [0, 10], [viz], 0.1), null); // apoio dentro: não resolve
});

test("V fora da área, mas com o lado para o próximo vértice cruzando a divisa", () => {
  // faixa vizinha x ∈ [4, 6], y ≤ 9; apoio P = (0, 20), V = (0, 10) fora; o lado V→(10, 8) corta a faixa.
  const faixa: Pt[] = [[4, -10], [6, -10], [6, 9], [4, 9]];
  const r = pullBackVertex([0, 20], [0, 10], null, [10, 8], [faixa], 0)!;
  // o lado passa a tocar o canto (6, 9) quando Vy = 10,5 → t = 20 − 10,5 = 9,5
  assert.ok(Math.abs(r.t - 9.5) < 0.05, String(r.t));
  assert.equal(pullBackVertex([0, 20], [0, 10], null, [10, 12], [faixa], 0), null); // não cruza: nada a fazer
});

test("PA1: afastamento único da paralela inteira tira a sobreposição sem recuar só um V", () => {
  // P em y=0 (x=0, 50, 100), paralela a 50 m (V em y=50); vizinha começa em y=45 entre x=40 e 60.
  const ring: Pt[] = [[0, 50], [50, 50], [100, 50], [100, -100], [0, -100]];
  const members = [0, 1, 2].map((i) => ({ i, P: [i * 50, 0] as Pt, u: [0, 1] as Pt }));
  const neighbor: Pt[] = [[40, 45], [60, 45], [60, 80], [40, 80]];
  const d = uniformChainOffset(ring, members, [neighbor], 0.1, 50)!;
  assert.ok(Math.abs(d - 44.9) < 0.01, String(d));
  // Sem vizinha no caminho: mantém o afastamento máximo (serve para voltar a paralela a um valor único).
  assert.equal(uniformChainOffset(ring, members, [[[200, 0], [210, 0], [210, 10], [200, 10]]], 0.1, 50), 50);
});

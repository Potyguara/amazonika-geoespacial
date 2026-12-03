// node --experimental-strip-types --test tests/overlap-edit.test.mts
import assert from "node:assert/strict";
import test from "node:test";
import { intersectionArea, selfIntersects, offsetSide, segmentTouches, type Pt } from "../lib/overlap-edit.ts";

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

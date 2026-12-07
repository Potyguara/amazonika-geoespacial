// node --experimental-strip-types --test tests/auto-polygon.test.mts
import assert from "node:assert/strict";
import test from "node:test";
import { autoPolygon } from "../lib/auto-polygon.ts";

test("poligonal côncava: M pelo ângulo e P em sequência, norte primeiro, horário", () => {
  // Retângulo de marcos com a margem (P) entrando no lado leste.
  const pts = [
    { name: "X-M-0001", latitude: 0.010, longitude: -51.010 }, // NO
    { name: "X-M-0002", latitude: 0.011, longitude: -51.000 }, // NE (mais ao norte)
    { name: "X-M-0003", latitude: 0.000, longitude: -51.000 }, // SE
    { name: "X-M-0004", latitude: 0.000, longitude: -51.010 }, // SO
    { name: "X-P-0010", latitude: 0.008, longitude: -51.004 },
    { name: "X-P-0011", latitude: 0.005, longitude: -51.006 },
    { name: "X-P-0012", latitude: 0.002, longitude: -51.004 },
  ];
  const { order, warnings } = autoPolygon(pts);
  assert.deepEqual(order, ["X-M-0002", "X-P-0010", "X-P-0011", "X-P-0012", "X-M-0003", "X-M-0004", "X-M-0001"]);
  assert.deepEqual(warnings, []);
});

test("menos de 3 pontos pede seleção", () => {
  assert.match(autoPolygon([{ name: "A-M-1", latitude: 0, longitude: 0 }]).warnings[0], /3 vértices/);
});

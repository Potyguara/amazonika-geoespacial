// node --experimental-strip-types --test tests/remeasure-marks.test.mts
import assert from "node:assert/strict";
import test from "node:test";
import { autoMatch, shiftBetween, hasSigmas, remeasurableMarks } from "../lib/remeasure-marks.ts";

const boundary = [
  { name: "M-0299", sigef_vertex_code: "EQGV-M-0299", latitude: 0.5, longitude: -51.4 },
  { name: "M0223", sigef_vertex_code: "EQGV-M-0223", latitude: 0.49, longitude: -51.41 },
  { name: "V001", sigef_vertex_code: "EQGV-V-0112", latitude: 0.48, longitude: -51.4, derived_calculation: { m: "PA1" } },
];

test("casa por nome ou código SIGEF, ignora controle e não oferece V construído", () => {
  const m = autoMatch([
    { name: "m 0299", latitude: 0, longitude: 0, sigma_n_m: 1, sigma_e_m: 1, sigma_u_m: 1 },
    { name: "EQGV-M-0223", latitude: 0, longitude: 0, sigma_n_m: 1, sigma_e_m: 1, sigma_u_m: 1 },
    { name: "EQGV-V-0112", latitude: 0, longitude: 0, sigma_n_m: 1, sigma_e_m: 1, sigma_u_m: 1 },
    { name: "BASE 1", latitude: 0, longitude: 0, sigma_n_m: 1, sigma_e_m: 1, sigma_u_m: 1, point_role: "CONTROL" },
  ], boundary);
  assert.deepEqual(m, { "m 0299": "M-0299", "EQGV-M-0223": "M0223", "EQGV-V-0112": "" });
  assert.equal(remeasurableMarks(boundary).length, 2);
});

test("deslocamento e azimute", () => {
  const d = 3.57 / 110574; // ~3,57 m para o norte
  const s = shiftBetween({ latitude: 0.5, longitude: -51.4 }, { latitude: 0.5 + d, longitude: -51.4 });
  assert.ok(Math.abs(s.distance_m - 3.57) < 0.05, String(s.distance_m));
  assert.ok(s.azimuth_deg < 1 || s.azimuth_deg > 359, String(s.azimuth_deg));
});

test("exige os três sigmas", () => {
  assert.equal(hasSigmas({ name: "x", latitude: 0, longitude: 0, sigma_n_m: 0.01, sigma_e_m: 0.01, sigma_u_m: null }), false);
});

test("ponto remedido com outro nome casa com o marco livre mais próximo (até 10 m)", () => {
  const marks = [
    { name: "P-063", sigef_vertex_code: "CPBR-P-063", latitude: 0, longitude: -51 },
    { name: "P-064", sigef_vertex_code: "CPBR-P-064", latitude: 0.001, longitude: -51 },
  ];
  const pts = [
    { name: "063R", latitude: 0.00001, longitude: -51.00001, sigma_n_m: 0.01, sigma_e_m: 0.01, sigma_u_m: 0.02 },
    { name: "LONGE", latitude: 0.01, longitude: -51, sigma_n_m: 0.01, sigma_e_m: 0.01, sigma_u_m: 0.02 },
    { name: "BASE", latitude: 0, longitude: -51, sigma_n_m: 0, sigma_e_m: 0, sigma_u_m: 0, point_role: "CONTROL" },
  ];
  assert.deepEqual(autoMatch(pts, marks), { "063R": "P-063", LONGE: "" });
});

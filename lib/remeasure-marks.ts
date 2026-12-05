/**
 * Marcos remedidos em campo (ex.: deslocados para sair de uma sobreposição).
 * Casa os pontos de um novo relatório GNSS com os marcos do perímetro e mede
 * o deslocamento de cada um. Nada aqui altera a peça: só calcula.
 */

export type RemeasureMark = { name: string; sigef_vertex_code?: string; latitude: number | null; longitude: number | null;
  derived_calculation?: unknown };
export type RemeasurePoint = { name: string; latitude: number | null; longitude: number | null;
  sigma_n_m: number | null; sigma_e_m: number | null; sigma_u_m: number | null; point_role?: string };

export const normId = (text: string) => text.toUpperCase().normalize("NFD")
  .replace(/[\u0300-\u036f]/g, "").replace(/[^A-Z0-9]/g, "");

/** Marcos que podem ser remedidos: medidos em campo (os V construídos se recalculam, não se remedem). */
export function remeasurableMarks<T extends RemeasureMark>(boundary: T[]): T[] {
  return boundary.filter((b) => !b.derived_calculation);
}

/** Para cada ponto novo (exceto bases de controle), o marco do perímetro de mesmo nome ou código SIGEF. */
export function autoMatch(points: RemeasurePoint[], boundary: RemeasureMark[]): Record<string, string> {
  const marks = remeasurableMarks(boundary);
  const out: Record<string, string> = {};
  for (const p of points) {
    if (p.point_role === "CONTROL") continue;
    const id = normId(p.name);
    const hit = marks.find((b) => normId(b.name) === id || (b.sigef_vertex_code && normId(b.sigef_vertex_code) === id));
    out[p.name] = hit ? hit.name : "";
  }
  return out;
}

/** Deslocamento horizontal (m) e azimute geodésico (graus a partir do norte verdadeiro), GRS80 local. */
export function shiftBetween(from: { latitude: number; longitude: number }, to: { latitude: number; longitude: number }) {
  const a = 6378137, f = 1 / 298.257222101, e2 = f * (2 - f);
  const phi = ((from.latitude + to.latitude) / 2) * Math.PI / 180;
  const w = Math.sqrt(1 - e2 * Math.sin(phi) ** 2);
  const M = a * (1 - e2) / w ** 3, N = a / w;
  const dN = (to.latitude - from.latitude) * Math.PI / 180 * M;
  const dE = (to.longitude - from.longitude) * Math.PI / 180 * N * Math.cos(phi);
  const az = (Math.atan2(dE, dN) * 180 / Math.PI + 360) % 360;
  return { distance_m: Math.hypot(dE, dN), azimuth_deg: az, dE, dN };
}

export const hasSigmas = (p: RemeasurePoint) =>
  [p.sigma_n_m, p.sigma_e_m, p.sigma_u_m].every((v) => typeof v === "number" && Number.isFinite(v) && v > 0);

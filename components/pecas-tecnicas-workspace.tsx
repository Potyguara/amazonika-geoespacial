"use client";
import {CartographicCatalog,type CartographicProfile} from "@/components/cartographic-catalog";

import { Component, type ReactNode, useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, Download, FileText, Map, X } from "lucide-react";
import { SituationMapPreview, type SituationSnapshot } from "@/components/situation-map-preview";
import { Pa2WitnessMap } from "@/components/pa2-witness-map";
import { trackedFetch } from "@/components/app-feedback";
import { BoundaryOrderMap } from "@/components/boundary-order-map";
import { InpeCbersSceneSearch } from "@/components/inpe-cbers-scene-search";
import { Ps4EvidencePanel } from "@/components/ps4-evidence-panel";
import { Ps4RasterDiagnosticCard } from "@/components/ps4-raster-diagnostic-card";
import { Ps4CheckpointAnalysis } from "@/components/ps4-checkpoint-analysis";
import { Pb1SheetLookup } from "@/components/pb1-sheet-lookup";
import { getApiUrl } from "@/lib/api";
import { buildPs4Closure } from "@/lib/ps4-closure";
import { lonLatToSirgasUtm } from "@/lib/utm-sirgas-preview";
import { autoMatch, hasSigmas, remeasurableMarks, shiftBetween } from "@/lib/remeasure-marks";
import { distToRing, intersectionArea, offsetSide, pointInRing, pullBackAlongRay, segmentTouches, selfIntersects, snapOutside, tilesForView, uniformChainOffset } from "@/lib/overlap-edit";
import { estimatePs4NormalAltitudes } from "@/lib/ps4-normal-altitude-preview";
import { evaluatePs4Controls, type Ps4Quality, type Ps4Control } from "@/lib/ps4-quality";
import { autoPolygon } from "@/lib/auto-polygon";
import { localDraftKey as ownerDraftKey } from "@/lib/local-draft";

export type ProfessionalDocumentProfile = {
  full_name: string;
  rg: string;
  cpf: string;
  profession: string;
  specialization: string;
  crea: string;
  visto: string;
  incra_code: string;
  art: string;
};

export const PLANT_OPTIONS = [
  ["title", "Título e identificação da planta"],
  ["grid", "Grade UTM georreferenciada"],
  ["north", "Seta do norte / orientação"],
  ["scale_text", "Escala numérica (1:...)"],
  ["scale_bar", "Escala gráfica"],
  ["vertex_labels", "Rótulos dos vértices"],
  ["azimuths", "Azimutes dos segmentos"],
  ["distances", "Distâncias dos segmentos"],
  ["confrontants", "Rótulos de confrontantes"],
  ["coordinates", "Quadro de coordenadas"],
  ["situation", "Planta de situação"],
  ["technical_stamp", "Carimbo do responsável técnico"],
  ["magnetic_declination", "Declinação magnética (WMM2025 automática ou manual)"],
] as const;
export type PlantElementKey = (typeof PLANT_OPTIONS)[number][0];
export type PlantElementFlags = Record<PlantElementKey, boolean>;
export const DEFAULT_PLANT_ELEMENTS: PlantElementFlags = {
  title: true, grid: true, north: true, scale_text: true,
  scale_bar: false, vertex_labels: true, azimuths: true,
  distances: true, confrontants: true, coordinates: true,
  situation: true, technical_stamp: true, magnetic_declination: true,
};

export type PecasPolygon = {
  id: string;
  name: string;
  vertices: string[];
  coordinates?: Array<[number,number]>;
  confrontants: string[];
  altitudes: string[];
  vertexDetails?: Array<Record<string, unknown>>;
  areaHa: number;
  perimeterM: number;
};

export type PecasData = {
  title: string;
  plantHeading: string;
  memorialHeading: string;
  owner: string;
  rg: string;
  cpf: string;
  address: string;
  croqui: boolean;
  format: "A4" | "A3" | "A2" | "A1" | "A0";
  orientation: "paisagem" | "retrato";
  layoutTemplate: "lateral" | "inferior" | "classic_lateral" | "cartographic_frame" | "modern_lateral";
  scale: string;
  customScale: string;
};

type TopconPoint = {
  name: string;
  northing_m: number;
  easting_m: number;
  elevation_reported_m: number;
  latitude: number | null;
  longitude: number | null;
  sigma_n_m: number | null;
  sigma_e_m: number | null;
  sigma_hz_m: number | null;
  sigma_u_m: number | null;
  point_role: "CONTROL" | "UNCLASSIFIED";
  ellipsoidal_height_reported_m?: number | null;
  sigma_source?: string | null;
  sigma_vector_estimate?: { sigma_lat_m: number; sigma_lon_m: number; sigma_h_m: number;
    baselines: string[]; method: string } | null;
};
export type TopconBoundaryPoint = Omit<TopconPoint, "point_role" | "elevation_reported_m"> & {
  elevation_reported_m: number | null;
  sigef_vertex_code: string;
  sigef_method: string;
  boundary_type: string;
  boundary_detail?: string;
  confrontant: string;
  ellipsoidal_height_m: number | null;
  sigma_lon_m: number | null;
  sigma_lat_m: number | null;
  sigma_reference_confirmed?: boolean;
  sigma_h_m: number | null;
  confrontant_cns: string;
  confrontant_registration: string;
  height_reference_confirmed: boolean;
  point_role: "BOUNDARY";
  parcel_number: string;
  parcel_name: string;
  derived_physical_altitude_m?: number | null;
  derived_physical_model?: "HN" | "H" | null;
  /** true só quando a HN/H veio da conversão oficial (fator do modelo IBGE no próprio ponto). */
  derived_physical_official?: boolean;
  sigma_suggestion_e_m?: number | null;
  sigma_suggestion_n_m?: number | null;
  sigma_suggestion_h_m?: number | null;
  derived_calculation?: Record<string, unknown> | null;
};
type PaLine = { a: string; b: string; offset: string; side: "LEFT" | "RIGHT"; offsetSigma: string;
  /** Afastamento próprio em cada ponto (ex.: barco ancorado a distâncias diferentes da margem). */
  perPoint?: boolean; offsetB?: string; offsetSigmaB?: string;
  direction?: "PERPENDICULAR" | "AZIMUTH"; azA?: string; azB?: string; azSigma?: string };
const emptyPaLine: PaLine = { a: "", b: "", offset: "", side: "LEFT", offsetSigma: "" };
type PaChainVertex = {
  sequence: number; support_point: string; position: "START" | "INTERNAL" | "END";
  easting_m: number; northing_m: number; longitude: number | null; latitude: number | null;
  height_m: number | null; height_source: string | null; reference_points?: string[];
  sigma_e_m: number | null; sigma_n_m: number | null; sigma_horizontal_m: number | null; sigma_h_m: number | null;
  turn_angle_deg: number; miter_factor: number; is_support_point?: boolean;
  /** PT5/PT6: observações de campo do vértice (distância, direção, segundo ponto). */
  observations?: Record<string, unknown>;
};
type PaChainResult = {
  method: string; operation: "OFFSET_POLYLINE" | "RADIATION" | "LINEAR_INTERSECTION"; offset_m: number; vertex_type?: string; side: string; offset_sigma_m: number | null;
  end_mode: string; support_points: string[]; sigma_model: string | null; vertices: PaChainVertex[]; warnings: string[];
  anchor_start?: string | null; anchor_end?: string | null;
  offset_from_mark?: { mark: string; line: string[]; offset_m: number; offset_sigma_m: number | null; side: string } | null;
};
type PaChain = {
  id: string; points: string[]; offset: string; side: "LEFT" | "RIGHT"; offsetSigma: string;
  /** Como o afastamento foi obtido: documento (σ 0) ou medição (σ informado pelo RT). */
  offsetSource?: "" | "DOC" | "MEDIDO";
  /** Afastamento medido em cada ponto (desmarcado "mesmo valor para todos"), com o σ de cada medição. */
  offsetPerPoint?: boolean; offsets?: Record<string, string>; offsetSigmas?: Record<string, string>;
  endMode: "PERPENDICULAR" | "NONE"; replace: boolean;
  /** Afastamento tirado do marco M da ponta (START/END) em vez de digitado. */
  offsetFrom?: "" | "START" | "END";
  result: PaChainResult | null; error: string; insertedNames: string[];
  /** Método da cadeia (Plinio, 10/12/2026): PA1 só com afastamento único; distâncias diferentes = PT5 ou PT6. */
  fieldMethod?: "PA1" | "PT5" | "PT6";
  /** PT5: como a direção foi observada; valor por ponto (graus) e σ da direção (graus). */
  dirMode?: "PERPENDICULAR" | "ANGLE" | "AZIMUTH"; directions?: Record<string, string>; angleSigma?: string;
  /** PT6: distância do vértice ao P vizinho e σ. */
  seconds?: Record<string, string>; secondSigmas?: Record<string, string>;
  /** Pontos retirados do perímetro na inserção, para desfazer. */
  removed?: TopconBoundaryPoint[];
  /** Histórico de afastamentos alterados depois da inserção (ex.: V afastado da divisa vizinha). */
  offsetAdjustments?: Array<{ point: string; from: number | null; to: number; at: string; reason: string;
    vertex?: string; v_from?: { longitude: number; latitude: number } }>;
};
const newPaChain = (n: number): PaChain => ({ id: "C" + n + "-" + Date.now().toString(36), points: [], offset: "", side: "LEFT",
  offsetSigma: "", endMode: "PERPENDICULAR", replace: true, result: null, error: "", insertedNames: [] });
type TopconReview = {
  ready_for_geometry?: boolean;
  ready_for_ods: boolean;
  missing_sigmas?: string[];
  errors: string[];
  warnings: string[];
  vertex_count: number;
  area_ha: number | null;
  perimeter_m: number | null;
  geometry: Record<string, unknown> | null;
  parcel_geometries?: Array<{ number: string; name: string; geometry: Record<string, unknown> }>;
};

type TopconPreview = {
  source: "TOPCON_TOOLS";
  filename: string;
  project: Record<string, string | number | null>;
  points: TopconPoint[];
  point_count: number;
  observations?: Array<{ baseline: string; horizontal_rms_m: number; vertical_rms_m: number;
    sigma_x_m: number; sigma_y_m: number; sigma_z_m: number; solution_type: string }>;
  solution: Array<{
    baseline: string; distance_m: number; solution_type: string;
    orbit: string; pdop: number; hdop: number; vdop: number;
  }>;
  sessions: Array<{
    point: string; started_at_reported: string; ended_at_reported: string;
    duration: string; method: string; antenna: string; interval_ms: string;
  }>;
  checks: { errors: string[]; warnings: string[] };
  ready_for_sigef: false;
};

type Pb1Source = {catalog_profile?:CartographicProfile;sheet:string;product:string;accuracy_reference:string;vertical_datum:string;
  scale?:string;pec?:string;vertical_kind?:string;source_model?:string;vertical_reference?:string};
function sourceFromCatalog(p:CartographicProfile,old:Pb1Source):Pb1Source {
  const kind=p.vertical_kind.toUpperCase();
  const vertical_kind=kind==="NORMAL"||kind.includes("NORMAL")?"NORMAL":
    kind==="ORTHOMETRIC"||kind.includes("ORTOMÉTR")||kind.includes("ORTOMETR")?"ORTHOMETRIC":
    kind==="ELLIPSOIDAL"||kind.includes("ELIPSOID")?"ELLIPSOIDAL":"";
  const modelText=(p.source_model+" "+p.vertical_kind).toUpperCase();
  const source_model=vertical_kind==="ELLIPSOIDAL"?"NONE":
    ["HGEOHNOR2020","MAPGEO2015","MAPGEO2010"].find(m=>modelText.includes(m))??"";
  // A classe bibliográfica é preservada no perfil, mas não convertida em precisão comprovada.
  const pec=/^PEC [ABC]$/i.test(p.pec.trim())?p.pec.trim().toUpperCase():"";
  return {...old,catalog_profile:p,product:[p.name,p.product].filter(Boolean).join(" — "),
    scale:(()=>{const digits=p.scale.replaceAll(" ","").replaceAll(".","").replace(/^1:/,"");
      return /^[0-9]+$/.test(digits)&&Number(digits)>0&&Number(digits)<=1000000?digits:"";})(),
    pec,vertical_kind,source_model,
    vertical_datum:p.vertical_datum,vertical_reference:p.vertical_reference,
    accuracy_reference:p.accuracy_reference};
}

const PB1_SCALE_OPTIONS=["10000","25000","50000","100000","Outra"];
const PB1_PEC_OPTIONS=["PEC A","PEC B","PEC C","PEC-PCD A","PEC-PCD B","PEC-PCD C","PEC-PCD D","Outra"];
const PB1_DATUM_OPTIONS=["Santana — AP","Imbituba — SC","GRS80 — SIRGAS 2000 (elipsoidal)","Referência local","Outro"];
const PB1_MODEL_OPTIONS=["MAPGEO2010","MAPGEO2015","hgeoHNOR2020","EGM96","EGM2008","NONE","Outro"];
const PB1_KIND_OPTIONS=[["NORMAL","Altitude normal (HN)"],["ORTHOMETRIC","Altitude ortométrica (H)"],["ELLIPSOIDAL","Altitude geométrica (h)"],["OTHER","Outra referência"]];
const PB1_PEC_MM:Record<string,[number,number]>={"PEC A":[0.5,0.3],"PEC B":[0.8,0.5],"PEC C":[1,0.6]};

export type RemeasureLogEntry = { at: string; file: string; reason: string; mark: string; code: string; new_point: string;
  old: { latitude: number; longitude: number; h: number | null; sigma_n: number | null; sigma_e: number | null; sigma_u: number | null };
  new: { latitude: number; longitude: number; h: number | null; sigma_n: number | null; sigma_e: number | null; sigma_u: number | null };
  shift_m: number; azimuth_deg: number };
export type TopconDraft = {
  version: 1;
  remeasure_log?: RemeasureLogEntry[];
  preview: TopconPreview | null;
  boundary: TopconBoundaryPoint[];
  vertical_model: "hgeoHNOR2020" | "MAPGEO2015";
  vertical_factors: Record<string, string>;
  vertical_factor_uncertainty?: Record<string, number>;
  vertical_origin: string;
  vertical_confirmed: Record<string, boolean>;
  vertical_calculated: Array<{
    name: string; ellipsoidal_height_m: number;
    normal_height_m?: number; orthometric_height_m?: number;
    conversion_factor_m?: number; eta_m?: number; geoid_undulation_m?: number;
  }> | null;
  municipalities: string;
  situation: string;
  cns: string;
  registration: string;
  area_nature?:string;
  sncr?:string;
  stage: number;
  premium_step?:number;
  step_order?:number;
  replaced_parcels?: string; replaced_justification?: string; replaced_kind?: string; replaced_kinds?: Record<string, string>;
  // Última análise de sobreposição (vale enquanto a assinatura da geometria e as parcelas substituídas forem as mesmas).
  overlap_review?: Record<string, unknown> & { signature: string; analyzed_at?: string };
  // Antigo: um plano por base+parcela (colidia com várias sobreposições na mesma parcela).
  overlap_plans?: Record<string, Record<string, [number, number]>>;
  overlap_plan?: AdjustmentPlan;
  // Pré-validação SIGEF e planta/memorial: valem enquanto a assinatura dos dados for a mesma.
  sigef_prevalidation?: { signature: string; review: { status: string; errors: string[]; warnings: string[];
    parcels: Array<{ number: string; area_ha: number }> } };
  plant_pdf?: { key: string };
  ps4_closure?: { start: string; confirmed: boolean; signature?: string };
  ps4_selected_scene?: string;
  construction_skipped?: boolean;
  construction_requested?: boolean;
  ps4_ortho_report?: {scene_id:string;reference:string;rms_m:number|null;reviewed_by_rt:boolean};
  official_overlap?: {signature:string;status:string;complete:boolean;count:number};
  ps4_quality?: Ps4Quality & {source:string;filename:string;scene_id:string};
  pb1_draft?: Array<{name:string;sigef_vertex_code?:string;latitude:number;longitude:number;source_elevation_m:number|null;raster_sha256:string;created_at:string}>;
  pb1_closure?: {start:string;confirmed:boolean;signature?:string};
  pb1_source?: Pb1Source;
  ps4_draft?: Array<{
    name: string; latitude: number; longitude: number; scene_id: string; created_at: string;
  }>;
  construction?: {
    method: "PA1" | "PA2" | "PT8" | "PS4" | "PB1" | "PS1";
    pa2_variant: "SUPPORT_LINE" | "INTERSECTION" | "OFFSET_LINES" | "CHAIN";
    pa_lines?: PaLine[];
    pa_chains?: PaChain[];
    witnesses: string[];
    distance: string;
    side: "LEFT" | "RIGHT" | "FORWARD" | "BACKWARD";
    crs_confirmed: boolean;
    insert_after: string;
    hint: { longitude: number; latitude: number } | null;
    last_result: Record<string, unknown> | null;
  };
};

// GEO125_SIGEF_CANONICAL_ORDER_V1
// Aplicada apenas ao payload da ODS, sem deslocar geometria ou modificar
// os dados do projeto. O servidor permanece responsavel pela validacao.
type Geo125SigefVertex = {
  latitude: number; longitude: number;
  boundary_type?: string; boundary_detail?: string; confrontant?: string;
  confrontant_cns?: string; confrontant_registration?: string;
};
function geo125CanonicalSigefOrder<T extends Geo125SigefVertex>(source: T[]): {
  vertices: T[]; reversed: boolean; rotated: boolean;
} {
  if (source.length < 3) throw new Error("SIGEF: perímetro com menos de três vértices.");
  if (source.some(v => !Number.isFinite(v.latitude) || !Number.isFinite(v.longitude)))
    throw new Error("SIGEF: coordenadas inválidas na ordenação.");
  // Cálculo robusto do sinal em coordenadas métricas locais; o backend faz
  // a revisão geodésica definitiva do sentido e da validade do polígono.
  const lat0 = source[0].latitude, lon0 = source[0].longitude;
  const cos0 = Math.cos(lat0 * Math.PI / 180);
  const xy = source.map(v => ({
    x: (v.longitude - lon0) * 111320 * cos0,
    y: (v.latitude - lat0) * 111132,
  }));
  const doubleArea = xy.reduce((sum, p, i) => {
    const next = xy[(i + 1) % xy.length];
    return sum + p.x * next.y - next.x * p.y;
  }, 0);
  if (!Number.isFinite(doubleArea) || Math.abs(doubleArea) < 1e-7)
    throw new Error("SIGEF: perímetro degenerado; revise os vértices antes da ODS.");
  const reversed = doubleArea > 0; // lon=eixo X, lat=eixo Y: CCW > 0
  const count = source.length;
  // O confrontante e o tipo de limite pertencem ao segmento que parte
  // deste vertice e chega ao proximo. Ao inverter, migram do vertice
  // anterior, sem trocar atributos como codigo, h, metodo ou sigmas.
  const oriented: T[] = reversed ? Array.from({length: count}, (_, j) => {
    const oldIndex = j === 0 ? 0 : count - j;
    const vertex = source[oldIndex];
    const preceding = source[(oldIndex + count - 1) % count];
    return { ...vertex,
      boundary_type: preceding.boundary_type,
      boundary_detail: preceding.boundary_detail,
      confrontant: preceding.confrontant,
      confrontant_cns: preceding.confrontant_cns,
      confrontant_registration: preceding.confrontant_registration,
    } as T;
  }) : source.slice();
  let north = 0;
  for (let i = 1; i < oriented.length; i++) {
    if (oriented[i].latitude > oriented[north].latitude ||
       (oriented[i].latitude === oriented[north].latitude &&
        oriented[i].longitude < oriented[north].longitude)) north = i;
  }
  return {vertices: [...oriented.slice(north), ...oriented.slice(0, north)],
    reversed, rotated: north !== 0};
}

const SIGEF_POSITION_METHODS = [
  ["PG1", "Relativo estático"], ["PG2", "Relativo estático-rápido"],
  ["PG3", "Relativo semicinemático"], ["PG4", "Relativo cinemático"],
  ["PG5", "Relativo a partir de códigos"], ["PG6", "RTK convencional / RTPPP"],
  ["PG7", "RTK em rede"], ["PG8", "DGPS"],
  ["PG9", "Posicionamento por Ponto Preciso"], ["PT1", "Poligonação"],
  ["PT2", "Triangulação"], ["PT3", "Trilateração"],
  ["PT4", "Triangulateração"], ["PT5", "Irradiação"],
  ["PT6", "Interseção linear"], ["PT7", "Interseção angular"],
  ["PT8", "Alinhamento"], ["PT9", "Estação livre"],
  ["PA1", "Paralela"], ["PA2", "Interseção de retas"],
  ["PA3", "Projeção técnica"], ["PS1", "Aerofotogrametria"],
  ["PS2", "Radar aerotransportado"], ["PS3", "Laser scanner aerotransportado"],
  ["PS4", "Sensores orbitais"], ["PB1", "Base cartográfica com precisão conhecida"],
  ["PB2", "Base cartográfica sem precisão conhecida"],
] as const;
const SIGEF_BOUNDARY_TYPES = [
  ["LA1","Cerca"],["LA1","Cerca viva"],["LA2","Muro"],
  ["LA3","Estrada"],["LA3","Estrada interna"],["LA3","Estrada municipal"],["LA3","Estrada vicinal"],["LA3","Rodovia"],["LA3","Ramal"],
  ["LA4","Vala"],["LA5","Canal"],["LA6","Linha ideal"],
  ["LA7","Ferrovia"],["LA7","Limite artificial não tipificado"],
  ["LN1","Corpo d'água ou curso d'água"],["LN1","Arroio"],["LN1","Córrego"],["LN1","Igarapé"],["LN1","Rio"],["LN1","Ribeirão"],["LN1","Sanga"],
  ["LN2","Linha de cumeada"],["LN3","Grota"],["LN4","Crista de encosta"],["LN5","Pé de encosta"],["LN6","Limite natural não tipificado"],
] as const;
const boundarySelection=(code?:string,detail?:string)=>{
  const exact=SIGEF_BOUNDARY_TYPES.find(([c,l])=>c===code&&l===detail);
  const fallback=exact??SIGEF_BOUNDARY_TYPES.find(([c])=>c===code);
  return fallback?fallback.join("|"):"";
};
const boundaryLabel=(code?:string,detail?:string)=>boundarySelection(code,detail).split("|")[1]||code||"—";



function groupTopconParcels(points: TopconBoundaryPoint[], fallback: string) {
  const groups = new globalThis.Map<string, { number: string; name: string; vertices: TopconBoundaryPoint[] }>();
  // A denominação é da parcela, não do vértice: vértices inseridos depois (V de paralela, adotados do
  // vizinho, remedidos) podem vir com outro nome ou vazio. Vale a denominação mais frequente do número.
  const names = new globalThis.Map<string, globalThis.Map<string, number>>();
  for (const point of points) {
    const number = point.parcel_number.trim();
    const name = (point.parcel_name ?? "").trim();
    if (!number || !name) continue;
    const m = names.get(number) ?? new globalThis.Map<string, number>();
    m.set(name, (m.get(name) ?? 0) + 1); names.set(number, m);
  }
  for (const point of points) {
    const number = point.parcel_number.trim();
    if (!number) throw new Error(`Ponto ${point.name}: informe o número da parcela.`);
    const counts = [...(names.get(number) ?? new globalThis.Map<string, number>()).entries()].sort((a, b) => b[1] - a[1]);
    const name = counts[0]?.[0] || fallback.trim() || `Parcela ${number}`;
    const parcel = groups.get(number);
    if (parcel) parcel.vertices.push(point);
    else groups.set(number, { number, name, vertices: [point] });
  }
  if (groups.size > 50) throw new Error("Máximo de 50 parcelas por exportação.");
  return [...groups.values()];
}

type PdfPart = "planta" | "memorial";

type Props = {
  open: boolean;
  onClose: () => void;
  data: PecasData;
  onDataChange: (key: keyof PecasData, value: string | boolean) => void;
  onLegalMetadataChange: (values: Record<string,string>) => void;
  polygons: PecasPolygon[];
  importedMetadata?: Record<string, string> | null;
  selectedIds: string[];
  rasterKey: string;
  onSelect: (id: string, checked: boolean) => void;
  onRenamePolygon: (id: string, name: string) => void;
  onRenameVertex: (id: string, index: number, name: string) => void;
  onConfrontant: (id: string, index: number, value: string) => void;
  onAdoptTopconParcels: (parcels: Array<{
    number: string; name: string; vertices: TopconBoundaryPoint[];
  }>) => void;
  onResetTopconWork?: () => void;
  onRemovePolygon?: (id: string) => void;
  memorialText: string;
  memorialLoading: boolean;
  externalError?: string | null;
  onGenerateMemorial: () => Promise<void>;
  onBuildPdf: () => Promise<Blob>;
  onDownloadDocx: () => Promise<void>;
  onBuildReport: (kind: "area" | "vertices", municipality: string) => Promise<Blob>;
  onExportPolygon: (id: string, format: "txt" | "kml" | "shp") => Promise<void>;
  onDownloadSigef: () => Promise<void>;
  sigefAvailable: boolean;
  rtProfile: ProfessionalDocumentProfile | null;
  rtLoading: boolean;
  rtError: string;
  onRtChange: (key: keyof ProfessionalDocumentProfile, value: string) => void;
  onRtReload: () => void;
  situationGeometry: Record<string, unknown>;
  situationKey: string;
  situationSaved: SituationSnapshot | null;
  onSaveSituation: (snapshot: SituationSnapshot) => void;
  elements: PlantElementFlags;
  onToggleElement: (key: PlantElementKey, checked: boolean) => void;
  declination: string;
  onDeclinationChange: (value: string) => void;
  surveyDate: string;
  onSurveyDateChange: (value: string) => void;
  onSavePiece: (memorialDraft: string, topconDraft: TopconDraft) => Promise<string>;
  loadedTopconDraft?: TopconDraft | null;
  loadedTopconRevision?: number;
  onSaveMemorial: (text: string | null) => void;
  loadedMemorialDraft?: string | null;
  loadedPieceId?: string | null;
  /** Planta + memorial já emitidos para esta peça (documento salvo no servidor). */
  savedPdfDocumentId?: string | null;
};

/** JSON estável: chaves ordenadas, nulos/indefinidos fora e números arredondados (1e-9).
 * Assim a mesma peça, salva e reaberta, gera a mesma assinatura. */
export function stableKey(value: unknown): string {
  const norm = (v: unknown): unknown => {
    if (v === null || v === undefined) return undefined;
    if (typeof v === "number") return Number.isFinite(v) ? Math.round(v * 1e9) / 1e9 : String(v);
    if (Array.isArray(v)) return v.map((x) => { const n = norm(x); return n === undefined ? null : n; });
    if (typeof v === "object") {
      const out: Record<string, unknown> = {};
      for (const k of Object.keys(v as Record<string, unknown>).sort()) {
        const n = norm((v as Record<string, unknown>)[k]);
        if (n !== undefined) out[k] = n;
      }
      return out;
    }
    return v;
  };
  return JSON.stringify(norm(value)) ?? "";
}

// CPF 000.000.000-00 e CNPJ 00.000.000/0000-00: é o formato que a macro da planilha SIGEF confere.
export function maskCpfCnpj(value: string): string {
  const d = value.replace(/\D/g, "").slice(0, 14);
  if (d.length <= 11) return d.replace(/^(\d{3})(\d)/, "$1.$2").replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3").replace(/\.(\d{3})(\d{1,2})$/, ".$1-$2");
  return d.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{0,2})$/, "$1.$2.$3/$4-$5").replace(/-$/, "");
}
export function cpfCnpjProblem(value: string): string {
  const d = value.replace(/\D/g, "");
  if (!d) return "";
  const dv = (base: string, weights: number[]) => { const r = base.split("").reduce((a, c, i) => a + Number(c) * weights[i], 0) % 11; return r < 2 ? 0 : 11 - r; };
  if (d.length === 11) {
    if (/^(\d)\1+$/.test(d)) return "CPF inválido.";
    const a = dv(d.slice(0, 9), [10, 9, 8, 7, 6, 5, 4, 3, 2]), b = dv(d.slice(0, 10), [11, 10, 9, 8, 7, 6, 5, 4, 3, 2]);
    return a === Number(d[9]) && b === Number(d[10]) ? "" : "CPF inválido: confira os dígitos.";
  }
  if (d.length === 14) {
    if (/^(\d)\1+$/.test(d)) return "CNPJ inválido.";
    const a = dv(d.slice(0, 12), [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]), b = dv(d.slice(0, 13), [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]);
    return a === Number(d[12]) && b === Number(d[13]) ? "" : "CNPJ inválido: confira os dígitos.";
  }
  return "Informe o CPF (11 dígitos) ou o CNPJ (14 dígitos).";
}

const premiumSteps = [
  { title: "Importação GNSS", detail: "Pontos e precisões TOPCON", stage: 0, target: "geo96-import" },
  { title: "Vértices do divisor", detail: "Seleção e ordenamento", stage: 0, target: "geo96-vertices" },
  { title: "Conversão altimétrica", detail: "Fator IBGE dos marcos e pontos medidos", stage: 0, target: "geo96-altimetry" },
  { title: "Construção de vértices", detail: "PA1/PA2, PB1 ou PS4 (se precisar)", stage: 0, target: "geo96-ps4" },
  { title: "Áreas e vértices", detail: "Parcela M–V consolidada", stage: 1, target: "" },
  { title: "Identificação jurídica", detail: "Titular, matrícula e situação", stage: 4, target: "geo97-legal" },
  { title: "Sobreposições SIGEF", detail: "SIGEF Mensais e Brasil", stage: 0, target: "geo97-overlaps" },
  { title: "Memorial", detail: "Conferência dos segmentos", stage: 2, target: "" },
  { title: "Planta", detail: "Prévia e elementos", stage: 3, target: "" },
  { title: "Revisão e exportação", detail: "Documentos preliminares", stage: 4, target: "geo97-export" },
] as const;


// Índices das etapas (Áreas e vértices e Identificação vêm antes das Sobreposições:
// a ODS simulada precisa de método, tipo de limite, confrontantes e titular preenchidos).
// step_order 4 (Plinio, 04/12/2026): Conversão altimétrica (2) antes da Construção (3), porque PA1/PA2
// precisam das altitudes dos marcos. Os V construídos depois também precisam do fator do IBGE:
// as etapas seguintes ficam bloqueadas até eles terem altitude (volta-se à Conversão para incluí-los).
const STEP_ALT = 2, STEP_BUILD = 3, STEP_AREAS = 4, STEP_LEGAL = 5, STEP_OVERLAPS = 6;

const IBGE_HGEOHNOR_URL = "https://www.ibge.gov.br/geociencias/informacoes-sobre-posicionamento-geodesico/servicos-para-posicionamento-geodesico/31283-hgeohnor2020-modeloconversaoaltitudesgeometricasgnss-datumverticalsgb.html";

const fileSlug = (value: string) => value.trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 80) || "imovel";

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 3000);
}

type GeoJsonArea = { type: string; coordinates: unknown };
type VertexHint = { vertex: string; method: string; boundary_type: string; inside: boolean; to_boundary_m: number;
  boundary_point: [number, number]; nearest_vertex_m: number | null; nearest_vertex: [number, number] | null; tolerance_m: number };

/** Rings (lon/lat) de Polygon/MultiPolygon GeoJSON. */
function geoRings(g: GeoJsonArea | null | undefined): Array<Array<[number, number]>> {
  if (!g) return [];
  if (g.type === "Polygon") return g.coordinates as Array<Array<[number, number]>>;
  if (g.type === "MultiPolygon") return (g.coordinates as Array<Array<Array<[number, number]>>>).flat();
  if (g.type === "GeometryCollection") return [];
  return [];
}

type CorrectionPoint = { longitude: number; latitude: number; easting_m: number; northing_m: number };
type OverlapCorrection = { utm_zone: number; hemisphere: string; strategy: string; margin_m: number;
  vertices: Array<{ vertex: string; method: string; rule: string; inside: boolean; original: CorrectionPoint; proposed: CorrectionPoint;
    displacement_m: number; azimuth_deg: number; tolerance_m: number; neighbor_vertex_m: number | null }>;
  area_before_m2: number; area_after_m2: number | null; overlap_before_m2: number; overlap_after_m2: number | null;
  valid: boolean; notes: string[]; applied_to_piece: boolean;
  // RECORTAR: anel proposto inteiro, vértices novos (depois de qual) e retirados.
  ring?: Array<{ vertex: string | null; new: boolean; longitude: number; latitude: number; easting_m: number; northing_m: number }>;
  inserted?: Array<{ after: string | null; longitude: number; latitude: number; easting_m: number; northing_m: number }>;
  removed?: string[] };

/** Plano de ajustes da peça inteira: todas as sobreposições e a parte fora da gleba juntas. */
export type AdjustmentPlan = {
  moves: Record<string, [number, number]>;
  inserts: Record<string, Array<[number, number]>>;
  removed: string[];
  adopted_codes: Record<string, string>;
};
export const EMPTY_PLAN: AdjustmentPlan = { moves: {}, inserts: {}, removed: [], adopted_codes: {} };
export const planIsEmpty = (p?: AdjustmentPlan | null) => !p || (!Object.keys(p.moves).length
  && !Object.values(p.inserts).some(v => v.length) && !p.removed.length);
// Vértice novo do plano: código provisório (o definitivo sai na ODS simulada).
const NEW_PREFIX = "NOVO:";
export const isPlanNew = (code: string) => code.startsWith(NEW_PREFIX);
const vCode = (v: Record<string, unknown>) => String(v.sigef_vertex_code ?? v.name ?? "");

/** Anel da parcela com retiradas e vértices novos do plano; withMoves também aplica os deslocamentos. */
export function planRing(vertices: Array<Record<string, unknown>>, plan: AdjustmentPlan, withMoves = false): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  for (const v of vertices) {
    const code = vCode(v);
    if (!plan.removed.includes(code)) {
      const m = withMoves ? plan.moves[code] : undefined;
      out.push(m ? { ...v, longitude: m[0], latitude: m[1] } : v);
    }
    (plan.inserts[code] ?? []).forEach((p, k) => {
      const id = `${NEW_PREFIX}${code}:${k}`; const m = withMoves ? plan.moves[id] : undefined;
      out.push({ ...v, sigef_vertex_code: id, name: id, longitude: m ? m[0] : p[0], latitude: m ? m[1] : p[1], adjustment_new: true });
    });
  }
  return out;
}

/** Junta ao plano uma correção calculada sobre o anel atual do plano (moves já aplicados). */
export function mergeCorrection(plan: AdjustmentPlan, original: Array<Record<string, unknown>>, fix: OverlapCorrection,
  adopted: Record<string, string> = {}): AdjustmentPlan {
  const next: AdjustmentPlan = { moves: { ...plan.moves }, inserts: { ...plan.inserts }, removed: [...plan.removed],
    adopted_codes: { ...plan.adopted_codes } };
  // Deslocamento de vértice novo vira nova posição dele no próprio plano.
  const setPoint = (code: string, p: [number, number]) => {
    if (!isPlanNew(code)) { next.moves[code] = p; return; }
    const [after, k] = code.slice(NEW_PREFIX.length).split(/:(?=\d+$)/);
    const list = [...(next.inserts[after] ?? [])]; if (list[Number(k)]) { list[Number(k)] = p; next.inserts[after] = list; }
  };
  if (fix.strategy !== "RECORTAR" || !fix.ring) {
    for (const m of fix.vertices) setPoint(m.vertex, [m.proposed.longitude, m.proposed.latitude]);
    for (const [own, code] of Object.entries(adopted)) if (code.trim()) next.adopted_codes[own] = code.trim().toUpperCase();
    return next;
  }
  // Recorte: o anel proposto passa a valer para esta parcela inteira.
  const codes = original.map(vCode);
  const coords: Record<string, [number, number]> = Object.fromEntries(original.map(v => [vCode(v), [Number(v.longitude), Number(v.latitude)]]));
  const ring = fix.ring;
  const start = ring.findIndex(r => r.vertex != null && codes.includes(r.vertex));
  if (start < 0) return next;
  const rows = [...ring.slice(start), ...ring.slice(0, start)];
  for (const c of codes) { delete next.inserts[c]; delete next.moves[c]; }
  for (const k of Object.keys(next.moves)) if (isPlanNew(k) && codes.includes(k.slice(NEW_PREFIX.length).replace(/:\d+$/, ""))) delete next.moves[k];
  const kept = new Set<string>();
  let last = "";
  for (const r of rows) {
    if (r.vertex != null && codes.includes(r.vertex)) {
      last = r.vertex; kept.add(last);
      const o = coords[last];
      if (Math.abs(o[0] - r.longitude) > 1e-9 || Math.abs(o[1] - r.latitude) > 1e-9) next.moves[last] = [r.longitude, r.latitude];
    } else {
      next.inserts[last] = [...(next.inserts[last] ?? []), [r.longitude, r.latitude]];
    }
  }
  next.removed = [...next.removed.filter(c => !codes.includes(c)), ...codes.filter(c => !kept.has(c))];
  return next;
}

const fmtN = (v: number, d = 3) => v.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
const dms = (deg: number, pos: string, neg: string) => {
  const a = Math.abs(deg); const g = Math.floor(a); const m = Math.floor((a - g) * 60); const sec = ((a - g) * 60 - m) * 60;
  return `${g}°${String(m).padStart(2, "0")}'${sec.toFixed(4).padStart(7, "0")}" ${deg < 0 ? neg : pos}`;
};
const azDms = (az: number) => { const g = Math.floor(az); const m = Math.floor((az - g) * 60); const sec = Math.round(((az - g) * 60 - m) * 60);
  return `${g}°${String(m).padStart(2, "0")}'${String(sec).padStart(2, "0")}"`; };

/** Corrigir sobreposição: propõe novas coordenadas para relocar marcos em campo (não altera a peça). */
/** Ajuda para o RT estimar o σ de um afastamento medido (trena/distanciômetro). */
const SIGMA_INSTRUMENTS = [
  { id: "T1", label: "Trena de aço classe I", mm: (L: number) => 0.1 + 0.1 * L },
  { id: "T2", label: "Trena de aço classe II", mm: (L: number) => 0.3 + 0.2 * L },
  { id: "T3", label: "Trena classe III ou de fibra", mm: (L: number) => 0.6 + 0.4 * L },
  { id: "LASER", label: "Distanciômetro a laser", mm: (L: number) => 1.5 + 0.02 * L },
] as const;
const SIGMA_FIELD = [
  { id: "BOM", label: "Terreno limpo, trena esticada, esquadro no ponto", m: 0.02 },
  { id: "MEDIO", label: "Mato baixo ou desnível, perpendicular a olho", m: 0.05 },
  { id: "RUIM", label: "Mata ciliar, alagado ou trena com barriga", m: 0.10 },
] as const;
function estimateOffsetSigma(instrument: string, field: string, distanceM: number) {
  const inst = SIGMA_INSTRUMENTS.find((i) => i.id === instrument) ?? SIGMA_INSTRUMENTS[2];
  const fld = SIGMA_FIELD.find((f) => f.id === field) ?? SIGMA_FIELD[1];
  const L = Number.isFinite(distanceM) && distanceM > 0 ? distanceM : 25;
  const instM = inst.mm(L) / 1000;
  const sigma = Math.sqrt(instM * instM + fld.m * fld.m);
  return { instM, fieldM: fld.m, sigma: Math.ceil(sigma * 100) / 100 };
}
function OffsetSigmaHelper({ distance, onApply }: { distance: string; onApply: (sigma: string) => void }) {
  const [open, setOpen] = useState(false);
  const [instrument, setInstrument] = useState("T3");
  const [fieldCond, setFieldCond] = useState("MEDIO");
  const L = Number(String(distance).replace(",", "."));
  const est = estimateOffsetSigma(instrument, fieldCond, L);
  const fmt = (x: number, d = 3) => x.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  if (!open) return <button type="button" className="geo-link-button" style={{justifySelf:"start"}} onClick={() => setOpen(true)}>
    Não sei o σ: ajude-me a estimar</button>;
  return <div className="geo-help-box">
    <strong>Como estimar o σ da medição</strong>
    <p style={{margin:0}}>O σ junta o erro do instrumento (pela classe gravada na trena) com o erro de campo
      (catenária, perpendicular a olho, vegetação). Os dois são somados em quadratura.</p>
    <label className="pecas-field"><span>Instrumento usado</span>
      <select value={instrument} onChange={(e) => setInstrument(e.target.value)}>
        {SIGMA_INSTRUMENTS.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
      </select></label>
    <label className="pecas-field"><span>Condição em campo</span>
      <select value={fieldCond} onChange={(e) => setFieldCond(e.target.value)}>
        {SIGMA_FIELD.map((f) => <option key={f.id} value={f.id}>{f.label} (≈ {fmt(f.m, 2)} m)</option>)}
      </select></label>
    <p style={{margin:0}}>Para {fmt(Number.isFinite(L) && L > 0 ? L : 25, 2)} m{Number.isFinite(L) && L > 0 ? "" : " (valor de referência)"}:
      instrumento ≈ {fmt(est.instM)} m, campo ≈ {fmt(est.fieldM, 2)} m,
      <strong> σ sugerido = {fmt(est.sigma, 2)} m</strong>.</p>
    <small>É uma sugestão: o valor final é escolha e responsabilidade do RT e fica registrado na peça.
      Para efeito de comparação, a tolerância de posicionamento de vértice em limite natural é 3,00 m.</small>
    <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
      <button type="button" className="pecas-primary" onClick={() => { onApply(String(est.sigma)); setOpen(false); }}>
        Usar {fmt(est.sigma, 2)} m</button>
      <button type="button" className="pecas-secondary" onClick={() => setOpen(false)}>Fechar</button>
    </div>
  </div>;
}

function OverlapCorrectionPanel({ item, vertices, planVertices, onResult, onAddToPlan, onAdoptInPiece, manual = {}, onManualMode, onManualReset, initialManual = false }: {
  item: { other_geometry?: GeoJsonArea | null; other_certified?: boolean; message?: string; gleba_outside?: boolean };
  vertices: Array<Record<string, unknown>>;
  // Anel com o plano já aplicado: as correções automáticas partem dele (somam aos ajustes anteriores).
  planVertices?: Array<Record<string, unknown>>;
  onResult: (r: OverlapCorrection | null) => void;
  onAddToPlan?: (r: OverlapCorrection, adopted: Record<string, string>) => void;
  // Vizinha certificada: adota na própria peça (coordenada e código do vizinho), sem remedição.
  onAdoptInPiece?: (r: OverlapCorrection, adopted: Record<string, string>) => string;
  manual?: Record<string, [number, number]>;
  onManualMode?: (on: boolean) => boolean | void;
  onManualReset?: () => void;
  initialManual?: boolean;
}) {
  const [adoptedCodes, setAdoptedCodes] = useState<Record<string, string>>({});
  const [added, setAdded] = useState(false);
  const [adoptMsg, setAdoptMsg] = useState("");
  const [option, setOption] = useState<"CERTIFICADOS" | "NAO_CERTIFICADOS" | "PROPRIOS" | "RECORTAR" | "MANUAL">(
    initialManual ? "MANUAL" : item.gleba_outside ? "RECORTAR" : item.other_certified ? "CERTIFICADOS" : "PROPRIOS");
  const [margin, setMargin] = useState("0,10");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<OverlapCorrection | null>(null);
  const isManual = option === "MANUAL";
  const adopt = option === "CERTIFICADOS" || option === "NAO_CERTIFICADOS";
  const manualKey = JSON.stringify(manual);
  // Ajuste no desenho: o servidor só avalia o que o usuário confirmou (todos ou vértice a vértice).
  useEffect(() => {
    if (!isManual) return;
    if (!Object.keys(manual).length) { setResult(null); onResult(null); return; }
    const t = window.setTimeout(() => { void run(); }, 350);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isManual, manualKey]);
  const mismatch = (option === "CERTIFICADOS" && !item.other_certified) || (option === "NAO_CERTIFICADOS" && item.other_certified);
  const run = async () => {
    setBusy(true); setError(""); setAdded(false); if (!isManual) { setResult(null); onResult(null); }
    try {
      // Adotar o vértice do vizinho é sem folga: a divisa passa a ser a dele.
      const m = isManual || adopt ? 0 : Number(margin.replace(",", "."));
      if (!Number.isFinite(m) || m < 0 || m > 5) throw new Error("Informe o afastamento de segurança entre 0 e 5 m.");
      const res = await fetch(`${getApiUrl()}/technical-pieces/sigef/overlap-correction`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ vertices: isManual ? vertices : planVertices ?? vertices, other_geometry: item.other_geometry,
          strategy: isManual ? "MANUAL" : adopt ? "ADOTAR_VIZINHO" : option === "RECORTAR" ? "RECORTAR" : "PROPRIO",
          margin_m: m, other_certified: Boolean(item.other_certified), ...(isManual ? { manual } : {}) }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Não foi possível calcular a correção.");
      setResult(body); onResult(body);
    } catch (e) { setError(e instanceof Error ? e.message : "Falha no cálculo."); }
    finally { setBusy(false); }
  };
  const csv = () => {
    if (!result) return;
    const head = "vertice;regra;E_original;N_original;lat_original;lon_original;E_proposto;N_proposto;lat_proposta;lon_proposta;deslocamento_m;azimute";
    const rows = [...result.vertices.map(v => [v.vertex, v.rule === "ADOTAR_VIZINHO" ? "adotar vertice vizinho" : v.rule === "MANUAL" ? "ajuste no desenho" : "vertice proprio",
      fmtN(v.original.easting_m), fmtN(v.original.northing_m), v.original.latitude.toFixed(9), v.original.longitude.toFixed(9),
      fmtN(v.proposed.easting_m), fmtN(v.proposed.northing_m), v.proposed.latitude.toFixed(9), v.proposed.longitude.toFixed(9),
      fmtN(v.displacement_m), azDms(v.azimuth_deg)].join(";")),
      ...(result.inserted ?? []).map((n, k) => [`novo ${k + 1} (depois de ${n.after ?? "—"})`, "vertice novo na divisa", "", "", "", "",
        fmtN(n.easting_m), fmtN(n.northing_m), n.latitude.toFixed(9), n.longitude.toFixed(9), "", ""].join(";"))];
    const text = [`# Proposta de relocação de marcos - UTM ${result.utm_zone}${result.hemisphere} SIRGAS 2000`,
      `# ${item.message ?? ""}`.replace(/\s+/g, " "), "# A peça não foi alterada. Meça os novos pontos em campo antes de usá-los.", head, ...rows].join("\r\n");
    downloadBlob(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" }), "correcao_sobreposicao.csv");
  };
  return <div style={{ display: "grid", gap: 8, padding: 10, border: "1px solid #e3c9a0", borderRadius: 8, background: "#fffaf0" }}>
    <strong>{item.gleba_outside ? "Trazer a parcela para dentro da gleba" : "Corrigir sobreposição"}</strong>
    <small>{item.gleba_outside
      ? "A área fora da gleba funciona como uma parcela vizinha: o sistema propõe as coordenadas para a parcela ficar inteira dentro dela. "
      : "O sistema afasta os vértices desta parcela que entram na outra área e mostra as coordenadas finais, para relocar os marcos em campo. "}
      O cálculo parte do plano de ajustes atual (soma com o que você já ajustou nas outras sobreposições). A peça não é alterada.</small>
    <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}>
      <label style={{ display: "grid", gap: 4 }}>Como corrigir
        <select value={option} onChange={e => { const v = e.target.value as typeof option;
          if (onManualMode?.(v === "MANUAL") === false) return;
          setOption(v); setResult(null); onResult(null); }}>
          <option value="CERTIFICADOS" disabled={!item.other_certified}>Usar vértices certificados{item.other_certified ? "" : " (a outra parcela não é certificada)"}</option>
          <option value="NAO_CERTIFICADOS" disabled={Boolean(item.other_certified)}>Usar vértices não certificados{item.other_certified ? " (a outra parcela é certificada)" : ""}</option>
          <option value="PROPRIOS">Utilizar vértices próprios</option>
          <option value="RECORTAR">Recortar pela divisa (inserir vértices novos)</option>
          <option value="MANUAL">Ajustar no desenho (arrastar os vértices)</option>
        </select></label>
      {!isManual && <>{!adopt && <label style={{ display: "grid", gap: 4 }}>Afastamento de segurança da divisa (m)
        <input inputMode="decimal" value={margin} onChange={e => setMargin(e.target.value)} style={{ width: 110 }} /></label>}
      <button type="button" className="pecas-primary" disabled={busy || !item.other_geometry || vertices.length < 3} onClick={run}>
        {busy ? "Calculando..." : "Corrigir sobreposição"}</button></>}
      {isManual && <button type="button" className="pecas-secondary" disabled={!Object.keys(manual).length} onClick={() => onManualReset?.()}>
        Desfazer ajustes</button>}
      {isManual && busy && <small>Calculando…</small>}
    </div>
    <small>{isManual
      ? "Arraste no desenho acima os vértices M e P (os V construídos ficam travados: mude os pontos de apoio). Enquanto você arrasta, a conta é só uma prévia local; nada é enviado. Use “Aplicar este vértice” ou, no fim, “Confirmar ajuste”: aí o servidor confere a área sobreposta, o deslocamento e o azimute. As coordenadas são proposta: a peça não muda e a ODS final continua bloqueada até você medir os marcos no local e importar o relatório."
      : option === "RECORTAR"
      ? "Recorte: a parcela segue a divisa da outra área (mais o afastamento). Entram vértices novos onde a divisa cruza os lados e nos cantos dela; saem os que ficariam do lado de dentro. Use quando a sobreposição passa entre os vértices (ex.: faixa fora da gleba), que mover vértice não resolve."
      : option === "PROPRIOS"
      ? "Vértices próprios: os seus marcos saem da outra área (até a divisa dela, mais o afastamento de segurança). Se a divisa vizinha entrar entre dois marcos, o lado inteiro recua paralelo até não sobrar sobreposição. Nenhum vértice da vizinha é adotado."
      : item.other_certified
        ? "A outra parcela é certificada: quando o vértice dela estiver dentro da tolerância, adote coordenadas e código dela com concordância em campo (MTGIR 2.3.1, responsabilidade solidária). Fora da tolerância, o sistema usa vértice próprio encostado na divisa. Se a sua linha corta a certificada, prefira o quadro “Seguir a divisa certificada”, acima."
        : "A outra parcela é apenas georreferenciada: adote o vértice dela se concordar em campo; havendo divergência, use vértice próprio (MTGIR 2.3.1). Fora da tolerância, o sistema usa vértice próprio."}
      {adopt && " Ao adotar, o vértice precisa levar o código do vizinho (o SIGEF informa qual na simulação); com o código da sua parcela o SIGEF recusa."}
      {mismatch && <strong style={{ color: "#8d4437" }}> Atenção: a outra parcela {item.other_certified ? "é" : "não é"} certificada.</strong>}</small>
    {error && <small style={{ color: "#8d4437" }}>{error}</small>}
    {result && <>
      {result.vertices.length === 0 && !(result.inserted?.length || result.removed?.length)
        ? <small>Nenhum vértice desta parcela está dentro da outra área ou encostado na divisa dela. A sobreposição vem do traçado entre vértices: inclua um vértice intermediário.</small>
        : <div className="pecas-table-wrap"><table className="pecas-table">
          <thead><tr><th>Vértice</th><th>Regra</th><th>Original E / N</th><th>Final E / N</th><th>Final latitude / longitude</th><th>Deslocamento</th><th>Azimute</th></tr></thead>
          <tbody>{result.vertices.map(v => <tr key={v.vertex}>
            <td>{v.vertex}</td><td>{v.rule === "MANUAL" ? "Ajuste no desenho" : v.rule === "ADOTAR_VIZINHO" ? <>Adotar vértice vizinho
              <input aria-label={"Código do vértice vizinho para " + v.vertex} placeholder="código do vizinho (ex.: CB7-M-9921)"
                value={adoptedCodes[v.vertex] ?? ""} style={{ display: "block", width: 190, marginTop: 4 }}
                onChange={e => setAdoptedCodes(old => ({ ...old, [v.vertex]: e.target.value.toUpperCase() }))} /></> : "Vértice próprio"}</td>
            <td>{fmtN(v.original.easting_m)}<br />{fmtN(v.original.northing_m)}</td>
            <td><strong>{fmtN(v.proposed.easting_m)}<br />{fmtN(v.proposed.northing_m)}</strong></td>
            <td>{dms(v.proposed.latitude, "N", "S")}<br />{dms(v.proposed.longitude, "E", "W")}</td>
            <td>{fmtN(v.displacement_m, 2)} m</td><td>{azDms(v.azimuth_deg)}</td></tr>)}
            {(result.inserted ?? []).map((n, k) => <tr key={"n" + k}><td>novo {k + 1}</td><td>Vértice novo na divisa (depois de {n.after ?? "—"})</td><td>—</td>
              <td><strong>{fmtN(n.easting_m)}<br />{fmtN(n.northing_m)}</strong></td>
              <td>{dms(n.latitude, "N", "S")}<br />{dms(n.longitude, "E", "W")}</td><td>—</td><td>—</td></tr>)}
            {(result.removed ?? []).map(c => <tr key={"r" + c}><td>{c}</td><td>Sai da parcela</td><td colSpan={5}>fica do lado de dentro da outra área</td></tr>)}
          </tbody></table></div>}
      <small>UTM {result.utm_zone}{result.hemisphere}, SIRGAS 2000. Área: {fmtN(result.area_before_m2, 2)} m² → {result.area_after_m2 == null ? "—" : fmtN(result.area_after_m2, 2) + " m²"}.
        Sobreposição: {fmtN(result.overlap_before_m2, 2)} m² → {result.overlap_after_m2 == null ? "—" : fmtN(result.overlap_after_m2, 2) + " m²"}.
        No desenho, a linha laranja tracejada é a parcela proposta.</small>
      <ul style={{ margin: 0, paddingLeft: 18 }}>{result.notes.map((n, k) => <li key={k}><small>{n}</small></li>)}</ul>
      {(result.vertices.length > 0 || (result.inserted?.length ?? 0) > 0 || (result.removed?.length ?? 0) > 0) && <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <button type="button" className="pecas-secondary" onClick={csv}>Baixar lista para campo (CSV)</button>
        {onAddToPlan && !isManual && <button type="button" className="pecas-primary" disabled={!result.valid || added}
          onClick={() => { onAddToPlan(result, adoptedCodes); setAdded(true); }}>{added ? "Incluída no plano de ajustes" : "Incluir no plano de ajustes"}</button>}
        {onAdoptInPiece && item.other_certified && option === "CERTIFICADOS" && result.vertices.some(v => v.rule === "ADOTAR_VIZINHO") && (() => {
          const adoptRows = result.vertices.filter(v => v.rule === "ADOTAR_VIZINHO");
          const okCodes = adoptRows.every(v => /^[A-Z0-9]{3,6}-[MPV]-\d{1,5}$/.test((adoptedCodes[v.vertex] ?? "").trim()));
          return <button type="button" className="pecas-primary" disabled={!okCodes}
            title={okCodes ? undefined : "Informe o código do vértice vizinho em cada linha \"Adotar vértice vizinho\""}
            onClick={() => { if (!window.confirm("Adotar na peça " + adoptRows.length + " vértice(s) do vizinho certificado (coordenada e código dele)? A peça muda; confirme a concordância em campo (MTGIR 2.3.1).")) return;
              setAdoptMsg(onAdoptInPiece(result, adoptedCodes)); }}>Adotar na peça ({adoptRows.length})</button>;
        })()}
      </div>}
      {adoptMsg && <small role="status" style={{ fontWeight: 600 }}>{adoptMsg}</small>}
      {onAddToPlan && !isManual && <small>Inclua cada correção no plano de ajustes. A ODS simulada sai uma vez só, no fim, com todos os ajustes juntos e
        depois que nenhuma sobreposição nem parte fora da gleba sobrar.</small>}
    </>}
  </div>;
}

/** Desenho da sobreposição: parcela (verde), outra área (cinza), área sobreposta (vermelho) e vértices envolvidos. */
type SketchImagery = { id: string; label: string; url: string; maxZoom: number };
const BASE_IMAGERY: Array<SketchImagery & { api?: boolean }> = [
  { id: "google", label: "Google Satélite", url: "/google-tiles/tiles/{z}/{x}/{y}", maxZoom: 20, api: true },
  { id: "mapbox", label: "Mapbox Satélite", url: "/mapbox-satellite/tiles/{z}/{x}/{y}", maxZoom: 20, api: true },
  { id: "esri", label: "Esri World Imagery", url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", maxZoom: 19 },
];
// Um erro no desenho não pode derrubar a página (nem a peça aberta).
class SketchBoundary extends Component<{ children: ReactNode }, { error: string }> {
  state = { error: "" };
  static getDerivedStateFromError(e: unknown) { return { error: e instanceof Error ? e.message : String(e) }; }
  componentDidCatch(e: unknown) { console.error("Desenho da sobreposição", e); }
  render() {
    if (!this.state.error) return this.props.children;
    return <div className="pecas-warning" role="alert" style={{ margin: "6px 0" }}>
      O desenho teve um erro e foi fechado ({this.state.error}). A peça não foi alterada.{" "}
      <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={() => this.setState({ error: "" })}>Reabrir o desenho</button>
    </div>;
  }
}
const fmtLen = (m: number) => m < 1 ? `${Math.round(m * 100)} cm` : `${m.toLocaleString("pt-BR")} m`;

export type CertifiedVertex = { code: string; longitude: number; latitude: number; ellipsoidal_height_m: number | null;
  sigma_lon_m: number | null; sigma_lat_m: number | null; sigma_h_m: number | null; sigef_method: string | null };
export type FollowCertifiedResult = {
  adopt: Array<{ vertex: string; neighbor: CertifiedVertex; distance_m: number }>;
  insert: Array<{ after: string; vertices: CertifiedVertex[] }>;
  remove: string[]; skipped: string[]; certified_count: number; valid: boolean;
  overlap_before_m2: number | null; overlap_after_m2: number | null; area_before_m2: number; area_after_m2: number | null;
  missing_sigma: string[]; mode?: "CONTOUR" | "COINCIDENT" | "FULL"; ring?: Array<[number, number]>;
  full_from?: string; full_to?: string; lateral?: string[]; certified_order?: string[];
};
// Seguir a divisa certificada (decisão do Plinio, 10/12/2026; MTGIR 2.3.1): cola a lista de vértices
// da parcela certificada (SIGEF) e o sistema adota os vértices dela no trecho comum, na própria peça.
function FollowCertifiedPanel({ item, ring, onApply, onPreview }: {
  item: { other_geometry?: GeoJsonArea | null };
  ring: Array<Record<string, unknown>>;
  onApply: (r: FollowCertifiedResult) => string;
  onPreview?: (ring: Array<[number, number]> | null) => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<FollowCertifiedResult | null>(null);
  const [msg, setMsg] = useState("");
  // Pergunta ao usuário (pedido do Plinio, 10/12/2026): contornar toda a lateral da certificada e assumir os vértices dela?
  // Duas opções (Plinio, 10/12/2026): só onde a linha cruza/encosta, ou a lateral inteira do confrontante.
  const [mode, setMode] = useState<"CONTOUR" | "FULL">("CONTOUR");
  const [extStart, setExtStart] = useState(0);
  const [extEnd, setExtEnd] = useState(0);
  const [range, setRange] = useState<[string, string] | null>(null);
  const nf = (x: number | null | undefined, d = 2) => x == null ? "—" : x.toLocaleString("pt-BR", { maximumFractionDigits: d });
  const run = async (ext: [number, number] = [extStart, extEnd], rng: [string, string] | null = range) => {
    setBusy(true); setError(""); setResult(null); setMsg(""); onPreview?.(null);
    try {
      const res = await fetch(`${getApiUrl()}/technical-pieces/sigef/follow-certified`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ vertices: ring, certified_text: text, other_geometry: item.other_geometry ?? null,
          mode, extend_start: mode === "CONTOUR" ? ext[0] : 0, extend_end: mode === "CONTOUR" ? ext[1] : 0,
          full_from: mode === "FULL" && rng ? rng[0] : null, full_to: mode === "FULL" && rng ? rng[1] : null }) });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Não foi possível calcular (HTTP " + res.status + ").");
      setResult(body); onPreview?.(Array.isArray(body?.ring) ? body.ring : null);
      if (body?.mode === "FULL" && body.full_from && body.full_to) setRange([body.full_from, body.full_to]);
    } catch (e) { setError(e instanceof Error ? e.message : "Falha no cálculo."); }
    finally { setBusy(false); }
  };
  const nIns = result ? result.insert.reduce((a, i) => a + i.vertices.length, 0) : 0;
  return <div className="pecas-card" style={{ display: "grid", gap: 6, border: "1px solid #7a3fb055" }}>
    <strong>Seguir a divisa certificada</strong>
    <small>No limite comum com parcela certificada, havendo concordância em campo, adotam-se os vértices dela (código, coordenadas,
      precisões e método do SIGEF), sem novo rastreio (MTGIR 2.3.1, responsabilidade solidária). Abra a parcela no SIGEF, copie a
      tabela de vértices (ou o CSV dela) e cole aqui.</small>
    <fieldset style={{ border: "none", padding: 0, margin: 0, display: "grid", gap: 2 }}>
      <legend style={{ fontWeight: 600, fontSize: 13 }}>Como seguir a parcela certificada?</legend>
      <label className="pecas-check" style={{ margin: 0 }}><input type="radio" checked={mode === "CONTOUR"}
        onChange={() => { setMode("CONTOUR"); setRange(null); setResult(null); setMsg(""); onPreview?.(null); }} />
        Só onde a nossa linha cruza ou encosta: contorna a certificada pelos vértices dela apenas no trecho da sobreposição
        (ou troca os nossos vértices que coincidem com os dela)</label>
      <label className="pecas-check" style={{ margin: 0 }}><input type="radio" checked={mode === "FULL"}
        onChange={() => { setMode("FULL"); setRange(null); setResult(null); setMsg(""); onPreview?.(null); }} />
        Contornar a lateral inteira do confrontante certificado, assumindo todos os vértices dela (você pode ajustar o início e o fim)</label>
    </fieldset>
    <textarea rows={5} value={text} onChange={e => { setText(e.target.value); setResult(null); setMsg(""); }}
      placeholder={"Código  Longitude  σ  Latitude  σ  Altitude  σ  Método\nABCD-M-0001  -51°12'34,567\"  0,012  -0°03'21,123\"  0,015  12,34  0,03  PG6"}
      style={{ fontFamily: "monospace", fontSize: 12 }} />
    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <button type="button" className="pecas-secondary" disabled={busy || !text.trim()} onClick={() => { setExtStart(0); setExtEnd(0); setRange(null); void run([0, 0], null); }}>
        {busy ? "Calculando…" : "Calcular"}</button>
      <label className="pecas-secondary" style={{ cursor: "pointer" }}>Abrir arquivo (.csv, .txt)
        <input type="file" accept=".csv,.txt,text/plain,text/csv" style={{ display: "none" }} onChange={async e => {
          const f = e.target.files?.[0]; e.target.value = ""; if (!f) return;
          if (f.size > 400_000) { setError("Arquivo grande demais."); return; }
          setText(await f.text()); setResult(null); setMsg(""); }} /></label>
    </div>
    {error && <small role="alert" style={{ color: "#8d4437" }}>{error}</small>}
    {result && <>
      <small style={{ color: "#6a2fb0", fontWeight: 600 }}>Prévia no desenho acima: linha roxa tracejada.
        {mode === "CONTOUR" && result.mode === "COINCIDENT" ? " A nossa linha não entra mais na certificada: só serão atualizados os vértices que coincidem com os dela." : ""}</small>
      <small>{result.certified_count} vértice(s) certificados lidos. {result.adopt.length} vértice(s) desta parcela viram do vizinho
        {nIns ? `, ${nIns} vértice(s) do vizinho entram na divisa` : ""}{result.remove.length ? `, ${result.remove.length} saem (${result.remove.join(", ")})` : ""}.
        {" "}Sobreposição com a certificada: {nf(result.overlap_before_m2)} → {nf(result.overlap_after_m2)} m². Área: {nf(result.area_before_m2)} → {nf(result.area_after_m2)} m².</small>
      <div className="pecas-table-wrap"><table className="pecas-table">
        <thead><tr><th>Nosso vértice</th><th>Passa a ser</th><th>Distância</th></tr></thead>
        <tbody>
          {result.adopt.map(a => <tr key={a.vertex}><td>{a.vertex}</td><td>{a.neighbor.code}</td><td>{nf(a.distance_m, 3)} m</td></tr>)}
          {result.insert.flatMap(i => i.vertices.map(v => <tr key={"i" + v.code}><td>—</td><td>{v.code} (entra depois de {i.after})</td><td></td></tr>))}
          {result.remove.map(c => <tr key={"r" + c}><td>{c}</td><td>{result.mode === "FULL" ? "sai (a divisa passa a ser a lateral certificada)" : "sai (fica sobre a divisa certificada)"}</td><td></td></tr>)}
        </tbody></table></div>
      {result.mode === "FULL" && result.certified_order && range && <small style={{ display: "grid", gap: 4 }}>
        <span>Lateral assumida ({result.lateral?.length ?? 0} vértices): {result.lateral?.join(" → ")}</span>
        <span style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          Do vértice
          <select value={range[0]} disabled={busy} onChange={e => { const r: [string, string] = [e.target.value, range[1]]; setRange(r); if (r[0] !== r[1]) void run(undefined, r); }}>
            {result.certified_order.map(c => <option key={c} value={c}>{c}</option>)}</select>
          até o vértice
          <select value={range[1]} disabled={busy} onChange={e => { const r: [string, string] = [range[0], e.target.value]; setRange(r); if (r[0] !== r[1]) void run(undefined, r); }}>
            {result.certified_order.map(c => <option key={c} value={c}>{c}</option>)}</select>
          <span>(o sistema escolhe o sentido pela divisa que não cria sobreposição)</span></span></small>}
      {mode === "CONTOUR" && result.mode === "CONTOUR" && <small style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
        Estender o contorno pela lateral certificada:
        <button type="button" className="pecas-secondary" style={{ padding: "1px 8px" }} disabled={busy}
          onClick={() => { const v = extStart + 1; setExtStart(v); void run([v, extEnd]); }}>+1 vértice no início</button>
        <button type="button" className="pecas-secondary" style={{ padding: "1px 8px" }} disabled={busy}
          onClick={() => { const v = extEnd + 1; setExtEnd(v); void run([extStart, v]); }}>+1 vértice no fim</button>
        {(extStart > 0 || extEnd > 0) && <button type="button" className="pecas-secondary" style={{ padding: "1px 8px" }} disabled={busy}
          onClick={() => { setExtStart(0); setExtEnd(0); void run([0, 0]); }}>Voltar ao mínimo</button>}
        <span>(só estende enquanto não criar sobreposição)</span></small>}
      {result.skipped.length > 0 && <small>Trechos mantidos (a nossa linha se afasta da divisa certificada): {result.skipped.join(", ")}.</small>}
      {result.missing_sigma.length > 0 && <small style={{ color: "#8a5a00" }}>Sem precisão (σ) na lista: {result.missing_sigma.slice(0, 6).join(", ")}
        {result.missing_sigma.length > 6 ? "…" : ""}. Copie a tabela completa do SIGEF, com os σ.</small>}
      {!result.valid && <small role="alert" style={{ color: "#8d4437" }}>O desenho resultante ficou inválido (cruzamento): confira a lista.</small>}
      <div><button type="button" className="pecas-primary" disabled={!result.valid || (!result.adopt.length && !nIns && !result.remove.length)}
        onClick={() => {
          if (!window.confirm("Aplicar na peça? Os vértices listados passam a ser os da parcela certificada (código, coordenadas, σ e método do SIGEF). "
            + "O credenciado confere a concordância em campo; não há novo rastreio.")) return;
          setMsg(onApply(result)); setResult(null); }}>Aplicar na peça</button>
        {" "}<button type="button" className="pecas-secondary" onClick={() => { setResult(null); onPreview?.(null); }}>Descartar</button></div>
    </>}
    {msg && <small role="status" style={{ color: msg.startsWith("Não") ? "#8d4437" : "#1d6b4f", fontWeight: 600 }}>{msg}</small>}
  </div>;
}

export function OverlapSketch({ item, parcels, odsVertices = [], imagery = [], plan = EMPTY_PLAN, onPlan, onAddToPlan, paVertex, onPullBackV, onAdoptInPiece, onFollowCertified }: {
  item: { overlap_geometry?: GeoJsonArea | null; other_geometry?: GeoJsonArea | null; vertex_hints?: VertexHint[];
    overlap_m2?: number; extent?: string; other_certified?: boolean; message?: string; gleba_outside?: boolean; category?: string };
  parcels: Array<Array<{ code: string; lon: number; lat: number }>>;
  odsVertices?: Array<Array<Record<string, unknown>>>;
  imagery?: SketchImagery[];
  // Plano de ajustes da peça inteira (proposta de relocação; as coordenadas medidas não mudam).
  plan?: AdjustmentPlan;
  // Deslocamentos confirmados no desenho (todos os vértices da peça).
  onPlan?: (moves: Record<string, [number, number]>) => void;
  // Correção automática incluída no plano (calculada sobre o anel original desta parcela).
  onAddToPlan?: (r: OverlapCorrection, original: Array<Record<string, unknown>>, adopted: Record<string, string>) => void;
  // V de paralela PA1: apoio, afastamento atual e posição (para "Afastar este V da divisa").
  paVertex?: (code: string) => { support: string; d: number; supportLL: [number, number]; vertexLL: [number, number];
    chainId: string; members: Array<{ code: string; d: number; supportLL: [number, number] }> } | null;
  onPullBackV?: (code: string, newOffset: number) => Promise<string>;
  onAdoptInPiece?: (r: OverlapCorrection, adopted: Record<string, string>) => string;
  onFollowCertified?: (original: Array<Record<string, unknown>>, r: FollowCertifiedResult) => string;
}) {
  const [whole, setWhole] = useState(false);
  const [pullMsg, setPullMsg] = useState("");
  const [pullBusy, setPullBusy] = useState("");
  // Janela do desenho em metros locais (centro e largura); null = enquadrar a sobreposição.
  const [view, setView] = useState<{ cx: number; cy: number; w: number } | null>(null);
  const [pxW, setPxW] = useState(640);
  const [pan, setPan] = useState<{ x: number; y: number; cx: number; cy: number } | null>(null);
  const [sel, setSel] = useState<{ kind: "v"; code: string } | { kind: "s"; i: number } | null>(null);
  const [imgId, setImgId] = useState("");
  const [imgOpacity, setImgOpacity] = useState(0.9);
  const [avail, setAvail] = useState({ google: false, mapbox: false });
  const [googleReady, setGoogleReady] = useState(false);
  const [imgError, setImgError] = useState("");
  const [gap, setGap] = useState("0,10");
  const [snapOn, setSnapOn] = useState(true);
  const [selectFirst, setSelectFirst] = useState(false);
  const [esriMax, setEsriMax] = useState<Record<string, number>>({});
  const [tileErrors, setTileErrors] = useState<Record<string, number>>({});
  const [typed, setTyped] = useState({ lat: "", lon: "", dist: "", az: "" });
  const wheelRef = useRef<(e: WheelEvent) => void>(() => {});
  useEffect(() => {
    let active = true;
    const status = (p: string) => fetch(getApiUrl() + p, { credentials: "include" })
      .then(r => r.ok ? r.json() : { enabled: false }).then(d => Boolean(d.enabled)).catch(() => false);
    void Promise.all([status("/google-tiles/status"), status("/mapbox-satellite/status")]).then(([google, mapbox]) => {
      if (!active) return;
      setAvail({ google, mapbox });
      setImgId(old => old || (google ? "google" : "esri"));
    });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (imgId !== "google" || googleReady) return;
    let active = true;
    setImgError("");
    void fetch(getApiUrl() + "/google-tiles/session", { credentials: "include" })
      .then(r => { if (!r.ok) throw new Error("Sessão Google indisponível."); if (active) setGoogleReady(true); })
      .catch(e => { if (active) setImgError(e instanceof Error ? e.message : "Falha Google."); });
    return () => { active = false; };
  }, [imgId, googleReady]);
  const esriProbe = useRef("");
  const probeEsri = (key: string, lon: number, lat: number) => {
    if (esriProbe.current === key) return;
    esriProbe.current = key;
    void (async () => {
      for (let z = 19; z >= 12; z--) {
        const n = 2 ** z, x = Math.floor((lon + 180) / 360 * n), y = Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n);
        try {
          const r = await fetch(`https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tilemap/${z}/${y}/${x}/1/1`);
          const d = await r.json();
          if (Array.isArray(d?.data) && d.data[0] === 1) { setEsriMax(old => ({ ...old, [key]: z })); return; }
        } catch { setEsriMax(old => ({ ...old, [key]: 17 })); return; }
      }
      setEsriMax(old => ({ ...old, [key]: 12 }));
    })();
  };
  const svgRef = useRef<SVGSVGElement | null>(null);
  useEffect(() => {
    const el = svgRef.current; if (!el) return;
    const onWheel = (e: WheelEvent) => wheelRef.current(e);
    el.addEventListener("wheel", onWheel, { passive: false });
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => setPxW(el.clientWidth || 640)) : null;
    ro?.observe(el); setPxW(el.clientWidth || 640);
    return () => { el.removeEventListener("wheel", onWheel); ro?.disconnect(); };
  }, []);
  const [correction, setCorrection] = useState<OverlapCorrection | null>(null);
  // Prévia do "Seguir a divisa certificada": anel novo desenhado antes de aplicar.
  const [followPreview, setFollowPreview] = useState<Array<[number, number]> | null>(null);
  const hasPlan = !planIsEmpty(plan);
  const [manualMode, setManualMode] = useState(hasPlan);
  const [manual, setManualRaw] = useState<Record<string, [number, number]>>(plan.moves);
  // Enviado ao servidor só quando o usuário confirma (todos, ou vértice a vértice).
  const [confirmed, setConfirmed] = useState<Record<string, [number, number]>>(plan.moves);
  const confirmedKey = JSON.stringify(confirmed);
  useEffect(() => { onPlan?.(confirmed); // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [confirmedKey]);
  // O plano mudou por fora (correção incluída, outra sobreposição): o desenho passa a partir dele.
  const planMovesKey = JSON.stringify(plan.moves);
  useEffect(() => {
    if (planMovesKey === confirmedKey) return;
    setConfirmed(plan.moves); setManualRaw(plan.moves); setCorrection(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [planMovesKey]);
  const history = useRef<Array<Record<string, [number, number]>>>([]);
  const setManual = (f: (old: Record<string, [number, number]>) => Record<string, [number, number]>) =>
    setManualRaw(old => { const next = f(old); if (next !== old) history.current = [...history.current.slice(-99), old]; return next; });
  // Arrasto: vértice (posição nova) ou lado (recuo paralelo, pontas deslizando nos lados vizinhos).
  const [drag, setDrag] = useState<{ kind: "v"; code: string; lon: number; lat: number; snap?: string }
    | { kind: "s"; i: number; start: [number, number]; cur: [number, number] } | null>(null);
  const overlap = geoRings(item.overlap_geometry);
  const other = geoRings(item.other_geometry);
  const hints = item.vertex_hints ?? [];
  const focus: Array<[number, number]> = whole
    ? parcels.flat().map(v => [v.lon, v.lat] as [number, number])
    : [...overlap.flat(), ...hints.flatMap(h => [h.boundary_point, ...(h.nearest_vertex ? [h.nearest_vertex] : [])])];
  // Sem área sobreposta (lasca mínima ou já resolvida): enquadra a outra parcela, para o desenho sempre abrir.
  if (!focus.length) focus.push(...other.flat());
  if (!focus.length) return null;
  const hintCodes = new Set(hints.map(h => h.vertex));
  const original = odsVertices.reduce<Array<Record<string, unknown>>>((best, pc) =>
    pc.filter(v => hintCodes.has(String(v.sigef_vertex_code ?? ""))).length > best.filter(v => hintCodes.has(String(v.sigef_vertex_code ?? ""))).length ? pc : best,
    odsVertices[0] ?? []);
  // Anel desta parcela com os vértices novos e as retiradas do plano (os deslocamentos ficam em `manual`).
  const target = planRing(original, plan);
  const planVertices = planRing(original, plan, true);
  const codeOf = (v: Record<string, unknown>) => String(v.sigef_vertex_code ?? v.name ?? "");
  const baseLL: Array<[number, number]> = target.map(v => manual[codeOf(v)] ?? [Number(v.longitude), Number(v.latitude)]);
  const lat0 = focus.reduce((a, p) => a + p[1], 0) / focus.length;
  const kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
  const xs = focus.map(p => p[0] * kx), ys = focus.map(p => p[1] * ky);
  const W = 640, H = 420;
  const fit = (() => {
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const pad = Math.max(x1 - x0, y1 - y0, 20) * 0.25;
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: Math.max(x1 - x0 + 2 * pad, (y1 - y0 + 2 * pad) * W / H) };
  })();
  const v = view ?? fit;
  const scale = W / v.w, Hm = v.w * H / W;
  const minX = v.cx - v.w / 2, minY = v.cy - Hm / 2;
  const X = (lon: number) => (lon * kx - minX) * scale, Y = (lat: number) => H - (lat * ky - minY) * scale;
  const path = (ring: Array<[number, number]>) => "M" + ring.map(([lo, la]) => X(lo).toFixed(2) + "," + Y(la).toFixed(2)).join("L") + "Z";
  const widthM = v.w;
  const mpp = v.w / (pxW || W); // metros por pixel de tela
  const bar = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].find(b => b * scale >= 80) ?? 2000;
  const MIN_W = 0.4, MAX_W = fit.w * 20;
  // Zoom mantendo fixo o ponto (px, py) do desenho (coordenadas do viewBox).
  const zoomAt = (factor: number, px = W / 2, py = H / 2) => {
    const mx = minX + px / scale, my = minY + (H - py) / scale;
    const w = Math.max(MIN_W, Math.min(MAX_W, v.w * factor)), s = W / w;
    setView({ cx: mx - px / s + w / 2, cy: my - (H - py) / s + w * H / W / 2, w });
  };
  const svgPoint = (ev: { clientX: number; clientY: number }) => {
    const svg = svgRef.current; const ctm = svg?.getScreenCTM(); if (!svg || !ctm) return null;
    const pt = svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
    return pt.matrixTransform(ctm.inverse());
  };
  wheelRef.current = (e: WheelEvent) => {
    e.preventDefault();
    const q = svgPoint(e); zoomAt(e.deltaY > 0 ? 1.25 : 0.8, q?.x, q?.y);
  };
  // Esri: maior zoom com imagem neste local (acima dele, estica o último bloco em vez de "Map data not yet available").
  const cLon = (minX + v.w / 2) / kx, cLat = (minY + Hm / 2) / ky;
  const esriKey = `${Math.floor((cLon + 180) / 360 * 4096)}/${Math.floor((1 - Math.asinh(Math.tan(cLat * Math.PI / 180)) / Math.PI) / 2 * 4096)}`;
  const lib = [...BASE_IMAGERY.map(i => ({ ...i, url: i.api ? getApiUrl() + i.url : i.url,
      maxZoom: i.id === "esri" ? esriMax[esriKey] ?? 17 : i.maxZoom,
      disabled: i.id !== "esri" && !avail[i.id as "google" | "mapbox"] })), ...imagery.map(i => ({ ...i, disabled: false }))];
  const img = lib.find(i => i.id === imgId && !i.disabled);
  if (imgId === "esri" && esriMax[esriKey] == null) probeEsri(esriKey, cLon, cLat);
  const tiles = img && (img.id !== "google" || googleReady)
    ? tilesForView(minX / kx, minY / ky, (minX + v.w) / kx, (minY + Hm) / ky, mpp, img.maxZoom) : [];
  const toLonLat = (ev: { clientX: number; clientY: number }): [number, number] | null => {
    const q = svgPoint(ev); if (!q) return null;
    return [(q.x / scale + minX) / kx, ((H - q.y) / scale + minY) / ky];
  };
  const metersBetween = (a: [number, number], b: [number, number]) => Math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * ky);
  const lockedV = (code: string) => /-V-/.test(code) || isPlanNew(code);
  const toM = (p: [number, number]): [number, number] => [p[0] * kx, p[1] * ky];
  const fromM = (p: [number, number]): [number, number] => [p[0] / kx, p[1] / ky];
  const proposed = manualMode ? previewRing() : correction?.ring ? correction.ring.map(r => [r.longitude, r.latitude] as [number, number])
    : correction ? planVertices.map(v => {
    const m = correction.vertices.find(c => c.vertex === String(v.sigef_vertex_code ?? v.name ?? ""));
    return [m ? m.proposed.longitude : Number(v.longitude), m ? m.proposed.latitude : Number(v.latitude)] as [number, number];
  }) : [];
  function previewRing(): Array<[number, number]> {
    if (!drag) return baseLL;
    if (drag.kind === "v") return target.map((v, i) => codeOf(v) === drag.code ? [drag.lon, drag.lat] : baseLL[i]);
    const ring = baseLL.map(toM);
    const a = ring[drag.i], b = ring[(drag.i + 1) % ring.length];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const [sx, sy] = toM(drag.start), [cx, cy] = toM(drag.cur);
    const d = ((cx - sx) * -(b[1] - a[1]) + (cy - sy) * (b[0] - a[0])) / len;
    const [na, nb] = offsetSide(ring, drag.i, d);
    return baseLL.map((p, k) => k === drag.i ? fromM(na) : k === (drag.i + 1) % ring.length ? fromM(nb) : p);
  }
  // Prévia ao vivo (metros locais): a conta oficial vem do servidor ao soltar.
  const otherM = other.map(r => r.map(p => toM(p as [number, number])));
  const ringM = manualMode ? proposed.map(toM) : [];
  const liveOverlap = manualMode ? otherM.reduce((acc, r) => acc + intersectionArea(ringM, r), 0) : 0;
  const crosses = manualMode && selfIntersects(ringM);
  const movedIdx = manualMode ? target.map((v, i) => i).filter(i => Math.hypot(...([0, 1].map(k => (ringM[i][k] - toM([Number(target[i].longitude), Number(target[i].latitude)])[k])) as [number, number])) > 0.001) : [];
  const nearest = movedIdx.length && otherM.length ? Math.min(...movedIdx.map(i => Math.min(...otherM.map(r => distToRing(ringM[i], r))))) : null;
  const editableSeg = (i: number) => manualMode && !lockedV(codeOf(target[i])) && !lockedV(codeOf(target[(i + 1) % target.length]))
    && otherM.some(r => segmentTouches(ringM, i, r));
  const editableV = (i: number) => manualMode && !lockedV(codeOf(target[i])) && (movedIdx.includes(i)
    || otherM.some(r => pointInRing(ringM[i], r)) || editableSeg(i) || editableSeg((i - 1 + target.length) % target.length)
    || (drag?.kind === "v" && drag.code === codeOf(target[i])));
  const commit = () => {
    if (!drag) return;
    const ring = previewRing();
    setManual(old => {
      const next = { ...old };
      target.forEach((v, i) => { const o = baseLL[i], p = ring[i]; if (o[0] !== p[0] || o[1] !== p[1]) next[codeOf(v)] = p; });
      return next;
    });
    setDrag(null);
  };
  // Ajuste fino: setas, coordenada digitada e encostar na divisa com folga.
  const selIdx = sel?.kind === "v" ? target.findIndex(t => codeOf(t) === sel.code) : -1;
  const moveTo = (code: string, ll: [number, number]) => setManual(old => ({ ...old, [code]: ll }));
  const nudge = (dxm: number, dym: number) => {
    if (!manualMode || !sel) return;
    if (sel.kind === "v") { if (selIdx < 0) return; const p = baseLL[selIdx]; moveTo(sel.code, [p[0] + dxm / kx, p[1] + dym / ky]); return; }
    const ring = baseLL.map(toM), n = ring.length, a = ring[sel.i], b = ring[(sel.i + 1) % n];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const [na, nb] = offsetSide(ring, sel.i, (dxm * -(b[1] - a[1]) + dym * (b[0] - a[0])) / len);
    setManual(old => ({ ...old, [codeOf(target[sel.i])]: fromM(na), [codeOf(target[(sel.i + 1) % n])]: fromM(nb) }));
  };
  const num = (s: string) => Number(s.trim().replace(",", "."));
  const snapSel = () => {
    if (selIdx < 0 || sel?.kind !== "v") return;
    const g = num(gap); if (!Number.isFinite(g) || g < 0) return;
    const p = snapOutside(toM(baseLL[selIdx]), otherM, g); if (p) moveTo(sel.code, fromM(p));
  };
  const typeCoord = () => {
    if (selIdx < 0 || sel?.kind !== "v") return;
    const la = num(typed.lat), lo = num(typed.lon);
    if (Number.isFinite(la) && Number.isFinite(lo) && Math.abs(la) <= 90 && Math.abs(lo) <= 180) moveTo(sel.code, [lo, la]);
  };
  const typeShift = () => {
    const d = num(typed.dist), az = num(typed.az) * Math.PI / 180;
    if (Number.isFinite(d) && Number.isFinite(az)) nudge(d * Math.sin(az), d * Math.cos(az));
  };
  const focusSel = () => {
    const i = selIdx >= 0 ? selIdx : sel?.kind === "s" ? sel.i : target.findIndex((_, k) => editableV(k));
    if (i < 0 || !ringM[i]) return;
    const q = sel?.kind === "s" ? ringM[(i + 1) % ringM.length] : ringM[i];
    setView({ cx: (ringM[i][0] + q[0]) / 2, cy: (ringM[i][1] + q[1]) / 2, w: Math.max(4, Math.hypot(q[0] - ringM[i][0], q[1] - ringM[i][1]) * 1.3) });
  };
  const onImagery = !!img;
  return <div style={{ display: "grid", gap: 6, margin: "6px 0", color: "#222" }}>
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", fontSize: 13 }}>
      <button type="button" className="pecas-secondary" style={{ padding: "2px 10px" }} onClick={() => zoomAt(0.5)} title="Aproximar (roda do mouse)">+</button>
      <button type="button" className="pecas-secondary" style={{ padding: "2px 10px" }} onClick={() => zoomAt(2)} title="Afastar">−</button>
      <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={() => setView(null)}>Enquadrar sobreposição</button>
      {manualMode && <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={focusSel}>Enquadrar vértice</button>}
      <label style={{ display: "flex", gap: 4, alignItems: "center" }}>Imagem
        <select value={imgId} onChange={e => setImgId(e.target.value)}>
          <option value="none">Sem imagem</option>
          {lib.map(i => <option key={i.id} value={i.id} disabled={i.disabled}>{i.label}{i.disabled ? " (sem chave neste ambiente)" : ""}</option>)}
        </select></label>
      {onImagery && <label style={{ display: "flex", gap: 4, alignItems: "center" }}>Opacidade
        <input type="range" min={0.2} max={1} step={0.05} value={imgOpacity} onChange={e => setImgOpacity(Number(e.target.value))} /></label>}
      <span style={{ color: "#555" }}>Escala ≈ 1:{Math.max(1, Math.round(mpp / 0.0002646)).toLocaleString("pt-BR")} · 1 px ≈ {mpp < 0.01 ? `${(mpp * 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mm` : `${(mpp * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} cm`}</span>
    </div>
    {manualMode && <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", fontSize: 13 }}>
      <label className="pecas-check" style={{ margin: 0 }}><input type="checkbox" checked={selectFirst} onChange={e => setSelectFirst(e.target.checked)} /> Selecionar antes de arrastar</label>
      <label className="pecas-check" style={{ margin: 0 }}><input type="checkbox" checked={snapOn} onChange={e => setSnapOn(e.target.checked)} /> Snap na divisa vizinha</label>
      {snapOn && <>folga <input style={{ width: 60 }} value={gap} onChange={e => setGap(e.target.value)} /> m
        <small style={{ color: "#555" }}>(perto de um vértice da vizinha: cola nele; perto da divisa: fica do lado de fora com a folga)</small></>}
    </div>}
    {manualMode && <small style={{ color: "#555" }}>Vértice (cursor de mira): move só o ponto; mudam azimute e distância dos dois lados ligados a ele. Lado (cursor de mover): recua paralelo, mantém o azimute e move as duas pontas, que deslizam nos lados vizinhos.{selectFirst ? " Clique uma vez para selecionar e depois arraste." : ""}</small>}
    {imgError && <small role="alert" style={{ color: "#8d1f12" }}>{imgError}</small>}
    {img && tiles.length > 0 && (tileErrors[img.id] ?? 0) >= Math.ceil(tiles.length / 2) && <small role="alert" style={{ color: "#8d1f12" }}>
      {img.label}: sem imagem neste local ou neste zoom. Escolha outra base.</small>}
    {img?.id === "cbers" && <small style={{ color: "#555" }}>A cena CBERS só tem imagem dentro da área da cena escolhida; fora dela o fundo fica vazio.</small>}
    <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} tabIndex={0} style={{ width: "100%", maxWidth: 960, background: onImagery ? "#dfe5e1" : "#fbfaf6",
      border: manualMode ? "2px solid #0b5cad" : "1px solid #d7e2dc", borderRadius: 8, touchAction: "none", cursor: pan ? "grabbing" : "grab", outline: "none" }}
      role="img" aria-label="Desenho da sobreposição"
      onPointerDown={e => { if (drag) return; (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
        setPan({ x: e.clientX, y: e.clientY, cx: v.cx, cy: v.cy }); }}
      onPointerMove={e => {
        if (pan) { setView({ cx: pan.cx - (e.clientX - pan.x) * mpp, cy: pan.cy + (e.clientY - pan.y) * mpp, w: v.w }); return; }
        if (!drag) return; let ll = toLonLat(e); if (!ll) return;
        if (drag.kind === "s") { setDrag({ ...drag, cur: ll }); return; }
        let snap: string | undefined;
        if (snapOn && otherM.length) {
          const p = toM(ll), tol = 12 * mpp, g = num(gap);
          const near = otherM.flat().reduce<{ q: [number, number]; d: number } | null>((best, q) => {
            const d = Math.hypot(q[0] - p[0], q[1] - p[1]); return d < tol && (!best || d < best.d) ? { q, d } : best; }, null);
          if (near) { ll = fromM(near.q); snap = "vértice da vizinha"; }
          else if (Number.isFinite(g) && g >= 0 && Math.min(...otherM.map(r => distToRing(p, r))) < tol + g) {
            const q = snapOutside(p, otherM, g); if (q) { ll = fromM(q); snap = `divisa + ${fmtLen(g)}`; }
          }
        }
        setDrag({ ...drag, lon: ll[0], lat: ll[1], snap }); }}
      onPointerUp={() => { setPan(null); commit(); }} onPointerLeave={() => { setPan(null); commit(); }}
      onKeyDown={e => {
        const step = e.shiftKey ? 0.1 : e.altKey ? 0.001 : 0.01;
        const dir: Record<string, [number, number]> = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
        if (dir[e.key] && manualMode && sel) { e.preventDefault(); nudge(dir[e.key][0] * step, dir[e.key][1] * step); }
        else if (e.key === "+" || e.key === "=") { e.preventDefault(); zoomAt(0.5); }
        else if (e.key === "-") { e.preventDefault(); zoomAt(2); }
      }}>
      {onImagery && img && tiles.map(t => <image key={`${img.id}-${t.z}-${t.x}-${t.y}`} href={img.url.replace("{z}", String(t.z)).replace("{x}", String(t.x)).replace("{y}", String(t.y))}
        x={X(t.west)} y={Y(t.north)} width={X(t.east) - X(t.west)} height={Y(t.south) - Y(t.north)} preserveAspectRatio="none" opacity={imgOpacity}
        onError={() => setTileErrors(old => ({ ...old, [img.id]: (old[img.id] ?? 0) + 1 }))} />)}
      {manualMode && <defs>{other.map((r, k) => <clipPath key={k} id={"ov-clip-" + k}><path d={path(r)} /></clipPath>)}</defs>}
      {other.map((r, k) => <path key={"o" + k} d={path(r)} fill={onImagery ? "#ffffff22" : "#e9e9e9"} stroke={onImagery ? "#ffd54f" : "#777"} strokeWidth={onImagery ? 2 : 1.2} />)}
      {parcels.map((pc, k) => <path key={"p" + k} d={path(pc.map(v => [v.lon, v.lat] as [number, number]))} fill="#2f5d5022" stroke={onImagery ? "#5dff9e" : "#1d6b4f"} strokeWidth={2} />)}
      {!manualMode && overlap.map((r, k) => <path key={"x" + k} d={path(r)} fill="#c0392b88" stroke="#a5281b" strokeWidth={1.5} />)}
      {manualMode && proposed.length >= 3 && other.map((_, k) => <path key={"lx" + k} d={path(proposed)} clipPath={`url(#ov-clip-${k})`} fill="#c0392b99" stroke="none" />)}
      {proposed.length >= 3 && <path d={path(proposed)} fill="none" stroke={manualMode ? "#0b5cad" : "#d9822b"} strokeWidth={2} strokeDasharray="6 4" />}
      {followPreview && followPreview.length >= 3 && <>
        <path d={path(followPreview)} fill="#b06bff22" stroke="#b06bff" strokeWidth={3} strokeDasharray="8 4" />
        {followPreview.map(([lo, la], k) => <circle key={"fp" + k} cx={X(lo)} cy={Y(la)} r={3.5} fill="#b06bff" stroke="#fff" strokeWidth={1} />)}
      </>}
      {manualMode && proposed.map((p, i) => { if (!editableSeg(i)) return null; const q = proposed[(i + 1) % proposed.length];
        return <line key={"sg" + i} x1={X(p[0])} y1={Y(p[1])} x2={X(q[0])} y2={Y(q[1])} stroke="#0b5cad" strokeOpacity={0.35} strokeWidth={12}
          style={{ cursor: "move" }} onPointerDown={e => { e.preventDefault(); e.stopPropagation(); (e.target as Element).setPointerCapture?.(e.pointerId);
            svgRef.current?.focus(); const already = sel?.kind === "s" && sel.i === i; setSel({ kind: "s", i });
            if (selectFirst && !already) return;
            const ll = toLonLat(e); if (ll) setDrag({ kind: "s", i, start: ll, cur: ll }); }}>
          <title>Arraste o lado: os dois vértices se movem juntos, o lado recua paralelo (mantém o azimute) e as pontas deslizam nos lados vizinhos</title></line>; })}
      {manualMode && target.map((v, k) => {
        const c = codeOf(v); const o: [number, number] = [Number(v.longitude), Number(v.latitude)];
        const at = proposed[k]; const moved = movedIdx.includes(k); const can = editableV(k);
        return <g key={"m" + k}>
          {moved && <line x1={X(o[0])} y1={Y(o[1])} x2={X(at[0])} y2={Y(at[1])} stroke="#0b5cad" strokeWidth={1.5} />}
          {sel?.kind === "v" && sel.code === c && <circle cx={X(at[0])} cy={Y(at[1])} r={12} fill="none" stroke="#ff9800" strokeWidth={2} />}
          <circle cx={X(at[0])} cy={Y(at[1])} r={can ? 7 : 3} fill={!can ? "#aaa" : moved ? "#0b5cad" : "#fff"} stroke={can ? "#0b5cad" : "#aaa"} strokeWidth={2}
            style={{ pointerEvents: "none" }} />
          {/* Área de pega maior que o desenho do vértice; cursor de mira distingue do lado (cursor de mover). */}
          <circle className={can ? "sketch-vertex-hit" : undefined} cx={X(at[0])} cy={Y(at[1])} r={can ? 14 : 3} fill="transparent" stroke="none"
            style={{ cursor: can ? "crosshair" : "default" }}
            onPointerDown={e => { if (!can) return; e.preventDefault(); e.stopPropagation(); (e.target as Element).setPointerCapture?.(e.pointerId);
              svgRef.current?.focus(); const already = sel?.kind === "v" && sel.code === c; setSel({ kind: "v", code: c });
              if (selectFirst && !already) return;
              setDrag({ kind: "v", code: c, lon: at[0], lat: at[1] }); }}>
            <title>{lockedV(c) ? c + " (V construído: travado)" : can ? c + " — arraste o vértice: só ele se move (mudam azimute e distância dos dois lados)" : c + " (não causa a sobreposição)"}</title></circle>
          {moved && <text x={X(at[0]) + 9} y={Y(at[1]) + 16} fontSize={11} fill="#0b5cad" stroke="#fff" strokeWidth={3} paintOrder="stroke">{c.replace(/^.*-([MPV]-)/, "$1")} {metersBetween(o, at).toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m</text>}
        </g>; })}
      {correction?.inserted?.map((n, k) => <rect key={"n" + k} x={X(n.longitude) - 4} y={Y(n.latitude) - 4} width={8} height={8} fill="#7b3fb5" />)}
      {manualMode && target.filter(t => isPlanNew(codeOf(t))).map((t, k) => <rect key={"pn" + k} x={X(Number(t.longitude)) - 4} y={Y(Number(t.latitude)) - 4}
        width={8} height={8} fill="#7b3fb5" style={{ pointerEvents: "none" }}><title>Vértice novo do plano (na divisa)</title></rect>)}
      {correction?.vertices.map((c, k) => <g key={"c" + k}>
        <line x1={X(c.original.longitude)} y1={Y(c.original.latitude)} x2={X(c.proposed.longitude)} y2={Y(c.proposed.latitude)} stroke="#d9822b" strokeWidth={1.5} />
        <rect x={X(c.proposed.longitude) - 4} y={Y(c.proposed.latitude) - 4} width={8} height={8} fill="#d9822b" />
      </g>)}
      {hints.map((h, k) => { const v = parcels.flat().find(p => p.code === h.vertex); if (!v) return null;
        return <g key={"h" + k}>
          <line x1={X(v.lon)} y1={Y(v.lat)} x2={X(h.boundary_point[0])} y2={Y(h.boundary_point[1])} stroke="#a5281b" strokeDasharray="4 3" />
          {h.nearest_vertex && <circle cx={X(h.nearest_vertex[0])} cy={Y(h.nearest_vertex[1])} r={4} fill="#555" />}
          <circle cx={X(v.lon)} cy={Y(v.lat)} r={5} fill={h.inside ? "#a5281b" : "#1d6b4f"} />
          <text x={X(v.lon) + 7} y={Y(v.lat) - 7} fontSize={12} stroke="#fff" strokeWidth={3} paintOrder="stroke">{h.vertex}</text>
        </g>; })}
      {parcels.flat().filter(v => !hints.some(h => h.vertex === v.code)).map((v, k) =>
        <circle key={"v" + k} cx={X(v.lon)} cy={Y(v.lat)} r={2.5} fill="#1d6b4f" />)}
      <g transform={`translate(12,${H - 16})`}><rect x={-6} y={-18} width={bar * scale + 12} height={24} fill="#ffffffcc" rx={4} />
        <line x1={0} y1={0} x2={bar * scale} y2={0} stroke="#222" strokeWidth={2} />
        <text x={0} y={-5} fontSize={11}>{fmtLen(bar)}</text></g>
      <text x={W - 12} y={18} fontSize={11} textAnchor="end" stroke="#fff" strokeWidth={3} paintOrder="stroke">↑ N · largura {widthM < 10 ? widthM.toLocaleString("pt-BR", { maximumFractionDigits: 2 }) : Math.round(widthM)} m · roda do mouse: zoom · arraste o fundo: mover</text>
    </svg>
    {/* Afastar a paralela diante de parcela confrontante (SIGEF/SNCI) ou de área protegida (quilombola, TI, UC):
        o Plinio não lança peça dentro de quilombo (11/12/2026). Embargo, CAR, ANM etc. não movem vértice.
        Sempre afastamento único na paralela inteira (MTGIR 3.3.1). */}
    {paVertex && onPullBackV && ["SIGEF_CERTIFIED", "SNCI_CERTIFIED", "PROTECTED"].includes(String(item.category ?? "")) && (() => {
      const g = num(gap);
      // PA1 = afastamento único: uma linha por paralela, com o maior afastamento igual em todos os pontos
      // que tira a sobreposição (todos os V andam juntos). Paralela com distâncias diferentes volta a ser única.
      const ringNow = baseLL.map(toM);
      const seen = new Set<string>();
      const rows = target.map(codeOf).filter((c, i, all) => all.indexOf(c) === i && lockedV(c)).map(c => {
        const info = paVertex(c); if (!info || seen.has(info.chainId)) return null;
        const members = info.members.map(m => { const i = target.findIndex(t => codeOf(t) === m.code); if (i < 0) return null;
          const P = toM(m.supportLL), V = ringNow[i];
          return { i, P, u: m.d > 0 ? [(V[0] - P[0]) / m.d, (V[1] - P[1]) / m.d] as [number, number] : null, d: m.d, code: m.code }; });
        if (members.some(m => !m)) return null;
        const ms = members as Array<{ i: number; P: [number, number]; u: [number, number] | null; d: number; code: string }>;
        const ds = ms.filter(m => m.d > 0).map(m => m.d);
        if (!ds.length) return null;
        const dMax = Math.max(...ds), uniform = ds.every(x => Math.abs(x - dMax) < 0.0005);
        const touching = ms.some(m => m.u && otherM.some(o => pointInRing(ringNow[m.i], o)))
          || otherM.reduce((a, o) => a + intersectionArea(ringNow, o), 0) > 0.01;
        if (uniform && !touching) return null;
        const d = uniformChainOffset(ringNow, ms, otherM, Number.isFinite(g) ? g : 0.1, dMax);
        if (d == null) return null;
        if (uniform && Math.abs(d - dMax) < 0.0005) return null;
        seen.add(info.chainId);
        const named = ms.filter(m => m.u);
        return { c, info, d, from: uniform ? dMax.toLocaleString("pt-BR", { maximumFractionDigits: 3 })
          : [...new Set(ds.map(x => x.toLocaleString("pt-BR", { maximumFractionDigits: 3 })))].join(" / "),
          span: named.length ? named[0].code + " … " + named[named.length - 1].code + " (" + named.length + " V)" : c };
      }).filter((x): x is NonNullable<typeof x> => Boolean(x));
      if (!rows.length && !pullMsg) return null;
      return <div className="pecas-card" style={{ display: "grid", gap: 6, fontSize: 13 }}>
        <strong>V da paralela (PA1) dentro da área vizinha ou com lado cruzando a divisa</strong>
        <small>A PA1 tem um afastamento único (MTGIR 3.3.1): o botão recalcula a paralela INTEIRA com o novo valor, e todos os V dela andam juntos.
          Se cada ponto precisa de uma distância diferente, não é PA1: meça a margem em campo e use PT5 Irradiação (ou PT6) em Construção de vértices.
          O valor é o maior afastamento único que tira a sobreposição de toda a paralela. Nomes e códigos não mudam. Folga <input style={{ width: 60 }} value={gap} onChange={e => setGap(e.target.value)} /> m</small>
        {rows.map(({ c, d, from, span }) => <div key={c} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <span>Paralela {span}: afastamento {from} → {d.toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m em todos os pontos</span>
          <button type="button" className="pecas-primary" style={{ padding: "2px 10px" }} disabled={Boolean(pullBusy)}
            onClick={() => { setPullBusy(c); setPullMsg("");
              void onPullBackV(c, Math.floor(d * 1000) / 1000).then(m => setPullMsg(m)).finally(() => setPullBusy("")); }}>
            {pullBusy === c ? "Recalculando..." : "Usar este afastamento na paralela inteira"}</button>
        </div>)}
        {pullMsg && <small role="status">{pullMsg}</small>}
      </div>;
    })()}
    {manualMode && <div role="status" aria-live="polite" style={{ padding: "8px 12px", borderRadius: 8, fontWeight: 700,
      background: crosses || liveOverlap > 0.01 ? "#fde8e6" : nearest !== null && nearest < 0.1 ? "#fff4d6" : "#e3f4ea",
      color: crosses || liveOverlap > 0.01 ? "#8d1f12" : nearest !== null && nearest < 0.1 ? "#6b4b00" : "#0f5a36" }}>
      {crosses ? "A parcela ficou cruzada: desfaça o último movimento."
        : liveOverlap > 0.01 ? `Ainda sobrepõe ${liveOverlap.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m²`
        : nearest !== null && nearest < 0.1 ? `Sem sobreposição, mas encostando na divisa (${nearest.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m): deixe uma folga`
        : movedIdx.length ? "Sem sobreposição" + (nearest !== null ? ` · folga ${nearest.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m da divisa` : "")
        : "Arraste os vértices ou os lados azuis que entram na outra área."}
      {drag?.kind === "v" && drag.snap && <span style={{ fontWeight: 400 }}> · snap: {drag.snap}</span>}
      <span style={{ fontWeight: 400 }}> · prévia local; nada é enviado até você confirmar.</span></div>}
    {manualMode && (() => {
      const codes = Object.keys(manual);
      const same = (a?: [number, number], b?: [number, number]) => !!a && !!b && a[0] === b[0] && a[1] === b[1];
      const pending = codes.filter(c => !same(manual[c], confirmed[c])).length + Object.keys(confirmed).filter(c => !manual[c]).length;
      return <div className="pecas-card" style={{ display: "grid", gap: 6, fontSize: 13 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          <strong>Vértices mexidos ({codes.length})</strong>
          <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} disabled={!history.current.length}
            onClick={() => { const prev = history.current.pop(); if (prev) setManualRaw(prev); }}>Desfazer</button>
          <button type="button" className="pecas-primary" style={{ padding: "2px 10px" }} disabled={!pending}
            onClick={() => setConfirmed({ ...manual })}>Confirmar ajuste{pending ? ` (${pending} pendente${pending > 1 ? "s" : ""})` : ""}</button>
        </div>
        {!codes.length ? <small>Nenhum vértice mexido ainda.</small> : <div className="pecas-table-wrap"><table className="pecas-table">
          <thead><tr><th>Vértice</th><th>Deslocamento</th><th>Latitude</th><th>Longitude</th><th>Situação</th><th></th></tr></thead>
          <tbody>{codes.map(c => { const t = target.find(x => codeOf(x) === c); if (!t) return null;
            const o: [number, number] = [Number(t.longitude), Number(t.latitude)], p = manual[c];
            const ok = same(p, confirmed[c]);
            return <tr key={c}><td>{c}</td><td>{metersBetween(o, p).toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m</td>
              <td>{p[1].toFixed(9)}</td><td>{p[0].toFixed(9)}</td>
              <td style={{ color: ok ? "#0f5a36" : "#8a5a00" }}>{ok ? "aplicado" : "não aplicado"}</td>
              <td style={{ whiteSpace: "nowrap" }}>
                <button type="button" className="pecas-secondary" style={{ padding: "1px 6px" }} disabled={ok}
                  onClick={() => setConfirmed(old => ({ ...old, [c]: p }))}>Aplicar este vértice</button>{" "}
                <button type="button" className="pecas-secondary" style={{ padding: "1px 6px" }}
                  onClick={() => { setManual(old => { const n = { ...old }; delete n[c]; return n; });
                    setConfirmed(old => { const n = { ...old }; delete n[c]; return n; }); }}>Voltar ao original</button>
              </td></tr>; })}</tbody></table></div>}
      </div>;
    })()}
    {manualMode && <div className="pecas-card" style={{ display: "grid", gap: 6, fontSize: 13 }}>
      {!sel ? <span>Clique num vértice ou lado azul para selecionar. Depois use as setas do teclado: 1 cm por toque, Shift = 10 cm, Alt = 1 mm.</span> : <>
        <strong>Selecionado: {sel.kind === "v" ? sel.code : `lado ${codeOf(target[sel.i])} → ${codeOf(target[(sel.i + 1) % target.length])}`}
          {selIdx >= 0 && <span style={{ fontWeight: 400 }}> · lat {baseLL[selIdx][1].toFixed(9)} · lon {baseLL[selIdx][0].toFixed(9)}</span>}</strong>
        <span>Setas do teclado (com o desenho em foco): 1 cm · Shift 10 cm · Alt 1 mm{sel.kind === "s" ? " (o lado anda só na perpendicular)" : ""}.</span>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          Deslocar <input style={{ width: 70 }} placeholder="m" value={typed.dist} onChange={e => setTyped({ ...typed, dist: e.target.value })} />
          m no azimute <input style={{ width: 70 }} placeholder="graus" value={typed.az} onChange={e => setTyped({ ...typed, az: e.target.value })} />°
          <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={typeShift}>Aplicar</button>
        </div>
        {sel.kind === "v" && <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
            Lat <input style={{ width: 130 }} placeholder={selIdx >= 0 ? baseLL[selIdx][1].toFixed(9) : ""} value={typed.lat} onChange={e => setTyped({ ...typed, lat: e.target.value })} />
            Lon <input style={{ width: 140 }} placeholder={selIdx >= 0 ? baseLL[selIdx][0].toFixed(9) : ""} value={typed.lon} onChange={e => setTyped({ ...typed, lon: e.target.value })} />
            <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={typeCoord}>Levar para esta coordenada</button>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
            Encostar na divisa vizinha deixando folga de <input style={{ width: 60 }} value={gap} onChange={e => setGap(e.target.value)} /> m
            <button type="button" className="pecas-secondary" style={{ padding: "2px 8px" }} onClick={snapSel}>Encostar</button>
          </div></>}
      </>}
      {onImagery && <small style={{ color: "#6b4b00" }}>A imagem é só referência visual (pode estar deslocada alguns metros). A coordenada oficial é a calculada aqui e, depois, a medida em campo.</small>}
    </div>}
    <label className="pecas-check"><input type="checkbox" checked={whole} onChange={e => { setWhole(e.target.checked); setView(null); }} /> Mostrar a parcela inteira</label>
    <small>Verde: esta parcela (medida). Cinza: {item.gleba_outside ? "fora da gleba" : "a outra área"}. Roxo: vértice novo do plano. Vermelho: área sobreposta{item.overlap_m2 != null ? ` (${item.overlap_m2.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m²)` : ""}.
      Linha tracejada vermelha: menor distância do vértice até a divisa da outra área.</small>
    {hints.length > 0 && <div className="pecas-table-wrap"><table className="pecas-table">
      <thead><tr><th>Vértice</th><th>Situação</th><th>Até a divisa</th><th>Até o vértice vizinho</th><th>Tolerância</th><th>Como resolver</th></tr></thead>
      <tbody>{hints.map((h, k) => {
        const gnss = /^PG/.test(h.method) || (!h.method && /-[MP]-/.test(h.vertex));
        const near = h.nearest_vertex_m != null && h.nearest_vertex_m <= h.tolerance_m;
        const dist = h.nearest_vertex_m == null ? "" : h.nearest_vertex_m.toLocaleString("pt-BR", { maximumFractionDigits: 2 });
        // MTGIR 2.3.1: certificada → concordância permite adotar (responsabilidade solidária); divergência acima
        // da tolerância leva ao cancelamento dela. Apenas georreferenciada → adota se concordar no campo;
        // havendo divergência, pode usar vértice próprio.
        const how = near && item.other_certified
          ? `Vértice da parcela certificada a ${dist} m, dentro da tolerância: confira no campo e, havendo concordância, adote coordenadas e código dela (MTGIR 2.3.1; responsabilidade solidária).`
          : near
            ? `Vértice da outra parcela (apenas georreferenciada) a ${dist} m: confira no campo marcos, cercas ou muros. Havendo concordância, adote coordenadas e código dela; havendo divergência, pode manter vértice próprio (MTGIR 2.3.1).`
          : gnss
            ? "Ponto medido em GNSS e sem vértice vizinho dentro da tolerância: não mover sem nova medição. Confira no campo; se a divisa da outra parcela estiver errada, siga pelo pedido de cancelamento ou retificação dela."
            : "Vértice calculado: ajuste o parâmetro do cálculo (afastamento, alinhamento) e recalcule.";
        return <tr key={k}><td>{h.vertex}</td><td>{h.inside ? "dentro da outra área" : "fora, perto da divisa"}</td>
          <td>{h.to_boundary_m.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m</td>
          <td>{h.nearest_vertex_m == null ? "—" : h.nearest_vertex_m.toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + " m"}</td>
          <td>{h.tolerance_m.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m</td>
          <td style={{ whiteSpace: "normal", minWidth: 220 }}>{how}</td></tr>;
      })}</tbody></table></div>}
    {onFollowCertified && item.other_certified && item.other_geometry && target.length >= 3
      && <FollowCertifiedPanel item={item} ring={planVertices} onPreview={setFollowPreview}
        onApply={r => { setFollowPreview(null); return onFollowCertified(original, r); }} />}
    {item.other_geometry && target.length >= 3 && <OverlapCorrectionPanel item={item} vertices={target} planVertices={planVertices} onResult={setCorrection}
      onAddToPlan={onAddToPlan ? (r, adopted) => onAddToPlan(r, original, adopted) : undefined}
      onAdoptInPiece={onAdoptInPiece}
      manual={Object.fromEntries(Object.entries(confirmed).filter(([c]) => target.some(t => codeOf(t) === c)))} onManualMode={on => {
        const pending = JSON.stringify(manual) !== JSON.stringify(confirmed);
        if (!on && pending && !window.confirm("Há vértices mexidos que não foram confirmados. Sair do ajuste no desenho mesmo assim?")) return false;
        setManualMode(on); if (on) setWhole(false); return true; }}
      onManualReset={() => { setManual(() => ({})); setConfirmed({}); }} initialManual={hasPlan} />}
  </div>;
}

export function PecasTecnicasWorkspace({
  open, onClose, data, onDataChange, onLegalMetadataChange, polygons, importedMetadata, selectedIds, rasterKey, onSelect,
  onRenamePolygon, onRenameVertex, onConfrontant, onAdoptTopconParcels, onResetTopconWork, onRemovePolygon, memorialText,
  memorialLoading, externalError, onGenerateMemorial, onBuildPdf, onDownloadDocx, onBuildReport,
  onExportPolygon, onDownloadSigef, sigefAvailable,
  rtProfile, rtLoading, rtError, onRtChange, onRtReload,
  situationGeometry, situationKey, situationSaved, onSaveSituation,
  elements, onToggleElement, declination, onDeclinationChange,
  surveyDate, onSurveyDateChange,
  onSavePiece: onSavePieceRaw, onSaveMemorial, loadedMemorialDraft, loadedPieceId,
  loadedTopconDraft, loadedTopconRevision, savedPdfDocumentId,
}: Props) {
  const [stage, setStage] = useState(0);
  const [premiumStep, setPremiumStep] = useState(0);
  const localBaselinePending = useRef(true);
  const [showAllTasks, setShowAllTasks] = useState(false);
  const [workflowNotice, setWorkflowNotice] = useState("");
  const jumpToWorkflow = (index: number) => {
    setShowAllTasks(false);
    // Etapas em sequência: não se entra numa etapa cujas anteriores estão pendentes ou desatualizadas.
    const blocker = stepBlocker(index);
    if (blocker !== null) {
      setPremiumStep(blocker);
      setStage(premiumSteps[blocker].stage);
      setWorkflowNotice(`Conclua primeiro “${premiumSteps[blocker].title}”: ${stepReason(blocker)}`);
      return;
    }
    if (index >= STEP_AREAS && index <= 8 && (selectedIds.length === 0 || !geometryCurrent()) && !ps4Ready && topconBoundary.length >= 3) {
      // Perímetro pronto (M, P e V calculados por qualquer método): aplica a parcela sozinho
      // em vez de voltar ao passo 2 sem explicar.
      if (!adoptTopconGeometry()) {
        setPremiumStep(1); setStage(0);
        setWorkflowNotice("Não foi possível montar a parcela com a sequência atual. Confira os vértices no passo 2.");
        return;
      }
      setPremiumStep(index);
      setStage(premiumSteps[index].stage);
      const stale = selectedIds.length > 0;
      if (stale && index > STEP_AREAS) { setPremiumStep(STEP_AREAS); setStage(premiumSteps[STEP_AREAS].stage); }
      setWorkflowNotice(stale
        ? `Os dados mudaram: a parcela foi remontada com os ${topconBoundary.length} vértices atuais. Confira áreas e vértices antes de seguir.`
        : `Parcela montada com os ${topconBoundary.length} vértices da sequência. Confira áreas e vértices.`);
      return;
    }
    if (index >= STEP_AREAS && index <= 8 && selectedIds.length === 0) {
      setPremiumStep(ps4Ready ? STEP_BUILD : 1);
      setStage(0);
      setWorkflowNotice(ps4Ready
        ? "Antes de gerar áreas, memorial ou planta, aplique a geometria M–V à parcela preliminar."
        : "Selecione e ordene os marcos GNSS; para o trecho natural, conclua PB1 ou PS4 e aplique a parcela preliminar.");
      return;
    }
    const item = premiumSteps[index];
    setPremiumStep(index);
    setStage(item.stage);
    if (index === STEP_BUILD) {
      if (topconBoundary.length < 2) {
        setWorkflowNotice("Para iniciar PB1 ou PS4, importe e selecione pelo menos dois marcos GNSS do divisor.");
        return;
      }
      setPa2Mode(false);
      setWorkflowNotice("Escolha se o perímetro necessita de vértices adicionais.");
      return;
    }
    setWorkflowNotice("Etapa selecionada: " + item.title + ". Confira os dados antes de continuar.");
    window.setTimeout(() => {
      if (item.target) {
        const target = document.getElementById(item.target);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
        else setWorkflowNotice("Esta seção aparece após importar o levantamento GNSS correspondente.");
      }
    }, 50);
  };

  const [topconPreview, setTopconPreview] = useState<TopconPreview | null>(null);
  const [topconLoading, setTopconLoading] = useState(false);
  const [topconError, setTopconError] = useState("");
  const [topconBoundary, setTopconBoundary] = useState<TopconBoundaryPoint[]>([]);
  const [topconReview, setTopconReview] = useState<TopconReview | null>(null);
  const [topconReviewBusy, setTopconReviewBusy] = useState(false);
  const [topconReviewFeedback, setTopconReviewFeedback] = useState<{status:"info"|"error"|"success";message:string}|null>(null);
  const [pa2Mode, setPa2Mode] = useState(false);
  const [constructionSkipped,setConstructionSkipped] = useState(false);
  const [constructionRequested,setConstructionRequested] = useState(false);
  const [constructionMethod, setConstructionMethod] = useState<"PA1" | "PA2" | "PT8" | "PS4" | "PB1" | "PS1">("PS4");
  const [ps1Id,setPs1Id]=useState<string|null>(null);
  const [ps1Assets,setPs1Assets]=useState<Record<string,{sha256:string;metadata?:{wgs84_extent?:{type:string;coordinates:number[][][]}}}>>({});
  const [ps1Points,setPs1Points]=useState<Array<{name:string;longitude:number;latitude:number;factor?:number;factor_sigma?:number}>>([]);
  const [ps1Form,setPs1Form]=useState({start:"",category:"ARTIFICIAL",vertical_kind:"ELLIPSOIDAL",vertical_reference:"",report_reference:"",gsd_m:"",pec_reference:"",checkpoints:"",ibge_output:"",reviewed:false});
  const [ps1Busy,setPs1Busy]=useState(false);
  const [ps1Notice,setPs1Notice]=useState("");
  useEffect(()=>{
    setPs1Id(loadedPieceId??null);setPs1Assets({});setPs1Points([]);
    if(!loadedPieceId)return;
    let active=true;
    fetch(getApiUrl()+"/technical-pieces/"+loadedPieceId+"/ps1/assets",{credentials:"include"}).then(r=>r.ok?r.json():null).then(body=>{if(active&&body?.assets)setPs1Assets(body.assets);}).catch(()=>{});
    return()=>{active=false;};
  },[loadedPieceId]);
  const [ps4Draft, setPs4Draft] = useState<NonNullable<TopconDraft["ps4_draft"]>>([]);
  const [pb1IbgeOutput,setPb1IbgeOutput]=useState("");
  const [pb1IbgeFilename,setPb1IbgeFilename]=useState("");
  const [pb1Technical,setPb1Technical]=useState({vertical_kind:"",vertical_datum:"",vertical_reference:"",accuracy_reference:"",sigma_e_m:"",sigma_n_m:"",source_sigma_m:"",limit_category:"",factor_reference:"",factors:""});
  const [pb1TechnicalResult,setPb1TechnicalResult]=useState<{points:Array<{vertex_id:string;source_value_m:number;h_ellipsoidal_m:number;sigma_h_m:number|null}>;horizontal_sigma_m:number;limit_m:number;meets_numeric_threshold:boolean}|null>(null);
  const [pb1Draft,setPb1Draft] = useState<NonNullable<TopconDraft["pb1_draft"]>>([]);
  const [pb1Start,setPb1Start] = useState("");
  const [pb1ClosureConfirmed,setPb1ClosureConfirmed] = useState(false);
  const [pb1ConfirmedSignature,setPb1ConfirmedSignature] = useState("");
  const [pb1Candidate,setPb1Candidate] = useState<{longitude:number;latitude:number}|null>(null);
  const [pb1Notice,setPb1Notice] = useState("");
  const [pb1Busy,setPb1Busy] = useState(false);
  const [pb1Diagnostic,setPb1Diagnostic]=useState<{rows:Array<{name:string;h_gnss_m:number|null;hn_ibge_m:number|null;mdt_m:number|null;residual_hn_m:number|null;error?:string}>;vs_hn:{count:number;mean_m:number;rmse_m:number;sample_std_m:number|null;max_abs_m:number}|null;vs_h:{count:number;mean_m:number;rmse_m:number;sample_std_m:number|null;max_abs_m:number}|null}|null>(null);
  const runPb1Diagnostic=async()=>{
    setPb1Busy(true);setPb1Diagnostic(null);setPb1Notice("");
    try{
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/diagnostic",{credentials:"include",cache:"no-store"});
      const body=await res.json();
      if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Diagnóstico indisponível.");
      setPb1Diagnostic(body);
    }catch(e){setPb1Notice(e instanceof Error?e.message:"Falha no diagnóstico.");}
    finally{setPb1Busy(false);}
  };

  const [pb1PieceId,setPb1PieceId] = useState<string|null>(null);
  const [pb1Assets,setPb1Assets] = useState<Record<string,{
    sha256:string;size_bytes:number;kind:string;metadata?:{width?:number;height?:number;bands?:Array<{type?:string}>;
      wgs84_extent?:{type:string;coordinates:number[][][]};
      crs_authority?:string|null; vertical_crs_name?:string|null;
      embedded_source_tags?:Record<string,string>};
  }>>({});
  const [pb1Source,setPb1Source] = useState<Pb1Source>({sheet:"",product:"",accuracy_reference:"",vertical_datum:""});
  const [ps4SceneId,setPs4SceneId] = useState("CBERS4A_WPM_PCA_RGB321_20261016_214_113");
  const [ps4Armed,setPs4Armed] = useState(false);
  const [ps4ApprovalConfirmed, setPs4ApprovalConfirmed] = useState(false);
  const [ps4ReportAttached, setPs4ReportAttached] = useState(false);
  const [ps4ImportRevision, setPs4ImportRevision] = useState(0);
  const [ps4RasterAsset, setPs4RasterAsset] = useState<{
    kind: "raster" | "report"; sha256: string; size_bytes: number;
    metadata?: { width?: number; height?: number; crs_wkt?: string;
      wgs84_extent?: { type: string; coordinates: number[][][] } };
  } | null>(null);
  const [ps4OrthoReport,setPs4OrthoReport] = useState<NonNullable<TopconDraft["ps4_ortho_report"]>>({
    scene_id:"",reference:"",rms_m:null,reviewed_by_rt:false,
  });
  const [officialOverlap, setOfficialOverlap] = useState<TopconDraft["official_overlap"]>(undefined);
  const [ps4Quality, setPs4Quality] = useState<TopconDraft["ps4_quality"]>(undefined);
  const [ps4QualitySource, setPs4QualitySource] = useState("");
  const [ps4QualityError, setPs4QualityError] = useState("");
  const [ps4Start, setPs4Start] = useState("");
  const [ps4ClosureConfirmed, setPs4ClosureConfirmed] = useState(false);
  const [ps4ConfirmedSignature, setPs4ConfirmedSignature] = useState("");
  const [ps4Status, setPs4Status] = useState<{ kind: "success" | "error" | "info"; message: string }>({
    kind: "info", message: "Etapa 1/3: marque os vértices V no mapa; depois feche o trecho entre dois marcos."
  });
  const [ps4Candidate, setPs4Candidate] = useState<{ longitude: number; latitude: number } | null>(null);
  const [ps4CheckCapture,setPs4CheckCapture] = useState(false);
  const [ps4CheckPoint,setPs4CheckPoint] = useState<{longitude:number;latitude:number}|null>(null);
  const [ps4CandidateName, setPs4CandidateName] = useState("");
  const [ps4Notice, setPs4Notice] = useState("");
  const [ps4ConfirmFeature, setPs4ConfirmFeature] = useState(false);
  const PS4_SCENE = ps4SceneId;
  const ps4StartIndex = topconBoundary.findIndex(p => p.name === ps4Start);
  const ps4End = ps4StartIndex < 0 ? "" :
    topconBoundary[(ps4StartIndex + 1) % topconBoundary.length]?.name ?? "";
  const ps4Closure = buildPs4Closure(topconBoundary, ps4Draft, ps4Start, ps4End);
  const ps4Signature = JSON.stringify({
    start: ps4Start,
    boundary: topconBoundary.map(p => [p.name, p.sigef_vertex_code, p.longitude, p.latitude]),
    draft: ps4Draft.map(p => [p.name, p.longitude, p.latitude, p.scene_id]),
  });
  const ps4Ready = ps4ClosureConfirmed && ps4ConfirmedSignature === ps4Signature && ps4Closure.valid;
  const ps4PreviewGeometry = ps4Ready ? ps4Closure.geometry : null;
  const pb1StartIndex=topconBoundary.findIndex(p=>p.name===pb1Start);
  const pb1End=pb1StartIndex<0?"":topconBoundary[(pb1StartIndex+1)%topconBoundary.length]?.name??"";
  const pb1Closure=buildPs4Closure(topconBoundary,pb1Draft,pb1Start,pb1End);
  const pb1Signature=JSON.stringify({
    start:pb1Start,boundary:topconBoundary.map(p=>[p.name,p.longitude,p.latitude]),
    draft:pb1Draft.map(p=>[p.name,p.longitude,p.latitude,p.source_elevation_m,p.raster_sha256]),
  });
  const pb1Ready=pb1Closure.valid && pb1ClosureConfirmed && pb1Signature===pb1ConfirmedSignature;
  const pb1Raster=pb1Assets.pb1_color;
  const pb1Dtm=pb1Assets.pb1_dtm;
  useEffect(()=>{
    if(!loadedPieceId)return;
    setPb1PieceId(loadedPieceId);
    setPb1TechnicalResult(null);setPb1Diagnostic(null);
    setPb1IbgeOutput("");setPb1IbgeFilename("");
    setPb1Technical({vertical_kind:"",vertical_datum:"",vertical_reference:"",accuracy_reference:"",sigma_e_m:"",sigma_n_m:"",source_sigma_m:"",limit_category:"",factor_reference:"",factors:""});
    let active=true;
    fetch(getApiUrl()+"/technical-pieces/"+loadedPieceId+"/pb1/ibge-factors",{credentials:"include",cache:"no-store"})
      .then(r=>r.ok?r.json():null).then(body=>{
        if(active&&body?.record?.raw){setPb1IbgeOutput(body.record.raw);setPb1IbgeFilename("Retorno IBGE salvo");}
      }).catch(()=>{});
    fetch(getApiUrl()+"/technical-pieces/"+loadedPieceId+"/pb1/technical-preview",
      {credentials:"include",cache:"no-store"})
      .then(r=>{if(!r.ok)throw new Error("Não foi possível recuperar a prévia PB1.");return r.json();})
      .then(body=>{
        if(!active||!body?.preview)return;
        const p=body.preview;
        setPb1TechnicalResult(p);
        const inputs=p.inputs??{};
        setPb1Technical({
          vertical_kind:String(inputs.vertical_kind??""),vertical_datum:String(inputs.vertical_datum??""),
          vertical_reference:String(inputs.vertical_reference??""),accuracy_reference:String(inputs.accuracy_reference??""),
          sigma_e_m:String(inputs.sigma_e_m??""),sigma_n_m:String(inputs.sigma_n_m??""),
          source_sigma_m:String(inputs.source_sigma_m??""),limit_category:String(inputs.limit_category??""),
          factor_reference:String(inputs.factor_reference??""),
          factors:Object.entries(inputs.factors??{}).map(([id,values])=>id+";"+(Array.isArray(values)?values.join(";"):"")).join("\n")
        });
      })
      .catch(e=>{if(active)setPb1Notice(String(e.message??e));});
    fetch(`${getApiUrl()}/technical-pieces/${loadedPieceId}/pb1/assets`,
      {credentials:"include",cache:"no-store"})
      .then(r=>r.ok?r.json():null)
      .then(body=>{if(active&&body?.assets)setPb1Assets(body.assets);})
      .catch(()=>undefined);
    return ()=>{active=false;};
  },[loadedPieceId]);

  // A folha deve ser identificada antes da restituição quando a parcela já está desenhada.
  const pb1SelectedParcel = polygons.find(p =>
    selectedIds.includes(p.id) && (p.coordinates?.length ?? 0) >= 3
  );
  const pb1LookupGeometry: Record<string, unknown> | null = pb1SelectedParcel?.coordinates
    ? {type:"Polygon", coordinates:[[
        ...pb1SelectedParcel.coordinates,
        pb1SelectedParcel.coordinates[0],
      ]]}
    : ps4Closure.valid ? (ps4Closure.geometry ?? null) : null;

  const [pb1AppliedSignature,setPb1AppliedSignature]=useState("");
  const [pb1LocalHeight,setPb1LocalHeight]=useState(false);
  const [pb1Partial,setPb1Partial]=useState<{points:Array<{vertex_id:string;latitude:number;longitude:number;source_value_m:number|null;h_ellipsoidal_m:number|null;sigma_e_m:number|null;sigma_n_m:number|null;sigma_h_m:number|null;pending_reasons?:string[];conversion_factor_m?:number|null;normal_height_m?:number|null;status?:string}>;local_height_model?:{count:number;offset_m:number;rmse_loo_m:number}|null;sigma_origin:string;horizontal_sigma_m:number|null}|null>(null);
  useEffect(()=>{
    let active=true;setPb1Partial(null);
    if(loadedPieceId)fetch(getApiUrl()+"/technical-pieces/"+loadedPieceId+"/pb1/process-partial",{credentials:"include",cache:"no-store"}).then(r=>r.ok?r.json():null).then(body=>{if(active&&body?.preview){setPb1Partial(body.preview);
        const p=body.preview;
        if(p.sigma_origin==="DECLARED")setPb1Technical(old=>({...old,sigma_e_m:String(p.sigma_e_m??""),sigma_n_m:String(p.sigma_n_m??""),source_sigma_m:String(p.source_sigma_m??"")}));
      }}).catch(()=>{});
    return ()=>{active=false;};
  },[loadedPieceId]);
  const processPb1Partial=async(finish=false)=>{
    setPb1Busy(true);setPb1Notice("");setPb1AppliedSignature("");
    try{
      if(!pb1Dtm||!pb1Draft.length)throw new Error("Vincule o MDT numérico e digitalize os vértices.");
      if(finish&&!pb1Closure.valid)throw new Error(pb1Closure.message);
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      if(pb1IbgeOutput){
        const res=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/ibge-factors",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},body:JSON.stringify({ibge_output:pb1IbgeOutput})});
        const body=await res.json();
        if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Retorno IBGE inválido.");
      }
      const payload:Record<string,number|boolean>={local_height_estimate:pb1LocalHeight};
      for(const key of ["sigma_e_m","sigma_n_m","source_sigma_m"] as const){
        const raw=pb1Technical[key].trim();
        if(raw){const value=Number(raw.replace(",","."));if(!Number.isFinite(value)||value<=0)throw new Error("Sigma inválido: "+key);payload[key]=value;}
      }
      const res=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/process-partial",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
      const body=await res.json();
      if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Falha no processamento PB1.");
      setPb1Partial(body);
      if(finish){await adoptPb1WorkingParcel(true,body);}else{
      // GEO125: somente transportar numeros calculados no servidor;
        // NAO confirmar h/sigmas nem aprovar o RT automaticamente.
        type PB1Row = {vertex_id:string;latitude:number;longitude:number;status:string;
          h_ellipsoidal_m:number|null;sigma_e_m:number|null;
          sigma_n_m:number|null;sigma_h_m:number|null};
        const calculated = new globalThis.Map<string,PB1Row>(
          (Array.isArray(body?.points) ? body.points : [])
            .filter((r:PB1Row)=>typeof r?.vertex_id==="string")
            .map((r:PB1Row)=>[r.vertex_id,r] as [string,PB1Row])
        );
        const currentPB1=topconBoundary.filter(p=>p.sigef_method==="PB1");
        // GEO125: validar coordenadas antes da comparacao.
        const geo125SameCoord=(
          a:number|null|undefined,
          b:number|null|undefined
        ):boolean=>{
          if(typeof a!=="number" || typeof b!=="number")return false;
          return Number.isFinite(a) &&
            Number.isFinite(b) &&
            Math.abs(a-b)<=5.1e-10;
        };
        const canTransfer=body?.sigma_origin==="DECLARED" &&
          currentPB1.length>0 && calculated.size===currentPB1.length &&
          currentPB1.every(p=>{
            const r=calculated.get(p.name);
            return !!r && r.status==="DECLARED_REFERENCE" &&
              typeof r.h_ellipsoidal_m==="number" && Number.isFinite(r.h_ellipsoidal_m) &&
              [r.sigma_e_m,r.sigma_n_m,r.sigma_h_m].every(v=>
                typeof v==="number" && Number.isFinite(v) && v>0) &&
              geo125SameCoord(p.latitude,r.latitude) &&
              geo125SameCoord(p.longitude,r.longitude);
          });
        if(canTransfer){
          setTopconBoundary(current=>current.map(p=>{
            if(p.sigef_method!=="PB1")return p;
            const r=calculated.get(p.name);
            if(!r || !geo125SameCoord(p.latitude,r.latitude) ||
               !geo125SameCoord(p.longitude,r.longitude))return p;
            return {...p,ellipsoidal_height_m:r.h_ellipsoidal_m,
              sigma_lon_m:r.sigma_e_m,sigma_lat_m:r.sigma_n_m,sigma_h_m:r.sigma_h_m,
              height_reference_confirmed:false,sigma_reference_confirmed:false};
          }));
          setTopconReview(null);setSigefParcelReview(null);setSigefValidatedSignature("");
          setPb1Notice("Resultados calculados aplicados aos vértices PB1. Salve a peça e confirme as referências e os sigmas na revisão RT; a ODS ainda não está aprovada.");
        }else{
          setPb1Notice("Processamento salvo. Os dados sem fundamentação continuam pendentes e não foram aplicados ao perímetro.");
        }
      }
    }catch(e){setPb1Notice(e instanceof Error?e.message:"Falha no processamento.");}
    finally{setPb1Busy(false);}
  };
  const calculatePb1Technical=async(saveFactorsOnly=false)=>{
    setPb1Busy(true);setPb1TechnicalResult(null);setPb1Notice("");
    try{
      const t=pb1Technical;
      if(saveFactorsOnly){
        if(!pb1IbgeOutput)throw new Error("Selecione o TXT do IBGE.");
        const id=await onSavePiece(editableMemorial.trim(),draftForSave());
        const res=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/ibge-factors",{
          method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({ibge_output:pb1IbgeOutput})
        });
        const body=await res.json();
        if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Retorno IBGE inválido.");
        setPb1Notice(body.count+" fatores IBGE conferidos e salvos. A conversão de h pode ser concluída depois, com o datum compatível; os sigmas não impedem a importação.");
        return;
      }

      if(pb1Source.source_model && pb1Source.source_model!=="Outro"){
        const expected:Record<string,string>={NORMAL:"hgeoHNOR2020",ORTHOMETRIC:"MAPGEO2015",ELLIPSOIDAL:"NONE"};
        if(expected[t.vertical_kind] && pb1Source.source_model!==expected[t.vertical_kind])
          throw new Error("O modelo original declarado ("+pb1Source.source_model+") difere do modelo de conversão disponível. Verifique a compatibilidade documental; a conversão direta não está habilitada.");
      }

      if(!t.vertical_kind||!t.limit_category||[t.sigma_e_m,t.sigma_n_m,t.source_sigma_m].some(v=>!v.trim()))throw new Error("Preencha o tipo vertical, categoria do limite e sigmas documentados.");
      const factors:Record<string,number[]>={};
      for(const line of (pb1IbgeOutput&&t.vertical_kind==="NORMAL"?"":t.factors).trim().split(/\r?\n/).filter(Boolean)){
        const [id,eta,sigma,...extra]=line.trim().split(/[;\s]+/);
        if(!id||!eta||!sigma||extra.length||factors[id])throw new Error("Fatores: uma linha por V, código;fator;sigma.");
        const values=[eta,sigma].map(v=>Number(v.replace(",",".")));
        if(values.some(v=>!Number.isFinite(v)))throw new Error("Fator inválido: "+id);
        factors[id]=values;
      }
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/technical-preview",{
        method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...t,factors,ibge_output:t.vertical_kind==="NORMAL"?pb1IbgeOutput:"",sigma_e_m:Number(t.sigma_e_m.replace(",",".")),sigma_n_m:Number(t.sigma_n_m.replace(",",".")),source_sigma_m:Number(t.source_sigma_m.replace(",","."))})
      });
      const body=await res.json();
      if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Dados técnicos inválidos.");
      setPb1TechnicalResult(body);
      setPb1Notice("Prévia calculada e salva no servidor. Não constitui aprovação RT.");
    }catch(e){setPb1Notice(e instanceof Error?e.message:"Falha no cálculo PB1.");}
    finally{setPb1Busy(false);}
  };
  const pb1Upload=async(kind:"pb1_color"|"pb1_dtm",file:File)=>{
    setPb1Busy(true);setPb1Notice("");
    try{
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      setPb1PieceId(id);
      const form=new FormData();form.append("file",file);
      const res=await trackedFetch(`${getApiUrl()}/technical-pieces/${id}/pb1/files/${kind}`,
        {method:"POST",credentials:"include",body:form},"Enviando arquivo PB1");
      const body=await res.json().catch(()=>null);
      if(!res.ok)throw new Error(typeof body?.detail==="string"?body.detail:"Falha no upload PB1");
      setPb1Assets(old=>({...old,[kind]:body.asset}));
      if(kind==="pb1_color" && pb1Raster?.sha256!==body.asset.sha256){
        setPb1Draft([]);setPb1ClosureConfirmed(false);setPb1ConfirmedSignature("");
      }
      if(kind==="pb1_dtm" && pb1Dtm?.sha256!==body.asset.sha256){
        setPb1Draft(old=>old.map(p=>({...p,source_elevation_m:null})));
        setPb1ClosureConfirmed(false);
      }
      setPb1Notice(`${kind==="pb1_color"?"ORIXP RGB":"MDT numérico"} vinculado à peça. A aprovação PB1 permanece pendente.`);
    }catch(err){setPb1Notice(err instanceof Error?err.message:"Erro no upload PB1");}
    finally{setPb1Busy(false);}
  };
  const pb1AddPoint=async()=>{
    if(!pb1Candidate||!pb1Dtm||!pb1PieceId)return;
    setPb1Busy(true);setPb1Notice("");
    try{
      const prefix=(rtProfile?.incra_code??"").trim().toUpperCase().replace(/[^A-Z0-9]/g,"");
      const code=prefix.length>=3&&prefix.length<=6?prefix:"VIRTUAL";
      const taken=new Set([...topconBoundary.map(p=>p.sigef_vertex_code||p.name),
        ...ps4Draft.map(p=>p.name),...pb1Draft.flatMap(p=>[p.name,p.sigef_vertex_code??p.name])].map(v=>v.toUpperCase()));
      let i=1;while(taken.has(`${code}-V-${String(i).padStart(4,"0")}`))i++;
      const name=`${code}-V-${String(i).padStart(4,"0")}`;
      let elevation:number|null=null;
      if(pb1Dtm){
        const res=await fetch(`${getApiUrl()}/technical-pieces/${pb1PieceId}/pb1/dtm/sample`,
          {method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},
           body:JSON.stringify(pb1Candidate)});
        const body=await res.json().catch(()=>null);
        if(!res.ok)throw new Error(typeof body?.detail==="string"?body.detail:"MDT não amostrado");
        elevation=Number(body.source_elevation_m);
        if(!Number.isFinite(elevation))throw new Error("Valor MDT inválido");
      }
      setPb1Draft(old=>[...old,{name,sigef_vertex_code:name,...pb1Candidate,source_elevation_m:elevation,
        raster_sha256:pb1Raster?.sha256??pb1Dtm.sha256,
        created_at:new Date().toISOString()}]);
      setPb1ClosureConfirmed(false);
      setPb1Candidate(null);
      setPb1Notice(`Vértice ${name} criado por PB1. Altitude original: ${elevation??"MDT pendente"}; h elipsoidal não calculada.`);
    }catch(err){setPb1Notice(err instanceof Error?err.message:"Falha na captura PB1");}
    finally{setPb1Busy(false);}
  };
  const ps4SuggestedName = () => {
    const code = (rtProfile?.incra_code ?? "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
    const prefix = code.length >= 3 && code.length <= 6 ? code : "VIRTUAL";
    const existing = [...topconBoundary.map(p => p.sigef_vertex_code || p.name), ...ps4Draft.map(p => p.name)];
    const pattern = new RegExp("^" + prefix + "-V-([0-9]{4})$");
    const taken = new Set(existing.map(value => pattern.exec(value)?.[1]).filter(Boolean).map(Number));
    let number = 1;
    while (taken.has(number)) number++;
    return `${prefix}-V-${String(number).padStart(4, "0")}`;
  };
  const addPs4DraftPoint = () => {
    if (!ps4Candidate || !ps4ConfirmFeature) {
      setPs4Notice("Confirme a identificação visual da feição antes de registrar o ponto provisório.");
      return;
    }
    const name = ps4CandidateName.trim().toUpperCase();
    if (!new RegExp("^[A-Z0-9]{3,12}-V-[0-9]{4}$").test(name)) {
      setPs4Notice("Use o formato CODIGO-V-0001. Confira o código do credenciado no perfil.");
      return;
    }
    if ([...topconBoundary.map(p => p.sigef_vertex_code || p.name), ...ps4Draft.map(p => p.name)]
      .some(value => value.toUpperCase() === name)) {
      setPs4Notice("O código informado já existe neste rascunho.");
      return;
    }
    setPs4ClosureConfirmed(false);
    setPs4Draft(points => [...points, {
      name, longitude: ps4Candidate.longitude, latitude: ps4Candidate.latitude,
      scene_id: PS4_SCENE, created_at: new Date().toISOString(),
    }]);
    setPs4Candidate(null);
    setPs4CandidateName("");
    setPs4ConfirmFeature(false);
    setPs4Notice(`Vértice ${name} registrado como rascunho. Continue marcando a feição e depois confira o fechamento.`);
    setPs4Status({kind:"success", message:`Vértice ${name} registrado. Próximo: marcar outro V ou validar fechamento.`});
  };
  const [pa2Variant, setPa2Variant] = useState<"SUPPORT_LINE" | "INTERSECTION" | "OFFSET_LINES" | "CHAIN">("CHAIN");
  const [paChains, setPaChains] = useState<PaChain[]>([]);
  const [activeChainId, setActiveChainId] = useState("");
  const [paChainBusy, setPaChainBusy] = useState("");
  const [paLines, setPaLines] = useState<PaLine[]>([{ ...emptyPaLine }, { ...emptyPaLine }]);
  const offsetMode = (constructionMethod === "PA1" || constructionMethod === "PA2") && pa2Variant === "OFFSET_LINES";
  const chainMode = (constructionMethod === "PA1" || constructionMethod === "PA2") && pa2Variant === "CHAIN";
  const [constructionDistance, setConstructionDistance] = useState("");
  const [pt8PointConfirmed, setPt8PointConfirmed] = useState(false);
  const [constructionSide, setConstructionSide] = useState<"LEFT" | "RIGHT" | "FORWARD" | "BACKWARD">("LEFT");
  const [mapHint, setMapHint] = useState<{ longitude: number; latitude: number } | null>(null);
  const [pa2Witnesses, setPa2Witnesses] = useState<string[]>([]);
  const [pa2InsertAfter, setPa2InsertAfter] = useState("");
  const [pa2ConfirmedCrs, setPa2ConfirmedCrs] = useState(false);
  const [pa2Result, setPa2Result] = useState<{
    status: string; method: string; vertex_type: string;
    easting_m: number; northing_m: number;
    latitude: number | null; longitude: number | null;
    angle_deg_acute?: number; height_m: number | null;
    physical_altitude_m?: number | null;
    physical_altitude_type?: "HN" | "H" | null;
    fraction?: number;
    distance_a_v_m?: number;
    distance_a_b_m?: number;
    witnesses?: string[];
    sigma_e_m: number | null; sigma_n_m: number | null; sigma_h_m: number | null;
    sigma_horizontal_m?: number | null; sigma_model?: string | null; operation?: string;
    warnings: string[]; ready_for_sigef: boolean;
  } | null>(null);
  const [pa2Busy, setPa2Busy] = useState(false);
  const [pa2Error, setPa2Error] = useState("");
  const [verticalModel, setVerticalModel] = useState<"hgeoHNOR2020" | "MAPGEO2015">("hgeoHNOR2020");
  const [verticalFactors, setVerticalFactors] = useState<Record<string, string>>({});
  const [verticalFactorUncertainty, setVerticalFactorUncertainty] = useState<Record<string, number>>({});
  const [verticalOrigin, setVerticalOrigin] = useState("IBGE - fator informado manualmente");
  const [verticalConfirmed, setVerticalConfirmed] = useState<Record<string, boolean>>({});
  const [verticalCalculated, setVerticalCalculated] = useState<Array<{
    name: string; ellipsoidal_height_m: number;
    normal_height_m?: number; orthometric_height_m?: number;
    conversion_factor_m?: number; eta_m?: number;
    geoid_undulation_m?: number;
  }> | null>(null);
  const [verticalError, setVerticalError] = useState("");
  const [verticalLoading, setVerticalLoading] = useState(false);
  const [ibgeBatchNotice, setIbgeBatchNotice] = useState("");
  // Marcos remedidos em campo (relatório complementar), sem recomeçar a peça.
  const [remeasure, setRemeasure] = useState<{ preview: TopconPreview; match: Record<string, string>; unchanged: string[] } | null>(null);
  const [remeasureBusy, setRemeasureBusy] = useState(false);
  const [remeasureError, setRemeasureError] = useState("");
  const [remeasureNotice, setRemeasureNotice] = useState("");
  const [remeasureLog, setRemeasureLog] = useState<RemeasureLogEntry[]>([]);
  const exportIbgeBatch = () => {
    setIbgeBatchNotice("");
    if (verticalModel !== "hgeoHNOR2020") {
      setIbgeBatchNotice("A exportação é destinada ao hgeoHNOR2020. Selecione esse modelo.");
      return;
    }
    const points = topconBoundary.filter(point =>
      Number.isFinite(point.latitude) && Number.isFinite(point.longitude));
    if (!points.length) {
      setIbgeBatchNotice("Selecione os vértices com latitude e longitude SIRGAS2000.");
      return;
    }
    const lines = points.map(point =>
      `${point.name} ${Number(point.latitude).toFixed(9)} ${Number(point.longitude).toFixed(9)}`);
    downloadBlob(new Blob([lines.join("\n") + "\n"], { type: "text/plain;charset=utf-8" }),
      "amazonika_hgeoHNOR2020_entrada_IBGE.txt");
    setIbgeBatchNotice(`Arquivo para consulta IBGE: ${points.length} ponto(s), ordem ID LAT LON (grau decimal). Confira o referencial SIRGAS2000.`);
  };
  const importIbgeBatch = async (file: File) => {
    setIbgeBatchNotice("");
    try {
      if (file.size > 1_000_000) throw new Error("Arquivo excede 1 MB.");
      const raw = (await file.text()).replace(/^\uFEFF/, "").trim();
      const lines = raw.split(/\r?\n/).map(line => line.trim())
        .filter(line => line && !line.startsWith("#"));
      if (!lines.length) throw new Error("Arquivo de resultados vazio.");
      const norm = (text: string) => text.toUpperCase().normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "").replace(/[^A-Z0-9]/g, "");
      const split = (line: string, delim: string) => (delim === " "
        ? line.trim().split(/\s+/)
        : line.split(delim).map(v => v.trim().replace(/^"|"$/g, "")));
      // Official hgeoHNOR2020 saida.txt: ID LAT LON ETA SIGMA GRADE, no header.
      const first = lines[0];
      const isOfficialTxt = !/[;,]/.test(first)
        && /^\S+\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s+\S+/.test(first);
      const delimiter = isOfficialTxt ? " " :
        first.includes(";") ? ";" : first.includes("\t") ? "\t" : ",";
      const header = isOfficialTxt ? [] : split(first, delimiter).map(norm);
      const idIndex = isOfficialTxt ? 0 : header.findIndex(v =>
        ["ID", "PONTO", "NAME", "IDENTIFICACAO"].includes(v));
      const factorIndex = isOfficialTxt ? 3 : header.findIndex(v =>
        ["FATCOR", "ETAM", "ETA", "ONDGEO", "NM"].includes(v));
      const latIndex = isOfficialTxt ? 1 : header.findIndex(v => ["LAT", "LATITUDE"].includes(v));
      const lonIndex = isOfficialTxt ? 2 : header.findIndex(v => ["LON", "LONG", "LONGITUDE"].includes(v));
      const sigmaIndex = isOfficialTxt ? 4 : header.findIndex(v =>
        ["SIGMA", "SIGMAM", "INCERTEZA", "INCERTEZAM"].includes(v));
      const modelIndex = isOfficialTxt ? 5 : header.findIndex(v =>
        ["MODELO", "MODEL", "GRADE"].includes(v));
      if (idIndex < 0 || factorIndex < 0)
        throw new Error("Formato não reconhecido. Use saida.txt oficial ou CSV com ID;FATCOR (ou ID;ETA_M).");
      if (isOfficialTxt && verticalModel !== "hgeoHNOR2020")
        throw new Error("O arquivo oficial é de hgeoHNOR2020, mas o modelo selecionado é diferente.");
      if (!isOfficialTxt && ["ONDGEO", "NM"].includes(header[factorIndex]) !==
        (verticalModel === "MAPGEO2015"))
        throw new Error("O tipo do fator não corresponde ao modelo selecionado.");

      const known = new globalThis.Map(topconBoundary.map(point => [norm(point.name), point]));
      const next: Record<string, string> = {};
      const uncertainties: Record<string, number> = {};
      const warnings: string[] = [];
      for (const [index, line] of lines.entries()) {
        if (!isOfficialTxt && index === 0) continue;
        const values = split(line, delimiter);
        const id = norm(values[idIndex] ?? "");
        const point = known.get(id);
        if (!point) {
          warnings.push(values[idIndex] ?? "sem ID");
          continue;
        }
        if (Object.prototype.hasOwnProperty.call(next, point.name))
          throw new Error("Identificador duplicado no arquivo: " + point.name);
        const factor = Number((values[factorIndex] ?? "").replace(",", "."));
        if (!Number.isFinite(factor) || (values[factorIndex] ?? "") === "")
          throw new Error("Fator η inválido em " + point.name);
        if (latIndex >= 0 && lonIndex >= 0) {
          const latitude = Number((values[latIndex] ?? "").replace(",", "."));
          const longitude = Number((values[lonIndex] ?? "").replace(",", "."));
          if (!Number.isFinite(latitude) || !Number.isFinite(longitude))
            throw new Error("Coordenadas inválidas no arquivo para " + point.name);
          if (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude))
            throw new Error("Coordenadas GNSS indisponíveis para conferir " + point.name);
          // ~2 m latitude/longitude guard against attaching a factor from a different location.
          if (Math.abs(latitude - Number(point.latitude)) > 0.00002 ||
              Math.abs(longitude - Number(point.longitude)) > 0.00002)
            throw new Error("Coordenadas do IBGE divergentes do ponto " + point.name +
              ". Confira ordem, época e sistema de referência.");
        }
        if (modelIndex >= 0 && values[modelIndex]) {
          const model = norm(values[modelIndex]);
          if (verticalModel === "hgeoHNOR2020" &&
              !model.includes("HGEOHNOR") && !model.includes("SANTANA") &&
              !model.includes("IMBITUBA"))
            throw new Error("Grade/modelo inesperado no ponto " + point.name);
          if (verticalModel === "MAPGEO2015" && !model.includes("MAPGEO2015"))
            throw new Error("Modelo inesperado no ponto " + point.name);
        }
        if (sigmaIndex >= 0 && values[sigmaIndex]) {
          const sigma = Number(values[sigmaIndex].replace(",", "."));
          if (!Number.isFinite(sigma) || sigma < 0)
            throw new Error("Incerteza de fator inválida no ponto " + point.name);
          uncertainties[point.name] = sigma;
        }
        next[point.name] = String(factor);
      }
      const accepted = Object.keys(next);
      if (!accepted.length)
        throw new Error("Nenhum identificador do arquivo corresponde aos vértices selecionados.");
      const missingPoints = topconBoundary.filter(point =>
        !Object.prototype.hasOwnProperty.call(next, point.name));
      const missing = missingPoints.map(point => point.sigef_vertex_code || point.name);
      // Arquivo gerado antes da construção: traz os P que os V substituíram e não traz os V.
      const staleP = warnings.filter(id => Object.keys(replacedByVRecord).some(n => norm(n) === norm(id)));
      const missingV = missingPoints.filter(point => Boolean(point.derived_calculation));
      // Commit all factors together; never retain stale values for points missing from this file.
      setVerticalFactors(next);
      setVerticalFactorUncertainty(uncertainties);
      setVerticalOrigin("Arquivo " + file.name + " — " + verticalModel +
        " (resultado declarado; origem e referencial sujeitos a conferência pelo RT)");
      setVerticalCalculated(null);
      setVerticalError("");
      if (missingV.length) {
        setIbgeBatchNotice(`Importados ${accepted.length} fator(es). Faltam os ${missingV.length} vértice(s) V construídos `
          + `(${missingV.map(p => p.sigef_vertex_code || p.name).join(", ")}). `
          + (staleP.length ? "Este saida.txt foi gerado antes da construção: traz os pontos P que os V substituíram. " : "")
          + "Clique de novo em “Exportar pontos para o IBGE” (passo 1), rode no IBGE e importe o novo saida.txt.");
        return;
      }
      setIbgeBatchNotice("Importação concluída: " + accepted.length +
        " fator(es) preenchido(s) automaticamente." +
        (missing.length ? " Faltam: " + missing.join(", ") + "." : " Todos os pontos encontrados.") +
        (warnings.length ? " IDs não selecionados ignorados: " + warnings.join(", ") + "." : "") +
        " A confirmação de h SIRGAS2000 permanece independente.");
    } catch (err) {
      setIbgeBatchNotice(err instanceof Error ? err.message : "Falha ao interpretar o resultado do IBGE.");
    }
  };
  // Fator η de um V calculado (PA1/PA2) sem fator próprio do IBGE: média dos fatores dos pontos
  // de referência, como a altitude do V (MTGIR 3.3.2). Evita reexportar ao IBGE só por causa dos V;
  // um fator próprio importado depois tem precedência.
  const refFactor = (name: string): { value: string; refs: string[]; uncertainty: number | null } | null => {
    const point = topconBoundary.find((b) => b.name === name);
    const vertex = (point?.derived_calculation as { vertex?: { reference_points?: unknown } } | null | undefined)?.vertex;
    const refs = Array.isArray(vertex?.reference_points) ? (vertex!.reference_points as unknown[]).map(String) : [];
    if (!refs.length || refs.includes(name)) return null;
    // Só até 200 m do apoio (decisão do Plinio, 10/12/2026): além disso, fator próprio do IBGE.
    const refPts = refs.map((r) => topconPreview?.points.find((q) => q.name === r));
    const far = refPts.some((q) => !q || !Number.isFinite(q.latitude as number) || !Number.isFinite(q.longitude as number)
      || !Number.isFinite(point!.latitude as number) || !Number.isFinite(point!.longitude as number)
      || Math.hypot(((q.longitude as number) - (point!.longitude as number)) * 111320 * Math.cos((point!.latitude as number) * Math.PI / 180),
        ((q.latitude as number) - (point!.latitude as number)) * 110574) > 200);
    if (far) return null;
    const vals = refs.map((r) => Number(String(verticalFactors[r] ?? "").trim().replace(",", ".")));
    if (vals.some((v) => !Number.isFinite(v)) || refs.some((r) => String(verticalFactors[r] ?? "").trim() === "")) return null;
    const unc = refs.map((r) => verticalFactorUncertainty[r]);
    return { value: (vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(4), refs,
      uncertainty: unc.every((u) => typeof u === "number") ? Math.max(...(unc as number[])) : null };
  };
  const factorOf = (name: string) => {
    const own = String(verticalFactors[name] ?? "").trim();
    return own !== "" ? own : refFactor(name)?.value ?? "";
  };
  // Depois de inserir/atualizar V com o cálculo altimétrico já feito, refaz sozinho (fator dos apoios).
  const autoVertical = useRef(false);
  const calculateVertical = async () => {
    setVerticalCalculated(null);
    setVerticalError("");
    // Sem o arquivo do IBGE ainda não é erro: é etapa pendente (aviso neutro, sem chamar o servidor).
    const pending = topconBoundary
      .filter((point) => topconPreview?.points.some((original) => original.name === point.name)
        || (Boolean(point.derived_calculation) && !["PS4", "PB1", "PS1"].includes(point.sigef_method)
            && Number.isFinite(point.ellipsoidal_height_m as number)))
      .filter((point) => factorOf(point.name) === "");
    if (pending.length) {
      setIbgeBatchNotice(`Aguardando o arquivo do IBGE: faltam os fatores de ${pending.length} ponto(s) `
        + `(${pending.slice(0, 4).map(p => p.sigef_vertex_code || p.name).join(", ")}${pending.length > 4 ? "…" : ""}). `
        + (pending.some(p => p.derived_calculation)
          ? "Os V construídos precisam de fator próprio: exporte de novo os pontos (passo 1), rode no IBGE e importe o novo saida.txt (passo 3)."
          : "Importe o saida.txt no passo 3."));
      return;
    }
    setVerticalLoading(true);
    try {
      const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/vertical-conversion`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: verticalModel,
          // Marcos/pontos GNSS e V calculados por geometria (PA1/PA2/PT8), que têm h = média dos
          // vértices de referência (MTGIR 3.3). V de PS4/PB1/PS1 dependem de fonte altimétrica própria.
          points: topconBoundary
            .filter((point) => topconPreview?.points.some((original) => original.name === point.name)
              || (Boolean(point.derived_calculation) && !["PS4", "PB1", "PS1"].includes(point.sigef_method)
                  && Number.isFinite(point.ellipsoidal_height_m as number)))
            .map((point) => ({
            name: point.name,
            latitude: point.latitude,
            longitude: point.longitude,
            ellipsoidal_height_m: point.ellipsoidal_height_m??topconPreview?.points.find(p=>p.name===point.name)?.ellipsoidal_height_reported_m??null,
            height_reference_confirmed: Boolean(verticalConfirmed[point.name] || point.height_reference_confirmed),
            conversion_factor_m: factorOf(point.name),
            factor_uncertainty_m: verticalFactorUncertainty[point.name] ?? refFactor(point.name)?.uncertainty ?? null,
            factor_origin: verticalOrigin,
          })),
        }),
      });
      const result = await response.json().catch(() => null);
      if (!response.ok) throw new Error(
        typeof result?.detail === "string" ? result.detail : "Falha na conversão altimétrica.");
      if (result?.status !== "READY") throw new Error(
        (result?.errors ?? []).join("; ") || "Dados altimétricos incompletos.");
      setVerticalCalculated(result.points);
      readoptPending.current = true;
      setTopconBoundary(old=>old.map(p=>{const v=result.points.find((x:{name:string})=>x.name===p.name);return v?{...p,ellipsoidal_height_m:v.ellipsoidal_height_m??p.ellipsoidal_height_m??topconPreview?.points.find(x=>x.name===p.name)?.ellipsoidal_height_reported_m??null,height_reference_confirmed:true,derived_physical_altitude_m:v.normal_height_m??v.orthometric_height_m??null,derived_physical_model:v.normal_height_m!=null?"HN" as const:v.orthometric_height_m!=null?"H" as const:null,derived_physical_official:v.normal_height_m!=null||v.orthometric_height_m!=null}:p;}));
    } catch (error) {
      setVerticalError(error instanceof Error ? error.message : "Falha na conversão.");
    } finally {
      setVerticalLoading(false);
    }
  };
  const [sigefMunicipalities, setSigefMunicipalities] = useState("");
  const [municipalityUF,setMunicipalityUF]=useState("AP");
  const [municipalityOptions,setMunicipalityOptions]=useState<string[]>([]);
  const [municipalityError,setMunicipalityError]=useState("");
  useEffect(()=>{
    let active=true;setMunicipalityOptions([]);setMunicipalityError("");
    fetch("https://servicodados.ibge.gov.br/api/v1/localidades/estados/"+municipalityUF+"/municipios?orderBy=nome")
      .then(r=>{if(!r.ok)throw Error("Consulta indisponível");return r.json();})
      .then((rows:Array<{nome:string}>)=>{if(active)setMunicipalityOptions(rows.map(r=>r.nome+"-"+municipalityUF));})
      .catch(()=>{if(active)setMunicipalityError("Não foi possível consultar a lista IBGE. Tente outra UF ou informe manualmente.");});
    return ()=>{active=false;};
  },[municipalityUF]);
  const [sigefSituation, setSigefSituation] = useState("Área não Titulada");
  const [sigefCns, setSigefCns] = useState("");
  const [sigefRegistration, setSigefRegistration] = useState("");
  const [areaNature,setAreaNature] = useState("");
  const [sncr,setSncr] = useState("");
  const [sigefParcelReview, setSigefParcelReview] = useState<{
    status: string; errors: string[]; warnings: string[];
    parcels: Array<{ number: string; area_ha: number }>;
  } | null>(null);
  const [pb1OdsAudit,setPb1OdsAudit] = useState<{
    status:string;vertex_count:number;original_count:number;pb1_count:number;complete_count:number;
    global_issues:string[];vertices:Array<{name:string;code:string;method:string;ready:boolean;reasons:string[]}>;
    notice:string;signature:string;
  }|null>(null);
  const [sigefParcelBusy, setSigefParcelBusy] = useState(false);
  type OverlapItem = { severity: "BLOQUEIA"|"AVISO_GRAVE"|"NAO_VERIFICADO"|"INFORMATIVO"; category: string;
    message: string; parcel?: string; source?: string; reference_date?: string|null;
    extent?: "QUASE_TOTAL"|"GRANDE"|"PEQUENA"; overlap_m2?: number; overlap_percent?: number;
    overlap_geometry?: GeoJsonArea|null; other_geometry?: GeoJsonArea|null; vertex_hints?: VertexHint[]; other_certified?: boolean;
    feature?: { id?: string; name?: string; parcel_code?: string }; gleba_outside?: boolean };
  const [overlapReview, setOverlapReview] = useState<{
    status: string; blocks_final_ods: boolean; complete: boolean;
    counts: Record<string, number>; items: OverlapItem[];
    layers: Array<{ source: string; slug?: string; role: string; status: string; reference_date: string|null; feature_count: number; message: string|null }>;
    note: string; signature: string; replaced: string[]; justification: string; kind: string; kinds?: Record<string, string>; analyzed_at?: string;
  } | null>(null);
  const [replacedParcelsText, setReplacedParcelsText] = useState("");
  const [replacedJustification, setReplacedJustification] = useState("");
  // SUBSTITUICAO: retificação/reenvio desta parcela. CANCELAMENTO: pedido de cancelamento de parcela
  // inserida irregularmente (a ODS sai qualquer que seja o tamanho da sobreposição com ela).
  const [replacedKind, setReplacedKind] = useState<"SUBSTITUICAO"|"CANCELAMENTO">("SUBSTITUICAO");
  // Tipo por código: com várias parcelas, uma pode ser cancelamento e outra substituição.
  const [replacedKinds, setReplacedKinds] = useState<Record<string, "SUBSTITUICAO"|"CANCELAMENTO">>({});
  const justificationRef = useRef<HTMLTextAreaElement|null>(null);
  const [sketchItem, setSketchItem] = useState(-1);
  // Plano de ajustes da peça inteira (todas as sobreposições e a parte fora da gleba): proposta salva com a peça.
  const [adjPlan, setAdjPlan] = useState<AdjustmentPlan>(EMPTY_PLAN);
  const [planCheck, setPlanCheck] = useState<{ key: string; ready: boolean; items: OverlapItem[]; pending: OverlapItem[];
    summary: { moved: unknown[]; inserted: Array<{ vertex: string }>; removed: string[] } } | null>(null);
  const [planBusy, setPlanBusy] = useState(false);
  // Só para a ODS simulada (coordenadas de relocação): não é salvo na peça.
  const [ignorePrecision, setIgnorePrecision] = useState(false);
  const [planError, setPlanError] = useState("");
  const [planSim, setPlanSim] = useState<{ key: string; ok: boolean; text: string } | null>(null);
  const itemKey = (i: OverlapItem) => `${i.category}|${i.source ?? ""}|${i.parcel ?? ""}|${i.feature?.id ?? ""}|${i.gleba_outside ? "fora" : ""}`;
  const needsAdjustment = (i: OverlapItem) => i.severity === "BLOQUEIA" || Boolean(i.gleba_outside);
  const replacedParcelIds = () => Array.from(new Set(replacedParcelsText.split(/[\s,;]+/).map(v=>v.trim()).filter(Boolean))).slice(0,20);
  const effectiveKinds = (codes: string[] = replacedParcelIds()) =>
    Object.fromEntries(codes.map(c => [c, replacedKinds[c] ?? replacedKind])) as Record<string, "SUBSTITUICAO"|"CANCELAMENTO">;
  const overlapReviewCurrent = () => !!overlapReview && overlapReview.signature===sigefSignature()
    && overlapReview.replaced.join("|")===replacedParcelIds().join("|")
    && overlapReview.justification===replacedJustification.trim()
    && overlapReview.kind===replacedKind
    && JSON.stringify(overlapReview.kinds ?? effectiveKinds(overlapReview.replaced))===JSON.stringify(effectiveKinds());
  // Botão no item que bloqueia: põe o código da parcela SIGEF na lista com o tipo escolhido.
  const markParcel = (code: string, kind: "SUBSTITUICAO"|"CANCELAMENTO") => {
    const codes = replacedParcelIds();
    if (!codes.some(c => c.toLowerCase() === code.toLowerCase())) setReplacedParcelsText([...codes, code].join(", "));
    const next = { ...replacedKinds, [code]: kind }; setReplacedKinds(next);
    const all = [...codes.filter(c => c.toLowerCase() !== code.toLowerCase()), code].map(c => next[c] ?? replacedKind);
    if (all.every(k => k === kind)) setReplacedKind(kind);
    setTimeout(() => { justificationRef.current?.focus(); justificationRef.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, 50);
  };
  const unmarkParcel = (code: string) => {
    setReplacedParcelsText(replacedParcelIds().filter(c => c !== code).join(", "));
    setReplacedKinds(k => { const n = { ...k }; delete n[code]; return n; });
  };
  const [overlapBusy, setOverlapBusy] = useState(false);
  // SIGEF Brasil do INCRA sem resposta completa: a ODS final exige justificativa do RT (decisão de 01/12/2026).
  const [sigefUnverifiedJustification, setSigefUnverifiedJustification] = useState("");
  const sigefBrasilUnverified = !!overlapReview
    && !overlapReview.layers.some(l=>l.slug==="incra-sigef-brasil"&&l.status==="CONSULTADO");
  const sigefUnverifiedMissing = sigefBrasilUnverified && sigefUnverifiedJustification.trim().replace(/\s+/g," ").length<15;
  const [overlapError, setOverlapError] = useState("");
  const [sigefValidatedSignature, setSigefValidatedSignature] = useState("");
  const [reviewedOdsBusy, setReviewedOdsBusy] = useState(false);
  const [workingOdsBusy,setWorkingOdsBusy] = useState(false);
  const [workingOdsError,setWorkingOdsError] = useState("");
  const downloadWorkingSigefOds = async () => {
    setWorkingOdsBusy(true);setWorkingOdsError("");
    try {
      const parcels=polygons.filter(p=>selectedIds.includes(p.id)).map((parcel,index)=>{
        if(!parcel.coordinates || parcel.coordinates.length!==parcel.vertices.length)
          throw new Error("Coordenadas da parcela "+parcel.name+" indisponíveis. Salve a parcela antes da exportação.");
        return {
          name:parcel.name,number:String(index+1),
          vertices:parcel.vertices.map((name,i)=>{
            const details=parcel.vertexDetails?.[i]??{};
            const coord=parcel.coordinates![i];
            const height=details.height_reference_confirmed===true ?
              parcel.altitudes[i]?.trim() : "";
            return {
              sigef_vertex_code:name,
              longitude:coord[0],latitude:coord[1],
              ellipsoidal_height_m:height?Number(height.replace(",",".")):null,
              sigma_lon_m:typeof details.sigma_lon_m==="number"?details.sigma_lon_m:null,
              sigma_lat_m:typeof details.sigma_lat_m==="number"?details.sigma_lat_m:null,
              sigma_h_m:typeof details.sigma_h_m==="number"?details.sigma_h_m:null,
              sigef_method:typeof details.sigef_method==="string"?details.sigef_method:"",
              boundary_type:typeof details.boundary_type==="string"?details.boundary_type:"",
              confrontant:parcel.confrontants[i]??"",
              confrontant_cns:typeof details.confrontant_cns==="string"?details.confrontant_cns:"",
              confrontant_registration:typeof details.confrontant_registration==="string"?details.confrontant_registration:"",
            };
          }),
        };
      }).map(parcel => ({...parcel,
        vertices: geo125CanonicalSigefOrder(parcel.vertices).vertices,
      }));
      if(!parcels.length)throw new Error("Selecione uma parcela antes de baixar a ODS de trabalho.");
      const response=await trackedFetch(getApiUrl()+"/technical-pieces/sigef/rascunho-ods",{
        method:"POST",credentials:"include",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({identification:makeSigefIdentity(),parcels,piece_id:pb1PieceId||loadedPieceId||undefined}),
      }, "Gerando a planilha ODS");
      if(!response.ok){
        const info=await response.json().catch(()=>null);
        throw new Error(typeof info?.detail==="string"?info.detail:"Falha na ODS de trabalho (HTTP "+response.status+").");
      }
      downloadBlob(await response.blob(),"RASCUNHO_INCOMPLETO_NAO_SUBMETER_SIGEF.ods");
    }catch(e){setWorkingOdsError(e instanceof Error?e.message:"Falha na ODS de trabalho.");}
    finally{setWorkingOdsBusy(false);}
  };
  const [blankOdsBusy,setBlankOdsBusy] = useState(false);
  const [blankOdsError,setBlankOdsError] = useState("");
  const downloadBlankSigefOds = async () => {
    setBlankOdsBusy(true);setBlankOdsError("");
    try {
      const response=await trackedFetch(getApiUrl()+"/technical-pieces/sigef/modelo-ods",{
        credentials:"include",cache:"no-store",
      },"Baixando o modelo ODS do SIGEF");
      if(!response.ok)throw new Error("Modelo SIGEF indisponível (HTTP "+response.status+").");
      const blob=await response.blob();
      downloadBlob(blob,"MODELO_SIGEF_EM_BRANCO.ods");
    }catch(e){setBlankOdsError(e instanceof Error?e.message:"Falha no download do modelo ODS.");}
    finally{setBlankOdsBusy(false);}
  };

  const applyTopconDraft = (d: TopconDraft) => {
    setTopconPreview(d.preview);
    setTopconBoundary(d.boundary.map(p=>({...p,sigma_lon_m:p.sigma_lon_m??p.sigma_e_m??null,sigma_lat_m:p.sigma_lat_m??p.sigma_n_m??null,sigma_h_m:p.sigma_h_m??p.sigma_u_m??null})));
    setPs4Draft(d.ps4_draft ?? []);
    setRemeasureLog(d.remeasure_log ?? []); setRemeasure(null); setRemeasureNotice(""); setRemeasureError("");
    setPb1Draft(d.pb1_draft ?? []);
    setPb1Start(d.pb1_closure?.start ?? "");
    setPb1ClosureConfirmed(Boolean(d.pb1_closure?.confirmed));
    setPb1ConfirmedSignature(d.pb1_closure?.signature ?? "");
    setPb1Source(d.pb1_source ?? {sheet:"",product:"",accuracy_reference:"",vertical_datum:""});
    const existingAdditional=Boolean(d.pb1_draft?.length||d.ps4_draft?.length||d.boundary?.some(p=>Boolean(p.derived_calculation)));
    setConstructionSkipped(Boolean(d.construction_skipped)&&!existingAdditional);
    setConstructionRequested(existingAdditional||d.construction_requested===true&&!d.construction_skipped);
    setPs4SceneId(d.ps4_selected_scene || d.ps4_draft?.[0]?.scene_id ||
      "CBERS4A_WPM_PCA_RGB321_20261016_214_113");
    setPs4Armed(Boolean(d.ps4_draft?.length));
    setPs4OrthoReport(d.ps4_ortho_report??{scene_id:"",reference:"",rms_m:null,reviewed_by_rt:false});
    setOfficialOverlap(d.official_overlap);
    setPs4Quality(d.ps4_quality);
    setPs4QualitySource(d.ps4_quality?.source ?? "");
    setPs4Start(d.ps4_closure?.start ?? "");
    setPs4ClosureConfirmed(Boolean(d.ps4_closure?.confirmed));
    setPs4ConfirmedSignature(d.ps4_closure?.signature ?? "");
    setPs4Candidate(null);
    setVerticalModel(d.vertical_model);
    setVerticalFactors(d.vertical_factors);
    setVerticalFactorUncertainty(d.vertical_factor_uncertainty ?? {});
    setVerticalOrigin(d.vertical_origin);
    setVerticalConfirmed(d.vertical_confirmed);
    setVerticalCalculated(d.vertical_calculated);
    setSigefMunicipalities(d.municipalities);
    setSigefSituation(d.situation);
    setSigefCns(d.cns);
    setSigefRegistration(d.registration);
    setAreaNature(d.area_nature??"");setSncr(d.sncr??"");
    // step_order 2: Áreas (4) e Identificação (5) antes das Sobreposições (6). Rascunhos antigos: 4→6, 5→4, 6→5.
    // step_order 3: Construção (2) e Altimetria (3) trocaram de lugar; step_order 4 voltou Altimetria para 2.
    const v2 = d.premium_step == null ? null
      : (d.step_order ?? 1) >= 2 ? d.premium_step : ({4: STEP_OVERLAPS, 5: STEP_AREAS, 6: STEP_LEGAL} as Record<number, number>)[d.premium_step] ?? d.premium_step;
    const savedStep = v2 == null ? null : (d.step_order ?? 1) !== 3 ? v2 : v2 === 2 ? STEP_BUILD : v2 === 3 ? STEP_ALT : v2;
    const restoredStep = savedStep ?? (d.stage>0?[0,STEP_AREAS,7,8,9][d.stage]:(d.pb1_closure?.confirmed||d.ps4_closure?.confirmed)?STEP_BUILD:0);
    setReplacedParcelsText(d.replaced_parcels ?? ""); setReplacedJustification(d.replaced_justification ?? "");
    setReplacedKind(d.replaced_kind === "CANCELAMENTO" ? "CANCELAMENTO" : "SUBSTITUICAO");
    setReplacedKinds(Object.fromEntries(Object.entries(d.replaced_kinds ?? {}).map(([c, k]) => [c, k === "CANCELAMENTO" ? "CANCELAMENTO" : "SUBSTITUICAO"])) as Record<string, "SUBSTITUICAO"|"CANCELAMENTO">);
    // Planos antigos (um por sobreposição) viram deslocamentos do plano único.
    setAdjPlan(d.overlap_plan ? { ...EMPTY_PLAN, ...d.overlap_plan }
      : { ...EMPTY_PLAN, moves: Object.assign({}, ...Object.values(d.overlap_plans ?? {}).filter(v => v && typeof v === "object")) });
    setPlanCheck(null); setPlanSim(null);
    setOverlapReview(d.overlap_review && Array.isArray(d.overlap_review.items) ? d.overlap_review as unknown as NonNullable<typeof overlapReview> : null);
    setStage(premiumSteps[restoredStep]?.stage ?? (d.stage >= 0 && d.stage <= 4 ? d.stage : 0));
    setPremiumStep(restoredStep);
    setTopconReview(null);
    // A pré-validação salva volta; o botão da ODS final só libera se a assinatura atual for a mesma.
    setSigefParcelReview(d.sigef_prevalidation?.review ?? null);
    setPb1OdsAudit(null);
    setSigefValidatedSignature(d.sigef_prevalidation?.signature ?? "");
    setPa2Mode(false);
    setConstructionMethod(d.construction?.method === "PT8" ? "PT8" :
      d.construction?.method === "PA1" ? "PA1" : d.construction?.method === "PA2" ? "PA2" :
      d.construction?.method === "PB1" ? "PB1" : d.construction?.method === "PS1" ? "PS1" : "PS4");
    setPa2Variant(d.construction?.pa2_variant === "OFFSET_LINES" ? "OFFSET_LINES" : "CHAIN");
    setPaChains(Array.isArray(d.construction?.pa_chains) ? d.construction.pa_chains : []);
    setActiveChainId("");
    setPaLines(d.construction?.pa_lines?.length === 2 ? d.construction.pa_lines : [{ ...emptyPaLine }, { ...emptyPaLine }]);
    setPa2Witnesses(d.construction?.witnesses ?? []);
    setConstructionDistance(d.construction?.distance ?? "");
    setConstructionSide(d.construction?.side ?? "LEFT");
    setPa2ConfirmedCrs(Boolean(d.construction?.crs_confirmed));
    setPa2InsertAfter(d.construction?.insert_after ?? "");
    setMapHint(d.construction?.hint ?? null);
    setPa2Result((d.construction?.last_result ?? null) as typeof pa2Result);
  };
  useEffect(() => {
    if (!loadedTopconDraft || loadedTopconDraft.version !== 1) {
      // Novo projeto (ou peça excluída): nada da peça anterior pode sobrar na tela
      // (perímetro, paralelas, plano de ajustes, avisos). Fazenda Raquel, 11/12/2026.
      if (!loadedTopconRevision) return;
      applyTopconDraft({ version: 1, preview: null, boundary: [], ps4_draft: [], pb1_draft: [], stage: 0, premium_step: 0,
        vertical_model: "hgeoHNOR2020", vertical_factors: {}, vertical_factor_uncertainty: {},
        vertical_origin: "IBGE - fator informado manualmente", vertical_confirmed: {}, vertical_calculated: null,
        municipalities: "", situation: "Área não Titulada", cns: "", registration: "" } as unknown as TopconDraft);
      setPs1Points([]); setPb1Partial(null); setOverlapReview(null);
      setActionError(""); setActionFeedback(""); setSavedPieceNotice(""); setWorkflowNotice("");
      setTopconError(""); setTopconReviewFeedback(null); setSigmaImportFeedback("");
      localBaselinePending.current = true;
      return;
    }
    applyTopconDraft(loadedTopconDraft);
    localBaselinePending.current = true;
  }, [loadedTopconRevision]);
  const draftForSave = (): TopconDraft => ({
    version: 1, preview: topconPreview, boundary: topconBoundary, ps4_draft: ps4Draft,
    ...(remeasureLog.length ? { remeasure_log: remeasureLog } : {}),
    pb1_draft: pb1Draft, pb1_source: pb1Source,
    pb1_closure: {start:pb1Start,confirmed:pb1Ready,signature:pb1Ready?pb1ConfirmedSignature:""},
    ps4_selected_scene: ps4SceneId,
    construction_skipped: constructionSkipped,
    construction_requested: constructionRequested,
    ps4_ortho_report: ps4OrthoReport,
    official_overlap:overlapCurrent?officialOverlap:undefined,
    ps4_quality:ps4Quality,
    ps4_closure: { start: ps4Start, confirmed: ps4Ready,
      signature: ps4Ready ? ps4ConfirmedSignature : "" },
    vertical_model: verticalModel, vertical_factors: verticalFactors,
    vertical_factor_uncertainty: verticalFactorUncertainty,
    vertical_origin: verticalOrigin, vertical_confirmed: verticalConfirmed,
    vertical_calculated: verticalCalculated,
    municipalities: sigefMunicipalities, situation: sigefSituation,
    cns: sigefCns, registration: sigefRegistration,
    area_nature:areaNature, sncr, stage, premium_step:premiumStep, step_order:4,
    replaced_parcels: replacedParcelsText, replaced_justification: replacedJustification, replaced_kind: replacedKind, replaced_kinds: replacedKinds,
    ...(!planIsEmpty(adjPlan) ? { overlap_plan: adjPlan } : {}),
    ...(overlapReview ? { overlap_review: overlapReview as unknown as NonNullable<TopconDraft["overlap_review"]> } : {}),
    ...(sigefParcelReview?.status === "PREVALIDATED" && sigefValidatedSignature
      ? { sigef_prevalidation: { signature: sigefValidatedSignature, review: sigefParcelReview } } : {}),
    ...(pdfReady ? { plant_pdf: { key: pdfKeyStored } } : {}),
    construction: {
      method: constructionMethod, pa2_variant: pa2Variant, pa_lines: paLines, pa_chains: paChains,
      witnesses: pa2Witnesses, distance: constructionDistance,
      side: constructionSide, crs_confirmed: pa2ConfirmedCrs,
      insert_after: pa2InsertAfter, hint: mapHint,
      last_result: pa2Result,
    },
  });

  // Rascunho local: protege o trabalho contra F5, fechar a aba ou queda da sessão.
  // Chave do usuário logado (lib/local-draft); sem usuário, nada é gravado.
  const localDraftKey = () => ownerDraftKey(loadedPieceId);
  const localBaseline = useRef("");
  const localDirty = useRef(false);
  type LocalDraft = {savedAt: string; memorial: string; draft: TopconDraft; data?: Partial<PecasData>};
  const [localRecovery, setLocalRecovery] = useState<LocalDraft | null>(null);
  // Inclui os dados do imóvel (título, titular, jurídico…), não só a área de trabalho.
  const draftSignature = (memorial: string, draft: TopconDraft, pieceData: Partial<PecasData> = data) => {
    const { stage: _s, premium_step: _p, ...rest } = draft;
    return JSON.stringify({ memorial: memorial.trim(), draft: rest, data: pieceData });
  };
  const readLocalDraft = (): LocalDraft | null => {
    try {
      const key = localDraftKey();
      const raw = key ? window.localStorage.getItem(key) : null;
      const parsed = raw ? JSON.parse(raw) : null;
      return parsed && parsed.draft && parsed.draft.version === 1 ? parsed : null;
    } catch { return null; }
  };
  const clearLocalDraft = () => {
    const key = localDraftKey();
    try { if (key) window.localStorage.removeItem(key); } catch { /* sem armazenamento */ }
  };
  const onSavePiece = async (memorial: string, draft: TopconDraft) => {
    const id = await onSavePieceRaw(memorial, draft);
    localBaseline.current = draftSignature(editableMemorial, draftForSave());
    localDirty.current = false;
    clearLocalDraft();
    const newKey = ownerDraftKey(null);
    try { if (newKey) window.localStorage.removeItem(newKey); } catch { /* idem */ }
    setLocalRecovery(null);
    return id;
  };
  // Salvamento pendente depois de aplicar a parcela (a parcela nova chega do mapa num render seguinte).
  const saveAfterAdopt = useRef("");
  useEffect(() => {
    const what = saveAfterAdopt.current;
    if (!what || selectedIds.length === 0) return;
    saveAfterAdopt.current = "";
    onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave())
      .then(() => setSavedPieceNotice(what + "; parcela atualizada e peça salva no servidor."))
      .catch(() => setSavedPieceNotice(what + "; a parcela foi atualizada, mas a peça NÃO foi salva. Clique em Salvar peça."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedIds, polygons]);
  const autosaveTick = useRef<() => void>(() => {});
  autosaveTick.current = () => {
    if (!open) return;
    const current = draftSignature(editableMemorial, draftForSave());
    if (localBaselinePending.current) {
      localBaselinePending.current = false;
      localBaseline.current = current;
      const stored = readLocalDraft();
      if (stored && draftSignature(stored.memorial, stored.draft, stored.data ?? data) !== current) setLocalRecovery(stored);
      return;
    }
    localDirty.current = current !== localBaseline.current;
    if (!localDirty.current || localRecovery) return;
    const key = localDraftKey();
    if (!key) return;
    try {
      window.localStorage.setItem(key, JSON.stringify({
        savedAt: new Date().toISOString(), memorial: editableMemorial, draft: draftForSave(), data }));
    } catch { /* cota cheia ou armazenamento bloqueado: segue só o aviso ao sair */ }
  };
  useEffect(() => {
    const timer = window.setInterval(() => autosaveTick.current(), 3000);
    const warn = (event: BeforeUnloadEvent) => {
      autosaveTick.current();
      if (!localDirty.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => { window.clearInterval(timer); window.removeEventListener("beforeunload", warn); };
  }, []);
  useEffect(() => { localBaselinePending.current = true; }, [open, loadedPieceId]);
  useEffect(() => {
    if (!autoVertical.current) return;
    autoVertical.current = false;
    void calculateVertical();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topconBoundary]);
  // Depois do "Seguir a divisa certificada": remonta a parcela com os vértices novos e refaz a análise.
  const followRefresh = useRef(false);
  const followReview = useRef(false);
  useEffect(() => {
    if (!followRefresh.current) return;
    followRefresh.current = false;
    if (adoptTopconGeometry(true)) followReview.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topconBoundary]);
  useEffect(() => {
    if (!followReview.current) return;
    followReview.current = false;
    void runOverlapReview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [polygons]);
  const recoverLocalDraft = () => {
    if (!localRecovery) return;
    applyTopconDraft(localRecovery.draft);
    for (const [key, value] of Object.entries(localRecovery.data ?? {}) as Array<[keyof PecasData, unknown]>) {
      if ((typeof value === "string" || typeof value === "boolean") && value !== data[key]) onDataChange(key, value);
    }
    setEditableMemorial(localRecovery.memorial || "");
    if (localRecovery.memorial) { setMemorialDirty(true); setMemorialSaved(false); }
    setLocalRecovery(null);
    localDirty.current = true;
  };
  const discardLocalDraft = () => { clearLocalDraft(); setLocalRecovery(null); };
  const uploadPs1=async(kind:string,file:File)=>{
    setPs1Busy(true);setPs1Notice("");
    try{
      const id=ps1Id||await onSavePiece(editableMemorial.trim(),draftForSave());
      setPs1Id(id);
      const form=new FormData();form.append("file",file);
      const res=await trackedFetch(getApiUrl()+"/technical-pieces/"+id+"/ps1/files/"+kind,{method:"POST",credentials:"include",body:form},"Enviando arquivo PS1");
      const body=await res.json();
      if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:"Falha no arquivo PS1.");
      setPs1Assets(old=>({...old,[kind]:body.asset}));
      if(kind==="ps1_ortho")setPs1Points([]);
    }catch(e){setPs1Notice(e instanceof Error?e.message:"Falha no upload.");}
    finally{setPs1Busy(false);}
  };
  const finalizePs1=async()=>{
    setPs1Busy(true);setPs1Notice("");
    try{
      if(!ps1Id||!ps1Points.length||!ps1Form.start||!ps1Form.reviewed)throw new Error("Importe os arquivos, escolha o trecho, marque os V e confirme a revisão.");
      const lines=ps1Form.checkpoints.trim().split(/\r?\n/).filter(Boolean);
      if(lines.shift()?.trim().toUpperCase()!=="ID;DE;DN;DH")throw new Error("CSV esperado: ID;DE;DN;DH");
      const checkpoints=lines.map(line=>{
        const [id,...values]=line.split(";").map(x=>x.trim());
        const nums=values.map(x=>x?Number(x.replace(",",".")):NaN);
        if(!id||nums.length!==3||nums.some(x=>!Number.isFinite(x)))throw new Error("CSV de resíduos inválido.");
        return {id,delta_e_m:nums[0],delta_n_m:nums[1],delta_h_m:nums[2],used_for_control:false};
      });
      await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await fetch(getApiUrl()+"/technical-pieces/"+ps1Id+"/ps1/finalize",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},body:JSON.stringify({
        ...ps1Form,gsd_m:Number(ps1Form.gsd_m),checkpoints,vertices:ps1Points.map(p=>({...p,code:p.name})),
        rt_reviewed:true,gsd_compatible:true,pec_compatible:true,independent_sample_representative:true,
        report_matches_assets_and_residuals:true,datum_and_vertical_accuracy_checked:true,sirgas2000_and_boundaries_checked:true
      })});
      const body=await res.json();
      if(!res.ok)throw new Error(typeof body.detail==="string"?body.detail:JSON.stringify(body.detail));
      const merged:TopconBoundaryPoint[]=body.vertices.map((p:TopconBoundaryPoint)=>{
        if(p.sigef_method!=="PS1")return p;
        const utm=lonLatToSirgasUtm(p.longitude!,p.latitude!);
        return {...p,easting_m:utm.easting_m,northing_m:utm.northing_m,
          elevation_reported_m:null,sigma_e_m:p.sigma_lon_m,sigma_n_m:p.sigma_lat_m,sigma_u_m:p.sigma_h_m,
          confrontant_cns:p.confrontant_cns??"",confrontant_registration:p.confrontant_registration??""};
      });
      setTopconBoundary(merged);onAdoptTopconParcels(groupTopconParcels(merged,data.title));
      await onSavePiece(editableMemorial.trim(),{...draftForSave(),boundary:merged,stage:1,premium_step:STEP_AREAS,step_order:4});
      setPa2Mode(false);setStage(1);setPremiumStep(STEP_AREAS);
      setSavedPieceNotice("Vértices PS1 calculados e incorporados. Confira a parcela.");
    }catch(e){setPs1Notice(e instanceof Error?e.message:"Falha na conclusão PS1.");}
    finally{setPs1Busy(false);}
  };
  const hasAdditionalVertices = ps1Points.length>0 || pb1Draft.length>0 || ps4Draft.length>0 ||
    topconBoundary.some(p=>Boolean(p.derived_calculation)) ||
    polygons.some(p=>p.vertexDetails?.some(d=>["PS1","PB1","PS4","PA1","PA2","PT8","PT5","PT6"].includes(String(d.sigef_method??""))));
  // Método escolhido pelo usuário antes de abrir o editor (nada de cair direto no PS4).
  const [pendingMethod,setPendingMethod]=useState<""|"PA1"|"PA2"|"PT8"|"PS4"|"PB1"|"PS1">("");
  const chooseMethod=(m:"PA1"|"PA2"|"PT8"|"PS4"|"PB1"|"PS1")=>{
    setConstructionMethod(m);
    if(m==="PA1"||m==="PA2")setPa2Variant("OFFSET_LINES");
    setPa2Witnesses([]);setPa2Result(null);setMapHint(null);
    setConstructionSide(m==="PT8"?"FORWARD":"LEFT");
  };
  const openAdditionalVertices = () => {
    setActionError("");
    setConstructionSkipped(false);setConstructionRequested(true);
    const existing:""|"PB1"|"PS4"|"PS1"=pb1Draft.length?"PB1":ps4Draft.length?"PS4":ps1Points.length?"PS1":"";
    const method=pendingMethod||existing||(hasAdditionalVertices?constructionMethod:"");
    if(!method){setPa2Mode(false);setWorkflowNotice("Escolha primeiro o método de posicionamento.");return;}
    if(method!==constructionMethod)chooseMethod(method);
    setPa2Mode(true);setPa2Error("");
    setWorkflowNotice("Espaço de trabalho aberto com o método "+method+".");
  };
  const skipAdditionalVertices = async () => {
    // Do not discard an existing draft or adopted geometry through a checkbox.
    if(hasAdditionalVertices){
      setActionError("Existem vértices adicionais registrados. Revise ou remova-os explicitamente antes de dispensar a construção.");
      return;
    }
    setActionBusy(true); setActionError("");
    try {
      await onSavePiece(editableMemorial.trim(), {...draftForSave(), construction_skipped:true, construction_requested:false});
      setConstructionSkipped(true);setConstructionRequested(false);setPa2Mode(false);
      setSavedPieceNotice("Sem vértices adicionais: decisão salva.");
      setWorkflowNotice("Construção adicional dispensada para todos os métodos.");
    } catch(e) {setActionError(e instanceof Error?e.message:"Falha ao salvar a decisão.");}
    finally{setActionBusy(false);}
  };
  const [reviewedOdsError, setReviewedOdsError] = useState("");
  const [reviewedOdsNotice, setReviewedOdsNotice] = useState("");
  const [pb1Review,setPb1Review]=useState({category:"",position_reference:"",inaccessible_reason:"",rt_reviewed:false});
  useEffect(()=>setPb1Review({category:"",position_reference:"",inaccessible_reason:"",rt_reviewed:false}),[loadedPieceId]);

  const makeSigefIdentity = () => ({
    holder_name: data.owner, holder_document: data.cpf,
    property_name: data.title, service_nature: "Particular",
    area_nature: areaNature || "Particular", sncr, situation: sigefSituation,
    cns: sigefCns, registration: sigefRegistration,
    municipalities: sigefMunicipalities.split(/[;,]/).map((item) => item.trim()).filter(Boolean),
  });
  // Export and review must consume the same selected geometry as the technical documents.
  const parcelsForOds = () => {
    const selected=polygons.filter(p=>selectedIds.includes(p.id));
    if(!selected.length)throw new Error("Selecione a parcela consolidada.");
    return selected.map((parcel,index)=>{
      if(!parcel.coordinates || parcel.coordinates.length!==parcel.vertices.length)
        throw new Error("Coordenadas indisponíveis: "+parcel.name);
      const number=String(parcel.vertexDetails?.[0]?.parcel_number??index+1);
      return {number,name:parcel.name,vertices:parcel.vertices.map((code,i)=>{
        const d=parcel.vertexDetails?.[i]??{};
        const [longitude,latitude]=parcel.coordinates![i];
        const original=topconBoundary.find(p=>p.sigef_vertex_code===code && p.longitude!=null && p.latitude!=null &&
          Math.abs(p.longitude-longitude)<1e-8 && Math.abs(p.latitude-latitude)<1e-8);
        const h=parcel.altitudes[i]?.trim();
        const numeric=(x:unknown)=>typeof x==="number"&&Number.isFinite(x)?x:null;
        const method=String(d.sigef_method??d.positioning_method??"");
        return {...original,name:String(d.name??code),point_role:"BOUNDARY",
          parcel_number:number,parcel_name:parcel.name,sigef_vertex_code:code,longitude,latitude,
          ellipsoidal_height_m:h&&Number.isFinite(Number(h.replace(",",".")))?Number(h.replace(",",".")):null,
          height_reference_confirmed:d.height_reference_confirmed===true,
          sigma_lon_m:numeric(d.sigma_lon_m),sigma_lat_m:numeric(d.sigma_lat_m),sigma_h_m:numeric(d.sigma_h_m),
          sigef_method:method,boundary_type:String(d.boundary_type??""),confrontant:parcel.confrontants[i]??"",
          confrontant_cns:String(d.confrontant_cns??original?.confrontant_cns??""),
          confrontant_registration:String(d.confrontant_registration??original?.confrontant_registration??""),
          derived_calculation:original?.derived_calculation??null};
      })};
    }).map(parcel => ({...parcel,
      vertices: geo125CanonicalSigefOrder(parcel.vertices).vertices,
    }));
  };
  const sigefSignature = () => {
    try {
      return stableKey({ identification: makeSigefIdentity(), parcels: parcelsForOds() });
    } catch {
      return "";
    }
  };
  const downloadReviewedOds = async () => {
    if(sigefParcelReview?.status!=="PREVALIDATED"){setReviewedOdsError("Execute a pré-validação da parcela atual.");return;}
    if (ps4SigefIncomplete) {
      setReviewedOdsError("ODS preenchida bloqueada: os vértices PS4 exigem acurácia horizontal aprovada, h elipsoidal confirmada e sigmas individuais.");
      return;
    }
    // Original adjusted-point precisions from TOPCON are retained. Manual adjustment
    // and a second confirmation click are optional; mandatory SIGEF columns are not.
    let current:ReturnType<typeof parcelsForOds>;
    try{current=parcelsForOds();}catch(e){setReviewedOdsError(e instanceof Error?e.message:"Parcela inválida.");return;}
    // GEO125_PIECE_ID_FOR_REVIEWED_SIGEF_ODS: a GEO124 já salva a peça e envia piece_id (exportPieceId).
    const pb1Parcels=current.filter(p=>p.vertices.some(v=>v.sigef_method==="PB1"));
    if(pb1Parcels.length){
      if(pb1Parcels.length!==1||!pb1Review.rt_reviewed||!pb1Review.category||pb1Review.position_reference.trim().length<12){
        setReviewedOdsError("PB1: informe a categoria, a fonte de posicionamento e a revisão técnica do perímetro.");return;
      }
      if(!pb1Partial||pb1Partial.sigma_origin!=="DECLARED"){
        setReviewedOdsError("PB1: conclua a construção com os sigmas documentados, sem estimativa PEC não confirmada.");return;
      }
      for(const p of pb1Parcels)for(const v of p.vertices){
        if(v.sigef_method!=="PB1")continue;
        const row=pb1Partial.points.find(r=>r.vertex_id===v.name&&Math.abs(r.latitude-v.latitude)<5.1e-10&&Math.abs(r.longitude-v.longitude)<5.1e-10);
        if(!row||row.h_ellipsoidal_m==null||row.sigma_e_m==null||row.sigma_n_m==null||row.sigma_h_m==null){
          setReviewedOdsError("PB1: cálculo documentado incompleto para "+v.sigef_vertex_code);return;
        }
        // RT confirmation is submitted explicitly; the server compares every value
        // against its own persisted calculation and verifies the full perimeter.
        v.ellipsoidal_height_m=row.h_ellipsoidal_m;
        v.sigma_lon_m=row.sigma_e_m;v.sigma_lat_m=row.sigma_n_m;v.sigma_h_m=row.sigma_h_m;
        v.height_reference_confirmed=true;
      }
    }
    const incomplete = current.flatMap(p=>p.vertices).filter(point =>
      ![point.sigma_lon_m, point.sigma_lat_m, point.sigma_h_m]
        .every(value => typeof value === "number" && Number.isFinite(value) && value > 0));
    if (incomplete.length) {
      setReviewedOdsError("Não é possível produzir a ODS: faltam σ Longitude, σ Latitude ou σ h para " +
        incomplete.map(point => point.sigef_vertex_code || point.name).join(", ") +
        ". Importe o Point Summary com as precisões individuais ajustadas; nenhum valor será inventado.");
      return;
    }
    if (!sigefValidatedSignature || sigefValidatedSignature !== sigefSignature()) {
      setReviewedOdsError("Dados alterados: refaça a pré-validação SIGEF antes da exportação.");
      return;
    }
    if (!overlapReview || !overlapReviewCurrent()) {
      setReviewedOdsError("Execute a análise de sobreposição da parcela atual antes da ODS final.");
      return;
    }
    if (overlapReview.blocks_final_ods) {
      setReviewedOdsError("ODS final bloqueada: resolva os itens que impedem o lançamento na análise de sobreposição.");
      return;
    }
    if (cpfCnpjProblem(String(data.cpf ?? "")) || !String(data.cpf ?? "").replace(/\D/g, "")) {
      setReviewedOdsError("CPF/CNPJ do detentor inválido: a planilha do SIGEF recusa. Corrija em Identificação jurídica.");
      return;
    }
    if (sigefUnverifiedMissing) {
      setReviewedOdsError("O SIGEF Brasil do INCRA não foi consultado: informe a justificativa do RT para gerar a ODS final.");
      return;
    }
    setReviewedOdsBusy(true);
    setReviewedOdsError("");
    setReviewedOdsNotice("");
    try {
      let exportPieceId=ps1Id||loadedPieceId||undefined;
      if(pb1Parcels.length){
        exportPieceId=await onSavePiece(editableMemorial.trim(),draftForSave());
        const approval=await fetch(getApiUrl()+"/technical-pieces/"+exportPieceId+"/pb1/approve",{
          method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({...pb1Review,vertices:pb1Parcels[0].vertices})
        });
        const body=await approval.json().catch(()=>null);
        if(!approval.ok)throw new Error(typeof body?.detail==="string"?body.detail:"Revisão técnica PB1 não concluída.");
      }
      const response = await trackedFetch(`${getApiUrl()}/technical-pieces/sigef/reviewed-ods`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          identification: makeSigefIdentity(),
          parcels: current,
          piece_id: exportPieceId,
          neighbors: [],
          uf: municipalityUF.toLowerCase(),
          replaced_parcel_ids: overlapReview.replaced,
          replaced_justification: overlapReview.justification,
          replaced_kind: overlapReview.kind,
          replaced_kinds: overlapReview.kinds ?? {},
          sigef_unverified_justification: sigefBrasilUnverified ? sigefUnverifiedJustification.trim() : "",
        }),
      }, "Gerando a ODS revisada");
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(typeof error?.detail === "string"
          ? error.detail : "Não foi possível gerar a ODS revisada.");
      }
      const blob = await response.blob();
      if (blob.size < 100) throw new Error("A planilha gerada está vazia ou incompleta.");
      downloadBlob(blob, `SIGEF-${fileSlug(data.title)}.ods`);
      setReviewedOdsNotice("ODS gerada para conferência técnica; não certificada pelo SIGEF.");
    } catch (error) {
      setReviewedOdsError(error instanceof Error ? error.message : "Falha no download ODS.");
    } finally {
      setReviewedOdsBusy(false);
    }
  };

  const runOverlapReview = async () => {
    let current:ReturnType<typeof parcelsForOds>;
    try{current=parcelsForOds();}catch(e){setOverlapError(e instanceof Error?e.message:"Parcela inválida.");return;}
    const signature=sigefSignature();
    const replaced=replacedParcelIds();
    const justification=replacedJustification.trim();
    setOverlapBusy(true); setOverlapError(""); setOverlapReview(null);
    try {
      const response = await trackedFetch(`${getApiUrl()}/technical-pieces/sigef/overlap-review`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          uf: municipalityUF.toLowerCase(),
          replaced_parcel_ids: replaced,
          replaced_justification: justification,
          replaced_kind: replacedKind,
          replaced_kinds: effectiveKinds(replaced),
          parcels: current.map(({number,name,vertices})=>{
            const ring=vertices.map(v=>[v.longitude,v.latitude]);
            return {number,name,geometry:{type:"Polygon",coordinates:[[...ring,ring[0]]]},
              vertices:vertices.map(v=>({sigef_vertex_code:v.sigef_vertex_code,longitude:v.longitude,latitude:v.latitude,
                boundary_type:v.boundary_type,sigef_method:v.sigef_method}))};
          }),
        }),
      }, "Analisando sobreposições");
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail : "A análise de sobreposição não foi concluída.");
      setOverlapReview({...payload, signature, replaced, justification, kind: replacedKind, kinds: effectiveKinds(replaced), analyzed_at: new Date().toISOString()}); setSketchItem(-1);
    } catch (error) {
      setOverlapError(error instanceof Error ? error.message : "Falha na análise de sobreposição.");
    } finally {
      setOverlapBusy(false);
    }
  };

  const validateSigefParcel = async () => {
    if (!selectedIds.length){setTopconError("Selecione uma parcela consolidada.");return;}
    setSigefParcelBusy(true);
    setSigefParcelReview(null);
    setSigefValidatedSignature("");
    setTopconError("");
    try {
      const response = await fetch(`${getApiUrl()}/technical-pieces/sigef/parcels-review`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          identification: makeSigefIdentity(),
          parcels: parcelsForOds().map(({number,name,vertices})=>{
            const ring=vertices.map(v=>[v.longitude,v.latitude]);
            return {number,name,geometry:{type:"Polygon",coordinates:[[...ring,ring[0]]]},parcelling_type:"SEM_PARCELAMENTO",
              // Verificação normativa por vértice (NTGIR 3.3, 4.2–4.4; MTGIR Tabelas 6 e 7).
              vertices:vertices.map(v=>({sigef_vertex_code:v.sigef_vertex_code,sigef_method:v.sigef_method,boundary_type:v.boundary_type,
                longitude:v.longitude,latitude:v.latitude,ellipsoidal_height_m:v.ellipsoidal_height_m,
                sigma_lat_m:v.sigma_lat_m,sigma_lon_m:v.sigma_lon_m,sigma_h_m:v.sigma_h_m}))};
          }),
          neighbors: [],
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(
        typeof payload?.detail === "string" ? payload.detail :
        "A pré-validação cadastral SIGEF não foi concluída.");
      setSigefParcelReview(payload);
      if (payload?.status === "PREVALIDATED") setSigefValidatedSignature(sigefSignature());
      const selectedParcels=parcelsForOds();
      const pb1Parcel=selectedParcels.filter(p=>p.vertices.some(v=>v.sigef_method==="PB1"));
      if(pb1Parcel.length){
        const id=pb1PieceId||loadedPieceId;
        if(id&&pb1Parcel.length===1){
          const auditResponse=await fetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/ods-audit",{
            method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({vertices:pb1Parcel[0].vertices})
          });
          const diagnostic=await auditResponse.json().catch(()=>null);
          if(!auditResponse.ok)throw new Error(typeof diagnostic?.detail==="string"?diagnostic.detail:"Não foi possível auditar os atributos PB1.");
          setPb1OdsAudit({...diagnostic,signature:sigefSignature()});
        }else throw new Error("Salve a peça com uma única parcela PB1 para conferir os atributos da ODS.");
      }
    } catch (error) {
      setTopconError(error instanceof Error ? error.message : "Erro na revisão cadastral.");
    } finally {
      setSigefParcelBusy(false);
    }
  };
  const pickPa2Witness = (name: string) => {
    setPa2Result(null);
    setPa2Error("");
    const limit = constructionMethod === "PA2" && pa2Variant === "INTERSECTION" ? 4 : 2;
    setPa2Witnesses((old) => old.includes(name) ? old.filter((n) => n !== name)
      : old.length >= limit ? [name] : [...old, name]);
  };
  const calculatePa2 = async () => {
    if (!topconPreview || !verticalCalculated ||
        pa2Witnesses.length !== (constructionMethod === "PA2" && pa2Variant === "INTERSECTION" ? 4 : 2)) return;
    setPa2Busy(true); setPa2Error(""); setPa2Result(null);
    try {
      const witnesses = pa2Witnesses.map((name) => topconPreview.points.find((p) => p.name === name));
      if (witnesses.some((point) => !point)) throw new Error("Marco de apoio não encontrado no relatório.");
      const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/${
        constructionMethod === "PA2"
          ? (pa2Variant === "SUPPORT_LINE" ? "pa2-support-line" : "pa2-intersection")
          : "constructed-vertex"
      }`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(constructionMethod === "PA2" && pa2Variant === "SUPPORT_LINE" ? {
            supports: witnesses.map((point) => {
              const physical = verticalCalculated.find((v) => v.name === point?.name);
              const boundary = topconBoundary.find((v) => v.name === point?.name);
              return {
                name: point?.name,
                easting_m: point?.easting_m, northing_m: point?.northing_m,
                physical_altitude_m: verticalModel === "hgeoHNOR2020"
                  ? physical?.normal_height_m : physical?.orthometric_height_m,
                sigma_e_m: boundary?.sigma_lon_m ?? null,
                sigma_n_m: boundary?.sigma_lat_m ?? null,
                sigma_h_m: boundary?.sigma_h_m ?? null,
              };
            }),
            hint_longitude: mapHint?.longitude,
            hint_latitude: mapHint?.latitude,
            altitude_type: verticalModel === "hgeoHNOR2020" ? "HN" : "H",
          } : {
            witnesses: witnesses.map((point) => ({
              name: point?.name, easting_m: point?.easting_m, northing_m: point?.northing_m,
            })),
            ...(constructionMethod === "PA2" ? {} : {
              method: constructionMethod, distance_m: Number(constructionDistance),
              side: constructionSide,
              ...(constructionMethod === "PA1" && mapHint
                ? { hint_longitude: mapHint.longitude, hint_latitude: mapHint.latitude }
                : {}),
            }),
          }),
          utm_zone: topconPreview.project.utm_zone,
          hemisphere: topconPreview.project.hemisphere,
          sirgas2000_confirmed: pa2ConfirmedCrs,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string"
        ? payload.detail : "Não foi possível calcular a interseção PA2.");
      // PA1 e PA2 geométrico: projeção da solução na primeira linha de apoio.
      // A altitude é SEMPRE física (HN/H), nunca a h elipsoidal do TOPCON.
      if (payload && payload.physical_altitude_m == null && witnesses.length >= 2) {
        const a = witnesses[0]!, b = witnesses[1]!;
        const dx = b.easting_m - a.easting_m;
        const dy = b.northing_m - a.northing_m;
        const length2 = dx*dx + dy*dy;
        const t = length2 > 0 ? (
          ((payload.easting_m - a.easting_m)*dx +
           (payload.northing_m - a.northing_m)*dy) / length2
        ) : NaN;
        const pa = verticalCalculated.find(p => p.name === a.name);
        const pb = verticalCalculated.find(p => p.name === b.name);
        const hA = verticalModel === "hgeoHNOR2020" ? pa?.normal_height_m : pa?.orthometric_height_m;
        const hB = verticalModel === "hgeoHNOR2020" ? pb?.normal_height_m : pb?.orthometric_height_m;
        if (Number.isFinite(t) && t >= 0 && t <= 1 &&
            Number.isFinite(hA) && Number.isFinite(hB)) {
          payload.physical_altitude_m = (hA as number) + t*((hB as number)-(hA as number));
          payload.physical_altitude_type = verticalModel === "hgeoHNOR2020" ? "HN" : "H";
          payload.warnings = [...(payload.warnings ?? []),
            "Altitude física interpolada pelo alinhamento dos dois primeiros marcos.",
            "A altura elipsoidal h requer conversão específica no ponto resultante."];
        }
        const ba = topconBoundary.find(p => p.name === a.name);
        const bb = topconBoundary.find(p => p.name === b.name);
        for (const [field, dest] of [
          ["sigma_lon_m", "sigma_e_m"], ["sigma_lat_m", "sigma_n_m"],
          ["sigma_h_m", "sigma_h_m"],
        ] as const) {
          const x = ba?.[field], y = bb?.[field];
          if (x != null && y != null && x >= 0 && y >= 0) {
            payload[dest] = (x+y)/2;
          }
        }
      }
      setPa2Result(payload);
    } catch (error) {
      setPa2Error(error instanceof Error ? error.message : "Falha ao calcular PA2.");
    } finally {
      setPa2Busy(false);
    }
  };
  const nonNeg = (v?: string) => (v ?? "").trim() !== "" && Number.isFinite(Number(v!.replace(",", "."))) && Number(v!.replace(",", ".")) >= 0;
  const paLineReady = (line: PaLine) => Boolean(line.a && line.b && line.a !== line.b && nonNeg(line.offset) &&
    (!line.perPoint || nonNeg(line.offsetB)) &&
    (!line.perPoint || line.direction !== "AZIMUTH" || ((line.azA ?? "").trim() !== "" && (line.azB ?? "").trim() !== "")));
  const calculatePaOffsetLines = async () => {
    if (!topconPreview) return;
    setPa2Busy(true); setPa2Error(""); setPa2Result(null);
    try {
      if (!paLines.every(paLineReady)) throw new Error("Preencha as duas retas: dois pontos distintos e o afastamento (0 para usar o próprio alinhamento).");
      const point = (name: string) => {
        const p = topconPreview.points.find((item) => item.name === name);
        if (!p) throw new Error("Ponto " + name + " não encontrado no relatório importado.");
        const boundary = topconBoundary.find((b) => b.name === name);
        return { name: p.name, easting_m: p.easting_m, northing_m: p.northing_m,
          latitude: p.latitude, longitude: p.longitude,
          sigma_e_m: p.sigma_e_m, sigma_n_m: p.sigma_n_m,
          ellipsoidal_height_m: boundary?.ellipsoidal_height_m ?? p.ellipsoidal_height_reported_m ?? null,
          sigma_h_m: boundary?.sigma_h_m ?? p.sigma_u_m ?? null };
      };
      const num = (v: string) => v.trim() === "" ? null : Number(v.replace(",", "."));
      const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/offset-lines-intersection`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          method: constructionMethod,
          lines: paLines.map((line) => line.perPoint ? ({
            points: [point(line.a), point(line.b)],
            side: line.side,
            direction: line.direction ?? "PERPENDICULAR",
            point_offsets: [
              { offset_m: num(line.offset), offset_sigma_m: num(line.offsetSigma),
                azimuth_deg: num(line.azA ?? ""), azimuth_sigma_deg: num(line.azSigma ?? "") },
              { offset_m: num(line.offsetB ?? ""), offset_sigma_m: num(line.offsetSigmaB ?? ""),
                azimuth_deg: num(line.azB ?? ""), azimuth_sigma_deg: num(line.azSigma ?? "") },
            ],
          }) : ({
            points: [point(line.a), point(line.b)],
            offset_m: num(line.offset) ?? 0,
            side: line.side,
            offset_sigma_m: num(line.offsetSigma),
          })),
          utm_zone: topconPreview.project.utm_zone,
          hemisphere: topconPreview.project.hemisphere,
          sirgas2000_confirmed: pa2ConfirmedCrs,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string"
        ? payload.detail : "Não foi possível calcular a interseção das retas.");
      setPa2Result(payload);
    } catch (error) {
      setPa2Error(error instanceof Error ? error.message : "Falha no cálculo.");
    } finally {
      setPa2Busy(false);
    }
  };
  const updatePaChain = (id: string, patch: Partial<PaChain>, keepResult = false) =>
    setPaChains((old) => old.map((c) => c.id === id ? { ...c, ...(keepResult ? {} : { result: null, error: "" }), ...patch } : c));
  const addPaChain = () => {
    const chain = newPaChain(paChains.length + 1);
    setPaChains((old) => [...old, chain]);
    setActiveChainId(chain.id);
    return chain.id;
  };
  // Marco de canto (tipo M): fica fixo no perímetro e a paralela liga-se a ele por segmento reto.
  const isCornerMark = (name: string) => {
    const code = topconBoundary.find((p) => p.name === name)?.sigef_vertex_code ?? "";
    return /-M-/i.test(code) || /^M[-_ ]?\d/i.test(name);
  };
  const undoPaChain = (chain: PaChain, boundaryIn?: TopconBoundaryPoint[]) => {
    const boundary = boundaryIn ?? topconBoundary;
    if (!chain.insertedNames.length) return boundary;
    const at = boundary.findIndex((p) => chain.insertedNames.includes(p.name));
    const kept = boundary.filter((p) => !chain.insertedNames.includes(p.name));
    const pos = at < 0 ? kept.length : at;
    return [...kept.slice(0, pos), ...(chain.removed ?? []), ...kept.slice(pos)];
  };
  const resetInvalidations = () => { setTopconReview(null); setSigefParcelReview(null); setSigefValidatedSignature(""); };
  // Remedíveis: marcos e P do perímetro + P que saíram do perímetro por servirem de apoio a uma paralela.
  const remeasureCandidates = (): TopconBoundaryPoint[] => {
    const out = [...topconBoundary];
    for (const c of paChains) for (const r of c.removed ?? []) if (!out.some((b) => b.name === r.name)) out.push(r);
    return out;
  };
  const supportOnly = (name: string) => !topconBoundary.some((b) => b.name === name);
  const loadRemeasure = async (file: File) => {
    setRemeasureError(""); setRemeasureNotice(""); setRemeasure(null); setRemeasureBusy(true);
    try {
      const payload = new FormData();
      payload.append("file", file);
      const response = await trackedFetch(`${getApiUrl()}/technical-pieces/import-topcon`, {
        method: "POST", credentials: "include", body: payload,
      }, "Lendo o relatório dos marcos remedidos");
      const result = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof result?.detail === "string" ? result.detail : "Relatório TOPCON não pôde ser interpretado.");
      const preview = result as TopconPreview;
      const candidates = remeasureCandidates();
      const match = autoMatch(preview.points, candidates);
      if (!Object.keys(match).length) throw new Error("O relatório não traz pontos além das bases de controle.");
      const autoUnmatched = Object.entries(match).filter(([, m]) => !m).map(([n]) => n);
      // Compara com a peça: só entra o que mudou (posição > 5 mm ou σ diferente).
      const unchanged: string[] = [];
      let matched = 0;
      for (const p of preview.points) {
        const mark = match[p.name];
        if (!mark) continue;
        matched++;
        const old = candidates.find((b) => b.name === mark);
        if (!old || old.latitude == null || old.longitude == null || p.latitude == null || p.longitude == null) continue;
        const moved = shiftBetween({ latitude: old.latitude, longitude: old.longitude }, { latitude: p.latitude, longitude: p.longitude }).distance_m;
        const sameSigma = [[old.sigma_lat_m, p.sigma_n_m], [old.sigma_lon_m, p.sigma_e_m], [old.sigma_h_m, p.sigma_u_m]]
          .every(([a, b]) => a != null && b != null && Math.abs(Number(a) - Number(b)) < 0.0005);
        if (moved < 0.005 && sameSigma) { unchanged.push(old.sigef_vertex_code || mark); match[p.name] = ""; }
      }
      const changed = Object.values(match).filter(Boolean).length;
      const total = remeasurableMarks(candidates).length;
      if (!matched) {
        // Nada casa: é outro levantamento, recomeça a peça.
        if (window.confirm("Nenhum ponto deste relatório corresponde aos marcos da peça. Recomeçar a peça com ele (apaga perímetro, construções e fatores)?"))
          void importTopcon(file);
        return;
      }
      // Mesmo que todos tenham mudado (ex.: base reprocessada), a poligonal, a ordem, os códigos SIGEF
      // e os vértices adotados ficam: só as coordenadas e σ são trocadas (Plinio, 11/12/2026).
      void total;
      const unmatchedNames = preview.points.filter((p) => p.point_role !== "CONTROL" && autoUnmatched.includes(p.name)).map((p) => p.name);
      if (!changed && unmatchedNames.length) {
        // Pontos do relatório sem marco correspondente: mostra a tabela para o usuário indicar o marco.
        setRemeasure({ preview, match, unchanged });
        setRemeasureNotice("Nenhum ponto casou automaticamente com um marco que mudou. Indique na tabela a qual marco corresponde cada ponto: "
          + unmatchedNames.join(", ") + ".");
        return;
      }
      if (!changed) { setRemeasureNotice(`Nenhum marco mudou: ${matched} ponto(s) conferido(s) com a peça.`); return; }
      setRemeasure({ preview, match, unchanged });
    } catch (e) {
      setRemeasureError(e instanceof Error ? e.message : "Falha ao ler o relatório.");
    } finally { setRemeasureBusy(false); }
  };
  const applyRemeasure = () => {
    if (!remeasure) return;
    setRemeasureError("");
    const pairs = Object.entries(remeasure.match).filter(([, mark]) => mark);
    if (!pairs.length) { setRemeasureError("Indique a qual marco do perímetro cada ponto remedido corresponde."); return; }
    const targets = pairs.map(([, mark]) => mark);
    if (new Set(targets).size !== targets.length) { setRemeasureError("Dois pontos do relatório apontam para o mesmo marco."); return; }
    const byName = new globalThis.Map(remeasure.preview.points.map((p) => [p.name, p]));
    const now = new Date().toISOString();
    const updates: Record<string, TopconPoint> = {};
    const entries: RemeasureLogEntry[] = [];
    for (const [newName, mark] of pairs) {
      const np = byName.get(newName)!;
      const old = remeasureCandidates().find((b) => b.name === mark)!;
      if (np.latitude == null || np.longitude == null) { setRemeasureError("Sem latitude/longitude no relatório para " + newName + "."); return; }
      if (!hasSigmas(np)) { setRemeasureError("O ponto " + newName + " não traz os três desvios-padrão no relatório."); return; }
      if (old.latitude == null || old.longitude == null) { setRemeasureError("Marco " + mark + " sem coordenada anterior."); return; }
      const sh = shiftBetween({ latitude: old.latitude, longitude: old.longitude }, { latitude: np.latitude, longitude: np.longitude });
      updates[mark] = np;
      entries.push({ at: now, file: remeasure.preview.filename, reason: "", mark,
        code: old.sigef_vertex_code || mark, new_point: newName,
        old: { latitude: old.latitude, longitude: old.longitude, h: old.ellipsoidal_height_m,
          sigma_n: old.sigma_lat_m, sigma_e: old.sigma_lon_m, sigma_u: old.sigma_h_m },
        new: { latitude: np.latitude, longitude: np.longitude, h: np.ellipsoidal_height_reported_m ?? null,
          sigma_n: np.sigma_n_m, sigma_e: np.sigma_e_m, sigma_u: np.sigma_u_m },
        shift_m: sh.distance_m, azimuth_deg: sh.azimuth_deg });
    }
    const fresh = (np: TopconPoint) => ({ latitude: np.latitude, longitude: np.longitude, northing_m: np.northing_m,
      easting_m: np.easting_m, elevation_reported_m: np.elevation_reported_m,
      ellipsoidal_height_reported_m: np.ellipsoidal_height_reported_m ?? null,
      sigma_n_m: np.sigma_n_m, sigma_e_m: np.sigma_e_m, sigma_hz_m: np.sigma_hz_m, sigma_u_m: np.sigma_u_m,
      sigma_source: np.sigma_source ?? null, sigma_vector_estimate: null });
    const refreshed = (r: TopconBoundaryPoint): TopconBoundaryPoint => updates[r.name] ? { ...r, ...fresh(updates[r.name]),
      ellipsoidal_height_m: updates[r.name].ellipsoidal_height_reported_m ?? null,
      sigma_lat_m: updates[r.name].sigma_n_m, sigma_lon_m: updates[r.name].sigma_e_m, sigma_h_m: updates[r.name].sigma_u_m,
      sigma_reference_confirmed: false, height_reference_confirmed: false,
      derived_physical_altitude_m: null, derived_physical_model: null, derived_physical_official: false } : r;
    // Nova importação = recomeça tudo o que foi construído sobre as posições antigas (pedido do Plinio, 11/12/2026):
    // desfaz as paralelas (PA1/PT5/PT6, os P de apoio voltam ao perímetro), tira os V de outros métodos
    // (PA2, PT8...), apaga rascunhos PS4/PB1/PS1, o plano de ajustes e as análises de sobreposição.
    // Vértices adotados de parcela certificada (SIGEF) continuam: a coordenada deles é a do SIGEF.
    const hasBuilt = paChains.length > 0 || ps4Draft.length > 0 || pb1Draft.length > 0 || ps1Points.length > 0
      || topconBoundary.some((b) => b.derived_calculation) || Boolean(overlapReview)
      || Object.keys(adjPlan.moves).length > 0 || Object.keys(adjPlan.inserts ?? {}).length > 0;
    if (hasBuilt && !window.confirm("Atualizar os marcos remedidos vai apagar a construção de vértices (paralelas, PT5/PT6, PA2, PT8, PS4, PB1), "
      + "o plano de ajustes e a análise de sobreposição antiga. Os vértices adotados de parcela certificada ficam. Continuar?")) return;
    let boundary = topconBoundary;
    for (const chain of [...paChains].reverse())
      boundary = undoPaChain({ ...chain, removed: (chain.removed ?? []).map(refreshed) }, boundary);
    const droppedV = boundary.filter((b) => b.derived_calculation && !(b as { adopted_from_certified?: unknown }).adopted_from_certified).map((b) => b.sigef_vertex_code || b.name);
    boundary = boundary.filter((b) => !b.derived_calculation || (b as { adopted_from_certified?: unknown }).adopted_from_certified).map(refreshed);
    const hadChains = paChains.length;
    setTopconBoundary(boundary);
    // Pontos novos do relatório (não casados com marco) entram na lista para poderem ser incluídos na poligonal.
    const usedNew = new Set(pairs.map(([n]) => n));
    const extra = remeasure.preview.points.filter((p) => p.point_role !== "CONTROL" && !usedNew.has(p.name));
    setTopconPreview((old) => old && ({ ...old, points: [...old.points.map((p) => updates[p.name] ? { ...p, ...fresh(updates[p.name]) } : p),
      ...extra.filter((p) => !old.points.some((q) => q.name === p.name))] }));
    // Fator do IBGE é por ponto: os remedidos precisam de novo fator.
    setVerticalFactors((old) => Object.fromEntries(Object.entries(old).filter(([k]) => !updates[k])));
    setVerticalFactorUncertainty((old) => Object.fromEntries(Object.entries(old).filter(([k]) => !updates[k])));
    setVerticalConfirmed((old) => Object.fromEntries(Object.entries(old).filter(([k]) => !updates[k])));
    setVerticalCalculated(null);
    setPaChains([]); setActiveChainId(""); setPa2Result(null); setPa2Witnesses([]); setMapHint(null); setPa2Mode(false);
    setPs4Draft([]); setPb1Draft([]); setPs1Points([]); setPb1Partial(null);
    setConstructionRequested(false); setConstructionSkipped(false); setActionError("");
    resetInvalidations(); setOverlapReview(null);
    setAdjPlan({ ...EMPTY_PLAN }); setPlanCheck(null); setPlanSim(null);
    // Remonta a parcela no mapa com as posições novas e refaz a análise de sobreposição.
    followRefresh.current = true;
    setRemeasureLog((old) => [...old, ...entries]);
    setRemeasure(null);
    setRemeasureNotice(`${entries.length} marco(s) atualizado(s): ${entries.map((e) => e.code).join(", ")}. `
      + "Construção, plano de ajustes e análises antigas foram limpos"
      + (hadChains ? " (" + hadChains + " paralela(s) desfeita(s)" + (droppedV.length ? ", " + droppedV.length + " V removido(s)" : "") + ")" : droppedV.length ? " (" + droppedV.length + " V removido(s))" : "")
      + ". Refaça o fator do IBGE dos pontos remedidos, a construção de vértices e a ODS.");
  };
  // Recomeçar construção e sobreposição sem nova importação (ex.: peça já remedida com a versão antiga).
  const clearBuiltWork = () => {
    if (!window.confirm("Apagar a construção de vértices (paralelas, PT5/PT6, PA2, PT8, PS4, PB1), o plano de ajustes e a análise "
      + "de sobreposição? Os pontos medidos e os vértices adotados de parcela certificada ficam. Continuar?")) return;
    let boundary = topconBoundary;
    for (const chain of [...paChains].reverse()) boundary = undoPaChain(chain, boundary);
    boundary = boundary.filter((b) => !b.derived_calculation || (b as { adopted_from_certified?: unknown }).adopted_from_certified);
    setTopconBoundary(boundary);
    setPaChains([]); setActiveChainId(""); setPa2Result(null); setPa2Witnesses([]); setMapHint(null); setPa2Mode(false);
    setPs4Draft([]); setPb1Draft([]); setPs1Points([]); setPb1Partial(null);
    setConstructionRequested(false); setConstructionSkipped(false); setActionError("");
    resetInvalidations(); setOverlapReview(null);
    setAdjPlan({ ...EMPTY_PLAN }); setPlanCheck(null); setPlanSim(null);
    followRefresh.current = true;
    setRemeasureNotice("Construção, plano de ajustes e análise de sobreposição apagados. Refaça a construção de vértices e a análise.");
  };
  // Sobreposição já na prévia da paralela (Plinio, 11/12/2026): antes de inserir os V, a parcela com os
  // V calculados vai para a mesma análise do servidor; para área vizinha/protegida com desenho, sugere o
  // maior afastamento único sem sobreposição (PA1).
  type ChainLayer = { key: string; group: string; color: string; geometry: Record<string, unknown>; fill?: number; dashed?: boolean; width?: number };
  type ChainOverlap = { busy: boolean; error: string; items: Array<{ severity: string; category: string; message: string; overlap_m2?: number }>;
    suggestion: number | null; at: string; layers?: ChainLayer[] };
  const [chainOverlap, setChainOverlap] = useState<Record<string, ChainOverlap>>({});
  // Grupos de camadas escondidos pelo usuário no mapa da prévia.
  const [hiddenGroups, setHiddenGroups] = useState<Record<string, boolean>>({});
  const prospectiveRing = (chain: PaChain, r: PaChainResult): { ring: Array<[number, number]>; vIdx: number[]; number: string; name: string } | string => {
    const vs = r.vertices.filter((v) => v.longitude != null && v.latitude != null);
    if (vs.length !== r.vertices.length) return "Sem coordenadas geográficas nos V: confirme SIRGAS2000 e recalcule.";
    const anchors = new Set([r.anchor_start, r.anchor_end].filter(Boolean) as string[]);
    const first = topconBoundary.find((b) => chain.points.includes(b.name));
    const number = first?.parcel_number ?? "1";
    const base = topconBoundary.filter((b) => b.parcel_number === number);
    const replaced = chain.points.filter((n) => !anchors.has(n));
    let pos: number, list = base;
    if (chain.replace) {
      const idx = replaced.map((n) => base.findIndex((b) => b.name === n));
      if (idx.some((i) => i < 0)) return "Os pontos da paralela não estão todos no perímetro.";
      list = base.filter((b) => !replaced.includes(b.name));
      pos = Math.min(...idx);
      const forward = idx.length < 2 || idx[1] > idx[0];
      const ordered = forward ? vs : [...vs].reverse();
      const ring: Array<[number, number]> = list.map((b) => [Number(b.longitude), Number(b.latitude)]);
      ring.splice(pos, 0, ...ordered.map((v) => [v.longitude as number, v.latitude as number] as [number, number]));
      const vIdx = ordered.map((_, k) => pos + k);
      return { ring, vIdx: forward ? vIdx : [...vIdx].reverse(), number, name: first?.parcel_name || data.title };
    }
    pos = base.findIndex((b) => b.name === pa2InsertAfter) + 1;
    if (pos <= 0) return "Escolha após qual vértice inserir os V para checar a sobreposição.";
    const ring: Array<[number, number]> = base.map((b) => [Number(b.longitude), Number(b.latitude)]);
    ring.splice(pos, 0, ...vs.map((v) => [v.longitude as number, v.latitude as number] as [number, number]));
    return { ring, vIdx: vs.map((_, k) => pos + k), number, name: first?.parcel_name || data.title };
  };
  const geoRings = (g: unknown): Array<Array<[number, number]>> => {
    const geo = g as { type?: string; coordinates?: unknown } | null;
    if (!geo?.coordinates) return [];
    if (geo.type === "Polygon") return [(geo.coordinates as number[][][])[0].map((p) => [p[0], p[1]] as [number, number])];
    if (geo.type === "MultiPolygon") return (geo.coordinates as number[][][][]).map((poly) => poly[0].map((p) => [p[0], p[1]] as [number, number]));
    return [];
  };
  const checkChainOverlap = async (chain: PaChain, r: PaChainResult) => {
    const pr = prospectiveRing(chain, r);
    if (typeof pr === "string") { setChainOverlap((o) => ({ ...o, [chain.id]: { busy: false, error: pr, items: [], suggestion: null, at: "" } })); return; }
    setChainOverlap((o) => ({ ...o, [chain.id]: { busy: true, error: "", items: [], suggestion: null, at: "" } }));
    try {
      const replaced = replacedParcelIds();
      const ring = pr.ring;
      const response = await fetch(`${getApiUrl()}/technical-pieces/sigef/overlap-review`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ uf: municipalityUF.toLowerCase(), replaced_parcel_ids: replaced,
          replaced_justification: replacedJustification.trim(), replaced_kind: replacedKind, replaced_kinds: effectiveKinds(replaced),
          parcels: [{ number: pr.number, name: pr.name, geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] }, vertices: [] }] }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail : "A checagem de sobreposição não foi concluída.");
      const all = (payload?.items ?? []) as Array<{ severity: string; category: string; message: string; overlap_m2?: number; other_geometry?: unknown }>;
      const items = all.filter((i) => i.severity === "BLOQUEIA" || i.severity === "AVISO_GRAVE");
      // Camadas para conferir no mapa: parcela final, ligações das pontas, áreas vizinhas e interseções.
      const CAT: Record<string, [string, string]> = { SIGEF_CERTIFIED: ["Parcelas SIGEF", "#d97706"], SNCI_CERTIFIED: ["Imóveis SNCI", "#7c3aed"],
        PROTECTED: ["Áreas protegidas (quilombola, TI, UC)", "#b91c1c"], GLEBA: ["Glebas", "#0e7490"], SPU: ["SPU", "#1d4ed8"],
        EMBARGO: ["Embargos", "#9f1239"], CAR: ["CAR", "#65a30d"], PARCELA_CANCELAMENTO: ["Parcelas em cancelamento/substituídas", "#6b7280"],
        PARCELA_SUBSTITUIDA: ["Parcelas em cancelamento/substituídas", "#6b7280"] };
      const n = ring.length, a = Math.min(...pr.vIdx), b = Math.max(...pr.vIdx);
      const layers: ChainLayer[] = [
        { key: "final", group: "Parcela final com os V", color: "#facc15", fill: 0.08, dashed: true, width: 3,
          geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] } },
        { key: "links", group: "Ligações das pontas (V ↔ vértice vizinho)", color: "#db2777", fill: 0, width: 4,
          geometry: { type: "MultiLineString", coordinates: [[ring[(a - 1 + n) % n], ring[a]], [ring[b], ring[(b + 1) % n]]] } },
        ...(all as Array<{ category: string; other_geometry?: unknown; overlap_geometry?: unknown }>).flatMap((i, k) => {
          const [group, color] = CAT[i.category] ?? [i.category, "#64748b"];
          const out: ChainLayer[] = [];
          if (i.other_geometry) out.push({ key: "o" + k, group, color, geometry: i.other_geometry as Record<string, unknown> });
          if (i.overlap_geometry) out.push({ key: "x" + k, group: "Sobreposição (interseção)", color: "#ef4444", fill: 0.45, width: 2,
            geometry: i.overlap_geometry as Record<string, unknown> });
          return out;
        }),
      ];
      // Sugestão de afastamento único (só PA1 com o mesmo valor em todos os pontos).
      let suggestion: number | null = null;
      const d = Number(String(chain.offset).replace(",", "."));
      const uniformPa1 = (chain.fieldMethod ?? "PA1") === "PA1" && !chain.offsetPerPoint && !chain.offsetFrom && d > 0;
      const others = items.filter((i) => ["SIGEF_CERTIFIED", "SNCI_CERTIFIED", "PROTECTED"].includes(i.category)).flatMap((i) => geoRings(i.other_geometry));
      if (uniformPa1 && others.length) {
        const lat0 = ring[0][1] * Math.PI / 180, kx = 111320 * Math.cos(lat0), ky = 110574;
        const toM = (p: [number, number]): [number, number] => [p[0] * kx, p[1] * ky];
        const ringM = ring.map(toM);
        const members = r.vertices.map((v, k) => {
          const P = topconPreview?.points.find((q) => q.name === v.support_point);
          if (!P || P.longitude == null || P.latitude == null) return null;
          const Pm = toM([P.longitude, P.latitude]), Vm = ringM[pr.vIdx[k]];
          return { i: pr.vIdx[k], P: Pm, u: v.is_support_point ? null : [(Vm[0] - Pm[0]) / d, (Vm[1] - Pm[1]) / d] as [number, number] };
        });
        if (members.every(Boolean)) {
          const got = uniformChainOffset(ringM, members as Array<{ i: number; P: [number, number]; u: [number, number] | null }>, others.map((o) => o.map(toM)), 0.1, d);
          suggestion = got != null && got < d - 0.0005 ? Math.floor(got * 1000) / 1000 : null;
        }
      }
      setChainOverlap((o) => ({ ...o, [chain.id]: { busy: false, error: "", items, suggestion, at: new Date().toISOString(), layers } }));
    } catch (e) {
      setChainOverlap((o) => ({ ...o, [chain.id]: { busy: false, error: e instanceof Error ? e.message : "Falha na checagem.", items: [], suggestion: null, at: "" } }));
    }
  };
  const undoPaChainInsertion = (chain: PaChain) => {
    setTopconBoundary(undoPaChain(chain)); resetInvalidations();
    updatePaChain(chain.id, { insertedNames: [], removed: [] }, true);
    setSavedPieceNotice("Inserção desfeita: os pontos originais voltaram ao perímetro e os V dessa paralela foram removidos.");
  };
  const deletePaChain = (chain: PaChain) => {
    if (chain.insertedNames.length) { setTopconBoundary(undoPaChain(chain)); resetInvalidations(); }
    setPaChains((old) => old.filter((c) => c.id !== chain.id));
    if (chain.id === activeChainId) setActiveChainId("");
  };
  const resetAllPaChains = () => {
    const hasBuilt = paChains.length > 0 || ps4Draft.length > 0 || pb1Draft.length > 0 || ps1Points.length > 0
      || topconBoundary.some((b) => b.derived_calculation) || Boolean(overlapReview)
      || Object.keys(adjPlan.moves).length > 0 || Object.keys(adjPlan.inserts ?? {}).length > 0;
    if (hasBuilt && !window.confirm("Atualizar os marcos remedidos vai apagar a construção de vértices (paralelas, PT5/PT6, PA2, PT8, PS4, PB1), "
      + "o plano de ajustes e a análise de sobreposição antiga. Os vértices adotados de parcela certificada ficam. Continuar?")) return;
    let boundary = topconBoundary;
    for (const chain of [...paChains].reverse()) boundary = undoPaChain(chain, boundary);
    setTopconBoundary(boundary); resetInvalidations();
    setPaChains([]); setActiveChainId(""); setPa2Error("");
    setSavedPieceNotice("Todas as paralelas e seus cálculos foram excluídos. O perímetro voltou aos pontos originais.");
  };
  const pickChainPoint = (name: string) => {
    const point = topconPreview?.points.find((p) => p.name === name);
    if (!point || point.point_role === "CONTROL") {
      setPa2Error("Use apenas pontos medidos do limite (P ou M). As bases de controle não entram no perímetro.");
      return;
    }
    setPa2Error("");
    const id = paChains.some((c) => c.id === activeChainId) ? activeChainId : addPaChain();
    setPaChains((old) => old.map((c) => {
      if (c.id !== id) return c;
      if (c.points[c.points.length - 1] === name) return { ...c, points: c.points.slice(0, -1), result: null, error: "" };
      if (c.points.includes(name)) return { ...c, error: name + " já está nesta cadeia. Clique no último ponto para desfazê-lo." };
      return { ...c, points: [...c.points, name], result: null, error: "" };
    }));
  };
  const calculatePaChain = async (chain: PaChain): Promise<PaChainResult | null> => {
    if (!topconPreview) return null;
    setPaChainBusy(chain.id);
    updatePaChain(chain.id, { result: null, error: "" });
    try {
      const num = (v: string) => v.trim() === "" ? null : Number(v.replace(",", "."));
      const offset = num(chain.offset);
      if (chain.points.length < 2) throw new Error("Clique em pelo menos dois pontos P em sequência no mapa.");
      const fm = chain.fieldMethod ?? "PA1";
      if (fm === "PT5" || fm === "PT6") {
        // PT5 Irradiação / PT6 Interseção linear (Plinio, 10/12/2026): um vértice tipo P por ponto da cadeia.
        const lastI = chain.points.length - 1;
        const corners = chain.points.map(isCornerMark);
        if (corners.slice(1, -1).some(Boolean))
          throw new Error("Um marco M só pode ficar na ponta da cadeia: ele é canto fixo do perímetro.");
        const rows = chain.points.filter((_, i) => !((i === 0 || i === lastI) && corners[i]));
        const val = (rec: Record<string, string> | undefined, n: string) => num(rec?.[n] ?? "");
        const missingD = rows.filter((n) => { const d = val(chain.offsets, n); return d == null || !Number.isFinite(d) || d < 0; });
        if (missingD.length) throw new Error("Informe a distância medida (0 = o próprio ponto é o vértice) em: " + missingD.join(", ") + ".");
        const measured = rows.filter((n) => (val(chain.offsets, n) ?? 0) > 0);
        const noSd = measured.filter((n) => !((val(chain.offsetSigmas, n) ?? 0) > 0));
        if (noSd.length) throw new Error("Informe o σ da distância (maior que zero) em: " + noSd.join(", ") + ".");
        if (fm === "PT5") {
          const mode = chain.dirMode ?? "PERPENDICULAR";
          if (!((num(chain.angleSigma ?? "") ?? 0) > 0)) throw new Error("Informe o σ da direção (graus), maior que zero.");
          if (mode !== "PERPENDICULAR") {
            const noDir = measured.filter((n) => { const a = val(chain.directions, n); return a == null || !(a >= 0 && a < 360); });
            if (noDir.length) throw new Error("Informe o " + (mode === "AZIMUTH" ? "azimute" : "ângulo") + " observado (0 a 360°) em: " + noDir.join(", ") + ".");
          }
        } else {
          const noSecond = measured.filter((n) => !((val(chain.seconds, n) ?? 0) > 0) || !((val(chain.secondSigmas, n) ?? 0) > 0));
          if (noSecond.length) throw new Error("Informe a distância ao P vizinho e o σ dela em: " + noSecond.join(", ") + ".");
        }
        const points = chain.points.map((name) => {
          const p = topconPreview.points.find((item) => item.name === name);
          if (!p) throw new Error("Ponto " + name + " não encontrado no relatório importado.");
          const boundary = topconBoundary.find((b) => b.name === name);
          return { name: p.name, easting_m: p.easting_m, northing_m: p.northing_m, latitude: p.latitude, longitude: p.longitude,
            sigma_e_m: p.sigma_e_m, sigma_n_m: p.sigma_n_m,
            ellipsoidal_height_m: boundary?.ellipsoidal_height_m ?? p.ellipsoidal_height_reported_m ?? null,
            sigma_h_m: boundary?.sigma_h_m ?? p.sigma_u_m ?? null };
        });
        const per = (rec: Record<string, string> | undefined) => chain.points.map((n, i) => (i === 0 || i === lastI) && corners[i] ? null : val(rec, n));
        const artificial = rows.some((n) => String(topconBoundary.find((b) => b.name === n)?.boundary_type ?? "").toUpperCase().startsWith("LA"));
        const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/field-chain`, {
          method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ method: fm, points, side: chain.side, distances_m: per(chain.offsets), distance_sigmas_m: per(chain.offsetSigmas),
            direction_mode: chain.dirMode ?? "PERPENDICULAR", directions_deg: per(chain.directions), angle_sigma_deg: num(chain.angleSigma ?? ""),
            second_distances_m: per(chain.seconds), second_sigmas_m: per(chain.secondSigmas),
            anchor_start: corners[0], anchor_end: corners[lastI], boundary_limit: artificial ? "ARTIFICIAL" : "NATURAL",
            utm_zone: topconPreview.project.utm_zone, hemisphere: topconPreview.project.hemisphere, sirgas2000_confirmed: pa2ConfirmedCrs }),
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail : "Não foi possível calcular os vértices (" + fm + ").");
        updatePaChain(chain.id, { result: payload as PaChainResult }, true);
        return payload as PaChainResult;
      }
      const fromMark = chain.offsetFrom || "";
      const perPoint = !fromMark && Boolean(chain.offsetPerPoint);
      const source = chain.offsetSource ?? (chain.offsetSigma.trim() === "0" ? "DOC" : chain.offsetSigma.trim() ? "MEDIDO" : "");
      if (!fromMark && !source) throw new Error("Informe como o afastamento foi obtido (documento ou medição): sem isso os V ficam sem σ e a ODS é recusada.");
      const lastIdx = chain.points.length - 1;
      const anchoredAt = (i: number) => (i === 0 || i === lastIdx) && isCornerMark(chain.points[i]);
      let offsetsList: Array<number | null> | null = null, sigmasList: Array<number | null> | null = null;
      if (perPoint) {
        offsetsList = chain.points.map((name, i) => anchoredAt(i) ? null : num(chain.offsets?.[name] ?? ""));
        // 0 = o próprio ponto P é o vértice da divisa (decisão do Plinio, 09/12/2026).
        const bad = chain.points.filter((name, i) => !anchoredAt(i) && !(Number.isFinite(offsetsList![i] as number) && (offsetsList![i] as number) >= 0));
        if (bad.length) throw new Error("Informe o afastamento medido (0 = o próprio ponto é o vértice) em: " + bad.join(", ") + ".");
        if (!offsetsList.some((d) => (d ?? 0) > 0)) throw new Error("Todos os afastamentos são zero: não há paralela a calcular.");
        if (!chain.insertedNames.length && new Set(offsetsList.filter((d) => (d ?? 0) > 0).map((d) => (d as number).toFixed(3))).size > 1)
          throw new Error("Com distâncias diferentes em cada ponto a linha não é paralela (MTGIR 3.3.1: PA1 tem afastamento único). "
            + "Escolha o método PT5 Irradiação (distância + direção observada) ou PT6 Interseção linear (distâncias a dois P) nesta cadeia.");
        const ownPoint = (i: number) => !anchoredAt(i) && offsetsList![i] === 0;
        sigmasList = chain.points.map((name, i) => anchoredAt(i) || ownPoint(i) ? null : source === "DOC" ? 0 : num(chain.offsetSigmas?.[name] ?? ""));
        const noSigma = chain.points.filter((name, i) => !anchoredAt(i) && !ownPoint(i) && !(Number.isFinite(sigmasList![i] as number) && (sigmasList![i] as number) > 0));
        if (source === "MEDIDO" && noSigma.length) throw new Error("Informe o σ da medição (maior que zero) em: " + noSigma.join(", ") + ".");
      } else {
        if (!fromMark && (offset == null || !Number.isFinite(offset) || offset <= 0)) throw new Error("Informe o afastamento da paralela em metros.");
        if (!fromMark && source === "MEDIDO") {
          const sd = num(chain.offsetSigma);
          if (sd == null || !Number.isFinite(sd) || sd <= 0) throw new Error("Informe o σ da medição do afastamento (m), maior que zero.");
        }
      }
      const points = chain.points.map((name) => {
        const p = topconPreview.points.find((item) => item.name === name);
        if (!p) throw new Error("Ponto " + name + " não encontrado no relatório importado.");
        const boundary = topconBoundary.find((b) => b.name === name);
        return { name: p.name, easting_m: p.easting_m, northing_m: p.northing_m,
          latitude: p.latitude, longitude: p.longitude,
          sigma_e_m: p.sigma_e_m, sigma_n_m: p.sigma_n_m,
          ellipsoidal_height_m: boundary?.ellipsoidal_height_m ?? p.ellipsoidal_height_reported_m ?? null,
          sigma_h_m: boundary?.sigma_h_m ?? p.sigma_u_m ?? null };
      });
      const corners = chain.points.map(isCornerMark);
      if (corners.slice(1, -1).some(Boolean))
        throw new Error("Um marco M só pode ficar na ponta da cadeia: ele é canto fixo do perímetro e não recebe paralela.");
      const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/offset-polyline`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          method: constructionMethod, points,
          ...(fromMark ? { offset_from: fromMark }
            : perPoint ? { side: chain.side, offsets_m: offsetsList, offset_sigmas_m: sigmasList }
            : { offset_m: offset, side: chain.side, offset_sigma_m: num(chain.offsetSigma) }),
          end_mode: chain.endMode,
          anchor_start: corners[0], anchor_end: corners[corners.length - 1],
          utm_zone: topconPreview.project.utm_zone, hemisphere: topconPreview.project.hemisphere,
          sirgas2000_confirmed: pa2ConfirmedCrs,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string"
        ? payload.detail : "Não foi possível calcular a paralela.");
      updatePaChain(chain.id, { result: payload as PaChainResult }, true);
      if (!chain.insertedNames.length) void checkChainOverlap(chain, payload as PaChainResult);
      return payload as PaChainResult;
    } catch (error) {
      updatePaChain(chain.id, { error: error instanceof Error ? error.message : "Falha no cálculo da paralela." }, true);
      return null;
    } finally {
      setPaChainBusy("");
    }
  };
  // Depois de inserir os V, recalcula a paralela e troca só as coordenadas no perímetro:
  // nomes, códigos SIGEF, atributos do lado e fatores ficam como estão.
  const paInsertedDiffers = (chain: PaChain) => {
    const r = chain.result; if (!r || !chain.insertedNames.length) return false;
    return r.vertices.some((v, i) => { const b = topconBoundary.find((p) => p.name === chain.insertedNames[i]);
      return !b || Math.abs(Number(b.latitude) - Number(v.latitude)) > 1e-9 || Math.abs(Number(b.longitude) - Number(v.longitude)) > 1e-9; });
  };
  const updateInsertedPaChain = (chain: PaChain, result: PaChainResult, extra: Partial<PaChain> = {}): string => {
    if (result.vertices.length !== chain.insertedNames.length)
      return "O novo cálculo tem outro número de vértices: use \"Desfazer inserção\" e insira de novo.";
    for (let i = 0; i < result.vertices.length; i++) {
      const v = result.vertices[i], name = chain.insertedNames[i];
      const b = topconBoundary.find((p) => p.name === name);
      if (!b) return name + " não está mais no perímetro: use \"Desfazer inserção\" e insira de novo.";
      const wasOwn = name === v.support_point;
      if (Boolean(v.is_support_point) !== wasOwn)
        return "O afastamento de " + v.support_point + " passou de 0 para outro valor (ou o contrário): use \"Desfazer inserção\" e insira de novo.";
      const prevSupport = ((b.derived_calculation as { vertex?: { support_point?: string } } | null)?.vertex?.support_point);
      if (!wasOwn && prevSupport && prevSupport !== v.support_point)
        return "A ordem dos pontos da paralela mudou: use \"Desfazer inserção\" e insira de novo.";
    }
    const generatedAt = new Date().toISOString();
    const byName: Record<string, PaChainVertex> = Object.fromEntries(result.vertices.map((v, i) => [chain.insertedNames[i], v]));
    const adjustments = extra.offsetAdjustments ?? chain.offsetAdjustments;
    setTopconBoundary((old) => old.map((b) => {
      const v = byName[b.name];
      if (!v || v.is_support_point) return b;
      return { ...b,
        northing_m: v.northing_m, easting_m: v.easting_m, latitude: v.latitude, longitude: v.longitude,
        ellipsoidal_height_m: v.height_m,
        derived_physical_altitude_m: null, derived_physical_model: null, derived_physical_official: false,
        sigma_suggestion_e_m: v.sigma_e_m, sigma_suggestion_n_m: v.sigma_n_m, sigma_suggestion_h_m: v.sigma_h_m,
        sigma_n_m: v.sigma_n_m, sigma_e_m: v.sigma_e_m, sigma_hz_m: v.sigma_horizontal_m, sigma_u_m: v.sigma_h_m,
        sigma_lon_m: v.sigma_e_m, sigma_lat_m: v.sigma_n_m, sigma_h_m: v.sigma_h_m,
        derived_calculation: { ...result, vertices: undefined, vertex: v, chain_points: chain.points, generated_at: generatedAt,
          ...(adjustments?.length ? { offset_adjustments: adjustments } : {}) },
      } as TopconBoundaryPoint;
    }));
    resetInvalidations();
    if (verticalCalculated) autoVertical.current = true;
    updatePaChain(chain.id, { ...extra, result, error: "" }, true);
    return "";
  };
  // "Afastar este V da divisa" (tela de sobreposições): muda só o afastamento do ponto de apoio
  // desse V. Na paralela por ponto, Vₖ depende só de dₖ: os outros V não se movem.
  const paVertexInfo = (code: string) => {
    const b = topconBoundary.find((p) => p.sigef_vertex_code === code || p.name === code);
    const calc = b?.derived_calculation as { operation?: string; offsets_m?: number[] | null; offset_m?: number;
      chain_points?: string[]; vertex?: { support_point?: string; is_support_point?: boolean } } | null | undefined;
    if (!b || calc?.operation !== "OFFSET_POLYLINE" || calc.vertex?.is_support_point) return null;
    const chain = paChains.find((c) => c.insertedNames.includes(b.name));
    const support = calc.vertex?.support_point;
    const P = topconPreview?.points.find((q) => q.name === support);
    if (!chain || !support || !P || !Number.isFinite(P.latitude as number) || !Number.isFinite(P.longitude as number)) return null;
    const k = (calc.chain_points ?? []).indexOf(support);
    const d = Array.isArray(calc.offsets_m) && k >= 0 ? Number(calc.offsets_m[k]) : Number(calc.offset_m);
    if (!Number.isFinite(d) || d <= 0 || chain.offsetFrom) return null;
    // Todos os vértices da paralela (para o afastamento único): código no anel, apoio e afastamento atual.
    const members = chain.insertedNames.map((name) => {
      const mb = topconBoundary.find((p) => p.name === name);
      const mc = mb?.derived_calculation as { offsets_m?: number[] | null; offset_m?: number; chain_points?: string[];
        vertex?: { support_point?: string; is_support_point?: boolean } } | null | undefined;
      const sp = mc?.vertex?.support_point, Q = topconPreview?.points.find((q) => q.name === sp);
      if (!mb || !sp || !Q || !Number.isFinite(Q.latitude as number) || !Number.isFinite(Q.longitude as number)) return null;
      const kk = (mc?.chain_points ?? []).indexOf(sp);
      const dk = mc?.vertex?.is_support_point ? 0 : Array.isArray(mc?.offsets_m) && kk >= 0 ? Number(mc!.offsets_m![kk]) : Number(mc?.offset_m);
      return { code: String(mb.sigef_vertex_code || mb.name), d: Number.isFinite(dk) ? dk : 0,
        supportLL: [Q.longitude as number, Q.latitude as number] as [number, number] };
    });
    if (members.some((m) => !m)) return null;
    return { support, d, supportLL: [P.longitude as number, P.latitude as number] as [number, number],
      vertexLL: [Number(b.longitude), Number(b.latitude)] as [number, number],
      chainId: chain.id, members: members as Array<{ code: string; d: number; supportLL: [number, number] }> };
  };
  // Vizinha certificada (decisão do Plinio, 10/12/2026): o vértice desta parcela passa a ser o do
  // vizinho na própria peça (coordenada e código SIGEF dele), sem remedição; o original fica no histórico.
  const adoptCertifiedInPiece = (r: OverlapCorrection, adopted: Record<string, string>): string => {
    const rows = r.vertices.filter((v) => v.rule === "ADOTAR_VIZINHO");
    const missing = rows.filter((v) => !topconBoundary.some((b) => (b.sigef_vertex_code || b.name) === v.vertex || b.name === v.vertex));
    if (!rows.length) return "Nenhum vértice a adotar nesta correção.";
    if (missing.length) return "Vértice não encontrado na peça: " + missing.map((v) => v.vertex).join(", ") + ".";
    const used = new Set(topconBoundary.map((b) => b.sigef_vertex_code));
    for (const v of rows) {
      const code = (adopted[v.vertex] ?? "").trim().toUpperCase();
      if (!code) return "Informe o código do vértice vizinho para " + v.vertex + ".";
      if (used.has(code) && code !== v.vertex) return code + " já é usado por outro vértice desta peça.";
    }
    const projZone = topconPreview?.project.utm_zone;
    const at = new Date().toISOString();
    setTopconBoundary((old) => old.map((b) => {
      const v = rows.find((x) => (b.sigef_vertex_code || b.name) === x.vertex || b.name === x.vertex);
      if (!v) return b;
      const sameZone = projZone === r.utm_zone;
      return { ...b,
        latitude: v.proposed.latitude, longitude: v.proposed.longitude,
        easting_m: sameZone ? v.proposed.easting_m : b.easting_m, northing_m: sameZone ? v.proposed.northing_m : b.northing_m,
        sigef_vertex_code: (adopted[v.vertex] ?? "").trim().toUpperCase(),
        adopted_from_certified: { neighbor_code: (adopted[v.vertex] ?? "").trim().toUpperCase(), original_code: b.sigef_vertex_code,
          original: { latitude: b.latitude, longitude: b.longitude, easting_m: b.easting_m, northing_m: b.northing_m },
          displacement_m: v.displacement_m, tolerance_m: v.tolerance_m, at },
      } as TopconBoundaryPoint;
    }));
    // O plano deixa de mover esses vértices (a peça já tem a posição do vizinho).
    setAdjPlan((old) => { const moves = { ...old.moves }; for (const v of rows) delete moves[v.vertex];
      const adopted_codes = { ...old.adopted_codes }; for (const v of rows) delete adopted_codes[v.vertex];
      return { ...old, moves, adopted_codes }; });
    resetInvalidations();
    return rows.length + " vértice(s) adotado(s) na peça: " + rows.map((v) => v.vertex + " → " + (adopted[v.vertex] ?? "").trim().toUpperCase()
      + " (" + v.displacement_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 }) + " m)").join(", ")
      + ". Rode a análise de sobreposições de novo.";
  };
  // "Seguir a divisa certificada": aplica na peça o resultado do servidor. Vértices nossos viram os do
  // vizinho (código, coordenadas, σ, método e h do SIGEF), vértices do vizinho entram na divisa e os nossos
  // que ficam sobre ela saem. O plano de ajustes perde o que foi resolvido; o histórico fica em adopted_from_certified.
  const followCertifiedInPiece = (original: Array<Record<string, unknown>>, r: FollowCertifiedResult): string => {
    const idOf = (v: Record<string, unknown>) => String(v.sigef_vertex_code ?? v.name ?? "");
    const findB = (id: string) => topconBoundary.find((b) => (b.sigef_vertex_code || b.name) === id);
    const ids = original.map(idOf);
    const missing = ids.filter((id) => !findB(id));
    if (missing.length) return "Não foi possível aplicar: vértice fora da peça (" + missing.slice(0, 3).join(", ") + ").";
    const adoptMap = Object.fromEntries(r.adopt.map((a) => [a.vertex, a]));
    const insertMap = Object.fromEntries(r.insert.map((i) => [i.after, i.vertices]));
    const removeSet = new Set(r.remove);
    const at = new Date().toISOString();
    const used = new Set(topconBoundary.filter((b) => !ids.includes(b.sigef_vertex_code || b.name)).map((b) => b.sigef_vertex_code));
    const clash = [...r.adopt.map((a) => a.neighbor.code), ...r.insert.flatMap((i) => i.vertices.map((v) => v.code))].filter((c) => used.has(c));
    if (clash.length) return "Não foi possível aplicar: " + clash[0] + " já é usado por outro vértice da peça.";
    const certFields = (c: CertifiedVertex, base: TopconBoundaryPoint) => {
      const utm = lonLatToSirgasUtm(c.longitude, c.latitude);
      const sameZone = topconPreview?.project.utm_zone == null || topconPreview.project.utm_zone === utm.zone;
      const sl = c.sigma_lon_m, sa = c.sigma_lat_m;
      return { sigef_vertex_code: c.code, longitude: c.longitude, latitude: c.latitude,
        easting_m: sameZone ? utm.easting_m : base.easting_m, northing_m: sameZone ? utm.northing_m : base.northing_m,
        ellipsoidal_height_m: c.ellipsoidal_height_m ?? base.ellipsoidal_height_m,
        sigma_lon_m: sl, sigma_lat_m: sa, sigma_h_m: c.sigma_h_m, sigma_e_m: sl, sigma_n_m: sa, sigma_u_m: c.sigma_h_m,
        sigma_hz_m: sl != null && sa != null ? Math.hypot(sl, sa) : null, sigma_reference_confirmed: sl != null && sa != null,
        sigef_method: c.sigef_method ?? base.sigef_method, height_reference_confirmed: c.ellipsoidal_height_m != null || base.height_reference_confirmed,
        derived_physical_altitude_m: null, derived_physical_model: null, derived_physical_official: false };
    };
    const out: TopconBoundaryPoint[] = [];
    const keptInserts: Array<{ after: string; p: [number, number] }> = [];
    let lastAdopted: TopconBoundaryPoint | null = null;
    const noteRemoved = (code: string, lon: unknown, lat: unknown) => {
      if (!lastAdopted) return;
      const info = (lastAdopted as unknown as { adopted_from_certified: { replaced?: unknown[] } }).adopted_from_certified;
      info.replaced = [...(info.replaced ?? []), { code, longitude: lon, latitude: lat }];
    };
    const pushNew = (c: CertifiedVertex, template: TopconBoundaryPoint) => {
      const p = { ...template, ...certFields(c, template), name: c.code, derived_calculation: null,
        adopted_from_certified: { neighbor_code: c.code, original_code: null, inserted: true, at } } as unknown as TopconBoundaryPoint;
      out.push(p); lastAdopted = p;
    };
    for (const id of ids) {
      const b = findB(id)!;
      if (removeSet.has(id)) noteRemoved(id, b.longitude, b.latitude);
      else if (adoptMap[id]) {
        const a = adoptMap[id];
        // Já era do vizinho (ex.: colou de novo a lista para trazer os σ): mantém o histórico.
        const prev = (b as unknown as { adopted_from_certified?: { neighbor_code?: string } }).adopted_from_certified;
        const p = { ...b, ...certFields(a.neighbor, b), derived_calculation: null,
          adopted_from_certified: prev && prev.neighbor_code === a.neighbor.code ? { ...prev, refreshed_at: at }
            : { neighbor_code: a.neighbor.code, original_code: b.sigef_vertex_code,
              original: { latitude: b.latitude, longitude: b.longitude, easting_m: b.easting_m, northing_m: b.northing_m },
              displacement_m: a.distance_m, at } } as unknown as TopconBoundaryPoint;
        out.push(p); lastAdopted = p;
      } else out.push(b);
      const template = out[out.length - 1] ?? b;
      for (const c of insertMap[id] ?? []) pushNew(c, template);
      (adjPlan.inserts[id] ?? []).forEach((pt, k) => {
        const nid = "NOVO:" + id + ":" + k;
        const pos = adjPlan.moves[nid] ?? pt;
        const tpl = out[out.length - 1] ?? b;
        if (removeSet.has(nid)) noteRemoved(nid, pos[0], pos[1]);
        else if (adoptMap[nid]) pushNew(adoptMap[nid].neighbor, tpl);
        else keptInserts.push({ after: (out[out.length - 1]?.sigef_vertex_code || out[out.length - 1]?.name) ?? id, p: pos });
        for (const c of insertMap[nid] ?? []) pushNew(c, out[out.length - 1] ?? tpl);
      });
    }
    if (out.length < 3) return "Não foi possível aplicar: a parcela ficaria com menos de três vértices.";
    // Mantém o início e o sentido que a peça já tinha (a lista da ODS começa no vértice mais ao norte).
    const oldIdx = topconBoundary.map((b, i) => ids.includes(b.sigef_vertex_code || b.name) ? i : -1).filter((i) => i >= 0);
    const oldIds = oldIdx.map((i) => topconBoundary[i].sigef_vertex_code || topconBoundary[i].name);
    let seq = out;
    if (oldIds.length >= 2) {
      const p1 = ids.indexOf(oldIds[0]), p2 = ids.indexOf(oldIds[1]);
      if ((p2 - p1 + ids.length) % ids.length === ids.length - 1) seq = [...seq].reverse();
    }
    const first = topconBoundary[oldIdx[0]];
    const start = seq.findIndex((p) => p.name === first?.name);
    if (start > 0) seq = [...seq.slice(start), ...seq.slice(0, start)];
    setTopconBoundary((old) => {
      const keep = old.filter((b) => !ids.includes(b.sigef_vertex_code || b.name));
      const at0 = Math.min(oldIdx[0] ?? keep.length, keep.length);
      return [...keep.slice(0, at0), ...seq, ...keep.slice(at0)];
    });
    setAdjPlan((old) => {
      const gone = new Set([...r.adopt.map((a) => a.vertex), ...r.remove]);
      const moves = Object.fromEntries(Object.entries(old.moves).filter(([c]) => !gone.has(c) && !(c.startsWith("NOVO:") && ids.some((id) => c.startsWith("NOVO:" + id + ":")))));
      const inserts: Record<string, Array<[number, number]>> = Object.fromEntries(Object.entries(old.inserts).filter(([c]) => !ids.includes(c)));
      for (const k of keptInserts) inserts[k.after] = [...(inserts[k.after] ?? []), k.p];
      const adopted_codes = Object.fromEntries(Object.entries(old.adopted_codes).filter(([c]) => !gone.has(c)));
      return { moves, inserts, removed: old.removed.filter((c) => !gone.has(c)), adopted_codes };
    });
    resetInvalidations();
    followRefresh.current = true;
    const nIns = r.insert.reduce((a, i) => a + i.vertices.length, 0);
    return `Aplicado na peça: ${r.adopt.length} vértice(s) adotado(s)` + (nIns ? `, ${nIns} vértice(s) do vizinho incluído(s)` : "")
      + (r.remove.length ? `, ${r.remove.length} retirado(s)` : "")
      + ". A parcela foi remontada e a análise de sobreposições está sendo refeita sozinha; não precisa clicar em “Corrigir sobreposição”.";
  };
  const pullBackPaVertex = async (code: string, newOffset: number): Promise<string> => {
    const info = paVertexInfo(code);
    const b = topconBoundary.find((p) => p.sigef_vertex_code === code || p.name === code);
    const chain = b && paChains.find((c) => c.insertedNames.includes(b.name));
    if (!info || !chain) return "Este V não veio de uma paralela PA1 inserida nesta peça.";
    const fmt = (x: number) => x.toFixed(3);
    // PA1 = um afastamento único entre as linhas (MTGIR 3.3.1). Mudar só o apoio deste V deixaria a
    // linha com distâncias diferentes, o que não é paralela: a cadeia inteira passa a usar o novo valor
    // (pontos com afastamento 0 continuam sendo o próprio P).
    const before: Record<string, string> = chain.offsetPerPoint ? { ...(chain.offsets ?? {}) }
      : Object.fromEntries(chain.points.map((n) => [n, chain.offset]));
    const isZero = (x: string | undefined) => Number(String(x ?? "").replace(",", ".")) === 0 && String(x ?? "").trim() !== "";
    const offsets: Record<string, string> = Object.fromEntries(chain.points.map((n) => [n, isZero(before[n]) ? "0" : fmt(newOffset)]));
    const sigmas: Record<string, string> = chain.offsetPerPoint ? { ...(chain.offsetSigmas ?? {}) }
      : Object.fromEntries(chain.points.map((n) => [n, chain.offsetSigma]));
    const at = new Date().toISOString();
    const changed = chain.points.filter((n) => !isZero(before[n]) && Number(String(before[n]).replace(",", ".")) !== Number(fmt(newOffset)));
    const vOf = (n: string) => topconBoundary.find((p) => (p.derived_calculation as { vertex?: { support_point?: string } } | null)?.vertex?.support_point === n
      && chain.insertedNames.includes(p.name));
    const adjustments = [...(chain.offsetAdjustments ?? []), ...changed.map((n) => { const vb = vOf(n);
      return { point: n, from: Number(String(before[n]).replace(",", ".")), to: Number(fmt(newOffset)), at,
        reason: "Paralela inteira com afastamento único (V " + code + " fora da divisa vizinha)",
        vertex: vb ? (vb.sigef_vertex_code || vb.name) : n,
        v_from: vb ? { longitude: Number(vb.longitude), latitude: Number(vb.latitude) } : undefined }; })];
    const patched: PaChain = { ...chain, offsetPerPoint: true, offsets, offsetSigmas: sigmas, offsetAdjustments: adjustments };
    const result = await calculatePaChain(patched);
    if (!result) return "Não foi possível recalcular a paralela: veja o erro em Construção de vértices.";
    const err = updateInsertedPaChain(patched, result, { offsetPerPoint: true, offsets, offsetSigmas: sigmas, offsetAdjustments: adjustments });
    return err || ("Paralela recalculada com afastamento único de " + newOffset.toLocaleString("pt-BR", { maximumFractionDigits: 3 })
      + " m em todos os pontos (antes " + info.d.toLocaleString("pt-BR", { maximumFractionDigits: 3 })
      + " m em " + info.support + "). Todos os V da paralela andaram; rode a análise de sobreposições de novo.");
  };
  const insertPaChain = (chain: PaChain) => {
    const result = chain.result;
    if (!topconPreview || !result) return;
    if (!pa2ConfirmedCrs || result.vertices.some((v) => !Number.isFinite(v.latitude) || !Number.isFinite(v.longitude))) {
      updatePaChain(chain.id, { error: "Confirme SIRGAS2000 e recalcule antes de inserir os vértices." }, true);
      return;
    }
    const boundary = topconBoundary;
    const len = boundary.length;
    const idx = chain.points.map((n) => boundary.findIndex((p) => p.name === n));
    const inBoundary = len > 0 && idx.every((i) => i >= 0);
    const forward = inBoundary && idx.every((v, i) => i === 0 || (v - idx[i - 1] + len) % len === 1);
    const backward = inBoundary && idx.every((v, i) => i === 0 || (idx[i - 1] - v + len) % len === 1);
    const replace = chain.replace && (forward || backward);
    const anchorStart = Boolean(result.anchor_start), anchorEnd = Boolean(result.anchor_end);
    const innerIdx = idx.slice(anchorStart ? 1 : 0, anchorEnd ? idx.length - 1 : idx.length);
    const anchorAt = boundary.findIndex((p) => p.name === pa2InsertAfter);
    const ownPoints = result.vertices.filter((v) => v.is_support_point).map((v) => v.support_point);
    if (ownPoints.length && !replace) {
      updatePaChain(chain.id, { error: "Os pontos " + ownPoints.join(", ") + " entram como vértices (afastamento 0): a cadeia precisa estar em sequência no perímetro e com a opção de substituir os pontos marcada." }, true);
      return;
    }
    if (!replace && anchorAt < 0) {
      updatePaChain(chain.id, { error: chain.replace
        ? "Os pontos da cadeia não estão em sequência no perímetro. Escolha abaixo após qual vértice inserir os V."
        : "Escolha após qual vértice do perímetro inserir os V." }, true);
      return;
    }
    const prefix = (rtProfile?.incra_code ?? "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
    const used = new Set([...topconPreview.points.map((p) => p.name), ...boundary.map((p) => p.name),
      ...boundary.map((p) => p.sigef_vertex_code)]);
    // PT5/PT6 geram vértice tipo P (MTGIR Tabela 7); PA1/PA2, tipo V.
    const vType = result.vertex_type === "P" ? "P" : "V";
    const vMethod = result.method === "PT5" || result.method === "PT6" ? result.method : constructionMethod;
    const codeRe = new RegExp("^" + (prefix || "") + (prefix ? "-" : "") + vType + "-?(\\d+)$");
    let counter = 1 + Math.max(0, ...[...used].map((u) => Number(codeRe.exec(String(u ?? ""))?.[1] ?? 0)).filter(Number.isFinite));
    const nextName = () => {
      for (;;) {
        const candidate = prefix ? `${prefix}-${vType}-${String(counter).padStart(4, "0")}` : `${vType}${String(counter).padStart(3, "0")}`;
        counter++;
        if (!used.has(candidate)) { used.add(candidate); return candidate; }
      }
    };
    const generatedAt = new Date().toISOString();
    const template = (support: string) => boundary.find((p) => p.name === support) ?? boundary[Math.max(anchorAt, 0)];
    const vertices: TopconBoundaryPoint[] = result.vertices.map((v) => {
      const base = template(v.support_point);
      // Afastamento 0: o próprio P rastreado continua no perímetro, com seus dados de campo.
      if (v.is_support_point && base?.name === v.support_point) return base;
      const name = nextName();
      return {
        ...base, name, derived_physical_official: false,
        northing_m: v.northing_m, easting_m: v.easting_m,
        latitude: v.latitude, longitude: v.longitude,
        elevation_reported_m: null, ellipsoidal_height_reported_m: null,
        ellipsoidal_height_m: v.height_m,
        derived_physical_altitude_m: null, derived_physical_model: null,
        sigma_suggestion_e_m: v.sigma_e_m, sigma_suggestion_n_m: v.sigma_n_m, sigma_suggestion_h_m: v.sigma_h_m,
        derived_calculation: { ...result, vertices: undefined, vertex: v, chain_points: chain.points, generated_at: generatedAt },
        sigma_n_m: v.sigma_n_m, sigma_e_m: v.sigma_e_m, sigma_hz_m: v.sigma_horizontal_m, sigma_u_m: v.sigma_h_m,
        sigma_lon_m: v.sigma_e_m, sigma_lat_m: v.sigma_n_m, sigma_h_m: v.sigma_h_m,
        sigma_reference_confirmed: false,
        // h do V = média de h já confirmados em SIRGAS2000 dos apoios: herda a confirmação.
        height_reference_confirmed: (v.reference_points ?? []).length > 0 && (v.reference_points ?? []).every((r) =>
          Boolean(verticalConfirmed[r] || boundary.find((p) => p.name === r)?.height_reference_confirmed)),
        sigef_vertex_code: prefix ? name : "", sigef_method: vMethod,
        boundary_type: base?.boundary_type ?? "", confrontant: base?.confrontant ?? "",
        confrontant_cns: base?.confrontant_cns ?? "", confrontant_registration: base?.confrontant_registration ?? "",
        point_role: "BOUNDARY",
      } as TopconBoundaryPoint;
    });
    let next: TopconBoundaryPoint[];
    if (replace) {
      const ordered = forward ? vertices : [...vertices].reverse();
      const start = forward ? innerIdx[0] : innerIdx[innerIdx.length - 1];
      const n = innerIdx.length;
      if (start + n <= len) next = [...boundary.slice(0, start), ...ordered, ...boundary.slice(start + n)];
      else {
        const rotated = [...boundary.slice(start), ...boundary.slice(0, start)];
        next = [...ordered, ...rotated.slice(n)];
      }
    } else {
      next = [...boundary.slice(0, anchorAt + 1), ...vertices, ...boundary.slice(anchorAt + 1)];
    }
    // Os P de afastamento 0 entram em insertedNames (alinhados à sequência dos vértices) e em removed
    // (para o desfazer devolver a ordem original); não contam como substituídos.
    const removedPoints = replace ? boundary.filter((_, i) => innerIdx.includes(i)) : [];
    const newVertices = vertices.filter((v) => !ownPoints.includes(v.name));
    setTopconBoundary(next);
    resetInvalidations();
    if (verticalCalculated) autoVertical.current = true;
    updatePaChain(chain.id, { insertedNames: vertices.map((v) => v.name), removed: removedPoints, error: "" }, true);
    setPa2Error("");
    setSavedPieceNotice(newVertices.length + " vértice(s) V inseridos " + (replace
      ? "no lugar dos pontos " + removedPoints.map((p) => p.name).join(", ")
        + (anchorStart || anchorEnd ? "; " + [result.anchor_start, result.anchor_end].filter(Boolean).join(" e ") + " seguem como cantos fixos" : "")
      : "após " + pa2InsertAfter)
      + (ownPoints.length ? "; " + ownPoints.join(", ") + " seguem como vértices (afastamento 0)" : "")
      + ". Confira identificação, h e sigmas na tabela antes de exportar.");
  };
  const addProvisionalPa2 = () => {
    if (!topconPreview || !pa2Result || !Number.isFinite(pa2Result.latitude)
        || !Number.isFinite(pa2Result.longitude)) {
      setPa2Error("Confirme SIRGAS2000 e recalcule antes de inserir o vértice.");
      return;
    }
    const at = topconBoundary.findIndex((p) => p.name === pa2InsertAfter);
    if (at < 0) { setPa2Error("Selecione o segmento de limite onde inserir V."); return; }
    const previous = topconBoundary[at];
    if (constructionMethod === "PT8" && !pt8PointConfirmed) {
      setPa2Error("PT8 requer caracterização do ponto tipo P em campo antes da inserção.");
      return;
    }
    const used = new Set([...topconPreview.points.map((p) => p.name),
      ...topconBoundary.map((p) => p.name)]);
    let suffix = 1;
    const prefix = constructionMethod === "PT8" ? "P" : "V";
    while (used.has(`${prefix}${String(suffix).padStart(3, "0")}`)) suffix++;
    const name = `${prefix}${String(suffix).padStart(3, "0")}`;
    const newVertex: TopconBoundaryPoint = {
      ...previous, name, derived_physical_official: false,
      northing_m: pa2Result.northing_m, easting_m: pa2Result.easting_m,
      latitude: pa2Result.latitude, longitude: pa2Result.longitude,
      elevation_reported_m: null, ellipsoidal_height_reported_m: null,
      derived_physical_altitude_m: pa2Result.physical_altitude_m ?? null,
      derived_physical_model: pa2Result.physical_altitude_type ?? null,
      sigma_suggestion_e_m: pa2Result.sigma_e_m,
      sigma_suggestion_n_m: pa2Result.sigma_n_m,
      sigma_suggestion_h_m: pa2Result.sigma_h_m,
      derived_calculation: { ...pa2Result, generated_at: new Date().toISOString() },
      ...(pa2Result.operation === "OFFSET_LINES_INTERSECTION" ? {
        // SGL + h média dos vértices de referência (MTGIR 3.8 b e 3.3.2).
        ellipsoidal_height_m: pa2Result.height_m, sigma_n_m: pa2Result.sigma_n_m, sigma_e_m: pa2Result.sigma_e_m,
        sigma_hz_m: pa2Result.sigma_horizontal_m ?? null, sigma_u_m: pa2Result.sigma_h_m,
        sigma_lon_m: pa2Result.sigma_e_m, sigma_lat_m: pa2Result.sigma_n_m, sigma_h_m: pa2Result.sigma_h_m,
      } : {
        ellipsoidal_height_m: null, sigma_n_m: null, sigma_e_m: null,
        sigma_hz_m: null, sigma_u_m: null,
        sigma_lon_m: null, sigma_lat_m: null, sigma_h_m: null,
      }),
      sigma_reference_confirmed: false,
      height_reference_confirmed: false,
      sigef_vertex_code: "", sigef_method: constructionMethod, boundary_type: previous.boundary_type,
      confrontant: previous.confrontant, confrontant_cns: previous.confrontant_cns,
      confrontant_registration: previous.confrontant_registration,
      point_role: "BOUNDARY",
    };
    setTopconBoundary((old) => [...old.slice(0, at + 1), newVertex, ...old.slice(at + 1)]);
    setTopconReview(null); setSigefParcelReview(null); setSigefValidatedSignature("");
    setPa2Result(null); setPa2Witnesses([]); setPa2InsertAfter(name);
    setPa2Error("Ponto provisório inserido: confira identificação, método, h e sigmas antes de exportar.");
  };
  const updateBoundaryPoint = (index: number, patch: Partial<TopconBoundaryPoint>) => {
    setTopconReview(null);
    setSigefParcelReview(null);
    setSigefValidatedSignature("");
    // Mudanças cadastrais, métodos e sigmas não invalidam conversão altimétrica.
    // Somente coordenada, altura ou confirmação do referencial obrigam recalcular.
    if (["latitude", "longitude", "ellipsoidal_height_m", "height_reference_confirmed"]
      .some((field) => field in patch)) {
      setVerticalCalculated(null);
      setPa2Result(null);
    }
    if (["sigma_lon_m", "sigma_lat_m", "sigma_h_m"].some(key => key in patch) &&
        !patch.sigma_reference_confirmed) {
      patch.sigma_reference_confirmed = false;
    }
    setTopconBoundary((current) => current.map((point, i) =>
      i === index ? { ...point, ...patch } : point));
  };
  const moveBoundaryPoint = (index: number, offset: number) => {
    setTopconReview(null);
    setSigefParcelReview(null);
    setSigefValidatedSignature("");
    setTopconBoundary((current) => {
      const dest = index + offset;
      if (dest < 0 || dest >= current.length) return current;
      const next = [...current];
      [next[index], next[dest]] = [next[dest], next[index]];
      return next;
    });
  };
  const useVectorSigmaEstimates = () => {
    if (!topconPreview) return;
    const estimates: Record<string, NonNullable<TopconPoint["sigma_vector_estimate"]>> = {};
    for (const p of topconPreview.points)
      if (p.sigma_n_m == null && p.sigma_vector_estimate) estimates[p.name] = p.sigma_vector_estimate;
    if (!Object.keys(estimates).length) return;
    setTopconReview(null); setSigefParcelReview(null); setSigefValidatedSignature("");
    setTopconPreview(old => old && ({...old, points: old.points.map(p => {
      const est = estimates[p.name];
      return est ? {...p, sigma_n_m: est.sigma_lat_m, sigma_e_m: est.sigma_lon_m,
        sigma_hz_m: est.sigma_lat_m, sigma_u_m: est.sigma_h_m, sigma_source: "VETOR_RMS_CONFIRMADO_RT"} : p;
    })}));
    setTopconBoundary(current => current.map(p => {
      const est = estimates[p.name];
      return est && p.sigma_lat_m == null ? {...p, sigma_lat_m: est.sigma_lat_m, sigma_lon_m: est.sigma_lon_m,
        sigma_h_m: est.sigma_h_m, sigma_reference_confirmed: false} : p;
    }));
  };
  const [autoPolygonNotice, setAutoPolygonNotice] = useState("");
  // Ponto do relatório entrando no perímetro (mesmos campos do "Incluir").
  const boundaryEntryFrom = (p: NonNullable<typeof topconPreview>["points"][number]): TopconBoundaryPoint => ({
    ...p, point_role: "BOUNDARY" as const, sigef_vertex_code: "", parcel_number: "1",
    parcel_name: data.title || "Parcela 1",
    ellipsoidal_height_m: p.ellipsoidal_height_reported_m ?? null,
    sigma_lon_m: p.sigma_e_m ?? null, sigma_lat_m: p.sigma_n_m ?? null,
    sigma_h_m: p.sigma_u_m ?? null, sigma_reference_confirmed: false,
    height_reference_confirmed: false, confrontant_cns: "",
    confrontant_registration: "", sigef_method: "",
    boundary_type: "", confrontant: "",
  } as TopconBoundaryPoint);
  // Pontos P trocados por V calculados (PA1/PA2): saem do perímetro e ficam como base de cálculo.
  // (Map é o ícone do lucide neste arquivo; por isso Record.)
  const replacedByVRecord: Record<string, string[]> = {};
  for (const chain of paChains) {
    if (!chain.insertedNames.length) continue;
    for (const removed of chain.removed ?? []) {
      if (chain.insertedNames.includes(removed.name)) continue; // P de afastamento 0: continua como vértice
      replacedByVRecord[removed.name] = chain.insertedNames;
    }
  }
  const replacedByV = { has: (name: string) => name in replacedByVRecord, size: Object.keys(replacedByVRecord).length,
    keys: () => Object.keys(replacedByVRecord) };
  const buildAutoPolygon = () => {
    if (!topconPreview) return;
    // Usa todos os pontos medidos do limite (não as bases) e os V já calculados.
    const missing = topconPreview.points.filter(p => p.point_role !== "CONTROL"
      && !replacedByV.has(p.name) && !topconBoundary.some(b => b.name === p.name));
    const candidates = [...topconBoundary, ...missing.map(boundaryEntryFrom)];
    const pts = candidates.filter(p => Number.isFinite(p.latitude) && Number.isFinite(p.longitude))
      .map(p => ({ name: p.name, latitude: p.latitude as number, longitude: p.longitude as number }));
    if (pts.length < 3) { setAutoPolygonNotice("São necessários ao menos 3 pontos com coordenadas."); return; }
    const { order, warnings } = autoPolygon(pts);
    setTopconReview(null); setSigefParcelReview(null); setSigefValidatedSignature("");
    setTopconBoundary([...candidates].sort((a, b) => {
      const ia = order.indexOf(a.name), ib = order.indexOf(b.name);
      return (ia < 0 ? 1e9 : ia) - (ib < 0 ? 1e9 : ib);
    }));
    setAutoPolygonNotice([`Poligonal montada com ${candidates.length} vértices: começa em ${order[0]} (mais ao norte) e segue em sentido horário.`
      + (missing.length ? ` ${missing.length} ponto(s) do relatório foram incluídos.` : "")
      + " Confira no mapa e ajuste com as setas se preciso.", ...warnings].join(" "));
  };
  const copyReportNames = () => {
    const used = new Set(topconBoundary.map(p => p.sigef_vertex_code.trim().toUpperCase()).filter(Boolean));
    let copied = 0, skipped = 0, offPattern = 0;
    setSigefValidatedSignature(""); setSigefParcelReview(null);
    const next = topconBoundary.map(p => {
      if (p.sigef_vertex_code.trim()) return p;
      const code = p.name.trim().toUpperCase().replace(/[\s_]+/g, "-");
      // Só nomes no padrão SIGEF (credenciamento-tipo-número, ex.: EQGV-M-0299, CPBR-P-055); V001 não vira código.
      // O número pode ter qualquer quantidade de dígitos (NTGIR 3.3; mesma regra do servidor).
      if (!/^[A-Z0-9]{3,4}-[MPV]-\d{1,6}$/.test(code)) { offPattern++; return p; }
      if (used.has(code)) { skipped++; return p; }
      used.add(code); copied++;
      return { ...p, sigef_vertex_code: code };
    });
    setTopconBoundary(next);
    setAutoPolygonNotice(`${copied} código(s) SIGEF copiados dos nomes do relatório`
      + (skipped ? `; ${skipped} ficaram vazios porque o nome já é usado em outro vértice` : "")
      + (offPattern ? `; ${offPattern} ficaram vazios porque o nome não está no padrão SIGEF (ex.: EQGV-V-0001)` : "")
      + ". Códigos já preenchidos não foram alterados.");
  };
  const [sigmaImportFeedback, setSigmaImportFeedback] = useState("");
  const importAdjustedSigmas = async (file: File) => {
    setSigmaImportFeedback("");
    try {
      if (file.size > 1024 * 1024) throw new Error("O arquivo não pode exceder 1 MB.");
      const lines = (await file.text()).replace(/^\uFEFF/, "").split(/\r?\n/)
        .map(v => v.trim()).filter(v => v && !v.startsWith("#"));
      if (lines.length < 2) throw new Error("Use CSV com cabeçalho e pelo menos um ponto ajustado.");
      const delim = lines[0].includes(";") ? ";" : lines[0].includes("\t") ? "\t" : ",";
      const fields = (s: string) => s.split(delim).map(v => v.trim().replace(/^"|"$/g,""));
      const normalize = (s: string) => s.toUpperCase().normalize("NFD")
        .replace(/[\u0300-\u036f]/g,"").replace(/[^A-Z0-9]/g,"");
      const header = fields(lines[0]).map(normalize);
      const col = (aliases: string[]) => header.findIndex(x => aliases.includes(x));
      const idCol = col(["ID","PONTO","VERTICE","CODIGO","NAME"]);
      const eCol = col(["SIGMAE","SIGMAEM","SIGMAESTE","SIGMALONGITUDE","SIGMALON"]);
      const nCol = col(["SIGMAN","SIGMANM","SIGMANORTE","SIGMALATITUDE","SIGMALAT"]);
      const hCol = col(["SIGMAH","SIGMAHM","SIGMAALTURA"]);
      if ([idCol,eCol,nCol].some(i => i < 0)) throw new Error(
        "Cabeçalho esperado: ID;SIGMA_E;SIGMA_N;SIGMA_H (metros). " +
        "Utilize as precisões dos pontos ajustados, não RMS das linhas de base.");
      const parseValue = (text: string, label: string) => {
        const value = Number(text.replace(",","."));
        if (!text || !Number.isFinite(value) || value < 0 || value > 100)
          throw new Error("Valor de precisão inválido em "+label);
        return value;
      };
      const lookup = new globalThis.Map<string, TopconBoundaryPoint>();
      for(const p of topconBoundary) {
        lookup.set(normalize(p.name),p);
        if(p.sigef_vertex_code)lookup.set(normalize(p.sigef_vertex_code),p);
      }
      const changes = new globalThis.Map<string,{e:number;n:number;h:number|null}>();
      for(const line of lines.slice(1)){
        const cells=fields(line), id=cells[idCol] || "";
        const point=lookup.get(normalize(id));
        if(!point)throw new Error("Ponto não encontrado na peça: "+id);
        if(changes.has(point.name))throw new Error("Ponto duplicado no arquivo: "+id);
        changes.set(point.name,{
          e:parseValue(cells[eCol] || "",id+" σE"),
          n:parseValue(cells[nCol] || "",id+" σN"),
          h:hCol>=0 && cells[hCol] ? parseValue(cells[hCol],id+" σh") : null,
        });
      }
      const unmatched=topconBoundary.filter(p=>!changes.has(p.name));
      if(unmatched.length)throw new Error("Arquivo incompleto: faltam "+unmatched
        .map(p=>p.sigef_vertex_code||p.name).join(", ")+". Nada foi alterado.");
      setTopconBoundary(old=>old.map(p=>{
        const row=changes.get(p.name);
        if(!row)return p;
        return {...p,sigma_lon_m:row.e,sigma_lat_m:row.n,
          sigma_h_m:row.h??p.sigma_h_m,sigma_reference_confirmed:false};
      }));
      setTopconReview(null);setSigefParcelReview(null);setSigefValidatedSignature("");
      setSigmaImportFeedback(changes.size+" precisões individuais importadas de "+file.name+
        ". Confira a origem do processamento e use 'Atualizar precisões disponíveis'.");
    } catch(error) {
      setSigmaImportFeedback("Importação não concluída: "+
        (error instanceof Error?error.message:"arquivo inválido"));
    }
  };
  const validateTopconBoundary = async () => {
    setTopconReviewBusy(true);
    setTopconReviewFeedback({ status:"info", message:"Conferindo os marcos GNSS, os sigmas e as parcelas TOPCON..." });
    setTopconError("");
    setTopconReview(null);
    setSigefParcelReview(null);
    setSigefValidatedSignature("");
    try {
      if(pb1Draft.length){if(pb1Closure.valid){await processPb1Partial(true);return;}throw new Error("Existe um traçado PB1. Conclua-o antes de substituir a parcela.");}
      if(ps4Draft.length){if(ps4Ready){adoptPs4WorkingParcel();return;}throw new Error("Existe um traçado PS4. Conclua-o antes de substituir a parcela.");}
      const parcels = groupTopconParcels(topconBoundary,data.title);
      if (!parcels.length) throw new Error("Nenhuma parcela TOPCON válida foi formada. Confira os marcos de limite, sua ordem e a identificação de parcela.");
      // A pré-validação geométrica não exige edição manual de sigmas.
      // A ODS segue sujeita às verificações completas do serviço específico.
      const reviews: Array<{ number: string; name: string; review: TopconReview }> = [];
      for (const parcel of parcels) {
        const response = await fetch(`${getApiUrl()}/technical-pieces/topcon/perimeter-review`, {
          method: "POST", credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ points: parcel.vertices }),
        });
        const result = await response.json().catch(() => null);
        if (!response.ok) throw new Error(
          typeof result?.detail === "string" ? result.detail : `Falha ao validar parcela ${parcel.number}.`);
        reviews.push({ number: parcel.number, name: parcel.name, review: result as TopconReview });
      }
      const errors = reviews.flatMap(({ number, review }) => review.errors.map((msg) => `Parcela ${number}: ${msg}`));
      const warnings = reviews.flatMap(({ number, review }) => review.warnings.map((msg) => `Parcela ${number}: ${msg}`));
      const ready = errors.length === 0 && reviews.every(({ review }) =>
        (review.ready_for_geometry ?? review.ready_for_ods) && review.geometry);
      setTopconReviewFeedback({
        status: ready ? "success" : "error",
        message: ready
          ? "Geometria TOPCON conferida. Sigmas individuais continuam facultativos nesta etapa; ODS exige verificação separada. Não inclui os V PS4."
          : "Pré-validação TOPCON executada com " + errors.length + " pendência(s). Leia os detalhes abaixo.",
      });
      setTopconReview({
        ready_for_geometry: Boolean(ready),
        ready_for_ods: Boolean(ready && reviews.every(({review})=>review.ready_for_ods)),
        missing_sigmas: reviews.flatMap(({review})=>review.missing_sigmas??[]),
        errors, warnings,
        vertex_count: topconBoundary.length,
        area_ha: reviews.reduce((total, { review }) => total + (review.area_ha ?? 0), 0),
        perimeter_m: reviews.reduce((total, { review }) => total + (review.perimeter_m ?? 0), 0),
        geometry: ready ? reviews[0].review.geometry : null,
        parcel_geometries: ready ? reviews.map(({ number, name, review }) => ({
          number, name, geometry: review.geometry as Record<string, unknown>,
        })) : [],
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Falha na revisão do perímetro.";
      setTopconError(message);
      setTopconReviewFeedback({status:"error",message});
    } finally {
      setTopconReviewBusy(false);
    }
  };
  const importTopcon = async (file: File) => {
    setTopconError("");
    setSigmaImportFeedback("");
    setFloatingFeedback(null);
    setActionFeedback("");
    setActionError("");
    setSavedPieceNotice("");
    setTopconLoading(true);
    try {
      const payload = new FormData();
      payload.append("file", file);
      const response = await trackedFetch(`${getApiUrl()}/technical-pieces/import-topcon`, {
        method: "POST", credentials: "include", body: payload,
      }, "Enviando o relatório Topcon");
      const result = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(typeof result?.detail === "string"
          ? result.detail : "Relatório TOPCON não pôde ser interpretado.");
      }
      const preview = result as TopconPreview;
    setPa2Mode(false); setConstructionSkipped(false);setConstructionRequested(false);
    setPa2Result(null); setPa2Witnesses([]); setMapHint(null);
    setPa2InsertAfter(""); setPa2ConfirmedCrs(false);
    setTopconBoundary([]);
    setPs4Draft([]);
    setPb1Draft([]);setPb1ClosureConfirmed(false);setPb1ConfirmedSignature("");
    setPb1Candidate(null);
    setPs4Armed(false);
    setPs4OrthoReport({scene_id:"",reference:"",rms_m:null,reviewed_by_rt:false});
    setOfficialOverlap(undefined);
    setPs4Quality(undefined);
    setPs4QualitySource("");
    setPs4Start("");
    setPs4ClosureConfirmed(false);
    setPs4ConfirmedSignature("");
    setPs4Candidate(null);
    setTopconReview(null);
    setVerticalFactors({});
    setVerticalFactorUncertainty({});
    setVerticalConfirmed({});
    setVerticalCalculated(null);
    setSigefParcelReview(null);
    setSigefValidatedSignature("");
      setPs1Points([]);
      setPs1Notice("");
      // Novo levantamento: nada do relatório anterior é preservado
      // (pontos, parcela M–V, V construídos, PB1/PS4/PA e revisões).
      setPb1Partial(null); setPb1OdsAudit(null); setPb1Start("");
      setPb1Source({sheet:"",product:"",accuracy_reference:"",vertical_datum:""});
      setPb1Review({category:"",position_reference:"",inaccessible_reason:"",rt_reviewed:false});
      setPs4ApprovalConfirmed(false); setPt8PointConfirmed(false);
      setPaLines([{...emptyPaLine},{...emptyPaLine}]);
      setPaChains([]); setActiveChainId("");
      onResetTopconWork?.();
      setTopconPreview(preview);
      const candidates=preview.points.filter(p=>p.point_role!=="CONTROL");
      const complete=candidates.filter(p=>[p.sigma_n_m,p.sigma_e_m,p.sigma_u_m].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)).length;
      setWorkflowNotice(`${preview.point_count} pontos importados · ${complete}/${candidates.length} pontos GNSS com os três sigmas individuais. Selecione os vértices do divisor na próxima etapa.`);
    } catch (error) {
      setTopconError(error instanceof Error ? error.message : "Falha ao ler relatório TOPCON.");
    } finally {
      setTopconLoading(false);
    }
  };
  const downloadPb1Report=async()=>{
    setActionBusy(true);setActionError("");
    try{
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await trackedFetch(getApiUrl()+"/technical-pieces/"+id+"/pb1/report.pdf",{credentials:"include",cache:"no-store"},"Baixando o relatório PB1");
      if(!res.ok){const body=await res.json();throw new Error(typeof body.detail==="string"?body.detail:"Relatório PB1 indisponível.");}
      const blob=await res.blob();const url=URL.createObjectURL(blob);
      const link=document.createElement("a");link.href=url;link.download="RELATORIO_TECNICO_PB1.pdf";link.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),30000);
      setSavedPieceNotice("Relatório técnico preliminar PB1 gerado.");
    }catch(e){setActionError(e instanceof Error?e.message:"Falha no relatório PB1.");}
    finally{setActionBusy(false);}
  };
  const hasPaChainVertices=topconBoundary.some(p=>(p.derived_calculation as {operation?:string}|null|undefined)?.operation==="OFFSET_POLYLINE");
  const downloadPaReport=async()=>{
    setActionBusy(true);setActionError("");
    try{
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await trackedFetch(getApiUrl()+"/technical-pieces/"+id+"/pa/report.pdf",{credentials:"include",cache:"no-store"},"Gerando o relatório de cálculo PA1");
      if(!res.ok){const body=await res.json().catch(()=>null);throw new Error(typeof body?.detail==="string"?body.detail:"Relatório de cálculo PA1 indisponível.");}
      const blob=await res.blob();
      downloadBlob(blob,`RELATORIO-CALCULO-PA1-${fileSlug(data.title)}.pdf`);
      setSavedPieceNotice("Relatório técnico de cálculo PA1 gerado.");
    }catch(e){setActionError(e instanceof Error?e.message:"Falha no relatório de cálculo PA1.");}
    finally{setActionBusy(false);}
  };
  // Memória de cálculo PT5/PT6 (irradiação / interseção linear), mesmo layout da PA1.
  const hasPtVertices=topconBoundary.some(p=>["RADIATION","LINEAR_INTERSECTION"].includes(String((p.derived_calculation as {operation?:string}|null|undefined)?.operation??"")));
  const downloadPtReport=async()=>{
    setActionBusy(true);setActionError("");
    try{
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const res=await trackedFetch(getApiUrl()+"/technical-pieces/"+id+"/pt/report.pdf",{credentials:"include",cache:"no-store"},"Gerando a memória de cálculo PT5/PT6");
      if(!res.ok){const body=await res.json().catch(()=>null);throw new Error(typeof body?.detail==="string"?body.detail:"Memória de cálculo PT5/PT6 indisponível.");}
      const blob=await res.blob();
      downloadBlob(blob,`MEMORIA-CALCULO-PT5-PT6-${fileSlug(data.title)}.pdf`);
      setSavedPieceNotice("Memória de cálculo PT5/PT6 gerada.");
    }catch(e){setActionError(e instanceof Error?e.message:"Falha na memória de cálculo PT5/PT6.");}
    finally{setActionBusy(false);}
  };
  // Relatório de campo (pedido do Plinio, 10/12/2026): todos os vértices alterados na sobreposição.
  const hasFieldChanges=!planIsEmpty(adjPlan)||topconBoundary.some(b=>{
    const calc=b.derived_calculation as {offset_adjustments?:unknown[]}|null|undefined;
    return !!(b as {adopted_from_certified?:unknown}).adopted_from_certified||(Array.isArray(calc?.offset_adjustments)&&calc!.offset_adjustments.length>0);
  });
  const [fieldReportMsg,setFieldReportMsg]=useState<{ok:boolean;text:string}|null>(null);
  const downloadFieldReport=async(format:"pdf"|"csv")=>{
    setActionBusy(true);setActionError("");setFieldReportMsg(null);
    try{
      const parcels=parcelsForOds();
      const id=await onSavePiece(editableMemorial.trim(),draftForSave());
      const support_points=Object.fromEntries((topconPreview?.points??[])
        .filter(q=>Number.isFinite(q.latitude as number)&&Number.isFinite(q.longitude as number))
        .map(q=>[q.name,{latitude:q.latitude,longitude:q.longitude}]));
      const res=await trackedFetch(getApiUrl()+"/technical-pieces/"+id+"/field-report",{method:"POST",credentials:"include",cache:"no-store",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({parcels,plan:planIsEmpty(adjPlan)?null:adjPlan,support_points,format,
          plan_ready:planIsEmpty(adjPlan)?null:(planCheckCurrent()?planCheck!.ready:null)})},"Gerando o relatório de campo");
      if(!res.ok){const body=await res.json().catch(()=>null);throw new Error(typeof body?.detail==="string"?body.detail:"Relatório de campo indisponível.");}
      const n=res.headers.get("X-Field-Changes");
      downloadBlob(await res.blob(),format==="csv"?`PONTOS-CAMPO-${fileSlug(data.title)}.csv`:`RELATORIO-CAMPO-${fileSlug(data.title)}.pdf`);
      setFieldReportMsg({ok:true,text:(format==="csv"?"Pontos para o coletor baixados":"Relatório de campo baixado")+(n?` (${n} vértice(s) alterado(s)).`:".")});
    }catch(e){setFieldReportMsg({ok:false,text:e instanceof Error?e.message:"Falha no relatório de campo."});}
    finally{setActionBusy(false);}
  };
  const fieldReportButtons=()=>hasFieldChanges&&<div style={{display:"flex",flexWrap:"wrap",gap:8,alignItems:"center"}}>
    <button type="button" disabled={actionBusy} onClick={()=>void downloadFieldReport("pdf")}>
      <FileText size={17}/> Relatório de campo: vértices alterados (PDF)</button>
    <button type="button" disabled={actionBusy} onClick={()=>void downloadFieldReport("csv")}>
      <Download size={17}/> Pontos para o coletor (CSV)</button>
    {fieldReportMsg&&<small role={fieldReportMsg.ok?"status":"alert"} style={{color:fieldReportMsg.ok?"#1d6b4f":"#8d4437",fontWeight:600}}>{fieldReportMsg.text}</small>}
  </div>;
  const adoptPb1WorkingParcel=async(finish=false,processed:typeof pb1Partial=pb1Partial)=>{
    setTopconError("");setWorkflowNotice("");
    try{
      if(!(finish?pb1Closure.valid:pb1Ready)||!pb1Closure.geometry||!pb1Dtm)
        throw new Error("Feche o perímetro PB1 e vincule o MDT numérico.");
      if(new Set(topconBoundary.map(p=>p.parcel_number)).size!==1)
        throw new Error("Trabalhe em uma única parcela de cada vez.");

      const initial=topconBoundary[pb1StartIndex];
      if(!initial||initial.longitude===null||initial.latitude===null)
        throw new Error("Marco inicial PB1 inválido.");
      const zone=lonLatToSirgasUtm(initial.longitude,initial.latitude);
      const newVertices:TopconBoundaryPoint[]=pb1Draft.map(v=>{
        const utm=lonLatToSirgasUtm(v.longitude,v.latitude);
        if(utm.zone!==zone.zone||utm.hemisphere!==zone.hemisphere)
          throw new Error("Vértice PB1 em zona UTM diferente: "+v.name);
        const r=processed?.points.find(p=>p.vertex_id===v.name && Math.abs(p.latitude-v.latitude)<=5.1e-10 && Math.abs(p.longitude-v.longitude)<=5.1e-10);
        return {
          ...initial,name:v.name,derived_physical_official:false,sigef_vertex_code:v.sigef_vertex_code?.trim().toUpperCase()||v.name,point_role:"BOUNDARY" as const,
          longitude:v.longitude,latitude:v.latitude,
          easting_m:utm.easting_m,northing_m:utm.northing_m,
          elevation_reported_m:null,ellipsoidal_height_reported_m:null,ellipsoidal_height_m:r?.h_ellipsoidal_m??null,
          sigma_e_m:null,sigma_n_m:null,sigma_u_m:null,sigma_hz_m:null,
          sigma_lon_m:processed?.sigma_origin==="DECLARED"?r?.sigma_e_m??null:null,sigma_lat_m:processed?.sigma_origin==="DECLARED"?r?.sigma_n_m??null:null,sigma_h_m:processed?.sigma_origin==="DECLARED"?r?.sigma_h_m??null:null,
          sigma_reference_confirmed:false,height_reference_confirmed:false,
          sigma_suggestion_e_m:r?.sigma_e_m??null,sigma_suggestion_n_m:r?.sigma_n_m??null,sigma_suggestion_h_m:r?.sigma_h_m??null,
          derived_physical_altitude_m:r?.status==="LOCAL_ESTIMATE_UNVALIDATED"?r.normal_height_m??null:r?.h_ellipsoidal_m!=null&&pb1Source.vertical_kind==="NORMAL"?r.source_value_m:null,derived_physical_model:r?.status==="LOCAL_ESTIMATE_UNVALIDATED"?(r.normal_height_m!=null?"HN":null):r?.h_ellipsoidal_m!=null&&pb1Source.vertical_kind==="NORMAL"?"HN":null,
          sigef_method:"PB1",boundary_type:initial.boundary_type||"LN1",boundary_detail:initial.boundary_type?initial.boundary_detail:"",
          derived_calculation:{
            method:"PB1",status:"PRELIMINAR",accuracy_verified:false,
            official_sheet:pb1Source.sheet,product:pb1Source.product,
            accuracy_document:pb1Source.accuracy_reference,
            raster_sha256:v.raster_sha256,dtm_sha256:pb1Dtm?.sha256??null,
            source_elevation_m:r?.source_value_m??v.source_elevation_m,
            preliminary_h_m:r?.h_ellipsoidal_m??null,
            source_vertical_datum:pb1Source.vertical_datum||"NAO_VERIFICADO",
            altitude_source:r?.status==="LOCAL_ESTIMATE_UNVALIDATED"?"MDT_AJUSTE_LOCAL_EXPLORATORIO":r?.h_ellipsoidal_m!=null?"MDT_CONVERSAO_PRELIMINAR":"MDT_ORIGINAL_NAO_CONVERTIDO",
            note:"Valores preliminares; precisão e referencial sujeitos à revisão. PB1 não liberado à ODS.",
          },
        };
      });
      const codes=[...topconBoundary.map(p=>p.sigef_vertex_code||p.name),...newVertices.map(p=>p.sigef_vertex_code||p.name)].map(c=>c.trim().toUpperCase());
      if(new Set(codes).size!==codes.length)throw new Error("Existem códigos SIGEF duplicados. Corrija a numeração sem alterar os IDs IBGE.");
      const originalMarcos=topconBoundary.map(p=>{
        const vertical=verticalCalculated?.find(r=>r.name===p.name);
        const original=topconPreview?.points.find(x=>x.name===p.name);
        const h=p.ellipsoidal_height_m??original?.ellipsoidal_height_reported_m??null;
        return {...p,ellipsoidal_height_m:h,height_reference_confirmed:Boolean(p.height_reference_confirmed||verticalConfirmed[p.name]||(vertical&&h!==null)),
          derived_physical_altitude_m:vertical?.normal_height_m??p.derived_physical_altitude_m??null,
          derived_physical_model:vertical?.normal_height_m!=null?"HN" as const:p.derived_physical_model,
          derived_physical_official:vertical?.normal_height_m!=null?true:p.derived_physical_official};
      });
      const vertices=[...originalMarcos.slice(0,pb1StartIndex+1),...newVertices,
        ...originalMarcos.slice(pb1StartIndex+1)];
      if(vertices.length!==pb1Closure.names.length||
         vertices.some((v,i)=>v.name!==pb1Closure.names[i]))
        throw new Error("Sequência diferente da poligonal confirmada. Refazer fechamento PB1.");
      onAdoptTopconParcels([{number:initial.parcel_number,
        name:initial.parcel_name||data.title||"Parcela preliminar",vertices:(()=>{
          const northern=vertices.reduce((best,v,i)=>Number(v.latitude)>Number(vertices[best].latitude)||(Number(v.latitude)===Number(vertices[best].latitude)&&Number(v.longitude)<Number(vertices[best].longitude))?i:best,0);
          return [...vertices.slice(northern),...vertices.slice(0,northern)];
        })()}]);
      await onSavePiece("",{...draftForSave(),pb1_closure:{start:pb1Start,confirmed:true,signature:pb1Signature},stage:0,premium_step:STEP_BUILD,step_order:4});
      if(finish){setPb1ConfirmedSignature(pb1Signature);setPb1ClosureConfirmed(true);}
      onDataChange("plantHeading","PLANTA PRELIMINAR PB1 — NÃO CERTIFICADA");
      onDataChange("memorialHeading","MEMORIAL PRELIMINAR PB1 — NÃO CERTIFICADO");
      setEditableMemorial("");setMemorialSaved(false);setMemorialDirty(false);
      setPdfBlob(null);setPdfUrl(null);lastPdfKey.current="";restoredPdfKey.current="";
      setPb1AppliedSignature(pb1Signature);
      setPb1Notice("Parcela salva com "+newVertices.length+" vértices V. Confira abaixo os resultados e as pendências antes de avançar.");
    }catch(error){
      setTopconError(error instanceof Error?error.message:"Não foi possível aplicar PB1.");
      setPb1Notice(error instanceof Error?error.message:"Não foi possível aplicar PB1.");
    }
  };
  const importPs4AccuracyControls = async (file:File) => {
    setPs4QualityError("");
    setPs4Quality(undefined);
    try{
      if(file.size>1024*1024)throw new Error("O arquivo de pontos excede 1 MB.");
      if(!ps4QualitySource.trim() || ps4QualitySource.trim().length<8)
        throw new Error("Informe a origem independente dos pontos GNSS antes da importação.");
      const raw=(await file.text()).replace(/^\uFEFF/,"");
      const lines=raw.split(/\r?\n/).map(l=>l.trim()).filter(Boolean);
      if(lines.length<2)throw new Error("CSV sem pontos de controle.");
      const hdr=lines[0].split(";").map(s=>s.trim().toUpperCase().replace(/[^A-Z0-9_]/g,""));
      const expected=["ID","LON_IMAGEM","LAT_IMAGEM","LON_CONTROLE","LAT_CONTROLE"];
      if(expected.some((name,index)=>hdr[index]!==name))
        throw new Error("Cabeçalho esperado: ID;LON_IMAGEM;LAT_IMAGEM;LON_CONTROLE;LAT_CONTROLE.");
      const rows:Ps4Control[]=lines.slice(1).map((line,index)=>{
        const fields=line.split(";").map(v=>v.trim());
        if(fields.length<5)throw new Error("Linha "+(index+2)+" incompleta.");
        const num=(t:string)=>{
          const x=Number(t.replace(",","."));
          if(!t||!Number.isFinite(x))throw new Error("Coordenada não numérica na linha "+(index+2));
          return x;
        };
        return {id:fields[0],image_lon:num(fields[1]),image_lat:num(fields[2]),
          reference_lon:num(fields[3]),reference_lat:num(fields[4])};
      });
      const evaluated=evaluatePs4Controls(rows);
      setPs4Quality({...evaluated,source:ps4QualitySource.trim(),filename:file.name,scene_id:PS4_SCENE});
      setPs4Status({kind:"info",message:"Diagnóstico de acurácia calculado. O RT deve conferir distribuição, independência e documentação da ortorretificação."});
    }catch(e){
      setPs4QualityError(e instanceof Error?e.message:"Falha na avaliação PS4.");
    }
  };

  const adoptPs4WorkingParcel = () => {
    setTopconError("");
    setWorkflowNotice("");
    try {
      if (!ps4Ready || !ps4Closure.geometry)
        throw new Error("Confirme primeiro a sequência e o fechamento da poligonal PS4.");
      const numbers = new Set(topconBoundary.map(p => p.parcel_number));
      if (numbers.size !== 1)
        throw new Error("A incorporação PS4 é feita uma parcela de cada vez. Separe as parcelas antes de continuar.");
      if (!topconBoundary.every(p => p.height_reference_confirmed))
        setWorkflowNotice("Existem alturas GNSS sem confirmação do referencial. A planta permanecerá preliminar.");
      const initial = topconBoundary[ps4StartIndex];
      if (!initial || initial.longitude == null || initial.latitude == null)
        throw new Error("Marco inicial da restituição PS4 inválido.");
      const utmZone = lonLatToSirgasUtm(initial.longitude,initial.latitude);
      const final = topconBoundary[(ps4StartIndex+1)%topconBoundary.length];
      if(!final||final.longitude===null||final.latitude===null)
        throw new Error("Marco final PS4 inválido.");
      const confirmedNormal = (name:string) =>
        verticalModel==="hgeoHNOR2020" ?
          (verticalCalculated?.find(p=>p.name===name)?.normal_height_m??null) : null;
      const virtualHN = estimatePs4NormalAltitudes(
        {longitude:initial.longitude,latitude:initial.latitude,
          normal_height_m:confirmedNormal(initial.name)},
        ps4Draft,
        {longitude:final.longitude,latitude:final.latitude,
          normal_height_m:confirmedNormal(final.name)},
      );
      const vertices: TopconBoundaryPoint[] = [
        ...topconBoundary.slice(0,ps4StartIndex+1).map(p=>({
          ...p,
          derived_physical_altitude_m: confirmedNormal(p.name) ?? p.derived_physical_altitude_m ?? null,
          derived_physical_model: confirmedNormal(p.name) !== null ? ("HN" as const) : p.derived_physical_model,
          derived_physical_official: confirmedNormal(p.name) !== null ? true : p.derived_physical_official,
        })),
        ...ps4Draft.map((point,pointIndex)=>{
          const utm = lonLatToSirgasUtm(point.longitude,point.latitude);
          if (utm.zone !== utmZone.zone || utm.hemisphere !== utmZone.hemisphere)
            throw new Error("O vértice "+point.name+" não está na zona UTM do marco. Revise a cena.");
          return {
            ...initial, derived_physical_official: false,
            name: point.name, sigef_vertex_code: point.name, point_role:"BOUNDARY" as const,
            longitude:point.longitude, latitude:point.latitude,
            easting_m:utm.easting_m,northing_m:utm.northing_m,
            elevation_reported_m:null,ellipsoidal_height_reported_m:null,ellipsoidal_height_m:null,
            sigma_e_m:null,sigma_n_m:null,sigma_u_m:null,sigma_hz_m:null,
            sigma_lon_m:null,sigma_lat_m:null,sigma_h_m:null,
            sigma_reference_confirmed:false,height_reference_confirmed:false,
            sigma_suggestion_e_m:null,sigma_suggestion_n_m:null,sigma_suggestion_h_m:null,
            derived_physical_altitude_m:virtualHN[pointIndex],
            derived_physical_model:virtualHN[pointIndex]===null?null:("HN" as const),
            sigef_method:"PS4",boundary_type:"LN1",boundary_detail:undefined,
            derived_calculation:{method:"PS4",scene_id:point.scene_id,
              status:ps4ApprovalConfirmed?"ACURACIA_HORIZONTAL_CONFERIDA_RT":"PRELIMINAR",
              accuracy_verified:ps4ApprovalConfirmed,
              altitude_source:virtualHN[pointIndex]===null?"AUSENTE":"INTERPOLACAO_HN_M_V_M",
              altitude_quality:"INDICATIVA_NAO_MEDIDA",
              note:"Posicionamento orbital visual sem h medida. HN estimada somente por interpolação entre os dois M, não válida para SIGEF"},
          };
        }),
        ...topconBoundary.slice(ps4StartIndex+1).map(p=>({
          ...p,
          derived_physical_altitude_m: confirmedNormal(p.name) ?? p.derived_physical_altitude_m ?? null,
          derived_physical_model: confirmedNormal(p.name) !== null ? ("HN" as const) : p.derived_physical_model,
          derived_physical_official: confirmedNormal(p.name) !== null ? true : p.derived_physical_official,
        })),
      ];
      if(vertices.length !== ps4Closure.names.length ||
         vertices.some((p,i) => p.name !== ps4Closure.names[i]))
        throw new Error("A ordem dos vértices mudou. Feche a prévia novamente.");
      if(!window.confirm("Aplicar a poligonal de "+vertices.length+
         " vértices à PARCELA PRELIMINAR para elaborar planta e memorial?\n"+
         "Os pontos V só terão acurácia horizontal confirmada quando houver revisão do RT; a altura permanece pendente.\n"+
         "Isto não libera a ODS nem constitui certificação SIGEF."))return;
      onAdoptTopconParcels([{
        number:initial.parcel_number,
        name:initial.parcel_name || data.title || "Parcela preliminar",
        vertices,
      }]);
      onDataChange("plantHeading","PLANTA PRELIMINAR — NÃO CERTIFICADA");
      onDataChange("memorialHeading","MEMORIAL PRELIMINAR — NÃO CERTIFICADO");
      setEditableMemorial("");
      setMemorialSaved(false);
      setMemorialDirty(false);
      setPdfBlob(null);setPdfUrl(null);lastPdfKey.current="";restoredPdfKey.current="";
      setStage(1);setPremiumStep(STEP_AREAS);
      setSavedPieceNotice("Parcela preliminar M–V transferida: "+vertices.length+
        " vértices. Regere memorial e planta; SIGEF permanece pendente.");
      setWorkflowNotice("Parcela M–V aplicada ao mapa. Confira áreas e vértices, depois regere o memorial.");
    }catch(error){
      setTopconError(error instanceof Error?error.message:"Não foi possível aplicar os V.");
      setWorkflowNotice("Falha ao aplicar poligonal M–V. Revise o fechamento e os marcos selecionados.");
    }
  };

  const adoptTopconGeometry = (keepStage = false): boolean => {
    setTopconError("");
    try {
      const parcels = groupTopconParcels(topconBoundary,data.title);
      if (!parcels.length) throw new Error("Selecione pelo menos três pontos de limite.");
      if (parcels.some((p) => p.vertices.length < 3)) {
        throw new Error("Cada parcela precisa de pelo menos três vértices.");
      }
      onAdoptTopconParcels(parcels.map(parcel=>({
        ...parcel,
        vertices:parcel.vertices.map(point=>{
          const normal=verticalModel==="hgeoHNOR2020"
            ? verticalCalculated?.find(row=>row.name===point.name)?.normal_height_m
            : undefined;
          return {
            ...point,
            derived_physical_altitude_m:
              normal!==undefined && Number.isFinite(normal) ? normal : point.derived_physical_altitude_m??null,
            derived_physical_model:
              normal!==undefined && Number.isFinite(normal) ? ("HN" as const) : point.derived_physical_model??null,
            derived_physical_official:
              normal!==undefined && Number.isFinite(normal) ? true : point.derived_physical_official,
          };
        }),
      })));
      if (!keepStage) setStage(1);
      return true;
    } catch (error) {
      setTopconError(error instanceof Error ? error.message : "Não foi possível transferir a geometria.");
      return false;
    }
  };
  // Parcela aplicada segue a sequência do perímetro: edição no passo 6 ou nova HN reaplicam a parcela
  // (a fonte dos dados dos vértices é o perímetro, não a tabela do mapa).
  const readoptPending = useRef(false);
  useEffect(() => {
    if (!readoptPending.current) return;
    readoptPending.current = false;
    if (selectedIds.length > 0 && topconBoundary.length >= 3) adoptTopconGeometry(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topconBoundary, verticalCalculated]);
  const editBoundary = (index: number, patch: Partial<TopconBoundaryPoint>) => {
    readoptPending.current = true;
    setSigefValidatedSignature(""); setSigefParcelReview(null);
    setTopconBoundary(old => old.map((p, i) => i === index ? { ...p, ...patch } : p));
  };
  // Repete o valor nas linhas seguintes até a próxima que já tenha outro valor preenchido.
  const repeatDown = (index: number, keys: Array<keyof TopconBoundaryPoint>) => {
    readoptPending.current = true;
    setSigefValidatedSignature(""); setSigefParcelReview(null);
    setTopconBoundary(old => {
      const src = old[index];
      const next = [...old];
      for (let i = index + 1; i < next.length; i++) {
        const filled = keys.some(k => String(next[i][k] ?? "") !== "" && String(next[i][k] ?? "") !== String(src[k] ?? ""));
        if (filled) break;
        next[i] = { ...next[i], ...Object.fromEntries(keys.map(k => [k, src[k]])) };
      }
      return next;
    });
  };
  const [gnssMethodFill, setGnssMethodFill] = useState("PG1");
  const [, setPdfUrl] = useState<string | null>(null);
  const [pdfBlob, setPdfBlob] = useState<Blob | null>(null);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const [actionFeedback, setActionFeedback] = useState("");
  const [editableMemorial, setEditableMemorial] = useState("");
  const [memorialSaved, setMemorialSaved] = useState(false);
  const [memorialDirty, setMemorialDirty] = useState(false);
  const memorialSavingRef = useRef(false);
  const [savedPieceNotice, setSavedPieceNotice] = useState("");
  useEffect(() => {
    if (!loadedPieceId || loadedMemorialDraft == null) return;
    setEditableMemorial(loadedMemorialDraft);
    setMemorialDirty(true);
    setMemorialSaved(true);
    setPdfBlob(null);
    setPdfUrl(null);
    lastPdfKey.current = "";
    restoredPdfKey.current = "";
    if (urlRef.current) {
      URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    }
  }, [loadedPieceId, loadedMemorialDraft]);
  const lastPdfKey = useRef("");
  const restoredPdfKey = useRef("");
  const urlRef = useRef<string | null>(null);
  // Ao reabrir a peça, recarrega a planta + memorial já emitida. Ela só vale se os dados
  // atuais gerarem a mesma chave salva; se algo mudou, a etapa pede nova geração.
  // Só ao abrir/recarregar a peça. Quando o id do documento muda porque a planta acabou de
  // ser gerada aqui, não restaura a chave antiga salva (isso escondia a planta recém-gerada:
  // "Documento ainda não gerado ou configurações alteradas").
  const restoreRevisionRef = useRef<unknown>(null);
  const pdfGeneratingRef = useRef(false);
  useEffect(() => {
    const key = loadedTopconDraft?.plant_pdf?.key;
    const sameRevision = restoreRevisionRef.current === loadedTopconRevision;
    restoreRevisionRef.current = loadedTopconRevision;
    if (sameRevision && (pdfGeneratingRef.current || lastPdfKey.current !== "")) return;
    if (!loadedPieceId || !savedPdfDocumentId || !key) return;
    let active = true;
    fetch(`${getApiUrl()}/tools/documents/${savedPdfDocumentId}`, { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => {
        if (!active || !blob || blob.size === 0) return;
        const url = URL.createObjectURL(blob);
        if (urlRef.current) URL.revokeObjectURL(urlRef.current);
        urlRef.current = url;
        lastPdfKey.current = "";
        restoredPdfKey.current = key;
        setPdfBlob(blob);
        setPdfUrl(url);
      })
      .catch(() => {});
    return () => { active = false; };
  }, [loadedPieceId, loadedTopconRevision, savedPdfDocumentId]);
  const memorialCallbackRef = useRef(onGenerateMemorial);
  const pdfCallbackRef = useRef(onBuildPdf);
  memorialCallbackRef.current = onGenerateMemorial;
  pdfCallbackRef.current = onBuildPdf;

  const chosen = polygons.filter((polygon) => selectedIds.includes(polygon.id));
  const hasProvisionalPs4Parcel = chosen.some(p =>
    p.vertexDetails?.some(d => d.preliminary_ps4 === true && d.accuracy_verified !== true));
  const ps4SigefIncomplete = topconBoundary.some(point => point.sigef_method === "PS4" && (
    point.derived_calculation?.accuracy_verified !== true ||
    point.height_reference_confirmed !== true ||
    point.ellipsoidal_height_m === null ||
    ![point.sigma_lon_m, point.sigma_lat_m, point.sigma_h_m]
      .every(value => typeof value === "number" && Number.isFinite(value) && value > 0)
  ));
  // Prévia cartográfica não substitui geometrias do mapa nem autoriza a ODS.
  // A sequência reflete o ordenamento atual do editor, inclusive erros a corrigir.
  const previewTopconGeometry = (() => {
    const groups = new globalThis.Map<string, Array<[number, number]>>();
    for (const point of topconBoundary) {
      if (!Number.isFinite(point.longitude) || !Number.isFinite(point.latitude)) continue;
      const coordinates = groups.get(point.parcel_number) ?? [];
      coordinates.push([point.longitude as number, point.latitude as number]);
      groups.set(point.parcel_number, coordinates);
    }
    const features = [...groups.entries()].filter(([, coords]) => coords.length >= 3)
      .map(([number, coords]) => ({
        type: "Feature" as const, properties: { parcel_number: number },
        geometry: { type: "Polygon" as const, coordinates: [[...coords, coords[0]]] },
      }));
    return features.length ? { type: "FeatureCollection", features } : null;
  })();
  // Parcela já selecionada no mapa é a fonte de verdade da Planta e do Memorial.
  // A prévia TOPCON/PS4 só assume o enquadramento quando ainda não há parcela aplicada.
  const displaySituationGeometry = chosen.length ? situationGeometry :
    ps4PreviewGeometry ? { type:"FeatureCollection",features:[
      {type:"Feature",properties:{status:"PRELIMINAR_PS4"},geometry:ps4PreviewGeometry},
    ]} : (previewTopconGeometry ?? situationGeometry);
  const displaySituationKey = chosen.length ? situationKey :
    JSON.stringify(displaySituationGeometry);
  // SIGEF compara a parcela selecionada, independente de haver vertices V.
  // Se nenhuma parcela foi selecionada, somente uma poligonal de previa
  // inequivoca pode ser analisada; nunca supor ausencia de sobreposicao.
  const overlapGeometry = (() => {
    const selected = chosen.filter(p => p.coordinates && p.coordinates.length >= 3);
    if (chosen.length === 1 && selected.length === 1) {
      const coords = selected[0].coordinates!;
      const ring = [...coords];
      if (ring[0][0] !== ring[ring.length - 1][0] ||
          ring[0][1] !== ring[ring.length - 1][1]) ring.push(ring[0]);
      return { type: "Polygon" as const, coordinates: [ring] };
    }
    if (chosen.length > 1) return null;
    if (ps4Ready) return ps4Closure.geometry;
    if (previewTopconGeometry?.features.length === 1) {
      return previewTopconGeometry.features[0].geometry;
    }
    return null;
  })();
  const overlapSignature = JSON.stringify(overlapGeometry);
  const overlapCurrent = officialOverlap?.signature === overlapSignature;

  const displayVertexNames = chosen.length
    ? chosen.map(polygon => polygon.vertices)
    : ps4Ready ? [ps4Closure.names.map(name =>
      topconBoundary.find(p=>p.name===name)?.sigef_vertex_code || name)]
    : previewTopconGeometry
      ? [...new Set(topconBoundary.map(point => point.parcel_number))]
        .map(number => topconBoundary.filter(point => point.parcel_number === number)
          .map(point => point.sigef_vertex_code || point.name))
      : [];
  // Ressalva de documento preliminar: só impedimento real. Análise "desatualizada" não
  // entra (a assinatura muda com detalhes que não são impedimento). A chave da planta usa
  // este valor calculado, não o campo salvo, para a planta não se invalidar sozinha
  // quando o campo é sincronizado depois de gerar/salvar/reabrir.
  function croquiPendencyList(): string[] {
    const out: string[] = [];
    if (!overlapReview) out.push("análise de sobreposição ainda não feita");
    else if (overlapReview.blocks_final_ods) out.push("sobreposição que impede a ODS");
    if (topconBoundary.length >= 3 && !altitudeAllDone()) out.push("altitudes do IBGE faltando");
    if (ps4Ready || pb1Ready) out.push("vértices por restituição de imagem (PS4/PB1)");
    return out;
  }
  const commonKey = stableKey({
    selected: selectedIds,
    polygons: chosen,
    title: data.title, plantHeading: data.plantHeading,
    memorialHeading: data.memorialHeading, owner: data.owner,
    rg: data.rg, cpf: data.cpf, address: data.address, croqui: croquiPendencyList().length > 0, rtProfile,
  });
  const pdfKey = stableKey({
    commonKey, format: data.format, orientation: data.orientation,
    scale: data.scale, customScale: data.customScale, layoutTemplate: data.layoutTemplate, rasterKey, elements, declination, surveyDate, situationKey, situationToken: situationSaved?.token, memorialRevision: memorialSaved ? editableMemorial : null,
  });
  // Mesma chave sem a vista do mapa: é a que vale para a planta salva ao reabrir a peça
  // (reabrir reposiciona o mapa, mas a planta emitida continua a mesma).
  const pdfKeyStored = stableKey({ ...JSON.parse(pdfKey), rasterKey: undefined });
  const pdfReady = Boolean(pdfBlob && (lastPdfKey.current === pdfKey
    || (restoredPdfKey.current !== "" && restoredPdfKey.current === pdfKeyStored)));
  // A emissão é única, mas planta e memorial são mostrados e baixados em PDFs separados.
  const [pdfPart, setPdfPart] = useState<PdfPart>("planta");
  const [partPreview, setPartPreview] = useState<{ url: string; error: string }>({ url: "", error: "" });
  const partsReady = pdfReady && Boolean(savedPdfDocumentId);
  const fetchPdfPart = async (part: PdfPart) => {
    const response = await fetch(`${getApiUrl()}/tools/documents/${savedPdfDocumentId}?part=${part}`,
      { credentials: "include", cache: "no-store" });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(typeof body?.detail === "string" ? body.detail : "Não foi possível carregar o PDF emitido.");
    }
    return response.blob();
  };
  useEffect(() => {
    if (!open || stage !== 3 || !partsReady) return;
    let active = true;
    let url = "";
    fetchPdfPart(pdfPart).then((blob) => {
      if (!active) return;
      url = URL.createObjectURL(blob);
      setPartPreview({ url, error: "" });
    }).catch((error) => {
      if (active) setPartPreview({ url: "", error: error instanceof Error ? error.message : "Falha ao abrir o PDF." });
    });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
      setPartPreview({ url: "", error: "" });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, stage, partsReady, pdfPart, savedPdfDocumentId, pdfBlob]);
  const finalOdsReady = !reviewedOdsBusy && sigefParcelReview?.status === "PREVALIDATED"
    && sigefValidatedSignature === sigefSignature() && Boolean(overlapReview) && overlapReviewCurrent()
    && !overlapReview?.blocks_final_ods && !sigefUnverifiedMissing;
  function finalOdsBlocker(): string {
    if (sigefParcelReview?.status !== "PREVALIDATED") return "falta a pré-validação de identificação e geometria.";
    if (sigefValidatedSignature !== sigefSignature()) return "os dados mudaram depois da pré-validação; pré-valide de novo.";
    if (!overlapReview || !overlapReviewCurrent()) return "rode a análise de sobreposições com os dados atuais.";
    if (overlapReview.blocks_final_ods) return "há sobreposição que impede a ODS.";
    if (sigefUnverifiedMissing) return "há base de verificação SIGEF pendente.";
    return "";
  }
  // ---- Dependência entre etapas (cada uma vale só com os dados atuais) ----
  function altitudeNeeded() { return topconBoundary.filter((point) => topconPreview?.points.some((o) => o.name === point.name)
    || (Boolean(point.derived_calculation) && !["PS4", "PB1", "PS1"].includes(point.sigef_method)
        && Number.isFinite(point.ellipsoidal_height_m as number))); }
  function altitudeAllDone() { return altitudeNeeded().every((p) => verticalCalculated?.some((r) => r.name === p.name)); }
  function geometryCurrent(): boolean {
    if (!selectedIds.length) return false;
    if (pb1Ready || ps4Ready) return true;
    // Tolerância ~1 cm (ida e volta de projeção no mapa).
    const have = polygons.filter((p) => selectedIds.includes(p.id)).flatMap((p) => p.coordinates ?? []);
    const want = topconBoundary.filter((b) => b.longitude != null && b.latitude != null);
    const near = (lon: number, lat: number) => have.some(([x, y]) => Math.abs(x - lon) < 1e-7 && Math.abs(y - lat) < 1e-7);
    return want.length > 0 && want.length === have.length && want.every((b) => near(b.longitude!, b.latitude!));
  }
  function stepDone(i: number): boolean {
    switch (i) {
      case 0: return Boolean(topconPreview);
      case 1: return topconBoundary.length >= 3;
      case STEP_BUILD: return constructionSkipped || pb1Ready || ps4Ready
        || (topconBoundary.some((p) => Boolean(p.derived_calculation)) && paChains.every((c) => !c.error));
      case STEP_ALT: { const need = altitudeNeeded().filter((p) => !p.derived_calculation);
        return need.length > 0 && Boolean(verticalCalculated) && need.every((p) => verticalCalculated!.some((r) => r.name === p.name)); }
      case STEP_AREAS: return geometryCurrent();
      case STEP_OVERLAPS: return Boolean(overlapReview && overlapReviewCurrent() && !overlapReview.blocks_final_ods);
      default: return true;
    }
  }
  function stepReason(i: number): string {
    switch (i) {
      case 0: return "importe o relatório GNSS.";
      case 1: return "selecione e ordene pelo menos 3 vértices do divisor.";
      case STEP_BUILD: return paChains.some((c) => c.error)
        ? "há paralela a recalcular (marco remedido ou dado alterado)."
        : "calcule e insira os vértices construídos, ou indique que o perímetro não precisa deles.";
      case STEP_ALT: { const miss = altitudeNeeded().filter((p) => !verticalCalculated?.some((r) => r.name === p.name));
        if (miss.length && miss.every((p) => p.derived_calculation))
          return `os vértices construídos (${miss.slice(0, 4).map((p) => p.sigef_vertex_code || p.name).join(", ")}${miss.length > 4 ? "…" : ""}) precisam do fator do IBGE: volte à Conversão altimétrica, exporte, rode no IBGE, importe e calcule.`;
        return miss.length ? `faltam as altitudes de ${miss.length} vértice(s) (${miss.slice(0, 4).map((p) => p.sigef_vertex_code || p.name).join(", ")}${miss.length > 4 ? "…" : ""}): exporte, rode no IBGE, importe e calcule.`
          : "calcule as altitudes normais."; }
      case STEP_AREAS: return "a parcela é de antes da última alteração: confira áreas e vértices.";
      case STEP_OVERLAPS: return overlapReview && overlapReviewCurrent()
        ? "resolva o que impede a ODS na análise de sobreposições."
        : "rode a análise de sobreposições com os dados atuais.";
      default: return "";
    }
  }
  /** Primeira etapa anterior a `index` que impede a entrada; null se pode entrar. */
  function stepBlocker(index: number): number | null {
    const required = [0, 1, STEP_ALT, STEP_BUILD].filter((k) => k < index);
    if (index === 9) required.push(STEP_OVERLAPS);
    for (const k of required) if (!stepDone(k)) return k;
    // Vértices construídos também precisam da altitude do IBGE antes de Áreas em diante.
    if (index > STEP_BUILD && !altitudeAllDone()) return STEP_ALT;
    return null;
  }
  const progressMilestones = [
    Boolean(topconPreview),
    topconBoundary.length>=3,
    Boolean(verticalCalculated?.length),
    // Construção concluída por qualquer método (PA1/PA2 inseridos, PB1, PS4 ou dispensada).
    stepDone(STEP_BUILD),
    Boolean(overlapReview && overlapReviewCurrent() && !overlapReview.blocks_final_ods),
    selectedIds.length>0,
    Boolean(memorialText || editableMemorial),
    Boolean(pdfReady),
    Boolean(sigefParcelReview?.status==="PREVALIDATED"),
  ];
  const verifiedProgress = progressMilestones.filter(Boolean).length;
  const progressPercent = Math.round(verifiedProgress / progressMilestones.length * 100);

  // Nenhuma mudança de configuração, etapa ou geometria dispara geração.
  // A referência da revisão é capturada antes da chamada e conferida ao fim.
  const handleGeneratePlantAndMemorial = async () => {
    if (!chosen.length || pdfBusy) return;
    const requestedKey = pdfKey;
    pdfGeneratingRef.current = true;
    setPdfBusy(true);
    setPdfError("");
    try {
      const blob = await pdfCallbackRef.current();
      const url = URL.createObjectURL(blob);
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = url;
      setPdfBlob(blob);
      setPdfUrl(url);
      lastPdfKey.current = requestedKey;
      restoredPdfKey.current = "";
    } catch (error) {
      setPdfError(error instanceof Error
        ? error.message : "Falha ao gerar planta e memorial.");
    } finally {
      pdfGeneratingRef.current = false;
      setPdfBusy(false);
    }
  };

  useEffect(() => () => {
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
  }, []);

  useEffect(() => {
    // O texto automático nunca substitui uma revisão salva pelo usuário.
    if (memorialDirty || memorialSaved || memorialSavingRef.current) return;
    setEditableMemorial(memorialText);
  }, [memorialText, memorialDirty, memorialSaved]);

  const [floatingFeedback,setFloatingFeedback]=useState<{message:string;error:boolean}|null>(null);
  const anyBusy=Boolean(actionBusy||pdfBusy||pb1Busy||verticalLoading||sigefParcelBusy||topconReviewBusy||pa2Busy||reviewedOdsBusy||workingOdsBusy||blankOdsBusy);
  const busyLabel=pdfBusy?"Gerando o PDF…":verticalLoading?"Convertendo altitudes…":topconReviewBusy?"Revisando o perímetro…":pa2Busy?"Calculando o vértice V…":(reviewedOdsBusy||workingOdsBusy||blankOdsBusy)?"Gerando a planilha ODS…":pb1Busy?"Processando PB1…":sigefParcelBusy?"Consultando parcelas SIGEF…":"Aguarde a conclusão da operação.";
  useEffect(()=>{const message=actionError||pdfError||topconError||verticalError||pa2Error||reviewedOdsError||workingOdsError||blankOdsError||actionFeedback||pb1Notice||sigmaImportFeedback||savedPieceNotice; if(message)setFloatingFeedback({message,error:Boolean(actionError||pdfError||topconError||verticalError||pa2Error||reviewedOdsError||workingOdsError||blankOdsError)});},[actionError,pdfError,topconError,verticalError,pa2Error,reviewedOdsError,workingOdsError,blankOdsError,actionFeedback,pb1Notice,sigmaImportFeedback,savedPieceNotice]);
  // Hooks precisam vir antes do retorno antecipado (senão a tela fica branca ao abrir a peça).
  // Plano de ajustes: confere a geometria com TODOS os ajustes juntos (um ajuste pode abrir outra sobreposição).
  const planKeyNow = () => JSON.stringify(adjPlan) + "|" + (overlapReview?.signature ?? "");
  const planCheckCurrent = () => !!planCheck && planCheck.key === planKeyNow();
  const planBody = () => ({ parcels: parcelsForOds(), uf: municipalityUF.toLowerCase(),
    replaced_parcel_ids: overlapReview?.replaced ?? [], plan: adjPlan });
  const runPlanCheck = async () => {
    if (planIsEmpty(adjPlan) || !overlapReview) { setPlanCheck(null); return; }
    const key = planKeyNow();
    setPlanBusy(true); setPlanError("");
    // Falha do servidor (ex.: sobrecarga) tenta mais uma vez antes de avisar; 422 é do plano e não repete.
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const res = await fetch(`${getApiUrl()}/technical-pieces/sigef/adjustment-plan/check`, {
          method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(planBody()) });
        const body = await res.json().catch(() => null);
        if (!res.ok) {
          const msg = typeof body?.detail === "string" ? body.detail : `o servidor respondeu HTTP ${res.status}`;
          if (res.status >= 500 && attempt === 0) { await new Promise(r => window.setTimeout(r, 3000)); continue; }
          throw new Error(msg);
        }
        setPlanCheck({ key, ready: body.ready, items: body.items, pending: body.pending, summary: body.summary });
        break;
      } catch (e) {
        if (attempt === 0 && !(e instanceof Error && /HTTP 4|Vértice|Parcela|plano/.test(e.message))) {
          await new Promise(r => window.setTimeout(r, 3000)); continue; }
        setPlanCheck(null); setPlanError(e instanceof Error ? e.message : "Falha ao conferir o plano."); break;
      }
    }
    setPlanBusy(false);
  };
  const planAutoKey = overlapReview ? planKeyNow() : "";
  useEffect(() => {
    if (!planAutoKey || planIsEmpty(adjPlan)) return;
    const t = window.setTimeout(() => { void runPlanCheck(); }, 900);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [planAutoKey]);
  // Ressalva de documento preliminar no rodapé da planta e no memorial: automática.
  // Só sai quando há pendência real (sobreposição que impede a ODS ou análise
  // desatualizada, altitudes faltando, geometria orbital/PB1). Sem pendência, nada.
  const croquiPendencies = croquiPendencyList();
  const croquiNeeded = croquiPendencies.length > 0;
  useEffect(() => {
    if (!open) return;
    if (data.croqui !== croquiNeeded) onDataChange("croqui", croquiNeeded);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, croquiNeeded, data.croqui]);
  if (!open) return null;

  const field = (label: string, key: keyof PecasData, placeholder = "") => {
    const isDoc = key === "cpf";
    const problem = isDoc ? cpfCnpjProblem(String(data[key] ?? "")) : "";
    return <label className="pecas-field" key={key}>
      <span>{label}</span>
      <input value={String(data[key])} placeholder={isDoc ? "000.000.000-00" : placeholder} inputMode={isDoc ? "numeric" : undefined}
        onChange={(event) => onDataChange(key, isDoc ? maskCpfCnpj(event.target.value) : event.target.value)} />
      {problem && <small className="pecas-warning">{problem}</small>}
    </label>;
  };

  const runAction = async (fn: () => Promise<void>) => {
    setActionError("");
    setActionFeedback("Executando ação...");
    setActionBusy(true);
    try {
      await fn();
      setActionFeedback("Ação concluída. Confira as informações atualizadas.");
    } catch (error) {
      const message = error instanceof Error ? error.message : "Falha na operação.";
      setActionFeedback("");
      setActionError(message);
      setPs4Status({ kind: "error", message: "Operação não concluída: " + message });
    } finally {
      setActionBusy(false);
    }
  };

  const generatePlanOds = async () => {
    const key = planKeyNow();
    setPlanBusy(true); setPlanSim(null);
    try {
      const review = overlapReview!;
      const res = await fetch(`${getApiUrl()}/technical-pieces/sigef/simulated-ods`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...planBody(), identification: makeSigefIdentity(), piece_id: loadedPieceId || undefined, neighbors: [],
          replaced_justification: review.justification, replaced_kind: review.kind, replaced_kinds: review.kinds ?? {},
          sigef_unverified_justification: sigefUnverifiedJustification.trim(), ignore_precision: ignorePrecision }) });
      if (!res.ok) {
        const info = await res.json().catch(() => null);
        throw new Error(typeof info?.detail === "string" ? info.detail : "Não foi possível gerar a ODS simulada (HTTP " + res.status + ").");
      }
      const created = decodeURIComponent(res.headers.get("X-New-Vertices") ?? "");
      const skipped = decodeURIComponent(res.headers.get("X-Precision-Ignored") ?? "");
      const unverified = decodeURIComponent(res.headers.get("X-Sigef-Unverified") ?? "");
      downloadBlob(await res.blob(), ignorePrecision ? "SIMULACAO_AJUSTES_NAO_CERTIFICAR_SEM_PRECISAO.ods" : "SIMULACAO_AJUSTES_NAO_CERTIFICAR.ods");
      setPlanSim({ key, ok: true, text: "ODS simulada baixada, com todos os ajustes do plano e sem sobreposição na análise local"
        + (unverified ? ` (atenção: ${unverified})` : "") + "."
        + (created ? ` Vértices novos: ${created}.` : "")
        + (skipped ? ` Precisões desconsideradas (só simulação; remeça antes da ODS final): ${skipped}` : "")
        + " Valide no SIGEF sem protocolar. Depois de implantar e medir os marcos em campo, gere a ODS final com a nova medição." });
    } catch (e) { setPlanSim({ key, ok: false, text: e instanceof Error ? e.message : "Falha na ODS simulada." }); }
    finally { setPlanBusy(false); }
  };
  const planSection = overlapReview && overlapReviewCurrent() && (() => {
    const original = overlapReview.items.filter(needsAdjustment);
    if (!original.length && planIsEmpty(adjPlan)) return null;
    const current = planCheckCurrent() ? planCheck : null;
    const left = current ? original.filter(i => current.pending.some(p => itemKey(p) === itemKey(i))) : original;
    const fresh = current ? current.pending.filter(p => !original.some(i => itemKey(i) === itemKey(p))) : [];
    const solved = original.length - left.length;
    const nMoves = Object.keys(adjPlan.moves).length, nNew = Object.values(adjPlan.inserts).reduce((a, v) => a + v.length, 0);
    const ready = !!current && current.ready && !planIsEmpty(adjPlan);
    return <div className="pecas-card" style={{ display: "grid", gap: 6, border: "1px solid #0b5cad55" }}>
      <strong>Plano de ajustes ({planIsEmpty(adjPlan) || current ? `${solved} de ${original.length} resolvida${original.length === 1 ? "" : "s"}`
        : planBusy ? "conferindo…" : "não conferido"})</strong>
      <small>Ajuste uma sobreposição de cada vez em “Ver no desenho” (inclusive a parte fora da gleba). Todos os ajustes ficam juntos neste plano,
        e a análise é refeita com eles aplicados, porque mexer num vértice pode resolver uma sobreposição e abrir outra.
        A ODS simulada só é liberada quando não sobrar nenhum bloqueio nem parte fora da gleba. As coordenadas medidas da peça não mudam.</small>
      {planIsEmpty(adjPlan) ? <small>Nenhum ajuste no plano ainda.</small>
        : <small>{nMoves} vértice(s) deslocado(s){nNew ? `, ${nNew} vértice(s) novo(s)` : ""}{adjPlan.removed.length ? `, ${adjPlan.removed.length} retirado(s)` : ""}.
          {" "}<button type="button" className="pecas-secondary" style={{ padding: "1px 8px" }}
            onClick={() => { if (window.confirm("Apagar todo o plano de ajustes? A peça não muda.")) { setAdjPlan(EMPTY_PLAN); setSketchItem(-1); } }}>Apagar plano</button></small>}
      {planBusy && <small>Conferindo o plano…</small>}
      {planError && !planBusy && <small role="alert" style={{ color: "#8d4437" }}>Não foi possível conferir o plano ({planError}).{" "}
        <button type="button" className="pecas-secondary" style={{ padding: "1px 8px" }} onClick={() => void runPlanCheck()}>Tentar de novo</button></small>}
      {(left.length > 0 || fresh.length > 0) && <ul style={{ margin: 0, paddingLeft: 18 }}>
        {left.map((i, k) => <li key={"l" + k}><small>Falta: {i.message}</small></li>)}
        {fresh.map((i, k) => <li key={"f" + k}><small style={{ color: "#8d4437" }}>Nova, causada pelo plano: {i.message}</small></li>)}
      </ul>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <button type="button" className="pecas-primary" disabled={!ready || planBusy} onClick={() => void generatePlanOds()}>
          Gerar ODS simulada com todos os ajustes</button>
        <label className="pecas-check" style={{ margin: 0 }}><input type="checkbox" checked={ignorePrecision}
          onChange={e => setIgnorePrecision(e.target.checked)} /> Desconsiderar precisões (σ), só para obter as coordenadas de relocação em campo</label>
        {!ready && <small>{planIsEmpty(adjPlan) ? "Faça os ajustes primeiro." : !current ? "Aguardando a conferência do plano." : "Liberada quando a lista acima zerar."}</small>}
      </div>
      {ignorePrecision && <small style={{ color: "#8a5a00" }}>Com essa opção, σP acima do limite da NTGIR 4.4 não trava a simulação. A ODS sai marcada "SEM_PRECISAO" e não deve ser protocolada.
        Os vértices fora do limite precisam ser remedidos antes da ODS final, que continua exigindo as precisões.</small>}
      {planSim && planSim.key === planKeyNow() && <small style={{ color: planSim.ok ? "#1d6b4f" : "#8d4437", fontWeight: 600 }}>{planSim.text}</small>}
    </div>;
  })();
  // Análise de sobreposição única (SIGEF Brasil ao vivo + bases internas): passo 5 e exportação.
  const overlapSection = (
<section aria-label="Análise de sobreposição" className="pecas-card" style={{display:"grid",gap:8}}>
                <h4 style={{margin:0}}>Análise de sobreposição</h4>
                <p style={{margin:0}}>Compara a parcela com as parcelas SIGEF certificadas, glebas, SPU, áreas protegidas, CAR
                  e os vértices SIGEF já cadastrados ({municipalityUF}). O que <strong>impede o lançamento</strong> bloqueia a ODS final;
                  os avisos não impedem, mas podem levar ao indeferimento da análise.</p>
                <label style={{display:"grid",gap:4}}>
                  <span>Parcela SIGEF que não deve impedir esta peça, se houver</span>
                  <select value={replacedKind} onChange={e=>setReplacedKind(e.target.value as "SUBSTITUICAO"|"CANCELAMENTO")}>
                    <option value="SUBSTITUICAO">Substituída por esta peça (retificação ou reenvio)</option>
                    <option value="CANCELAMENTO">Pedido de cancelamento (parcela inserida irregularmente)</option>
                  </select>
                  <input value={replacedParcelsText} onChange={e=>setReplacedParcelsText(e.target.value)}
                    placeholder="Código da parcela SIGEF (não o nome da área); separe vários por vírgula" />
                  {replacedParcelIds().length>0&&<ul style={{margin:0,paddingLeft:0,listStyle:"none",display:"grid",gap:4}}>
                    {replacedParcelIds().map(code=><li key={code} style={{display:"flex",gap:6,alignItems:"center",flexWrap:"wrap"}}>
                      <code style={{fontSize:12}}>{code}</code>
                      <select value={replacedKinds[code]??replacedKind} onChange={e=>setReplacedKinds(k=>({...k,[code]:e.target.value as "SUBSTITUICAO"|"CANCELAMENTO"}))}>
                        <option value="SUBSTITUICAO">Substituída por esta peça</option>
                        <option value="CANCELAMENTO">Pedido de cancelamento</option>
                      </select>
                      <button type="button" className="pecas-secondary" style={{padding:"2px 8px"}} onClick={()=>unmarkParcel(code)}>Tirar</button>
                    </li>)}
                  </ul>}
                  {replacedParcelsText.trim()&&<textarea ref={justificationRef} value={replacedJustification} onChange={e=>setReplacedJustification(e.target.value)}
                    rows={2} placeholder={replacedKind==="CANCELAMENTO"
                      ? "Justificativa (obrigatória): por que a parcela informada foi inserida irregularmente"
                      : "Justificativa (obrigatória): por que esta peça substitui a parcela informada"} />}
                  <small>{replacedKind==="CANCELAMENTO"
                    ? "A ODS desta parcela é gerada para instruir o pedido de cancelamento, qualquer que seja o tamanho da sobreposição com a parcela informada. Fica registrado com a justificativa, o usuário e a data."
                    : "A sobreposição com a parcela informada não bloqueia e fica registrada no relatório, com a justificativa, o usuário e a data. Informe só a parcela que esta peça substitui."}</small>
                </label>
                <button type="button" className="pecas-secondary" disabled={overlapBusy} onClick={()=>void runOverlapReview()}>
                  {overlapBusy?"Analisando…":"Analisar sobreposições"}</button>
                {overlapError&&<p role="alert" className="pecas-warning">{overlapError}</p>}
                {overlapReview&&!overlapReviewCurrent()&&<p className="pecas-warning">A parcela ou a parcela substituída mudou: analise de novo.</p>}
                {overlapReview&&overlapReviewCurrent()&&overlapReview.analyzed_at&&<small style={{color:"#555"}}>Análise de {new Date(overlapReview.analyzed_at).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"short"})}, salva com a peça. Só é preciso analisar de novo se a parcela mudar ou para consultar as bases outra vez.</small>}
                {overlapReview&&<div role="status" style={{display:"grid",gap:6}}>
                  <strong>{({BLOQUEADO:"Há itens que impedem a ODS final",COM_AVISOS:"Sem impedimentos, com avisos graves",
                    SEM_PENDENCIAS:"Sem sobreposições nas bases consultadas",INCOMPLETO:"Verificação incompleta: há bases não consultadas"} as Record<string,string>)[overlapReview.status]??overlapReview.status}</strong>
                  {([["BLOQUEIA","Impede o lançamento","#8d4437"],["AVISO_GRAVE","Aviso grave (não impede, pode indeferir a análise)","#8a5a00"],
                     ["NAO_VERIFICADO","Não verificado","#555"],["INFORMATIVO","Informativo","#2f5d50"]] as const).map(([level,label,color])=>{
                    const rows=overlapReview.items.filter(i=>i.severity===level);
                    if(!rows.length)return null;
                    return <details key={level} open={level!=="INFORMATIVO"}>
                      <summary style={{cursor:"pointer",fontWeight:600,color}}>{label} ({rows.length})</summary>
                      <ul style={{margin:"4px 0",paddingLeft:18}}>{rows.map((i)=>{const idx=overlapReview.items.indexOf(i);return <li key={idx} style={{color}}>
                        {i.extent&&<strong style={{marginRight:6,padding:"0 6px",borderRadius:6,background:i.extent==="PEQUENA"?"#fdf0d5":"#f6dcd6",color:"#5a3b00"}}>
                          {({QUASE_TOTAL:"Quase total",GRANDE:"Grande parte",PEQUENA:"Pequena parte"} as Record<string,string>)[i.extent]}</strong>}
                        {i.message}
                        {i.severity==="BLOQUEIA"&&i.category==="SIGEF_CERTIFIED"&&i.feature?.parcel_code&&(()=>{const code=i.feature.parcel_code!;
                          const marked=replacedParcelIds().some(c=>c.toLowerCase()===code.toLowerCase());
                          return <span style={{display:"block",marginTop:4,color:"#333"}}>
                            <small>Código da parcela SIGEF: <code>{code}</code></small>
                            {marked?<small style={{marginLeft:8,color:"#0b5cad"}}>Marcada ({(replacedKinds[code]??replacedKind)==="CANCELAMENTO"?"pedido de cancelamento":"substituída"}): escreva a justificativa e analise de novo.</small>
                            :<><button type="button" className="pecas-secondary" style={{marginLeft:8,padding:"2px 8px"}} onClick={()=>markParcel(code,"CANCELAMENTO")}>Marcar como pedido de cancelamento</button>
                              <button type="button" className="pecas-secondary" style={{marginLeft:6,padding:"2px 8px"}} onClick={()=>markParcel(code,"SUBSTITUICAO")}>Marcar como substituída por esta peça</button></>}
                          </span>;})()}
                        {i.source&&<small style={{color:"#666"}}> · {i.source}{i.reference_date?` (${i.reference_date})`:""}</small>}
                        {(i.overlap_geometry||i.other_geometry)&&<button type="button" className="pecas-secondary" style={{marginLeft:8,padding:"2px 8px"}}
                          onClick={()=>setSketchItem(sketchItem===idx?-1:idx)}>{sketchItem===idx?"Fechar desenho":"Ver no desenho"}</button>}
                        {needsAdjustment(i)&&!planIsEmpty(adjPlan)&&planCheckCurrent()&&<small style={{display:"block",fontWeight:600,
                          color:planCheck!.pending.some(p=>itemKey(p)===itemKey(i))?"#8d4437":"#0f5a36"}}>
                          {planCheck!.pending.some(p=>itemKey(p)===itemKey(i))?"Com o plano de ajustes: ainda falta resolver.":"Com o plano de ajustes: resolvida."}</small>}
                        {sketchItem===idx&&(i.overlap_geometry||i.other_geometry)&&<SketchBoundary><OverlapSketch item={i} plan={adjPlan}
                          onPlan={moves=>setAdjPlan(old=>JSON.stringify(old.moves)===JSON.stringify(moves)?old:{...old,moves})}
                          onAddToPlan={(r,original,adopted)=>setAdjPlan(old=>mergeCorrection(old,original,r,adopted))}
                          paVertex={paVertexInfo} onPullBackV={pullBackPaVertex} onAdoptInPiece={adoptCertifiedInPiece} onFollowCertified={followCertifiedInPiece} parcels={(()=>{try{return parcelsForOds().map(pc=>pc.vertices.map(v=>({code:String(v.sigef_vertex_code||""),lon:Number(v.longitude),lat:Number(v.latitude)})));}catch{return [];}})()}
                          odsVertices={(()=>{try{return parcelsForOds().map(pc=>pc.vertices.map(v=>({sigef_vertex_code:v.sigef_vertex_code,name:v.name,longitude:v.longitude,latitude:v.latitude,boundary_type:v.boundary_type,sigef_method:v.sigef_method,parcel_number:pc.number})));}catch{return [];}})()}
                          imagery={[
                            ...(/^CBERS4A_WPM_PCA_RGB321_2026(?:1016|0815|0715)_214_113$/.test(ps4SceneId)?[{id:"cbers",label:"CBERS-4A WPM "+ps4SceneId.split("_")[4],url:getApiUrl()+"/inpe-cbers/tiles/"+ps4SceneId+"/{z}/{x}/{y}.png",maxZoom:18}]:[]),
                            ...(ps1Id&&ps1Assets.ps1_ortho?[{id:"ps1",label:"Ortomosaico PS1 (desta peça)",url:getApiUrl()+"/technical-pieces/"+ps1Id+"/ps1/raster/tiles/"+ps1Assets.ps1_ortho.sha256+"/{z}/{x}/{y}.png",maxZoom:19}]:[]),
                            ...(loadedPieceId&&ps4RasterAsset?.kind==="raster"?[{id:"ps4",label:"Ortoimagem PS4 (desta peça)",url:getApiUrl()+"/technical-pieces/"+loadedPieceId+"/ps4/raster/tiles/"+ps4RasterAsset.sha256+"/{z}/{x}/{y}.png",maxZoom:19}]:[]),
                            ...(pb1PieceId&&pb1Raster?[{id:"pb1",label:"ORIXP PB1 (desta peça)",url:getApiUrl()+"/technical-pieces/"+pb1PieceId+"/pb1/raster/tiles/pb1_color/"+pb1Raster.sha256+"/{z}/{x}/{y}.png",maxZoom:19}]:[]),
                          ]}
                        /></SketchBoundary>}
                      </li>;})}</ul>
                    </details>;
                  })}
                  <SketchBoundary>{planSection}</SketchBoundary>
                  {fieldReportButtons()}
                  <details><summary style={{cursor:"pointer"}}>Bases consultadas</summary>
                    <div className="pecas-table-wrap"><table className="pecas-table"><thead><tr><th>Base</th><th>Situação</th><th>Data</th><th>Feições próximas</th></tr></thead>
                    <tbody>{overlapReview.layers.map((l,k)=><tr key={k}><td>{l.source}</td><td>{l.status}{l.message?` — ${l.message}`:""}</td><td>{l.reference_date??"—"}</td><td>{l.feature_count}</td></tr>)}</tbody></table></div>
                  </details>
                  <small>{overlapReview.note}</small>
                  {sigefBrasilUnverified&&!overlapReview.blocks_final_ods&&<label style={{display:"grid",gap:4}}>
                    <span style={{color:"#8a5a00",fontWeight:600}}>O SIGEF Brasil do INCRA não respondeu por completo. A ODS final só sai com a justificativa do RT.</span>
                    <textarea value={sigefUnverifiedJustification} onChange={e=>setSigefUnverifiedJustification(e.target.value)} rows={2}
                      placeholder="Ex.: conferido manualmente no SIGEF em 01/12/2026, sem sobreposição com parcelas certificadas" />
                    <small>Fica registrada na auditoria e na peça, com o usuário e a data. Se possível, analise de novo mais tarde.</small>
                  </label>}
                </div>}
              </section>
  );

  return (
    <section className="pecas-workspace" aria-label="Elaboração de peças técnicas">
      {localRecovery&&<div role="alert" className="pecas-warning" style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap",margin:"8px 16px"}}>
        <span>Há um rascunho desta peça não salvo no servidor, de {new Date(localRecovery.savedAt).toLocaleString("pt-BR")} (a página foi fechada ou atualizada antes de salvar).</span>
        <button type="button" className="pecas-primary" onClick={recoverLocalDraft}>Recuperar rascunho</button>
        <button type="button" className="pecas-secondary" onClick={discardLocalDraft}>Descartar</button>
      </div>}
      <header className="pecas-header geo96-header">
        <div>
          <small>AMAZÔNIKA GEOESPACIAL · PEÇAS TÉCNICAS</small>
          <h2>{data.title || "Imóvel em elaboração"}</h2>
          <p>Planta georreferenciada e memorial descritivo · Rascunho técnico do usuário autenticado</p>
        </div>
        <button className="pecas-return" type="button" onClick={onClose}>
          <X size={17} /> Voltar ao mapa
        </button>
      </header>
      <div className="geo96-shell">
        <aside className="geo96-sidebar" aria-label="Progresso e navegação da peça">
          <div className="geo96-sidebar-brand"><span className="geo96-logo">A</span>
            <span><strong>AMAZÔNIKA</strong><small>GEOESPACIAL</small></span>
          </div>
          <div className="geo96-progress">
            <div className="geo96-progress-head"><strong>PROGRESSO DO PROJETO</strong>
              <span>{progressPercent}%</span></div>
            <div className="geo96-progress-track"><span style={{width: progressPercent + "%"}} /></div>
            <p>Passo {premiumStep + 1} de {premiumSteps.length} · {verifiedProgress}/{progressMilestones.length} marcos de progresso concluídos</p>
          </div>
          <nav className="geo96-sidebar-nav" aria-label="Etapas do projeto">
            {premiumSteps.map((item, index) => {
              const locked = index !== premiumStep && stepBlocker(index) !== null;
              const done = stepDone(index);
              const stale = index < premiumStep && !stepDone(index);
              return <button type="button" key={item.title} onClick={() => jumpToWorkflow(index)}
                aria-current={premiumStep === index ? "step" : undefined}
                title={locked ? "Bloqueada: conclua antes “" + premiumSteps[stepBlocker(index)!].title + "”" : stale ? "Desatualizada: " + stepReason(index) : undefined}
                className={premiumStep === index ? "current" : stale ? "stale" : locked ? "locked" : done && index < premiumStep ? "completed" : ""}>
                <span className="geo96-step-index">{premiumStep === index ? index + 1 : stale ? "!" : locked ? "🔒" : done && index < premiumStep ? <Check size={13}/> : index + 1}</span>
                <span><strong>{item.title}</strong><small>{stale ? "Refazer: dados mudaram" : locked ? "Bloqueada" : item.detail}</small></span>
              </button>;
            })}
          </nav>
          <p className="geo96-sidebar-foot">Os dados originais GNSS são preservados. As etapas PS4
            permanecem preliminares até revisão do responsável técnico.</p>
        </aside>
        <div className="geo96-content">
      {(actionError || (actionFeedback && !pa2Mode)) && <div
        role={actionError ? "alert" : "status"} aria-live="polite"
        style={{ padding: "10px 16px", borderRadius: 8, margin: "8px 20px",
          background: actionError ? "#fff1ed" : "#e8f3ed",
          color: actionError ? "#942d19" : "#12513b", fontWeight: 600 }}>
        {actionError || actionFeedback}
        <button type="button" aria-label="Dispensar mensagem" onClick={() => {
          setActionFeedback(""); setActionError(""); setSigmaImportFeedback("");
        }} style={{ marginLeft: 12 }}>Fechar</button>
      </div>}
      <main className="pecas-main" id="geo96-main">
        {showAllTasks && stage===0 && <button type="button" className="pecas-secondary"
          style={{marginBottom:12}} onClick={()=>setShowAllTasks(false)}>
          Voltar ao fluxo guiado · mostrar somente a etapa atual
        </button>}
        {workflowNotice && <div className="geo96-workflow-feedback" role="status">
          <Check size={16}/><span>{workflowNotice}</span>
          <button type="button" onClick={() => setWorkflowNotice("")} aria-label="Fechar orientação">×</button>
        </div>}
        {stage === 0 && !showAllTasks && premiumStep === STEP_OVERLAPS && <div className="pecas-card geo96-main-card geo97-focused-card" id="geo97-overlaps">
          <div className="geo96-section-heading">
            <small>PASSO 5 DE {premiumSteps.length} · FLUXO GUIADO</small>
            <h3>Sobreposições</h3>
            <p>Mesma análise que libera ou bloqueia a ODS final: SIGEF Brasil consultado ao vivo no INCRA,
              glebas, SPU, áreas protegidas, embargos e a base mensal (só informativa).</p>
          </div>
          {selectedIds.length===0
            ? <div className="geo96-next-step" role="status" style={{display:"grid",gap:8}}>
                <span>A análise usa a parcela montada com a sequência do passo 2 ({topconBoundary.length} vértices).</span>
                <button type="button" className="pecas-primary" disabled={topconBoundary.length<3}
                  onClick={()=>{if(adoptTopconGeometry()){setStage(0);setPremiumStep(STEP_OVERLAPS);setWorkflowNotice("Parcela montada. Agora clique em Analisar sobreposições.");}}}>
                  Montar a parcela com os {topconBoundary.length} vértices</button>
              </div>
            : overlapSection}
        </div>}
        {stage === 0 && !showAllTasks && premiumStep !== STEP_OVERLAPS && (
          <div className={`pecas-data-layout geo97-focus-layout ${premiumStep===1?"geo115-order-layout":""}`}>
            <div className="pecas-card geo96-main-card geo97-focused-card">
              <div className="geo96-section-heading">
                <small>PASSO {premiumStep+1} DE {premiumSteps.length} · FLUXO GUIADO</small>
                <h3>{premiumSteps[premiumStep]?.title}</h3>
                <p>{premiumSteps[premiumStep]?.detail}. As demais tarefas ficam ocultas
                  para manter o foco. Os dados da peça continuam preservados.</p>
              </div>
              {premiumStep===0 && <>
                <h4>Importar processamento GNSS — TOPCON Tools</h4>
                {topconBoundary.length>0&&<section className="geo-help-box">
                  <strong>Novo relatório de processamento? O sistema compara com a peça</strong>
                  <p style={{margin:0}}>Pode ser o relatório completo ou só o dos marcos realocados. Só os pontos que mudaram
                    são atualizados (nome, código SIGEF e o resto da peça ficam); se mudou tudo, a peça recomeça com o novo levantamento.</p>
                  <label className="geo-dropzone">
                    <span>📂 Importar relatório TOPCON (HTML, XLSX ou PDF)</span>
                    <input type="file" accept=".html,.htm,.xlsx,.pdf" disabled={remeasureBusy} onChange={e=>{
                      const file=e.currentTarget.files?.[0];if(file)void loadRemeasure(file);e.currentTarget.value="";}}/></label>
                  <button type="button" className="pecas-secondary" style={{justifySelf:"start"}} disabled={remeasureBusy}
                    onClick={clearBuiltWork}>Recomeçar construção de vértices e sobreposição</button>
                  {remeasureBusy&&<p role="status" style={{margin:0}}>Lendo o relatório…</p>}
                  {remeasureError&&<p role="alert" className="pecas-warning" style={{margin:0}}>{remeasureError}</p>}
                  {remeasureNotice&&<p role="status" className="geo96-next-step" style={{margin:0}}>{remeasureNotice}</p>}
                  {remeasure&&remeasure.unchanged.length>0&&<p className="pecas-note" style={{margin:0}}>
                    Sem mudança (mantidos): {remeasure.unchanged.join(", ")}.</p>}
                  {remeasure&&(()=>{
                    const marks=remeasurableMarks(remeasureCandidates());
                    const f=(x:number|null|undefined,d=3)=>x==null?"—":x.toLocaleString("pt-BR",{minimumFractionDigits:d,maximumFractionDigits:d});
                    return <div style={{display:"grid",gap:8}}>
                      <div className="pecas-table-wrap"><table className="pecas-table">
                        <thead><tr><th>Ponto no relatório</th><th>Marco do perímetro</th><th>Deslocamento</th><th>Azimute</th><th>σN / σE / σh novos (m)</th></tr></thead>
                        <tbody>{remeasure.preview.points.filter(p=>p.point_role!=="CONTROL").map(p=>{
                          const mark=remeasure.match[p.name]??"";
                          const old=marks.find(b=>b.name===mark);
                          const sh=old&&old.latitude!=null&&old.longitude!=null&&p.latitude!=null&&p.longitude!=null
                            ?shiftBetween({latitude:old.latitude,longitude:old.longitude},{latitude:p.latitude,longitude:p.longitude}):null;
                          return <tr key={p.name}><td style={{whiteSpace:"nowrap"}}>{p.name}</td>
                            <td><select aria-label={"Marco para "+p.name} value={mark}
                              onChange={e=>setRemeasure(r=>r&&{...r,match:{...r.match,[p.name]:e.target.value}})}>
                              <option value="">Não usar este ponto</option>
                              {marks.map(b=><option key={b.name} value={b.name}>{(b.sigef_vertex_code||b.name)+(supportOnly(b.name)?" (P de apoio da paralela)":"")}</option>)}
                            </select></td>
                            <td style={{whiteSpace:"nowrap",color:sh&&sh.distance_m>50?"#a32020":undefined}}>
                              {sh?f(sh.distance_m,2)+" m"+(sh.distance_m>50?" — confira o ponto":""):"—"}</td>
                            <td>{sh?f(sh.azimuth_deg,1)+"°":"—"}</td>
                            <td style={{whiteSpace:"nowrap"}}>{hasSigmas(p)?[p.sigma_n_m,p.sigma_e_m,p.sigma_u_m].map(v=>f(v)).join(" / ")
                              :<span className="pecas-warning">faltam σ</span>}</td></tr>;})}</tbody></table></div>
                      <small>Compare o deslocamento com o previsto na correção de sobreposição (CSV da ODS simulada).
                        Depois de atualizar, refaça a análise de sobreposição: ela deve zerar.
                        Ponto P de apoio de paralela: a paralela fica marcada para recalcular e os V saem nas novas posições.</small>
                      <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
                        <button type="button" className="pecas-primary" onClick={applyRemeasure}>Atualizar estes marcos na peça</button>
                        <button type="button" className="pecas-secondary" onClick={()=>setRemeasure(null)}>Cancelar</button>
                      </div>
                    </div>;})()}
                  {remeasureLog.length>0&&<details><summary>Histórico interno de marcos atualizados ({remeasureLog.length})</summary>
                    <div className="pecas-table-wrap"><table className="pecas-table">
                      <thead><tr><th>Data</th><th>Marco</th><th>Deslocamento</th><th>Azimute</th><th>Relatório</th></tr></thead>
                      <tbody>{remeasureLog.map((e,i)=><tr key={i}><td>{new Date(e.at).toLocaleString("pt-BR")}</td><td>{e.code}</td>
                        <td>{e.shift_m.toLocaleString("pt-BR",{maximumFractionDigits:2})} m</td>
                        <td>{e.azimuth_deg.toLocaleString("pt-BR",{maximumFractionDigits:1})}°</td><td>{e.file}</td></tr>)}</tbody>
                    </table></div></details>}
                </section>}
                {topconBoundary.length===0&&<label className="pecas-field"><span>Relatório TOPCON (HTML, XLSX ou PDF textual)</span>
                  <input type="file" accept=".html,.htm,.xlsx,.pdf"
                    disabled={topconLoading} onChange={event=>{
                      const file=event.currentTarget.files?.[0];
                      if(file)void importTopcon(file);
                      event.currentTarget.value="";
                    }}/></label>}
                {topconLoading&&<p role="status">Lendo e interpretando o levantamento…</p>}
                {topconError&&<p role="alert" className="pecas-warning">{topconError}</p>}
                {topconPreview&&<div className="geo96-next-step" role="status">
                  {topconPreview.point_count} pontos identificados no arquivo {topconPreview.filename}.
                  {" "}{topconBoundary.length} marcos de limite selecionados.
                </div>}
                {topconPreview&&<div className="pecas-table-wrap"><table className="pecas-table">
                  <thead><tr><th>Ponto</th><th>Função</th><th>h reportada (m)</th><th>σ Latitude (m)</th><th>σ Longitude (m)</th><th>σ h (m)</th></tr></thead>
                  <tbody>{topconPreview.points.map(p=>{const est=p.sigma_n_m==null?p.sigma_vector_estimate:null;
                    const fmt=(v:number)=>v.toLocaleString("pt-BR",{minimumFractionDigits:3,maximumFractionDigits:3});
                    return <tr key={p.name}><td>{p.name}</td><td>{p.point_role==="CONTROL"?"Controle":"A classificar"}</td>{[p.ellipsoidal_height_reported_m,p.sigma_n_m,p.sigma_e_m,p.sigma_u_m].map((v,i)=><td key={i}>{typeof v==="number"&&Number.isFinite(v)?fmt(v)
                      :est&&i>0?<span title={"Estimado pelo vetor "+est.baselines.join(", ")+"; ainda não confirmado"}>~{fmt([0,est.sigma_lat_m,est.sigma_lon_m,est.sigma_h_m][i])} (vetor)</span>:"—"}</td>)}</tr>;})}</tbody>
                </table><p className="pecas-note">Valores originais reportados. A base não integra automaticamente o perímetro. Confirme datum e época antes da exportação.</p>
                {topconPreview.points.some(p=>p.sigma_n_m==null&&p.sigma_vector_estimate)&&<div className="pecas-warning" role="status" style={{display:"grid",gap:6}}>
                  <span>{topconPreview.points.filter(p=>p.sigma_n_m==null&&p.sigma_vector_estimate).length} ponto(s) sem desvio padrão no relatório (o ajustamento não foi exportado).
                    Os valores com "~" são estimados pelos vetores: σ Latitude = σ Longitude = Horz RMS e σh = Vert RMS do pior vetor. Valor 0,000 é recusado na ODS final, e a precisão da base não está somada: prefira o relatório ajustado.</span>
                  <button type="button" className="pecas-secondary" onClick={useVectorSigmaEstimates}>Usar os σ estimados pelos vetores (confirmo como RT)</button>
                </div>}</div>}
              </>}
              {premiumStep===1 && <>
                <h4>Vértices GNSS que compõem o imóvel</h4>
                <p>Escolha os marcos e confirme sua ordem. Os códigos SIGEF não alteram
                  os identificadores originais do processamento TOPCON.</p>
                {!topconPreview&&<p className="pecas-warning" role="status">
                  Ainda não há processamento TOPCON. Volte ao passo 1.</p>}
                {topconPreview&&<div className="pecas-table-wrap"><table className="pecas-table">
                  <thead><tr><th>Incluir</th><th>Ordem</th><th>Ponto TOPCON</th>
                    <th>Código SIGEF</th><th>Precisão GNSS</th><th>Reordenar</th></tr></thead>
                  <tbody>{[
                    // Perímetro na ordem final: marcos M, pontos P e os V calculados (PA1/PA2…).
                    ...topconBoundary.filter(p=>p.derived_calculation||topconPreview.points.some(source=>source.name===p.name&&source.point_role!=="CONTROL")),
                    ...topconPreview.points.filter(p=>p.point_role!=="CONTROL"&&!replacedByV.has(p.name)&&!topconBoundary.some(selected=>selected.name===p.name)),
                  ].map(p=>{
                      const i=topconBoundary.findIndex(item=>item.name===p.name);
                      const selected=i>=0?topconBoundary[i]:null;
                      const derived=Boolean(selected?.derived_calculation);
                      const support=derived?String((selected?.derived_calculation as {vertex?:{support_point?:string}}|null)?.vertex?.support_point??""):"";
                      return <tr key={p.name} style={derived?{background:"#f1f7f4"}:undefined}>
                        <td><input aria-label={"Selecionar "+p.name} type="checkbox"
                          checked={Boolean(selected)} disabled={derived}
                          title={derived?"Vértice calculado: para retirar, use Desfazer inserção no espaço de construção de vértices.":undefined}
                          onChange={e=>{
                            setTopconReview(null);setSigefParcelReview(null);
                            setSigefValidatedSignature("");
                            setTopconBoundary(current=>e.target.checked?
                              [...current,boundaryEntryFrom(p as NonNullable<typeof topconPreview>["points"][number])]:
                              current.filter(item=>item.name!==p.name));
                          }}/></td>
                        <td>{selected?i+1:"—"}</td>
                        <td><strong>{p.name}</strong>{derived&&<small style={{display:"block",color:"#2f5d50"}}>
                          {selected?.sigef_method||"V"} calculado{support?" · apoio "+support:""}</small>}</td>
                        <td>{selected?<input aria-label={"Código SIGEF "+p.name}
                          value={selected.sigef_vertex_code} onChange={e=>
                            setTopconBoundary(old=>old.map(item=>item.name===p.name?
                              {...item,sigef_vertex_code:e.target.value}:item))}/>:"—"}</td>
                        <td>{p.sigma_hz_m!=null?p.sigma_hz_m.toFixed(3)+" m":"Não fornecida"}</td>
                        <td>{selected&&<span className="geo97-order-actions">
                          <button type="button" aria-label={"Subir "+p.name}
                            disabled={i===0} onClick={()=>{setTopconReview(null);setSigefParcelReview(null);setSigefValidatedSignature("");setTopconBoundary(old=>{
                              const next=[...old];[next[i-1],next[i]]=[next[i],next[i-1]];return next;
                            });}}>↑</button>
                          <button type="button" aria-label={"Descer "+p.name}
                            disabled={i===topconBoundary.length-1} onClick={()=>{setTopconReview(null);setSigefParcelReview(null);setSigefValidatedSignature("");setTopconBoundary(old=>{
                              const next=[...old];[next[i+1],next[i]]=[next[i],next[i+1]];return next;
                            });}}>↓</button></span>}</td>
                      </tr>;
                    })}</tbody></table></div>}
                {replacedByV.size>0&&<p className="pecas-note">Substituídos pelos V calculados (não entram no perímetro;
                  ficam como base de cálculo no relatório): {Array.from(replacedByV.keys()).join(", ")}.</p>}
                {topconPreview&&<div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap",marginTop:8}}>
                  <button type="button" className="pecas-secondary" onClick={buildAutoPolygon}>Montar poligonal automaticamente</button>
                  <button type="button" className="pecas-secondary" disabled={!topconBoundary.length} onClick={copyReportNames}>Copiar nomes do relatório nos códigos SIGEF</button>
                  {autoPolygonNotice&&<span role="status" className="pecas-note">{autoPolygonNotice}</span>}
                </div>}
                <p className="geo96-next-step">{topconBoundary.length} marcos na sequência.
                  A pré-validação SIGEF e a edição manual de sigmas são procedimentos
                  separados desta seleção.</p>
              </>}
              {premiumStep===STEP_ALT && <>
                <h4>Altitudes normais — IBGE hgeoHNOR2020</h4>
                <div className="geo-steps">
                  <section className="geo-step-card">
                    <span className="geo-step-num">1</span>
                    <div><strong>Baixe o arquivo de entrada</strong>
                      <p>{topconBoundary.length} vértices da sequência (ID, latitude e longitude em SIRGAS2000).</p>
                      {(()=>{const sem=topconBoundary.filter(p=>factorOf(p.name)==="");
                        const algum=topconBoundary.some(p=>String(verticalFactors[p.name]??"").trim()!=="");
                        return algum&&sem.length>0&&<p className="pecas-warning" style={{marginTop:0}}>
                          {sem.length} ponto(s) ainda sem fator do IBGE ({sem.slice(0,6).map(p=>p.sigef_vertex_code||p.name).join(", ")}{sem.length>6?"…":""}).
                          Exporte de novo: o arquivo sai com todos os pontos atuais, incluindo os V construídos.</p>;})()}
                      <button type="button" className="pecas-primary" disabled={!topconBoundary.length} onClick={exportIbgeBatch}>
                        ⬇ Exportar pontos para o IBGE (.txt)</button></div>
                  </section>
                  <section className="geo-step-card">
                    <span className="geo-step-num">2</span>
                    <div><strong>Envie esse arquivo no site do IBGE</strong>
                      <p>No serviço hgeoHNOR2020, escolha o arquivo baixado no passo 1 e baixe o resultado (<code>saida.txt</code>).</p>
                      <a className="geo-link-button" href={IBGE_HGEOHNOR_URL} target="_blank" rel="noopener noreferrer">
                        Abrir o hgeoHNOR2020 no site do IBGE ↗</a></div>
                  </section>
                  <section className="geo-step-card">
                    <span className="geo-step-num">3</span>
                    <div><strong>Importe o resultado do IBGE</strong>
                      <p>Os fatores η são aplicados sem alterar o h original.</p>
                      <label className="geo-dropzone">
                        <span>📂 Clique aqui para escolher o <code>saida.txt</code> (ou .csv) devolvido pelo IBGE</span>
                        <input type="file" accept=".txt,.csv" onChange={e=>{
                          const file=e.currentTarget.files?.[0];
                          if(file)void importIbgeBatch(file);
                          e.currentTarget.value="";
                        }}/></label></div>
                  </section>
                </div>
                <label className="pecas-field"><span>Modelo de conversão</span>
                  <select value={verticalModel} onChange={e=>
                    setVerticalModel(e.target.value as "hgeoHNOR2020"|"MAPGEO2015")}>
                    <option value="hgeoHNOR2020">hgeoHNOR2020 · altitude normal</option>
                    <option value="MAPGEO2015">MAPGEO2015 · altitude ortométrica</option>
                  </select></label>
                {ibgeBatchNotice&&<p role="status" className="geo96-next-step">{ibgeBatchNotice}</p>}
                {verticalError&&<p role="alert" className="pecas-warning">{verticalError}</p>}
                <div className="pecas-table-wrap"><table className="pecas-table">
                  <thead><tr><th>Marco</th><th>h (m)</th><th>Fator η (m)</th><th>HN (m)</th></tr></thead>
                  <tbody>{topconBoundary.map(p=>{
                    const result=verticalCalculated?.find(x=>x.name===p.name);
                    return <tr key={p.name}><td style={{whiteSpace:"nowrap"}}>{p.sigef_vertex_code||p.name}</td>
                      <td>{p.ellipsoidal_height_m?.toFixed(3)??"—"}</td>
                      <td title={String(verticalFactors[p.name]??"").trim()===""&&refFactor(p.name)?"Média dos fatores de "+refFactor(p.name)!.refs.join(", ")+" (pontos de apoio do V)":undefined}>
                        {String(verticalFactors[p.name]??"").trim()!==""?verticalFactors[p.name]:refFactor(p.name)?refFactor(p.name)!.value+" (média dos apoios)":"—"}</td>
                      <td>{result?.normal_height_m?.toFixed(3)??"Pendente"}</td>
                    </tr>;
                  })}</tbody></table></div>
                <label className="pecas-check"><input type="checkbox" checked={topconBoundary.length>0&&topconBoundary.every(p=>Boolean(verticalConfirmed[p.name]||p.height_reference_confirmed))} onChange={e=>{const checked=e.target.checked;setVerticalConfirmed(Object.fromEntries(topconBoundary.map(p=>[p.name,checked])));setTopconBoundary(old=>old.map(p=>({...p,height_reference_confirmed:checked})));setVerticalCalculated(null);setVerticalError("");setSigefValidatedSignature("");}}/>Confirmo que as alturas h da tabela são elipsoidais em SIRGAS2000, conforme o processamento GNSS e a conferência de referencial.</label>
                <button type="button" className="pecas-primary" disabled={verticalLoading||!topconBoundary.length||!topconBoundary.every(p=>Boolean(verticalConfirmed[p.name]||p.height_reference_confirmed))}
                  onClick={()=>void calculateVertical()}>
                  {verticalLoading?"Calculando…":"Calcular altitudes normais"}
                </button>
                {topconBoundary.some(p=>p.derived_calculation&&!["PS4","PB1","PS1"].includes(p.sigef_method))&&<p className="pecas-note">
                  Vértices V calculados (PA1/PA2/PT8): h = média das altitudes dos vértices de referência (MTGIR 3.3) e
                  HN = h − η, com η do IBGE na posição do próprio V.</p>}
                {topconBoundary.some(p=>["PS4","PB1","PS1"].includes(p.sigef_method))&&<p className="pecas-note">A altitude dos V por PS4, PB1 ou PS1 exige fonte adicional
                  tecnicamente apropriada; não será estimada como se fosse GNSS.</p>}
              </>}
              {premiumStep===STEP_BUILD && <>
                <h4>Construção de vértices adicionais</h4>
                <p>Se os marcos GNSS já definem todo o perímetro, dispense esta etapa. Caso contrário, abra o editor e escolha o método de posicionamento adequado.</p>
                <label className="pecas-check">
                  <input type="checkbox" checked={constructionRequested||hasAdditionalVertices} disabled={actionBusy||!topconPreview||topconBoundary.length<2}
                    onChange={e=>{if(e.target.checked){setConstructionSkipped(false);setConstructionRequested(true);setPendingMethod("");}else void skipAdditionalVertices();}}/>
                  Preciso construir vértices adicionais (facultativo)
                </label>
                <p className="pecas-note">{constructionSkipped?"Dispensado — prossiga com os vértices existentes.":constructionRequested||hasAdditionalVertices?"Construção habilitada — escolha o método no editor.":"Sem seleção — confirme a dispensa ou marque para construir."}</p>
                {!constructionSkipped&&!constructionRequested&&!hasAdditionalVertices&&<button type="button" className="pecas-secondary" disabled={actionBusy} onClick={()=>void skipAdditionalVertices()}>Continuar sem vértices adicionais</button>}
                {actionError&&<p role="alert" className="pecas-warning">{actionError}</p>}
                {(constructionRequested||hasAdditionalVertices)&&<label className="pecas-field">
                  <span>Método de posicionamento</span>
                  <select value={pendingMethod||(hasAdditionalVertices?constructionMethod:"")} onChange={e=>setPendingMethod(e.target.value as typeof pendingMethod)}>
                    <option value="" disabled>Escolha o método…</option>
                    <option value="PA1">PA1 — Paralela (tipo V)</option>
                    <option value="PA2">PA2 — Interseção (tipo V)</option>
                    <option value="PT8">PT8 — Alinhamento (tipo M/P)</option>
                    <option value="PS1">PS1 — Aerofotogrametria</option>
                    <option value="PS4">PS4 — Sensores orbitais (tipo V, pré-restituição)</option>
                    <option value="PB1">PB1 — Base cartográfica com precisão conhecida</option>
                  </select></label>}
                {(constructionRequested||hasAdditionalVertices)&&<button type="button" className="pecas-primary"
                  disabled={!topconPreview||topconBoundary.length<2||actionBusy||!(pendingMethod||hasAdditionalVertices)}
                  onClick={openAdditionalVertices}>Abrir espaço de trabalho de vértices</button>}
                {pb1Draft.length>0&&<button type="button" className="pecas-secondary" disabled={actionBusy} onClick={()=>void downloadPb1Report()}>Baixar relatório técnico PB1 (PDF)</button>}
                {pb1Ready&&<p className="geo96-next-step">PB1: traçado preliminar com {pb1Draft.length} vértices V. Confira a parcela na próxima etapa.</p>}
                {ps4Ready&&<div className="geo97-adopt-banner" role="status">
                  <strong>Poligonal fechada com {ps4Closure.names.length} vértices.</strong>
                  <p>A prévia e o PDF de cinco marcos são diferentes até aplicar
                    o novo perímetro à parcela de trabalho.</p>
                  <button type="button" className="pecas-primary"
                    onClick={adoptPs4WorkingParcel}>
                    Aplicar geometria M–V à parcela preliminar
                  </button>
                </div>}

              </>}
              {premiumStep===1&&<details className="pecas-advanced"><summary>Editar precisões dos marcos GNSS</summary><label className="pecas-field"><span>Importar precisões individuais ajustadas (CSV)</span><input type="file" accept=".csv,.txt" onChange={e=>{const file=e.currentTarget.files?.[0];if(file)void importAdjustedSigmas(file);e.currentTarget.value="";}}/></label><p className="pecas-note">ID;SIGMA_E;SIGMA_N;SIGMA_H (m). RMS de linhas de base não substitui precisões individuais.</p><div className="pecas-table-wrap"><table className="pecas-table"><thead><tr><th>Marco</th><th>σE (m)</th><th>σN (m)</th><th>σh (m)</th></tr></thead><tbody>{topconBoundary.map((p,i)=><tr key={p.name}><td style={{whiteSpace:"nowrap"}}>{p.sigef_vertex_code||p.name}</td>{(["sigma_lon_m","sigma_lat_m","sigma_h_m"] as const).map(k=><td key={k}><input style={{minWidth:72,width:"100%"}} aria-label={p.name+" "+k} type="number" min="0" step="any" value={p[k]??""} onChange={e=>updateBoundaryPoint(i,{[k]:e.target.value===""?null:Number(e.target.value)})}/></td>)}</tr>)}</tbody></table></div></details>}
              <details className="pecas-advanced"><summary>Ferramentas legadas (transição)</summary><button type="button" className="pecas-secondary" onClick={()=>setShowAllTasks(true)}>Abrir ferramentas anteriores</button></details>
            </div>
            {premiumStep===1&&topconPreview&&<div className="geo97-map-aside"><BoundaryOrderMap points={topconPreview.points} ordered={topconBoundary}/></div>}
            {premiumStep===STEP_BUILD&&<div className="geo97-map-aside">
              <SituationMapPreview
                geometry={displaySituationGeometry}
                geometryKey={displaySituationKey}
                saved={chosen.length?situationSaved:null}
                onSave={onSaveSituation}
                vertexNames={displayVertexNames}
                showVertices={Boolean(previewTopconGeometry || chosen.length)}
                previewBasemap={previewTopconGeometry?"osm":"satellite"}
                ps4Draft={ps4Draft}
                ps4ClosureGeometry={ps4PreviewGeometry}
              />
            </div>}
          </div>
        )}
        {stage === 0 && showAllTasks && (
          <div className="pecas-data-layout">
            <div className="pecas-card geo96-main-card">
              <div className="geo96-section-heading">
                <small>ETAPA {premiumStep + 1} · IMÓVEL</small>
                <h3>{premiumSteps[premiumStep].stage === 0
                  ? premiumSteps[premiumStep].title : "Dados do imóvel"}</h3>
                <p>Selecione o próximo procedimento na navegação à esquerda. O sistema mantém
                  os resultados GNSS originais e fornece feedback em cada etapa.</p>
              </div>
              <div className="geo96-task-strip" aria-label="Atalhos do processamento">
                {premiumSteps.slice(0,5).map((item,index) => (
                  <button type="button" key={item.title} onClick={() => jumpToWorkflow(index)}
                    className={premiumStep===index ? "current" : ""}>
                    <span>{index+1}</span>{item.title}
                  </button>
                ))}
              </div>
              <div className="geo96-next-step" role="status">
                <strong>Próxima ação recomendada:</strong> {topconBoundary.length === 0
                  ? "Importe o processamento GNSS para iniciar a peça."
                  : !ps4Ready && ps4Draft.length
                    ? "Abra Construção PS4, confira o segmento M–V–M e feche a prévia."
                    : ps4Ready
                      ? "Prévia PS4 fechada: confira a tabela consolidada e salve a peça."
                      : "Confira os vértices importados; ajustes de sigmas são facultativos para a prévia."}
              </div>
              <div id="geo96-import" className="pecas-card geo96-task-card" aria-label="Pré-validação do processamento TOPCON Tools">
                <h4>Importar processamento GNSS — TOPCON Tools</h4>
                <p>Arquivo HTML/HTM, XLSX ou PDF textual. Extração preliminar dos pontos e das precisões; a importação não converte automaticamente estações de controle em vértices SIGEF.</p>
                <input
                  type="file"
                  accept=".html,.htm,.xlsx,.pdf"
                  aria-label="Selecionar relatório TOPCON Tools"
                  disabled={topconLoading}
                  onChange={(event) => {
                    const file = event.currentTarget.files?.[0];
                    if (file) void importTopcon(file);
                    event.currentTarget.value = "";
                  }}
                />
                {topconLoading && <p role="status">Interpretando relatório de processamento...</p>}
                {topconError && <p className={topconError.startsWith("Pendência de pré-validação SIGEF") ? "pecas-note" : "pecas-warning"} role="status">{topconError}</p>}
                {topconPreview && (
                  <div>
                    <p><strong>{topconPreview.point_count} pontos extraídos</strong> de {topconPreview.filename}.
                      Referencial: {topconPreview.project.datum || "não identificado"};
                      projeção: {topconPreview.project.projection || "não identificada"}.</p>
                    <p><strong>Pré-validação:</strong> {topconPreview.checks.errors.length} erro(s)
                      e {topconPreview.checks.warnings.length} ressalva(s).
                      A geração ODS dependerá da classificação dos vértices,
                      confrontações, altura elipsoidal e revisão pelo responsável técnico.</p>
                    {topconPreview.checks.errors.map((message, index) => (
                      <p key={index} className="pecas-warning" role="alert">{message}</p>
                    ))}
                    {topconPreview.checks.warnings.map((message, index) => (
                      <p key={index} className="pecas-note">{message}</p>
                    ))}
                    <div style={{ overflowX: "auto" }}>
                      <table>
                        <thead><tr><th>Ponto TOPCON</th><th>N (m)</th><th>E (m)</th>
                          <th>Elevação informada (m)</th><th>σ horizontal (m)</th><th>Função</th></tr></thead>
                        <tbody>
                          {topconPreview.points.map((point) => (
                            <tr key={point.name}>
                              <td>{point.name}</td>
                              <td>{point.northing_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })}</td>
                              <td>{point.easting_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })}</td>
                              <td>{point.elevation_reported_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })}</td>
                              <td>{point.sigma_hz_m?.toLocaleString("pt-BR", { maximumFractionDigits: 3 }) ?? "—"}</td>
                              <td>{point.point_role === "CONTROL" ? "Controle" : "A classificar"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div id="geo96-vertices" className="pecas-card geo96-task-card" aria-label="Revisão de perímetro TOPCON">
                      <div className="geo96-task-eyebrow">02 · SELEÇÃO DOS VÉRTICES</div>
                      <h4>Vértices do divisor</h4>
                      <p className="geo96-helper">Revise os códigos SIGEF, escolha os marcos integrantes
                        do perímetro e ajuste a sequência antes de prosseguir. As coordenadas
                        importadas não são sobrescritas por esta visualização.</p>
                      <p>Selecione apenas pontos integrantes do limite, informe os dados técnicos
                        confirmados e organize o percurso horário a partir do vértice mais ao norte.
                        A elevação TOPCON não é interpretada automaticamente como altura SIRGAS2000.
                        Atribua número e denominação aos vértices de cada parcela.</p>
                      <p><strong>Altura do relatório:</strong> o campo "Alt Elip WGS84" é
                        carregado como valor informado e editável. É necessário conferir
                        o referencial SIRGAS2000 e a época das coordenadas antes de
                        confirmar "h" para uso no SIGEF.</p>
                      <p><strong>Método e limite:</strong> selecione os códigos segundo o método
                        efetivamente aplicado e o tipo de divisa constatado em campo;
                        o relatório não identifica automaticamente essas classificações.</p>
                      <div style={{ overflowX: "auto" }}>
                        <table>
                          <thead><tr><th>Selecionar</th><th>Ponto</th><th>Código SIGEF</th>
                            <th>Parcela nº</th><th>Denominação da parcela</th><th>Altura elipsoidal (m)</th><th>Método</th><th>Tipo limite</th>
                            <th>Confrontante seguinte</th><th>Ordem</th></tr></thead>
                          <tbody>
                            {[...topconPreview.points.filter((point) => point.point_role !== "CONTROL"),
                               ...topconBoundary.filter((point) => !topconPreview.points.some((source) => source.name === point.name))]
                               .map((point) => {
                                const index = topconBoundary.findIndex((selected) => selected.name === point.name);
                                const selected = index >= 0 ? topconBoundary[index] : null;
                                return <tr key={point.name}>
                                  <td><input type="checkbox" aria-label={`Incluir ${point.name} no perímetro`}
                                    checked={Boolean(selected)} onChange={(event) => {
                                      setTopconReview(null);
                                      setSigefParcelReview(null);
                                       setSigefValidatedSignature("");
                                      setTopconBoundary((current) => event.target.checked
                                        ? [...current, { ...point, point_role: "BOUNDARY",
                                          sigef_vertex_code: "", parcel_number: "1",
                                           parcel_name: data.title || "Parcela 1",
                                           ellipsoidal_height_m: point.ellipsoidal_height_reported_m ?? null,
                                          sigma_lon_m: point.sigma_e_m ?? null,
                                          sigma_lat_m: point.sigma_n_m ?? null,
                                          sigma_h_m: point.sigma_u_m ?? null,
                                          sigma_reference_confirmed: false,
                                          height_reference_confirmed: false,
                                          confrontant_cns: "", confrontant_registration: "",
                                          sigef_method: "", boundary_type: "", confrontant: "" }]
                                        : current.filter((item) => item.name !== point.name));
                                    }} /></td>
                                  <td>{point.name}
                                     {!topconPreview.points.some((source) => source.name === point.name)
                                       && <small> · calculado</small>}
                                   </td>
                                  <td><input aria-label={`Código SIGEF ${point.name}`} disabled={!selected}
                                    value={selected?.sigef_vertex_code ?? ""}
                                    onChange={(event) => updateBoundaryPoint(index, { sigef_vertex_code: event.target.value })} /></td>
                                  <td><input aria-label={`Parcela do ponto ${point.name}`} disabled={!selected}
                                     value={selected?.parcel_number ?? ""}
                                     onChange={(event) => updateBoundaryPoint(index, { parcel_number: event.target.value })} /></td>
                                   <td><input aria-label={`Denominação da parcela ${point.name}`} disabled={!selected}
                                     value={selected?.parcel_name ?? ""}
                                     onChange={(event) => updateBoundaryPoint(index, { parcel_name: event.target.value })} /></td>
                                   <td><input key={`${point.name}:h:${loadedTopconRevision ?? 0}`}
                                    aria-label={`Altura elipsoidal ${point.name}`} disabled={!selected}
                                    inputMode="decimal" placeholder="Confirmar h"
                                    defaultValue={selected?.ellipsoidal_height_m ?? ""}
                                    onBlur={(event) => {
                                      const value = event.target.value.trim().replace(",", ".");
                                      if (value !== "" && !Number.isFinite(Number(value))) return;
                                      updateBoundaryPoint(index, { ellipsoidal_height_m:
                                        value === "" ? null : Number(value) });
                                    }} /></td>
                                  <td><select aria-label={`Método ${point.name}`} disabled={!selected}
                                    value={selected?.sigef_method ?? ""}
                                    onChange={(event) => updateBoundaryPoint(index, { sigef_method: event.target.value })}>
                                    <option value="">Selecione o método</option>
                                    {SIGEF_POSITION_METHODS.map(([code, label]) => <option key={code} value={code}>
                                      {code} — {label}
                                    </option>)}
                                  </select></td>
                                  <td><select aria-label={`Tipo de limite ${point.name}`} disabled={!selected}
                                    value={boundarySelection(selected?.boundary_type,selected?.boundary_detail)}
                                    onChange={(event) => {
                                      const [code,detail]=event.target.value.split("|");
                                      updateBoundaryPoint(index,{boundary_type:code,boundary_detail:detail??""});
                                    }}>
                                    <option value="">Selecione a divisa</option>
                                    {[...SIGEF_BOUNDARY_TYPES].sort((a,b)=>a[1].localeCompare(b[1],"pt-BR")).map(([code,label])=><option key={code+"|"+label} value={code+"|"+label}>{label}</option>)}
                                  </select>
                                  </td>
                                  <td><input aria-label={`Confrontante ${point.name}`} disabled={!selected}
                                    value={selected?.confrontant ?? ""}
                                    onChange={(event) => updateBoundaryPoint(index, { confrontant: event.target.value })} /></td>
                                  <td>{selected && <span>
                                    {index + 1} <button type="button" disabled={index === 0}
                                      onClick={() => moveBoundaryPoint(index, -1)}>↑</button>
                                    <button type="button" disabled={index === topconBoundary.length - 1}
                                      onClick={() => moveBoundaryPoint(index, 1)}>↓</button>
                                  </span>}</td>
                                </tr>;
                              })}
                          </tbody>
                        </table>
                      </div>
                      <div id="geo96-sigmas" className="pecas-card geo96-task-card" aria-label="Precisões SIGEF">
                        <h4>Precisões e confrontantes · conferência opcional</h4>
                        <p className="geo96-sigma-principle" role="note">
                          <Check size={16}/> O sistema preserva os valores efetivamente extraídos do TOPCON.
                          Os campos de σ Longitude e σ Latitude permanecem facultativos durante a elaboração
                          preliminar. A exportação SIGEF exige os dados técnicos previstos pelo seu esquema,
                          sem atribuir valores inexistentes nem confundir RMS de vetores com σ de coordenadas.
                        </p>
                        <details className="geo96-optional-section">
                          <summary>Ajustes avançados de sigmas e referências · opcional</summary>
                        <p className="pecas-note">As precisões individuais σE/σN são necessárias à pré-validação
                          oficial, mas <strong>não são exigidas para desenhar, fechar e salvar a poligonal preliminar PS4</strong>.
                          Não preencha valores estimados nem reaproveite os RMS das linhas de base.</p>
                        <label className="pecas-field"><span>Importar precisões de todos os pontos ajustados (CSV)</span>
                          <input type="file" accept=".csv,.txt,text/csv,text/plain"
                            onChange={e=>{
                              const file=e.currentTarget.files?.[0];
                              if(file)void importAdjustedSigmas(file);
                              e.currentTarget.value="";
                            }}/>
                        </label>
                        <p className="pecas-note">Formato: ID;SIGMA_E;SIGMA_N;SIGMA_H (metros).
                          Aceita o nome TOPCON ou código SIGEF. Valores importados precisam ser conferidos pelo RT.
                          Sem relatório de ajustamento individual, mantenha esta etapa pendente.</p>
                        {sigmaImportFeedback && <p role="status" className="pecas-note">{sigmaImportFeedback}</p>}
                        <p><strong>Valores individuais:</strong> {topconBoundary.filter(p =>
                          p.sigma_lon_m !== null && p.sigma_lat_m !== null).length}
                          /{topconBoundary.length} vértices com valores disponíveis.
                          {topconBoundary.filter(p => p.sigma_reference_confirmed).length}
                          /{topconBoundary.length} confirmações técnicas registradas.</p>
                        <button type="button" className="pecas-secondary"
                          disabled={!topconBoundary.length}
                          onClick={() => {
                            const valid=(v:number|null|undefined):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>0;
                            const first=(...values:Array<number|null|undefined>)=>values.find(valid)??null;
                            const next=topconBoundary.map(point=>{
                              const source=topconPreview?.points.find(p=>p.name===point.name);
                              const lon=first(point.sigma_lon_m,point.sigma_e_m,source?.sigma_e_m);
                              const lat=first(point.sigma_lat_m,point.sigma_n_m,source?.sigma_n_m);
                              const alt=first(point.sigma_h_m,point.sigma_u_m,source?.sigma_u_m);
                              return {...point,sigma_lon_m:lon,sigma_lat_m:lat,sigma_h_m:alt,
                                sigma_reference_confirmed:point.sigma_reference_confirmed===true};
                            });
                            setTopconBoundary(next);
                            const confirmed=next.filter(p=>p.sigma_lon_m!==null&&p.sigma_lat_m!==null&&p.sigma_h_m!==null).length;
                            setSigmaImportFeedback(confirmed+" de "+next.length+
                              " vértices com os três sigmas disponíveis na tabela avançada. "+
                              (confirmed<next.length?"Os valores ausentes precisam do relatório de pontos ajustados; RMS de linha de base não será usado como substituto.":""));
                            setTopconReview(null); setSigefParcelReview(null);
                            setSigefValidatedSignature("");
                          }}>Confirmar sigmas individuais preenchidos</button>
                        <p className="pecas-note" role="status">A ação confirma apenas valores
                          já presentes. Para preencher automaticamente os campos avançados,
                          importe o quadro de pontos ajustados do TOPCON; quando não existem
                          sigmas individuais, os campos permanecem vazios e facultativos.
                          A validação geométrica não depende desta ação.</p>
                        <p><strong>Revisão assistida:</strong> {topconBoundary.filter((p) =>
                          p.sigma_lon_m !== null && p.sigma_lat_m !== null).length}
                          /{topconBoundary.length} vértices com sigmas horizontalmente preenchidos;
                          {topconBoundary.filter((p) => p.height_reference_confirmed).length}
                          /{topconBoundary.length} alturas confirmadas.</p>
                        <p>Os RMS das linhas de base são detectados automaticamente.
                          A incerteza η importada do IBGE refere-se à conversão vertical e não preenche
                          σ Longitude/σ Latitude. Esta pendência não invalida a conversão HN já concluída.
                          Para sugerir sigmas individuais, importe no TOPCON o quadro
                          de desvios-padrão dos pontos ajustados (N, E e U) ou a matriz
                          de covariância. A conferência de referencial e a confirmação
                          técnica serão tratadas na revisão de exportação.</p>
                        <p><strong>Dados do TOPCON — vetores GNSS:</strong> os RMS horizontal e
                          vertical e σX/Y/Z são apresentados abaixo para conferência.
                          Não equivalem automaticamente aos sigmas das coordenadas ajustadas
                          de cada vértice exigidos pela ODS.</p>
                        {Boolean(topconPreview.observations?.length) && <div style={{ overflowX: "auto" }}>
                          <table>
                            <thead><tr><th>Vetor</th><th>RMS horizontal</th><th>RMS vertical</th>
                              <th>σX</th><th>σY</th><th>σZ</th><th>Solução</th></tr></thead>
                            <tbody>{topconPreview.observations?.map((obs) => <tr key={obs.baseline}>
                              <td>{obs.baseline}</td>
                              <td>{obs.horizontal_rms_m.toLocaleString("pt-BR")} m</td>
                              <td>{obs.vertical_rms_m.toLocaleString("pt-BR")} m</td>
                              <td>{obs.sigma_x_m.toLocaleString("pt-BR")} m</td>
                              <td>{obs.sigma_y_m.toLocaleString("pt-BR")} m</td>
                              <td>{obs.sigma_z_m.toLocaleString("pt-BR")} m</td>
                              <td>{obs.solution_type}</td>
                            </tr>)}</tbody>
                          </table>
                        </div>}
                        <p>O sigma horizontal Topcon não substitui automaticamente as precisões
                          separadas de longitude e latitude exigidas na ODS. Informe os valores
                          confirmados pelo processamento e confirme a referência de h.</p>
                        <details className="pecas-advanced"><summary>Correções individuais de sigmas e confrontantes (avançado · totalmente facultativo)</summary><p>Abra somente quando precisar revisar valores individuais.</p><div style={{ overflowX: "auto" }}>
                          <table>
                            <thead><tr><th>Vértice</th><th>σ Longitude (m)</th>
                              <th>σ Latitude (m)</th><th>σ h (m)</th><th>h confirmada</th>
                              <th>CNS confrontante</th><th>Matrícula confrontante</th></tr></thead>
                            <tbody>{topconBoundary.map((point, index) => <tr key={point.name}>
                              <td>{point.sigef_vertex_code || point.name}
                                {point.derived_physical_altitude_m != null && <p>
                                  {point.derived_physical_model}:{" "}
                                  {point.derived_physical_altitude_m.toLocaleString("pt-BR")} m
                                  <small> (h elipsoidal pendente)</small>
                                </p>}
                                {point.sigma_suggestion_e_m != null &&
                                  point.sigma_suggestion_n_m != null && <div>
                                    <small>Calculados: E={point.sigma_suggestion_e_m.toLocaleString("pt-BR")},
                                      N={point.sigma_suggestion_n_m.toLocaleString("pt-BR")} m</small>
                                    <button type="button" className="pecas-secondary"
                                      onClick={() => {
                                        if (!window.confirm(
                                          "Confirmo que conferi o cálculo e a metodologia dos sigmas " +
                                          "para " + point.name + " e aprovo seu uso no rascunho técnico."
                                        )) return;
                                        updateBoundaryPoint(index, {
                                          sigma_lon_m: point.sigma_suggestion_e_m ?? null,
                                          sigma_lat_m: point.sigma_suggestion_n_m ?? null,
                                          sigma_h_m: point.sigma_suggestion_h_m ?? null,
                                          sigma_reference_confirmed: true,
                                        });
                                      }}>Confirmar sigmas calculados</button>
                                  </div>}
                              </td>
                              {(["sigma_lon_m", "sigma_lat_m", "sigma_h_m"] as const)
                                .map((field) => <td key={field}>
                                  <input key={`${point.name}:${field}`}
                                     aria-label={`${field} ${point.name}`} inputMode="decimal"
                                     value={point[field] ?? ""}
                                     onChange={(event) => {
                                       const value = event.target.value.trim().replace(",", ".");
                                       if (value !== "" && !Number.isFinite(Number(value))) return;
                                       updateBoundaryPoint(index, {
                                         [field]: value === "" ? null : Number(value),
                                       });
                                     }} />
                                </td>)}
                              <td><input type="checkbox" aria-label={`Confirmar h ${point.name}`}
                                checked={point.height_reference_confirmed}
                                onChange={(event) => {
                                  updateBoundaryPoint(index, {
                                    height_reference_confirmed: event.target.checked,
                                  });
                                  setVerticalConfirmed((old) => ({
                                    ...old, [point.name]: event.target.checked,
                                  }));
                                }} /></td>
                              <td><input aria-label={`CNS confrontante ${point.name}`}
                                value={point.confrontant_cns}
                                onChange={(event) => updateBoundaryPoint(index, {
                                  confrontant_cns: event.target.value,
                                })} /></td>
                              <td><input aria-label={`Matrícula confrontante ${point.name}`}
                                value={point.confrontant_registration}
                                onChange={(event) => updateBoundaryPoint(index, {
                                  confrontant_registration: event.target.value,
                                })} /></td>
                            </tr>)}</tbody>
                          </table>
                        </div>
                         </details>
                        </details>
                      </div>
                       
                      <div id="geo96-altimetry" className="pecas-card geo96-task-card" aria-label="Conversão altimétrica IBGE">
                        <h4>Conversão altimétrica — IBGE</h4>
                        <p>A ODS SIGEF utiliza a altura elipsoidal (h). A altitude normal ou
                          ortométrica é complementar e depende do fator do modelo escolhido.
                          Confirme individualmente que h está referido ao SIRGAS2000.</p>
                        <label className="pecas-field"><span>Modelo do fator</span>
                          <select value={verticalModel} onChange={(event) => {
                            setVerticalModel(event.target.value as "hgeoHNOR2020" | "MAPGEO2015");
                            setVerticalCalculated(null);
                          }}>
                            <option value="hgeoHNOR2020">IBGE hgeoHNOR2020 — altitude normal (HN)</option>
                            <option value="MAPGEO2015">IBGE MAPGEO2015 — altitude ortométrica (H)</option>
                          </select>
                        </label>
                        <label className="pecas-field"><span>Origem dos fatores (protocolo/modelo)</span>
                          <input value={verticalOrigin} onChange={(event) => {
                            setVerticalOrigin(event.target.value); setVerticalCalculated(null);
                          }} />
                        </label>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
                          <button type="button" className="pecas-secondary" onClick={exportIbgeBatch}
                            disabled={topconBoundary.length === 0 || verticalModel !== "hgeoHNOR2020"}>
                            Exportar todos os pontos para o IBGE (.txt)
                          </button>
                          <label className="pecas-field">
                            <span>Importar fatores em lote (.csv / .txt delimitado)</span>
                            <input type="file" accept=".csv,.txt,text/csv,text/plain"
                              aria-label="Selecionar arquivo de fatores IBGE"
                              onChange={event => {
                                const file = event.currentTarget.files?.[0];
                                if (file) void importIbgeBatch(file);
                                event.currentTarget.value = "";
                              }} />
                          </label>
                        </div>
                        {ibgeBatchNotice && <p className="pecas-note" role="status">{ibgeBatchNotice}</p>}
                        <p className="pecas-note">
                          hgeoHNOR2020: no serviço IBGE selecione ID LAT LON (grau decimal). O saida.txt oficial com 6 colunas é reconhecido automaticamente.
                          Importe os resultados com cabeçalho ID;FATCOR;MODELO ou ID;ETA_M.
                          MAPGEO2015: utilize ID;ONDGEO;MODELO. Os valores são vinculados pelo ID, sem alterar h.
                          Os fatores continuam sujeitos à conferência de origem e qualidade pelo RT.
                        </p>
                        <div style={{ overflowX: "auto" }}>
                          <table>
                            <thead><tr><th>Ponto</th><th>h confirmado (m)</th>
                              <th>{verticalModel === "hgeoHNOR2020" ? "Fator η (m)" : "Ondulação N (m)"}</th>
                              <th>h é SIRGAS2000?</th></tr></thead>
                            <tbody>{topconBoundary.map((point) => <tr key={point.name}>
                              <td>{point.name}</td>
                              <td>{point.ellipsoidal_height_m ?? "Não informado"}</td>
                              <td><input aria-label={`Fator altimétrico ${point.name}`}
                                inputMode="decimal" value={verticalFactors[point.name] ?? ""}
                                onChange={(e) => {
                                  setVerticalFactors((old) => ({ ...old, [point.name]: e.target.value }));
                                  setVerticalFactorUncertainty(old => {
                                    const updated = { ...old }; delete updated[point.name]; return updated;
                                  });
                                  setVerticalCalculated(null);
                                }} /></td>
                              <td><input type="checkbox" aria-label={`Confirmar h SIRGAS2000 ${point.name}`}
                                checked={Boolean(verticalConfirmed[point.name])}
                                onChange={(e) => {
                                  setVerticalConfirmed((old) => ({ ...old, [point.name]: e.target.checked }));
                                  setVerticalCalculated(null);
                                }} /></td>
                            </tr>)}</tbody>
                          </table>
                        </div>
                        <button type="button" className="pecas-secondary"
                          disabled={verticalLoading || topconBoundary.length === 0}
                          onClick={() => void calculateVertical()}>
                          {verticalLoading ? "Calculando..." : "Calcular altitudes físicas"}
                        </button>
                        {verticalError && <p className="pecas-warning" role="alert">{verticalError}</p>}
                        {verticalCalculated && <div role="status">
                          <p><strong>Conversão altimétrica concluída. Nenhuma coordenada ou h foi alterada.</strong></p>
                          <p className="pecas-note">A conferência dos sigmas horizontais dos vértices é uma
                            etapa independente para a pré-validação SIGEF.</p>
                          {verticalCalculated.map((point) => <p key={point.name}>
                            {point.name}: h = {point.ellipsoidal_height_m.toLocaleString("pt-BR")} m;
                            {" "}{verticalModel === "hgeoHNOR2020" ? "HN" : "H"} =
                            {" "}{(point.normal_height_m ?? point.orthometric_height_m)?.toLocaleString("pt-BR")} m
                          </p>)}
                        </div>}
                        <p>O Amazonika não calcula η por uma API do IBGE nesta etapa:
                          a exportação e importação em lote preservam os fatores oficiais fornecidos pelo usuário.
                          A interpolação local das grades IBGE dependerá de validação metodológica independente.</p>
                      </div>
                      <div className="pecas-card">
                        <h4>Construção de vértices e ajustes cartográficos</h4>
                        <p>Depois de concluir a conversão de altitudes, abra o
                          espaço de trabalho para criar ou revisar vértices pelo método
                          PA1, PA2 ou PT8, sobre as bases cartográficas disponíveis.</p>
                        <button type="button" className="pecas-primary"
                          disabled={topconBoundary.length < 2}
                          onClick={() => {
                            openAdditionalVertices();
                          }}>
                          Abrir espaço de trabalho cartográfico
                        </button>
                        {!verticalCalculated && <p className="pecas-note">
                          Para PA1, PA2 e PT8, conclua a conversão altimétrica dos marcos de apoio.
                        </p>}
                      </div>
                      <div className="pecas-card" aria-label="Validação do perímetro TOPCON" style={{marginTop:12}}>
                        <h4>Validação técnica dos marcos GNSS (TOPCON)</h4>
                        <button type="button" className="pecas-secondary"
                          onClick={()=>{
                            const target=document.getElementById("ps4-preliminary-review");
                            if(!target){setTopconReviewFeedback({status:"error",
                              message:"Ainda não há poligonal PS4 fechada. Volte ao espaço de trabalho, selecione o segmento e confirme a prévia."});return;}
                            target.scrollIntoView({behavior:"smooth",block:"center"});
                            setTopconReviewFeedback({status:"info",message:
                              "Você está revisando a poligonal PS4 preliminar. Sigmas não são exigidos nesta etapa."});
                          }}>
                          Ir para poligonal PS4 preliminar (sem informar sigmas)
                        </button>
                        <p className="pecas-note"><strong>Não é necessário clicar nesta validação para concluir
                          a prévia PS4.</strong> Os 0/5 sigmas representam uma pendência documental para SIGEF,
                          não um erro de importação ou cálculo das altitudes.</p>
                        <p className="pecas-note">Esta ação confere somente os marcos GNSS do levantamento.
                          O fechamento PS4 em azul é uma prévia independente e NÃO é enviado como geometria certificada.</p>
                        <p className="pecas-note">Marcos disponíveis: {topconBoundary.length} ·
                          Precisões por eixo disponíveis: {topconBoundary.filter(point =>
                          [point.sigma_lon_m, point.sigma_lat_m, point.sigma_h_m]
                            .every(value => typeof value === "number" && Number.isFinite(value) && value > 0)).length}/{topconBoundary.length} ·
                          PS4: {ps4Ready ? "fechamento preliminar confirmado" : "fechamento pendente"}.</p>
                        <button type="button" className="pecas-primary"
                          disabled={topconReviewBusy || topconBoundary.length < 3}
                          onClick={() => void validateTopconBoundary()}>
                          {topconReviewBusy ? "Validando, aguarde..." : "Pré-validar perímetro TOPCON para SIGEF"}
                        </button>
                        {topconBoundary.length < 3 &&
                          <p role="status" className="pecas-warning">Importe pelo menos três marcos de limite para habilitar a validação.</p>}
                        {topconReviewFeedback && <div aria-live="assertive"
                          role={topconReviewFeedback.status === "error" ? "alert" : "status"}
                          style={{marginTop:10,padding:12,borderRadius:8,
                            background: topconReviewFeedback.status==="error"?"#fff1ed":"#e8f3ed",
                            color:topconReviewFeedback.status==="error"?"#962d1b":"#14563b"}}>
                          <strong>{topconReviewFeedback.status==="error"?"Validação não concluída":
                            topconReviewFeedback.status==="success"?"Validação concluída":"Processando"}</strong>
                          <p style={{margin:"6px 0 0"}}>{topconReviewFeedback.message}</p>
                          {topconReviewFeedback.status==="error" && <p style={{margin:"6px 0 0"}}>
                            Próximo passo: revise as precisões individuais dos marcos na seção
                            “Correções individuais de sigmas e confrontantes”. O resultado HN do IBGE continua válido.
                          </p>}
                        </div>}
                      </div>
                      {topconReview && <div role="status">
                        <p><strong>{topconReview.ready_for_geometry
                          ? "Geometria aprovada · ODS sujeita a requisitos adicionais"
                          : "Pré-validação geométrica com pendências"}</strong>
                          {" · "}{topconReview.vertex_count} vértices
                          {" · "}{topconReview.area_ha?.toLocaleString("pt-BR") ?? "—"} ha
                          {" · "}{topconReview.perimeter_m?.toLocaleString("pt-BR") ?? "—"} m</p>
                        {topconReview.errors.map((message, index) =>
                          <p key={index} className="pecas-warning" role="alert">{message}</p>)}
                        {topconReview.warnings.map((message, index) =>
                          <p key={index} className="pecas-note">{message}</p>)}
                        <p className="pecas-note">A identificação e a situação jurídica foram transferidas para a revisão final.</p>
                        <button type="button" className="pecas-primary"
                          disabled={!topconBoundary.length}
                          onClick={() => adoptTopconGeometry()}>
                          Aplicar poligonal ao mapa e avançar para Planta/Memorial (rascunho)
                        </button>
                        <p className="pecas-note">A transferência exige pelo menos três vértices
                          por parcela. Ela cria polígonos editáveis apenas após sua confirmação,
                          sem declarar que o processamento está apto ao SIGEF.</p>
                        <p>Este teste não gera ODS certificável nem modifica a geometria salva.
                          A próxima etapa será vincular o perímetro revisado ao modelo SIGEF, à planta e ao memorial.</p>
                      </div>}
                    </div>
                    {topconPreview.solution.length > 0 && (
                      <details>
                        <summary>Vetores e qualidade GNSS ({topconPreview.solution.length})</summary>
                        <div style={{ overflowX: "auto" }}>
                          <table><thead><tr>
                            <th>Linha-base</th><th>Distância (m)</th><th>Solução</th><th>Órbita</th>
                            <th>PDOP</th><th>HDOP</th><th>VDOP</th>
                          </tr></thead><tbody>
                            {topconPreview.solution.map((v) => (
                              <tr key={v.baseline}><td>{v.baseline}</td>
                                <td>{v.distance_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })}</td>
                                <td>{v.solution_type}</td><td>{v.orbit}</td>
                                <td>{v.pdop.toLocaleString("pt-BR")}</td>
                                <td>{v.hdop.toLocaleString("pt-BR")}</td>
                                <td>{v.vdop.toLocaleString("pt-BR")}</td>
                              </tr>
                            ))}
                          </tbody></table>
                        </div>
                      </details>
                    )}
                    {topconPreview.sessions.length > 0 && (
                      <details>
                        <summary>Sessões de levantamento ({topconPreview.sessions.length})</summary>
                        <div style={{ overflowX: "auto" }}>
                          <table><thead><tr>
                            <th>Ponto</th><th>Início informado</th><th>Fim informado</th>
                            <th>Duração</th><th>Método</th><th>Antena</th>
                          </tr></thead><tbody>
                            {topconPreview.sessions.map((v) => (
                              <tr key={v.point}><td>{v.point}</td>
                                <td>{v.started_at_reported}</td><td>{v.ended_at_reported}</td>
                                <td>{v.duration}</td><td>{v.method}</td><td>{v.antenna}</td>
                              </tr>
                            ))}
                          </tbody></table>
                        </div>
                      </details>
                    )}
                    <p className="pecas-note">Pré-visualização de processamento: nenhum ponto foi incluído no perímetro e nenhum documento oficial foi gerado.</p>
                  </div>
                )}
              </div>
              
              {importedMetadata?.source === "SIGEF_ODS" && (
                <div className="pecas-card" aria-label="Dados preservados da planilha SIGEF">
                  <h4>Identificação SIGEF importada</h4>
                  <dl>
                    {([["Situação jurídica", "legal_status"], ["Natureza da área", "area_nature"], ["Natureza do serviço", "service_nature"], ["Tipo de pessoa", "person_type"], ["Município", "municipality"], ["SNCR/INCRA", "sncr"], ["Cartório/CNS", "cns"], ["Matrícula", "registration"], ["Sistema geodésico", "reference_system"]] as const).map(([label, key]) => (
                      <div key={key}><dt>{label}</dt><dd>{importedMetadata[key] || "Não informado na planilha"}</dd></div>
                    ))}
                  </dl>
                </div>
              )}
              <div className="pecas-form-grid">
                {field("Denominação do imóvel ou lote", "title", "Ex.: Fazenda Boa Vista")}
                {field("Nome completo do detentor / posseiro", "owner")}
                {field("RG do detentor", "rg")}
                {field("CPF do detentor", "cpf")}
                {field("Localização / endereço do imóvel", "address")}
                {field("Título da planta", "plantHeading")}
                {field("Título do memorial", "memorialHeading")}
              </div>
              <p className="pecas-note">
                {croquiNeeded
                  ? `A planta e o memorial saem com a ressalva de documento preliminar no rodapé enquanto houver pendência: ${croquiPendencies.join("; ")}.`
                  : "Sem pendências: a planta e o memorial saem sem a ressalva de documento preliminar."}
              </p>
              <div className="pecas-rt-heading">
                <h3>Responsável técnico</h3>
                <button className="pecas-secondary" type="button" onClick={onRtReload}
                  disabled={rtLoading}>Recarregar cadastro</button>
              </div>
              <p>Pré-preenchido do perfil profissional. Alterações não atualizam o cadastro original.</p>
              {rtLoading && <p>Consultando cadastro do RT…</p>}
              {rtError && <p className="pecas-warning" role="alert">{rtError}</p>}
              {rtProfile && (
                <div className="pecas-form-grid">
                  {([
                    ["full_name", "Nome completo"],
                    ["profession", "Título profissional"],
                    ["specialization", "Especialização"],
                    ["crea", "CREA / CAU"],
                    ["visto", "Visto"],
                    ["incra_code", "Credenciamento INCRA"],
                    ["art", "ART específica da peça"],
                    ["rg", "RG do RT"],
                    ["cpf", "CPF do RT"],
                  ] as const).map(([key, label]) => (
                    <label className="pecas-field" key={key}>
                      <span>{label}</span>
                      <input value={rtProfile[key]} onChange={(e) => onRtChange(key, e.target.value)} />
                    </label>
                  ))}
                </div>
              )}
            </div>
<SituationMapPreview
                  geometry={displaySituationGeometry}
                  geometryKey={displaySituationKey}
                  saved={chosen.length ? situationSaved : null}
                  onSave={onSaveSituation}
                  vertexNames={displayVertexNames}
                  showVertices={Boolean(previewTopconGeometry || chosen.length)}
                  previewBasemap={previewTopconGeometry || chosen.length ? "osm" : "satellite"}
                  ps4Draft={ps4Draft}
                  ps4ClosureGeometry={ps4PreviewGeometry}
                 />
                 {ps4Draft.length > 0 && <div id="geo96-ps4" className="pecas-card geo96-task-card" aria-label="Resumo de restituição PS4 provisória">
                   <h4>Restituição PS4 — pontos provisórios</h4>
                   <p role="status" className="pecas-note">{ps4Ready
                     ? "Prévia do perímetro fechada: segmento orbital integrado visualmente entre " +
                       (topconBoundary.find(p=>p.name===ps4Start)?.sigef_vertex_code || ps4Start) + " e " +
                       (topconBoundary.find(p=>p.name===ps4End)?.sigef_vertex_code || ps4End) +
                       ". Ainda não liberado para a planta oficial, memorial ou ODS."
                     : "Trecho orbital aberto: use Fechar prévia da poligonal no espaço PS4 antes de preparar a planta."}</p>
                   <p>{ps4Draft.length} ponto(s) restituído(s) visualmente. O traçado aparece em vermelho no mapa
                     de situação. Estes pontos não substituem automaticamente os vértices oficiais nem são enviados
                     ao SIGEF enquanto não houver validação da acurácia orbital e revisão do RT.</p>
                   {ps4Ready && <div className="pecas-card" aria-label="Sequência consolidada da poligonal PS4">
                     <h4 id="ps4-preliminary-review">Prévia consolidada · marcos M e vértices V na ordem do perímetro</h4>
                     <div className="geo97-adopt-banner" role="status">
                       <strong>Próximo passo: aplicar os {ps4Closure.names.length} vértices à parcela de trabalho.</strong>
                       <p>Atualmente a tabela e o mapa mostram apenas a prévia PS4.
                         A planta e o memorial antigos continuam com a geometria de cinco marcos
                         até confirmar esta transferência.</p>
                       <button type="button" className="pecas-primary"
                         onClick={adoptPs4WorkingParcel}>
                         Aplicar geometria M–V na parcela preliminar
                       </button>
                       <small>A ação substitui a parcela TOPCON anterior na área de trabalho,
                         preservando o levantamento GNSS; os V continuam pendentes de acurácia e altitude.</small>
                     </div>
                     <p>O último ponto é ligado automaticamente ao primeiro para fechar a prévia.
                       Altitudes normais dos M são calculadas pelo IBGE quando disponíveis;
                       os pontos V permanecem sem altitude ou precisão certificável.</p>
                     <div style={{ overflowX: "auto" }}>
                       <table className="pecas-table">
                         <thead><tr><th>Ordem</th><th>Código</th><th>Tipo</th><th>Latitude</th>
                           <th>Longitude</th><th>HN (m)</th><th>Origem / Status</th></tr></thead>
                         <tbody>{ps4Closure.names.map((name, index) => {
                           const m = topconBoundary.find(p => p.name === name);
                           const v = ps4Draft.find(p => p.name === name);
                           const h = m ? verticalCalculated?.find(p => p.name === m.name)?.normal_height_m : null;
                           const lon = m?.longitude ?? v?.longitude;
                           const lat = m?.latitude ?? v?.latitude;
                           return <tr key={name + index}>
                             <td>{index + 1}</td>
                             <td>{m?.sigef_vertex_code || name}</td>
                             <td>{m ? "M (GNSS)" : "V (PS4)"}</td>
                             <td>{typeof lat === "number" ? lat.toFixed(8) : "—"}</td>
                             <td>{typeof lon === "number" ? lon.toFixed(8) : "—"}</td>
                             <td>{typeof h === "number" ? h.toFixed(3) : "Pendente"}</td>
                             <td>{m ? "Levantamento GNSS / revisar sigmas" : "CBERS-4A / provisório"}</td>
                           </tr>;
                         })}</tbody>
                       </table>
                     </div>
                     <button type="button" className="pecas-secondary" onClick={() => {
                       if (!ps4PreviewGeometry) return;
                       const feature = {
                         type: "Feature",
                         properties: {
                           status: "PREVIA_NAO_CERTIFICAVEL",
                           method: "PS4",
                           scene: PS4_SCENE,
                           vertices_in_order: ps4Closure.names,
                           disclaimer: "Restituição visual preliminar. Não é planta certificada ou ODS SIGEF.",
                         },
                         geometry: ps4PreviewGeometry,
                       };
                       downloadBlob(new Blob([JSON.stringify({
                         type: "FeatureCollection", features: [feature],
                       }, null, 2)], {type:"application/geo+json"}),
                         "amazonika_previa_ps4_nao_certificavel.geojson");
                       setSavedPieceNotice("GeoJSON de conferência gerado. Não utilizar como SIGEF.");
                     }}>
                       Baixar GeoJSON da prévia para conferência
                     </button>
                   </div>}
                   <div style={{ overflowX: "auto" }}>
                     <table className="pecas-table"><thead><tr>
                       <th>Vértice</th><th>Latitude</th><th>Longitude</th><th>Cena</th>
                     </tr></thead><tbody>{ps4Draft.map(point => <tr key={point.name}>
                       <td>{point.name}</td>
                       <td>{point.latitude.toFixed(8)}</td>
                       <td>{point.longitude.toFixed(8)}</td>
                       <td>{point.scene_id}</td>
                     </tr>)}</tbody></table>
                   </div>
                 </div>}
          </div>
        )}

        {stage === 1 && (
          <div className="pecas-data-layout pecas-layout-wide">
            <div className="pecas-card">
            <h3>2. Áreas, vértices e confrontações</h3>
            <p>Selecione as parcelas que comporão as peças. Os polígonos continuam sendo os mesmos do mapa, sem cópias ou alteração automática da geometria.</p>
            {polygons.map((polygon) => (
              <article className="pecas-polygon" key={polygon.id}>
                <div className="pecas-polygon-top">
                  <label className="pecas-check">
                    <input type="checkbox" checked={selectedIds.includes(polygon.id)}
                      onChange={(e) => onSelect(polygon.id, e.target.checked)} />
                    Incluir
                  </label>
                  <input aria-label="Denominação da área" value={polygon.name}
                    onChange={(e) => onRenamePolygon(polygon.id, e.target.value)} />
                  <span>{polygon.areaHa.toLocaleString("pt-BR", { maximumFractionDigits: 4 })} ha · {polygon.perimeterM.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} m</span>
                  {!selectedIds.includes(polygon.id) && onRemovePolygon && <button type="button" className="pecas-secondary"
                    title="Tira esta área do mapa e da peça (a parcela marcada não muda)"
                    onClick={() => onRemovePolygon(polygon.id)}>Remover</button>}
                </div>
                {selectedIds.includes(polygon.id) && polygon.id.startsWith("TOPCON-PARCEL-") && topconBoundary.length >= 3 && (
                  <div style={{display:"grid",gap:8}}>
                    <div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap"}}>
                      <span>Método dos pontos GNSS sem método:</span>
                      <select value={gnssMethodFill} onChange={e=>setGnssMethodFill(e.target.value)}>
                        {SIGEF_POSITION_METHODS.filter(([c])=>c.startsWith("PG")).map(([c,l])=><option key={c} value={c}>{c} — {l}</option>)}
                      </select>
                      <button type="button" className="pecas-secondary" onClick={()=>{
                        readoptPending.current=true;setSigefValidatedSignature("");setSigefParcelReview(null);
                        setTopconBoundary(old=>old.map(p=>!p.derived_calculation&&!p.sigef_method?{...p,sigef_method:gnssMethodFill}:p));
                      }}>Aplicar</button>
                    </div>
                    <div className="pecas-table-wrap" style={{maxHeight:"none"}}><table className="pecas-table" style={{minWidth:1180,tableLayout:"auto"}}>
                      <thead><tr><th>#</th><th>Vértice (código SIGEF)</th><th>Método</th><th>Tipo de limite até o próximo</th>
                        <th>Confrontante até o próximo</th><th>CNS</th><th>Matrícula</th><th>h (m)</th><th>HN (m)</th></tr></thead>
                      <tbody>{topconBoundary.map((p,i)=>{
                        const hn=verticalCalculated?.find(r=>r.name===p.name)?.normal_height_m??(p.derived_physical_model==="HN"?p.derived_physical_altitude_m:null);
                        const next=topconBoundary[(i+1)%topconBoundary.length];
                        return <tr key={p.name} style={p.derived_calculation?{background:"#f1f7f4"}:undefined}>
                          <td>{i+1}</td>
                          <td><input aria-label={"Código "+p.name} value={p.sigef_vertex_code} placeholder={p.name}
                            style={{width:150,minWidth:150}} title={p.sigef_vertex_code}
                            onChange={e=>editBoundary(i,{sigef_vertex_code:e.target.value.toUpperCase()})}/>
                            {p.derived_calculation&&<small style={{display:"block",color:"#2f5d50"}}>calculado</small>}</td>
                          <td><select aria-label={"Método "+p.name} value={p.sigef_method} style={{width:230,minWidth:230}}
                            disabled={Boolean(p.derived_calculation)} title={p.derived_calculation?"Método do cálculo (PA1/PA2/PT8…)":undefined}
                            onChange={e=>editBoundary(i,{sigef_method:e.target.value})}>
                            <option value="">—</option>
                            {SIGEF_POSITION_METHODS.map(([c,l])=><option key={c} value={c}>{c} — {l}</option>)}
                          </select></td>
                          <td style={{whiteSpace:"nowrap"}}><select aria-label={"Tipo de limite "+p.name} value={boundarySelection(p.boundary_type,p.boundary_detail)}
                            style={{width:280,minWidth:280}} title={boundaryLabel(p.boundary_type,p.boundary_detail)}
                            onChange={e=>{const [c,l]=e.target.value.split("|");editBoundary(i,{boundary_type:c??"",boundary_detail:l??""});}}>
                            <option value="">—</option>
                            {SIGEF_BOUNDARY_TYPES.map(([c,l])=><option key={c+l} value={c+"|"+l}>{c} — {l}</option>)}
                          </select>
                            <button type="button" title={"Repetir nos trechos seguintes (até "+(next?.sigef_vertex_code||next?.name)+"…)"} aria-label={"Repetir tipo de limite de "+p.name}
                              disabled={!p.boundary_type} onClick={()=>repeatDown(i,["boundary_type","boundary_detail"])}>⇣</button></td>
                          <td style={{whiteSpace:"nowrap"}}><input aria-label={"Confrontante após "+p.name} value={p.confrontant}
                            style={{width:240,minWidth:240}} title={p.confrontant}
                            onChange={e=>editBoundary(i,{confrontant:e.target.value})}/>
                            <button type="button" title="Repetir confrontante, CNS e matrícula nos trechos seguintes" aria-label={"Repetir confrontante de "+p.name}
                              disabled={!p.confrontant} onClick={()=>repeatDown(i,["confrontant","confrontant_cns","confrontant_registration"])}>⇣</button></td>
                          <td><input aria-label={"CNS após "+p.name} value={p.confrontant_cns} style={{width:90}}
                            onChange={e=>editBoundary(i,{confrontant_cns:e.target.value})}/></td>
                          <td><input aria-label={"Matrícula após "+p.name} value={p.confrontant_registration} style={{width:90}}
                            onChange={e=>editBoundary(i,{confrontant_registration:e.target.value})}/></td>
                          <td>{Number.isFinite(p.ellipsoidal_height_m as number)?(p.ellipsoidal_height_m as number).toFixed(3):"—"}</td>
                          <td>{typeof hn==="number"&&Number.isFinite(hn)?hn.toFixed(3):"—"}</td>
                        </tr>;})}</tbody></table></div>
                    <small>As alterações atualizam a parcela, o memorial e a ODS. ⇣ repete o valor nos trechos seguintes até encontrar um já preenchido com outro valor.</small>
                  </div>
                )}
                {selectedIds.includes(polygon.id) && !(polygon.id.startsWith("TOPCON-PARCEL-") && topconBoundary.length >= 3) && (
                  <div className="pecas-table-wrap">
                    <table className="pecas-table">
                      <thead><tr><th>#</th><th>Nome do vértice</th><th>Confrontante do segmento</th><th>Altitude geométrica h (m)</th><th>Altitude normal HN (m)</th><th>Método</th><th>Tipo limite</th></tr></thead>
                      <tbody>
                        {polygon.vertices.map((name, index) => (
                          <tr key={index}>
                            <td>{index + 1}</td>
                            <td><input aria-label={`Nome do vértice ${index + 1}`}
                              value={name} onChange={(e) => onRenameVertex(polygon.id, index, e.target.value)} /></td>
                            <td><input aria-label={`Confrontante do segmento ${index + 1}`}
                              value={polygon.confrontants[index] ?? ""}
                              onChange={(e) => onConfrontant(polygon.id, index, e.target.value)} /></td>
                            <td>{polygon.altitudes[index] || "—"}</td>
                            <td>{String(polygon.vertexDetails?.[index]?.normal_altitude_m ?? "—")}</td>
                            <td>{String(polygon.vertexDetails?.[index]?.positioning_method ?? polygon.vertexDetails?.[index]?.sigef_method ?? "—")}</td>
                            <td>{boundaryLabel(String(polygon.vertexDetails?.[index]?.boundary_type??""),String(polygon.vertexDetails?.[index]?.boundary_detail??""))}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </article>
            ))}
            {!polygons.length && <p className="pecas-warning">Não há polígono no mapa. Volte ao mapa para desenhar ou importar uma área.</p>}
            </div>
            <SituationMapPreview geometry={situationGeometry} geometryKey={situationKey}
              saved={situationSaved} onSave={onSaveSituation}
              showVertices vertexNames={chosen.map((polygon) => polygon.vertices)} />
          </div>
        )}

        {stage === 2 && (
          <div className="pecas-card pecas-large">
            <h3>3. Memorial descritivo</h3>
            <p>Edite o texto livremente. “Salvar alterações” grava a revisão no servidor e a aplica às exportações PDF e DOCX.</p>
            {memorialLoading && <p className="pecas-busy">Gerando memorial…</p>}
            <textarea className="pecas-memorial" value={editableMemorial}
              onChange={(event) => { setEditableMemorial(event.target.value); setMemorialDirty(true); setMemorialSaved(false); }}
              aria-label="Memorial descritivo editável" />
            <div className="pecas-situation-actions">
              <button type="button" className="pecas-primary"
                onClick={() => void runAction(async () => {
                  memorialSavingRef.current = true;
                  try {
                    await onSavePiece(editableMemorial, draftForSave());
                    onSaveMemorial(editableMemorial);
                    setMemorialDirty(false);
                    setMemorialSaved(true);
                    setSavedPieceNotice("Memorial salvo no servidor");
                  } finally {
                    memorialSavingRef.current = false;
                  }
                })}
                disabled={!editableMemorial.trim() || actionBusy}> {actionBusy ? "Salvando…" : "Salvar alterações do memorial"}</button>
              <button type="button" className="pecas-secondary"
                onClick={() => { onSaveMemorial(null); setMemorialDirty(false); setEditableMemorial(memorialText); setMemorialSaved(false); }}>Restaurar texto automático</button>
              <button type="button" className="pecas-secondary" disabled={memorialLoading}
                onClick={() => { onSaveMemorial(null); setMemorialDirty(false); void onGenerateMemorial(); }}>Regenerar memorial</button>
            </div>
            {memorialSaved && <p role="status">Memorial revisado salvo no servidor e aplicado às próximas exportações PDF e DOCX.</p>}
          </div>
        )}

        {stage === 3 && (
          <div className="pecas-card pecas-large">
            <h3>4. Planta georreferenciada — pré-visualização real</h3>
            <p>A visualização abaixo apresenta o PDF produzido pelo serviço oficial do sistema, e não uma imagem de exemplo. A planta de situação utiliza a captura do mapa atual.</p>
            <div className="pecas-print-grid">
              <label className="pecas-field"><span>Modelo da prancha</span>
                <select value={data.layoutTemplate} onChange={(event) => onDataChange("layoutTemplate", event.target.value)}>
                  <option value="classic_lateral">Profissional A — clássico lateral (A0–A4)</option>
                  <option value="cartographic_frame">Profissional B — moldura cartográfica (A0–A4)</option>
                  <option value="modern_lateral">Profissional C — moderno com quadro lateral (A0–A4)</option>
                </select>
              </label>
              <label className="pecas-field"><span>Formato da folha</span>
                <select value={data.format} onChange={(e) => onDataChange("format", e.target.value)}>
                  {(["A4", "A3", "A2", "A1", "A0"] as const).map((v) => <option key={v}>{v}</option>)}
                </select>
              </label>
              <label className="pecas-field"><span>Orientação</span>
                <select value={data.orientation} onChange={(e) => onDataChange("orientation", e.target.value)}>
                  <option value="retrato">Retrato</option>
                  <option value="paisagem">Paisagem</option>
                </select>
              </label>
              <label className="pecas-field"><span>Escala nominal</span>
                <select value={data.scale} onChange={(e) => onDataChange("scale", e.target.value)}>
                  <option value="auto">Automática</option>
                  {["500", "1000", "1500", "2000", "2500", "5000", "10000", "25000", "50000"].map(
                    (v) => <option key={v} value={v}>1:{Number(v).toLocaleString("pt-BR")}</option>
                  )}
                  <option value="custom">Outra escala</option>
                </select>
              </label>
              {data.scale === "custom" && <label className="pecas-field"><span>Denominador 1:</span>
                <input type="number" min={50} max={1000000} value={data.customScale}
                  onChange={(e) => onDataChange("customScale", e.target.value)} />
              </label>}
            </div>
            {["classic_lateral", "cartographic_frame", "modern_lateral"].includes(data.layoutTemplate) && <p className="pecas-note">Modelos profissionais: folhas A0, A1, A2, A3 e A4; retrato ou paisagem. Fonte e quadro técnico ajustados para composição de engenharia.</p>}
            {data.layoutTemplate === "inferior" && <p className="pecas-note">No modelo inferior, o quadro utiliza toda a largura da folha; quando houver muitos vértices, os demais seguem em folhas de continuação para manter a leitura.</p>}
            <details className="pecas-advanced">
              <summary>Configurações avançadas dos elementos da planta</summary>
              <p>Configure os elementos e clique em Gerar planta e memorial para atualizar os PDFs.</p>
              <div className="pecas-options-grid">
                {PLANT_OPTIONS.map(([key, label]) => (
                  <label className="pecas-check" key={key}>
                    <input type="checkbox" checked={elements[key]}
                      onChange={(event) => onToggleElement(key, event.target.checked)} />
                    {label}
                  </label>
                ))}
              </div>
              <label className="pecas-field">
                <span>Data do levantamento (opcional)</span>
                <input type="date" value={surveyDate} onChange={(event) => onSurveyDateChange(event.target.value)} />
                <small>Sem preenchimento: usa a data de elaboração da planta. O cálculo WMM2025 cobre 2025 a 2029.</small>
              </label>
              {elements.magnetic_declination && (
                <label className="pecas-field">
                  <span>Declinação magnética manual (graus decimais com sinal; opcional)</span>
                  <input type="number" min={-30} max={30} step="0.01"
                    value={declination} onChange={(event) => onDeclinationChange(event.target.value)} />
                  <small>Se ficar vazio, o sistema calcula pelo modelo WMM2025 no vértice mais ao norte, usando a data de referência.</small>
                </label>
              )}
              <button type="button" className="pecas-secondary"
                onClick={() => PLANT_OPTIONS.forEach(([key]) => onToggleElement(key, DEFAULT_PLANT_ELEMENTS[key]))}>
                Restaurar elementos padrão
              </button>
            </details>
            <div className="pecas-situation-actions">
              <button type="button" className="pecas-primary"
                disabled={pdfBusy || !chosen.length}
                onClick={() => void handleGeneratePlantAndMemorial()}>
                {pdfBusy ? "Gerando planta e memorial…" : "Gerar planta e memorial"}
              </button>
            </div>
            {!pdfReady && !pdfBusy && <p className="pecas-note" role="status">Documento ainda não gerado ou configurações alteradas. Clique em Gerar planta e memorial para atualizar a pré-visualização.</p>}
            {pdfBusy && <p className="pecas-busy">Gerando a planta e o memorial…</p>}
            {pdfError && <p role="alert" className="pecas-warning">{pdfError}</p>}
            {partsReady && !pdfBusy && <>
              <div className="pecas-situation-actions" role="group" aria-label="Documento em pré-visualização">
                {(["planta", "memorial"] as const).map((part) => (
                  <button key={part} type="button" aria-pressed={pdfPart === part}
                    className={pdfPart === part ? "pecas-primary" : "pecas-secondary"}
                    onClick={() => setPdfPart(part)}>{part === "planta" ? "Ver planta" : "Ver memorial"}</button>
                ))}
              </div>
              {partPreview.error && <p role="alert" className="pecas-warning">{partPreview.error}</p>}
              {partPreview.url && <iframe className="pecas-pdf-frame" src={partPreview.url}
                title={pdfPart === "planta" ? "Pré-visualização da planta" : "Pré-visualização do memorial"} />}
            </>}
          </div>
        )}

        {stage === 4 && (
          <div className="pecas-card">
            {premiumStep === STEP_LEGAL && <>
              {true && (
                          <div className="pecas-card" id="geo97-legal" aria-label="Revisão final de identificação SIGEF">
                            <h4>Identificação e situação jurídica</h4>
                            <div className="pecas-form-grid">{field("Denominação do imóvel","title")}{field("Titular","owner")}{field("CPF/CNPJ","cpf")}{field("RG","rg")}{field("Localização","address")}</div>
                            <details className="pecas-advanced"><summary>Responsável técnico e ART</summary>{rtProfile&&<div className="pecas-form-grid">{([["full_name","Nome completo"],["profession","Título profissional"],["specialization","Especialização"],["crea","CREA / CAU"],["visto","Visto"],["incra_code","Credenciamento INCRA"],["art","ART específica"],["rg","RG"],["cpf","CPF"]] as const).map(([key,label])=><label key={key} className="pecas-field"><span>{label}</span><input value={rtProfile[key]} onChange={e=>onRtChange(key,e.target.value)}/></label>)}</div>}<button type="button" className="pecas-secondary" disabled={rtLoading} onClick={onRtReload}>Recarregar cadastro</button></details>
                            <p>Os dados desta etapa serão utilizados nos documentos e na revisão final.</p>
                            <label className="pecas-field"><span>UF</span><select value={municipalityUF} onChange={e=>setMunicipalityUF(e.target.value)}>{["AC","AL","AP","AM","BA","CE","DF","ES","GO","MA","MT","MS","MG","PA","PB","PR","PE","PI","RJ","RN","RS","RO","RR","SC","SP","SE","TO"].map(uf=><option key={uf}>{uf}</option>)}</select></label>
                            <label className="pecas-field"><span>Adicionar município (Nome-UF)</span><select value="" onChange={e=>{
                              const list=Array.from(new Set([...sigefMunicipalities.split(/[;,]/).map(v=>v.trim()).filter(Boolean),e.target.value].filter(Boolean)));
                              setSigefMunicipalities(list.join("; "));setSigefParcelReview(null);onLegalMetadataChange({municipality:list.join("; ")});setPdfBlob(null);setPdfUrl(null);
                            }}><option value="">Selecione o município</option>{municipalityOptions.map(v=><option key={v}>{v}</option>)}</select></label>
                            {sigefMunicipalities.split(/[;,]/).map(v=>v.trim()).filter(Boolean).map(v=><div key={v} style={{display:"flex",alignItems:"center",justifyContent:"space-between",padding:8,borderBottom:"1px solid #dce7e0"}}>{v}<button type="button" className="pecas-secondary" onClick={()=>{
                              const next=sigefMunicipalities.split(/[;,]/).map(x=>x.trim()).filter(x=>x&&x!==v).join("; ");
                              setSigefMunicipalities(next);setSigefParcelReview(null);onLegalMetadataChange({municipality:next});setPdfBlob(null);setPdfUrl(null);
                            }}>Remover</button></div>)}
                            {municipalityError&&<label className="pecas-field"><span>{municipalityError}</span><input value={sigefMunicipalities} onChange={e=>{setSigefMunicipalities(e.target.value);setSigefParcelReview(null);onLegalMetadataChange({municipality:e.target.value});setPdfBlob(null);setPdfUrl(null);}} placeholder="Porto Grande-AP; Macapá-AP"/></label>}
                            <label className="pecas-field"><span>Situação jurídica</span>
                              <select value={sigefSituation}
                                onChange={(e) => {
                                  setSigefSituation(e.target.value);setSigefParcelReview(null);
                                  onLegalMetadataChange({legal_status:e.target.value});
                                  setPdfBlob(null);setPdfUrl(null);
                                }}>
                                <option>Imóvel Registrado</option>
                                <option>Área Titulada não Registrada</option>
                                <option>Área não Titulada</option>
                              </select>
                            </label>
                            <label className="pecas-field"><span>Natureza da área</span>
                              <select value={areaNature} onChange={e=>{
                                setAreaNature(e.target.value);onLegalMetadataChange({area_nature:e.target.value});
                                setPdfBlob(null);setPdfUrl(null);
                              }}>
                                <option value="">Selecione a natureza</option>
                                <option value="Particular">Particular</option>
                                <option value="Pública">Pública</option>
                              </select>
                            </label>
                            <label className="pecas-field"><span>Código SNCR / INCRA</span>
                              <input value={sncr} onChange={e=>{
                                setSncr(e.target.value);onLegalMetadataChange({sncr:e.target.value});
                                setPdfBlob(null);setPdfUrl(null);
                              }}/>
                            </label>
                            {sigefSituation === "Imóvel Registrado" && <div>
                              <label className="pecas-field"><span>CNS cartório</span>
                                <input value={sigefCns} onChange={(e) => { setSigefCns(e.target.value); setSigefParcelReview(null);onLegalMetadataChange({cns:e.target.value});setPdfBlob(null);setPdfUrl(null); }} />
                              </label>
                              <label className="pecas-field"><span>Matrícula / transcrição</span>
                                <input value={sigefRegistration} onChange={(e) => { setSigefRegistration(e.target.value); setSigefParcelReview(null);onLegalMetadataChange({registration:e.target.value});setPdfBlob(null);setPdfUrl(null); }} />
                              </label>
                            </div>}
                          </div>
                        )}

            </>}
            {premiumStep !== STEP_LEGAL && <div id="geo97-export">
            <h3>Revisão e exportação</h3>
            <section className="pecas-card"><h4>ODS SIGEF — revisão da parcela consolidada</h4>
              <p>Validação local da mesma geometria utilizada na planta e no memorial. A certificação é realizada pelo SIGEF.</p>
              {polygons.filter(p=>selectedIds.includes(p.id)).map(p=><p key={p.id}><strong>{p.name}</strong> · {p.vertices.length} vértices</p>)}
              {polygons.filter(p=>selectedIds.includes(p.id)).some(p=>p.vertexDetails?.some(d=>d.sigef_method==="PB1"))&&<div className="pecas-card">
                <h4>Revisão técnica PB1</h4>
                <p className="pecas-note">A aprovação e a geração da ODS utilizam o cálculo registrado no servidor. O fundo de mapa genérico não comprova a exatidão da base.</p>
                <label className="pecas-field"><span>Categoria do limite</span><select value={pb1Review.category} onChange={e=>setPb1Review(o=>({...o,category:e.target.value,rt_reviewed:false}))}><option value="">Selecione</option><option value="ARTIFICIAL">Artificial · 0,50 m</option><option value="NATURAL">Natural · 3,00 m</option><option value="INACCESSIBLE">Inacessível · 7,50 m</option></select></label>
                {pb1Review.category==="INACCESSIBLE"&&<label className="pecas-field"><span>Justificativa técnica da inacessibilidade</span><textarea value={pb1Review.inaccessible_reason} onChange={e=>setPb1Review(o=>({...o,inaccessible_reason:e.target.value,rt_reviewed:false}))}/></label>}
                <label className="pecas-field"><span>Fonte efetivamente utilizada para posicionar os V (produto, órgão, folha ou documento)</span><textarea value={pb1Review.position_reference} onChange={e=>setPb1Review(o=>({...o,position_reference:e.target.value,rt_reviewed:false}))}/></label>
                <label className="pecas-check"><input type="checkbox" checked={pb1Review.rt_reviewed} onChange={e=>setPb1Review(o=>({...o,rt_reviewed:e.target.checked}))}/>Confirmo, como responsável técnico, a identificação dos limites, os extremos determinados diretamente, o referencial SIRGAS2000, a documentação de exatidão da fonte realmente utilizada, as alturas e os sigmas calculados. Conferi os códigos dos V e a ausência de duplicidades. A aprovação não equivale à certificação SIGEF.</label>
              </div>}
              <div className="pecas-note" role="status" aria-label="Ordem dos vértices para o SIGEF">
                <strong>Ordem SIGEF automática (antes da pré-validação):</strong>{" "}
                {(() => { try {
                  return parcelsForOds().map(p =>
                    p.name + ": início " + (p.vertices[0]?.sigef_vertex_code ?? "—") +
                    "; perímetro em sentido horário").join(" · ");
                } catch (error) {
                  return error instanceof Error ? error.message : "Nenhuma parcela selecionada.";
                } })()}
                <p>Corrige o início pelo vértice mais ao norte e a orientação para o sentido horário
                  na sequência da ODS e da pré-validação. Se houver inversão, os atributos
                  de confrontação são transferidos para o segmento correspondente.
                  A geometria e a sequência originais da planta não são modificadas.</p>
              </div>
              <button type="button" className="pecas-secondary" disabled={sigefParcelBusy} onClick={()=>void validateSigefParcel()}>{sigefParcelBusy?"Validando…":"Pré-validar identificação e geometria"}</button>
              <details className="pecas-advanced"><summary>Pendências técnicas por vértice</summary>
                {polygons.filter(p=>selectedIds.includes(p.id)).map(p=><div key={p.id} className="pecas-table-wrap"><table className="pecas-table"><thead><tr><th>Vértice</th><th>h</th><th>σE</th><th>σN</th><th>σh</th><th>Pendências</th></tr></thead><tbody>{p.vertices.map((code,i)=>{
                  const d=p.vertexDetails?.[i]??{};const missing=[];const h=p.altitudes[i];
                  if(!h?.trim()||d.height_reference_confirmed!==true)missing.push("h");
                  for(const [k,l] of [["sigma_lon_m","σE"],["sigma_lat_m","σN"],["sigma_h_m","σh"]] as const)if(typeof d[k]!=="number"||!(Number(d[k])>0))missing.push(l);
                  if(!d.sigef_method)missing.push("Método");if(!d.boundary_type)missing.push("Divisa");if(!p.confrontants[i])missing.push("Confrontante");
                  if(d.sigef_method==="PB1")missing.push("Revisão PB1");
                  return <tr key={i}><td style={{whiteSpace:"nowrap"}}>{code}</td><td>{h||"—"}</td>{(["sigma_lon_m","sigma_lat_m","sigma_h_m"] as const).map(k=><td key={k}>{String(d[k]??"—")}</td>)}<td>{missing.join(", ")||"Sem ausências detectadas"}</td></tr>;
                })}</tbody></table></div>)}
              </details>
              {sigefParcelReview&&<div role="status"><strong>{sigefParcelReview.status==="PREVALIDATED"?"Pré-validação cadastral concluída":"Pendências cadastrais"}</strong>{[...sigefParcelReview.errors,...sigefParcelReview.warnings].map((m,i)=><p key={i}>{m}</p>)}</div>}
              {pb1OdsAudit&&pb1OdsAudit.signature===sigefSignature()&&
                <div className="pecas-note" role="status" style={{whiteSpace:"normal"}}>
                  <strong>Auditoria dos atributos ODS · PB1</strong>
                  <p>{pb1OdsAudit.complete_count}/{pb1OdsAudit.vertex_count} vértices completos
                    {" · "}{pb1OdsAudit.original_count} marcos GNSS
                    {" · "}{pb1OdsAudit.pb1_count} vértices V</p>
                  <p>{pb1OdsAudit.status==="READY_FOR_RT_REVIEW"
                    ?"Todos os atributos locais conferidos; falta aprovação RT e validação oficial SIGEF."
                    :"A ODS definitiva permanece bloqueada até a resolução das pendências abaixo."}</p>
                  {pb1OdsAudit.global_issues.map((m,i)=><p key={i} style={{color:"#8d4437"}}>{m}</p>)}
                  <details>
                    <summary style={{cursor:"pointer",fontWeight:600}}>Verificar cada vértice e sua pendência</summary>
                    <div className="pecas-table-wrap">
                      <table className="pecas-table"><thead><tr><th>Vértice</th><th>Método</th><th>Situação</th></tr></thead>
                      <tbody>{pb1OdsAudit.vertices.map((v,i)=><tr key={i}>
                        <td>{v.code||v.name}</td><td>{v.method||"—"}</td>
                        <td style={{whiteSpace:"normal"}}>{v.ready?"Atributos completos":v.reasons.join("; ")}</td>
                      </tr>)}</tbody></table>
                    </div>
                  </details>
                  <small>{pb1OdsAudit.notice}</small>
                </div>}
              <SketchBoundary>{overlapSection}</SketchBoundary>
              <button type="button" className="pecas-primary" disabled={!finalOdsReady} onClick={()=>void downloadReviewedOds()}>{reviewedOdsBusy?"Gerando…":"Gerar ODS final"}</button>
              {!finalOdsReady&&!reviewedOdsBusy&&<p className="pecas-note">ODS final: {finalOdsBlocker()}</p>}
              {reviewedOdsError&&<p role="alert" className="pecas-warning">{reviewedOdsError}</p>}
              {reviewedOdsNotice&&<p role="status">{reviewedOdsNotice}</p>}
            </section>
            <p>Documentos gerados pelos serviços existentes. As exportações vetoriais são feitas individualmente por polígono.</p>
            <div className="pecas-export-grid">
              <button type="button" disabled={!partsReady || actionBusy} onClick={() => void runAction(async () =>
                downloadBlob(await fetchPdfPart("planta"), `${fileSlug(data.title)}-planta-georreferenciada.pdf`))}>
                <Download size={17} /> Planta georreferenciada do imóvel (PDF)
              </button>
              <button type="button" disabled={!partsReady || actionBusy} onClick={() => void runAction(async () =>
                downloadBlob(await fetchPdfPart("memorial"), `${fileSlug(data.title)}-memorial-descritivo.pdf`))}>
                <Download size={17} /> Memorial descritivo (PDF)
              </button>
              <button disabled={actionBusy} onClick={() => void runAction(onDownloadDocx)}>
                <FileText size={17} /> Memorial descritivo (DOCX)
              </button>
              <button type="button" disabled={!chosen.length || actionBusy} onClick={() => void runAction(async () =>
                downloadBlob(await onBuildReport("area", sigefMunicipalities), `${fileSlug(data.title)}-calculo-analitico-area.pdf`))}>
                <FileText size={17} /> Cálculo analítico da área (PDF)
              </button>
              <button type="button" disabled={!chosen.length || actionBusy} onClick={() => void runAction(async () =>
                downloadBlob(await onBuildReport("vertices", sigefMunicipalities), `${fileSlug(data.title)}-relatorio-vertices-m-p-v.pdf`))}>
                <FileText size={17} /> Relatório de vértices M, P e V (PDF)
              </button>
              <button type="button" disabled={workingOdsBusy}
                onClick={() => void downloadWorkingSigefOds()}>
                <Download size={17}/>
                {workingOdsBusy?"Gerando ODS...":"ODS de trabalho M + V (com anexo altimétrico)"}
              </button>
              <button type="button" disabled={blankOdsBusy}
                onClick={() => void downloadBlankSigefOds()}>
                <Download size={17} />
                {blankOdsBusy?"Baixando modelo...":"Baixar modelo SIGEF (ODS em branco)"}
              </button>
              <button type="button" disabled={!finalOdsReady} title={finalOdsReady ? undefined : finalOdsBlocker()}
                onClick={() => void downloadReviewedOds()}>
                <Download size={17} /> {reviewedOdsBusy ? "Gerando ODS final..." : "ODS final SIGEF (pré-validada)"}
              </button>
              {hasPaChainVertices && <button type="button" disabled={actionBusy} onClick={() => void downloadPaReport()}>
                <FileText size={17} /> Relatório de cálculo PA1 (PDF)
              </button>}
              {hasPtVertices && <button type="button" disabled={actionBusy} onClick={() => void downloadPtReport()}>
                <FileText size={17} /> Memória de cálculo PT5/PT6 (PDF)
              </button>}
              {pb1Draft.length > 0 && <button type="button" disabled={actionBusy} onClick={() => void downloadPb1Report()}>
                <FileText size={17} /> Relatório técnico PB1 (PDF)
              </button>}
              {hasFieldChanges && <button type="button" disabled={actionBusy} onClick={() => void downloadFieldReport("pdf")}>
                <FileText size={17} /> Relatório de campo: vértices alterados (PDF)
              </button>}
              {hasFieldChanges && <button type="button" disabled={actionBusy} onClick={() => void downloadFieldReport("csv")}>
                <Download size={17} /> Pontos para o coletor (CSV)
              </button>}
            </div>
            {fieldReportMsg && <small role={fieldReportMsg.ok ? "status" : "alert"}
              style={{ color: fieldReportMsg.ok ? "#1d6b4f" : "#8d4437", fontWeight: 600 }}>{fieldReportMsg.text}</small>}
            {workingOdsError && <p role="alert" className="pecas-warning">{workingOdsError}</p>}
            {blankOdsError && <p role="alert" className="pecas-warning">{blankOdsError}</p>}
            <p className="pecas-note">O modelo em branco pode ser baixado a qualquer momento.
              A planilha preenchida depende de dados reais, incluindo h, coordenadas e precisão; HN estimada não substitui h SIGEF.</p>
            {ps4SigefIncomplete && <p className="pecas-warning" role="status">
              Os vértices PS4 ainda não têm todos os atributos exigidos para a ODS preenchida:
              acurácia horizontal revisada, altura elipsoidal h e sigmas individuais.
              A ODS de trabalho e os documentos preliminares continuam disponíveis.
            </p>}
            {hasProvisionalPs4Parcel && <p className="pecas-warning" role="status">
              Esta parcela contém vértices V restituídos por PS4 sem acurácia certificável.
              A ODS SIGEF permanece bloqueada. A planta e o memorial PRELIMINARES podem ser gerados.
            </p>}
            <h4>Exportações vetoriais por área</h4>
            {chosen.map((polygon) => (
              <div className="pecas-vector-row" key={polygon.id}>
                <strong>{/^(novo projeto|área analisada)?$/i.test(String(polygon.name ?? "").trim())
                  && data.title.trim() ? data.title : polygon.name}</strong>
                {(["txt", "kml", "shp"] as const).map((format) => (
                  <button key={format} disabled={actionBusy}
                    onClick={() => void runAction(() => onExportPolygon(polygon.id, format))}>
                    {format === "shp" ? "Shapefile ZIP" : format.toUpperCase()}
                  </button>
                ))}
              </div>
            ))}
            {(actionError || externalError) && <p className="pecas-warning" role="alert">{actionError || externalError}</p>}
            {!pdfReady && <p className="pecas-note">Os PDFs da planta e do memorial precisam ser conferidos novamente na etapa Planta antes da exportação.</p>}
            </div>}
          </div>
        )}
      </main>
      {(actionError || (externalError && stage !== 4)) && (
        <p role="alert" className="pecas-warning pecas-workspace-alert">
          {actionError || externalError}
        </p>
      )}
      {(floatingFeedback||anyBusy)&&<div className="app-modal-backdrop" role="presentation" onClick={()=>{if(!anyBusy)setFloatingFeedback(null);}}>
        <div className={"app-modal app-notice "+(anyBusy?"":floatingFeedback?.error?"app-notice-error":"app-notice-success")} role={!anyBusy&&floatingFeedback?.error?"alertdialog":"status"} aria-live="polite" onClick={e=>e.stopPropagation()}>
          <p className="app-modal-eyebrow">{anyBusy?"Processando":floatingFeedback?.error?"Ação não concluída":"Resultado da operação"}</p>
          <p>{anyBusy?<><span className="app-spinner"/>{busyLabel}</>:floatingFeedback?.message}</p>
          {!anyBusy&&<div className="app-modal-actions"><button type="button" className="app-modal-primary" autoFocus onClick={()=>setFloatingFeedback(null)}>Fechar</button></div>}
        </div>
      </div>}
      <footer className="pecas-footer">
        <span>{ps4Ready ? "Prévia PS4 fechada · " : ""}{selectedIds.length} parcela(s) oficial(is) selecionada(s) ·
          Passo {premiumStep + 1}/{premiumSteps.length} {savedPieceNotice && "· " + savedPieceNotice}</span>
        <div>
          <button className="pecas-secondary" type="button" disabled={actionBusy}
            onClick={() => void runAction(async () => {
              onSaveMemorial(editableMemorial.trim() ? editableMemorial : null);
              await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
              setSavedPieceNotice("Rascunho salvo no servidor");
            })}>Salvar peça</button>
          <button className="pecas-secondary" type="button" onClick={() => premiumStep===0 ? onClose() : jumpToWorkflow(premiumStep-1)}>
            <ArrowLeft size={16} /> {premiumStep === 0 ? "Mapa" : "Voltar"}
          </button>
          {premiumStep < 9 && <button className="pecas-primary" type="button"
            disabled={actionBusy || pdfBusy}
            onClick={() => {
              jumpToWorkflow(Math.min(9,premiumStep+1));
            }}>
            Avançar <ArrowRight size={16} />
          </button>}
          {premiumStep === 9 && <button className="pecas-primary" type="button" disabled={actionBusy}
            onClick={() => void runAction(async () => {
              // Salva tudo (sobreposição, pré-validação, planta e memorial) antes de fechar.
              onSaveMemorial(editableMemorial.trim() ? editableMemorial : null);
              await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
              setSavedPieceNotice("Peça salva no servidor");
              onClose();
            })}>
            <Map size={16} /> Concluir e voltar ao mapa
          </button>}
        </div>
      </footer>
      {topconPreview && pa2Mode && (Boolean(verticalCalculated) || offsetMode || chainMode || constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1") && (
        <div role="dialog" aria-modal="true" aria-label="Espaço de trabalho cartográfico" className={constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1" ? "ps4-redesigned-dialog" : undefined}
          style={{ position: "fixed", inset: 10, zIndex: 100000, background: "#f7faf8",
            border: "1px solid #99b9ae", borderRadius: 14, display: "flex",
            flexDirection: "column", padding: 16, boxShadow: "0 10px 50px #0005" }}>
          <div style={{ display: "flex", gap: 16, alignItems: "center",
            justifyContent: "space-between", marginBottom: 12 }}>
            <div>
              <strong>Espaço de trabalho — Construção de vértices</strong>
              <p style={{ margin: 0, fontSize: 12 }}>Planta de apoio · PA1 Paralela · PA2 Interseção · PT8 Alinhamento · PS4 Sensores orbitais · PB1 Base oficial</p>
            </div>
            {constructionMethod==="PS1"?<button type="button" className="pecas-primary" disabled={ps1Busy} onClick={()=>void finalizePs1()}>{ps1Busy?"Processando...":"Concluir, validar e salvar"}</button>:constructionMethod==="PB1"?null:<button type="button" className="pecas-secondary"
              disabled={actionBusy}
              onClick={() => {
                if (constructionMethod === "PS4" && !ps4Ready) {
                  setPs4Status({kind:"error",message:ps4Closure.valid
                    ? "Ainda falta confirmar o segmento e o fechamento da prévia (etapa 2)."
                    : "Não é possível concluir: " + ps4Closure.message +
                      " Use Salvar rascunho sem fechar, ou complete a etapa 2."});
                  return;
                }
                // Fechar a geometria M–V–M preliminar não certifica PS4.
                // Documentos, precisão e RT continuam bloqueando a validação
                // oficial em evaluate_verified_ps4 e exportação ODS SIGEF.
                void runAction(async () => {
                  setPs4Status({kind:"info",message:"Salvando peça e traçado no servidor..."});
                  if (constructionMethod !== "PS4" && topconBoundary.some(p => p.derived_calculation)) {
                    // PA1/PA2/PT8: aplica a parcela com o perímetro final (M + V) e só depois salva
                    // (o salvamento roda quando a parcela aplicada chega do mapa; ver efeito abaixo).
                    const vCount = topconBoundary.filter(p => p.derived_calculation).length;
                    const applied = topconBoundary.length >= 3 && adoptTopconGeometry();
                    setPa2Mode(false);setStage(0);setPremiumStep(1);
                    const what = vCount + " vértice(s) V no perímetro" + (replacedByV.size
                      ? ", no lugar de " + replacedByV.keys().join(", ") : "");
                    if (applied) {
                      saveAfterAdopt.current = what;
                      setSavedPieceNotice(what + "; parcela atualizada, salvando a peça…");
                    } else {
                      await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
                      setSavedPieceNotice(what + "; peça salva, mas a parcela não foi montada. Confira a sequência.");
                    }
                    return;
                  }
                  await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
                  setPa2Mode(false);setStage(0);setPremiumStep(STEP_BUILD);
                  setSavedPieceNotice(constructionMethod === "PS4"
                    ? "Prévia PS4 fechada e rascunho salvo — pendente de acurácia orbital"
                    : "Construção salva e prévia atualizada");
                });
              }}>{actionBusy ? "Salvando..." : constructionMethod === "PS4"
                ? "Concluir traçado PRELIMINAR e voltar à peça"
                : "Concluir, salvar e voltar à peça"}</button>}
            {(constructionMethod === "PS4" || constructionMethod === "PB1") && <button type="button" className="pecas-secondary"
              disabled={actionBusy}
              onClick={() => void runAction(async () => {
                setPs4Status({kind:"info",message:"Salvando rascunho cartográfico sem fechamento..."});
                await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
                setPa2Mode(true);
                setSavedPieceNotice("Rascunho cartográfico salvo. Continue no editor.");
              })}>Salvar rascunho sem fechar</button>}
            <button type="button" className="pecas-secondary" disabled={actionBusy||pb1Busy||ps1Busy}
              onClick={()=>void runAction(async()=>{
                await onSavePiece(editableMemorial.trim(),draftForSave());
                setPa2Mode(false);setStage(0);setPremiumStep(STEP_BUILD);
                setSavedPieceNotice("Rascunho salvo. Editor fechado sem aprovação técnica.");
              })}>Fechar e salvar</button>
          </div>
          {(actionError || actionBusy) && <div role={actionError ? "alert" : "status"}
            aria-live="polite" style={{ marginBottom: 8, padding: "10px 12px",
              borderRadius: 8, background: actionError ? "#fff1ed" : "#e8f3ed",
              color: actionError ? "#932a1c" : "#12513b", fontWeight: 600 }}>
            {actionError ? "Não foi possível concluir: " + actionError : "Processando e salvando..."}
          </div>}
          
<style>{`
.ps4-navigation {background:#05392e;color:#fff;border-radius:12px;display:flex;flex-direction:column;overflow-y:auto;min-height:0;padding:18px 12px;gap:24px;}
.ps4-brand-lockup {display:flex;align-items:center;gap:8px;padding:0 4px;}
.ps4-brand-mark {display:grid;place-items:center;width:31px;height:31px;min-width:31px;border-radius:8px;background:#43aa80;font-size:19px;font-weight:900;color:#064332;}
.ps4-brand-lockup strong {font-size:13px;letter-spacing:.035em;display:block;}
.ps4-brand-lockup small {font-size:9px;letter-spacing:.2em;color:#a2d6bf;display:block;margin-top:2px;}
.ps4-navigation-label {font-size:10px;letter-spacing:.12em;color:#a2cfbd;font-weight:750;padding:0 6px;}
.ps4-navigation-steps {padding:0;margin:0;list-style:none;display:grid;gap:6px;}
.ps4-navigation-steps li {display:flex;gap:8px;padding:10px 7px;align-items:center;border-radius:9px;color:#bbd8cd;}
.ps4-navigation-steps li>span {border:1px solid #3c7863;border-radius:100%;min-width:25px;height:25px;display:grid;place-items:center;font-size:10px;}
.ps4-navigation-steps strong {font-size:11px;display:block;color:inherit;line-height:1.3;}
.ps4-navigation-steps small {display:block;font-size:9px;margin-top:2px;color:#9dc5b5;}
.ps4-navigation-steps .ps4-navigation-active {background:#165540;color:white;}
.ps4-navigation-steps .ps4-navigation-active>span {border:0;background:#e1f4e7;color:#0b4e38;font-weight:900;}
.ps4-navigation-foot {margin-top:auto;border-top:1px solid #326a55;padding:14px 6px 0;display:grid;gap:5px;font-size:12px;}
.ps4-navigation-foot small {color:#a9d2bd;font-size:10px;}
.ps4-navigation-foot .ps4-sidebar-warning {color:#ffb6bc;}
@media(max-width:1180px) {.ps4-navigation {display:none;} .ps4-redesigned-dialog .ps4-main-grid {grid-template-columns:minmax(360px, 1fr) minmax(320px, 1fr)!important;}}
@media(max-width:800px) {.ps4-redesigned-dialog .ps4-main-grid {grid-template-columns:minmax(0,1fr)!important;}}
.ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card > label.pecas-field {display:none;}
.ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card > section > h4 {display:none;}
.ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card > section {display:grid;gap:7px;}
.ps4-redesigned-dialog .ps4-main-grid {gap:12px!important;}
.ps4-redesigned-dialog .ps4-flow-summary {padding:12px 14px;}
.ps4-redesigned-dialog .ps4-flow-card {margin:7px 0;}
.ps4-redesigned-dialog .ps4-redesign-intro {padding:13px 15px;}
.ps4-redesigned-dialog .ps4-alert-red {padding:11px 14px;}
.ps4-redesigned-dialog .ps4-flow-scroll {padding-bottom:18px;}
.ps4-redesigned-dialog .ps4-map-column {overflow:auto;min-width:0;}
.ps4-redesigned-dialog .ps4-map-column > .pecas-card {padding:12px;min-height:calc(100% - 6px);}
.ps4-redesigned-dialog .ps4-map-column > .pecas-card > h4 {margin:0 0 8px;}
.ps4-redesigned-dialog { --ps4-dark:#073b2f; --ps4-danger:#b4232d; --ps4-soft:#fff1f1; --ps4-line:#d9e3dc; background:#f4f8f5!important; }
.ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card { border:0; background:transparent; box-shadow:none; padding:0; }
.ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card > h4, .ps4-redesigned-dialog .ps4-flow-scroll > .pecas-card > p { display:none; }
.ps4-redesign-intro { display:flex; justify-content:space-between; gap:12px; align-items:center; background:#fff; border:1px solid var(--ps4-line); border-radius:13px; padding:18px; margin-bottom:10px; }
.ps4-eyebrow { color:#257b61; font-size:10px; font-weight:800; letter-spacing:.14em; }
.ps4-redesign-intro h4 { font-size:21px; color:#123d32; margin:2px 0; }
.ps4-redesign-intro p {font-size:12px; color:#687a72; margin:0;}
.ps4-state-pills {display:flex; gap:6px; flex-wrap:wrap; justify-content:flex-end;}
.ps4-pill {font-size:11px;font-weight:700;background:#edf1ed;color:#5c6e63;border-radius:999px;padding:6px 10px;white-space:nowrap;}
.ps4-pill--ok {background:#e2f5e9;color:#17633b;}
.ps4-pill--danger {background:#ffe9ea;color:#a31f2b;}
.ps4-alert-red {padding:14px 16px;background:#fff0f1;border-left:4px solid #c42733;border-radius:9px;margin-bottom:12px;color:#8e222c;}
.ps4-alert-red strong {font-size:13px;} .ps4-alert-red p {font-size:12px;margin:5px 0 0;}
.ps4-flow-card {border:1px solid var(--ps4-line);border-radius:13px;background:#fff;margin:10px 0;overflow:hidden;}
.ps4-flow-card--danger {border-color:#f0b6bb;}
.ps4-flow-summary {display:flex;align-items:center;gap:11px;padding:15px;cursor:pointer;list-style:none;user-select:none;}
.ps4-flow-summary::-webkit-details-marker {display:none;}
.ps4-flow-summary:hover {background:#f5faf7;}
.ps4-flow-card[open] .ps4-step-caret {transform:rotate(180deg);}
.ps4-flow-summary:focus-visible {outline:3px solid #168a69;outline-offset:-3px;}
.ps4-step-no {border-radius:50%;background:#e8f1eb;color:#14503c;width:29px;height:29px;min-width:29px;display:grid;place-items:center;font-size:13px;font-weight:800;}
.ps4-flow-card--danger .ps4-step-no {background:#cc2a35;color:white;}
.ps4-step-heading {display:flex;flex-direction:column;gap:3px;flex:1;min-width:0;}
.ps4-step-heading strong {font-size:14px;color:#183b2f;}
.ps4-step-heading small {font-size:11px;color:#718178;}
.ps4-step-state {font-size:11px;color:#2c7652;background:#e5f5eb;border-radius:999px;padding:5px 9px;white-space:nowrap;}
.ps4-flow-card--danger .ps4-step-state {background:#ffe9eb;color:#b4232d;}
.ps4-step-caret {color:#718178;font-size:20px;transition:transform .15s ease;}


.ps4-v-panel {min-width:0;border:1px solid #dbe6de;border-radius:12px;padding:12px;background:#fafffc;display:grid;gap:10px;}
.ps4-v-panel-head {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;}
.ps4-v-panel-head strong {font-size:13px;color:#173d2f;}
.ps4-v-count {background:#e4f4e9;color:#17633e;border-radius:999px;padding:5px 9px;font-size:11px;font-weight:800;}
.ps4-v-actions {display:flex;gap:8px;flex-wrap:wrap;}
.ps4-v-actions button {font-size:12px;padding:8px 12px;min-height:36px;}
.ps4-v-table-wrap {width:100%;min-width:0;overflow-x:auto;border:1px solid #dce7e0;border-radius:10px;background:#fff;}
.ps4-v-table {width:100%;border-collapse:collapse;table-layout:auto;font-size:12px;}
.ps4-v-table th {background:#eff7f2;color:#345847;text-align:left;font-size:10px;text-transform:uppercase;letter-spacing:.04em;padding:11px 12px;white-space:nowrap;}
.ps4-v-table td {padding:11px 12px;color:#173a2c;border-top:1px solid #e7eee9;vertical-align:middle;white-space:nowrap;}
.ps4-v-table tbody tr:nth-child(even) {background:#fbfdfb;}
.ps4-v-table tbody tr:hover {background:#f1f8f3;}
.ps4-v-code {font-weight:750;color:#16533b;font-variant-numeric:tabular-nums;}
.ps4-v-coord {font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-variant-numeric:tabular-nums;letter-spacing:-.025em;}
.ps4-v-row-action {border:1px solid #f0c9cc;background:#fff6f6;color:#a02c35;border-radius:8px;padding:7px 10px;cursor:pointer;font-weight:650;font-size:11px;}
.ps4-v-row-action:hover {background:#fde6e8;}
.ps4-v-row-action:focus-visible {outline:3px solid #ad343d;outline-offset:2px;}
.ps4-v-help {font-size:11px;color:#687b70;margin:0;line-height:1.5;}
.ps4-flow-body {border-top:1px solid #edf1ee;padding:14px 15px 17px;display:grid;gap:8px;}
.ps4-flow-body .geo97-cbers-panel {border-radius:9px;}
.ps4-analysis-note {background:#fff2f2;color:#96343b;border-left:3px solid #c62734;border-radius:8px;padding:12px;font-size:12px;}
.ps4-analysis-note p {margin:5px 0 0;}
.ps4-documentary-toggle {border:1px solid #e0e6e1;border-radius:10px;padding:10px;}
.ps4-documentary-toggle > summary {cursor:pointer;font-size:12px;font-weight:750;color:#315d4d;}
.ps4-redesigned-dialog .pecas-warning {border-left:3px solid #c42733!important;background:#fff0f0!important;color:#98232c!important;}
@media(max-width:1050px) {.ps4-redesigned-dialog {inset:4px!important;padding:9px!important;}  .ps4-redesign-intro {flex-wrap:wrap;} }
@media(prefers-reduced-motion:reduce) {.ps4-step-caret {transition:none;}}
`}</style>
          <div role="toolbar" aria-label="Métodos de construção e ferramentas cartográficas"
            style={{ display: "flex", alignItems: "center", gap: 8,
              flexWrap: "wrap", paddingBottom: 12, borderBottom: "1px solid #b8cfc5",
              marginBottom: 12 }}>
            {(["PA1", "PA2", "PT8", "PS4", "PB1", "PS1"] as const).map(method => <button
              key={method} type="button"
              title={method === "PA1" || method === "PA2"
                ? "Vértice V por interseção de paralelas a pontos medidos (sem clique)" : undefined}
              className={constructionMethod === method ? "pecas-primary" : "pecas-secondary"}
              onClick={() => {
                setConstructionMethod(method);
                setPs4Status({kind:"info",message: method === "PS4"
                  ? "Método PS4 ativado. Etapa 1: clique sobre a feição na imagem CBERS-4A."
                  : `Método ${method} selecionado. Confira o procedimento e as entradas exigidas.`});
                setPa2Witnesses([]); setPa2Result(null); setMapHint(null); setPa2Error("");
                if (method === "PA1" || method === "PA2") setPa2Variant("OFFSET_LINES");
                setConstructionSide(method === "PT8" ? "FORWARD" : "LEFT");
              }}>
              {method} — {method === "PA1" ? "Paralela"
                : method === "PA2" ? "Interseção/apoio"
                : method === "PS4" ? "Sensores orbitais" : method === "PB1" ? "Base cartográfica oficial" : method==="PS1"?"Aerofotogrametria":"Alinhamento"}
            </button>)}
            <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
              Outros métodos:
              <select value={constructionMethod==="PB1"?"PB1":""}
                aria-label="Métodos dependentes de fontes georreferenciadas"
                onChange={e=>{if(e.target.value==="PB1")setConstructionMethod("PB1");}}>
                <option value="">Selecione uma fonte</option>
                <option value="PS2" disabled>PS2 — Radar aerotransportado (requer validação)</option>

                <option value="PB1">PB1 — Base cartográfica oficial (ORIXP + MDT)</option>
                <option value="PB2" disabled>PB2 — Base cartográfica sem precisão conhecida</option>
              </select>
            </label>
            <details>
              <summary>Tutorial do método</summary>
              {constructionMethod === "PA1" ? <p>Selecione A e B, informe o
                afastamento perpendicular medido, escolha o lado e indique no mapa
                a posição aproximada. O cálculo projeta o clique na paralela.</p>
                : constructionMethod === "PA2" ? <p>Selecione o procedimento:
                  linha de apoio (dois marcos e clique projetado) ou interseção
                  geométrica (dois alinhamentos). O resultado precisa de revisão.</p>
                : constructionMethod === "PB1"
                ? <p>Importe o MDT numérico obrigatório e, se disponível, o ORIXP RGB. Digitalize a feição e obtenha as cotas no MDT. ODS depende de precisão e datum vertical validados.</p>
                : constructionMethod === "PS4"
                ? <p>Ative a cena CBERS-4A no mapa, clique sucessivamente ao longo da feição natural,
                  confirme cada ponto e atribua código V. Sem RMS da ortorretificação, os pontos
                  permanecem como rascunho, fora da ODS e da certificação.</p>
                : <p>Selecione dois marcos e informe a distância medida a partir
                  do primeiro, observando a direção. PT8 é aplicável a tipo M/P,
                  não a V automaticamente.</p>}
            </details>
          </div>
          <div className={constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1" ? "ps4-main-grid" : undefined} style={{ flex: 1, minHeight: 0, display: "grid",
            gridTemplateColumns: constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1" ? "minmax(390px, 42%) minmax(0, 1fr)" : "minmax(min(520px, 100%), 50%) minmax(0, 1fr)", gap: 16 }}>
            
            <div className={constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1" ? "ps4-flow-scroll" : undefined} style={{ overflowY: "auto", minHeight: 0, paddingRight: 8 }}>
                      <div className="pecas-card" aria-label="Construção assistida de vértices virtuais PA2">
                        <h4>Construção de vértices — PA1, PA2, PT8 e PS4</h4>
                        <p>PA1, PA2 e PT8 exigem conversão altimétrica prévia. Método PT8 gera
                          vértices M/P conforme a tabela oficial de compatibilidade; PA1/PA2
                          permitem vértice V, sujeito à conferência técnica.</p>
                        {!verticalCalculated && constructionMethod !== "PS4" && constructionMethod !== "PB1" && constructionMethod !== "PS1" && <p className="pecas-warning">
                          Conclua primeiro o cálculo das altitudes normais/ortométricas dos marcos
                          de apoio para habilitar a construção dos vértices.</p>}
                        <p>Após calcular as altitudes físicas, selecione o método adequado.
                          PA1 usa dois marcos, distância perpendicular e lado; PA2 utiliza
                          quatro marcos em duas retas; PT8 usa dois marcos e distância
                          medida a partir do primeiro. O mapa permite escolher visualmente
                          um local, mas o cálculo mantém as restrições geométricas do método. PS4 é independente da conversão altimétrica para criar rascunhos, mas exige acurácia comprovada para exportação.</p>
                        <label className="pecas-check"><input type="checkbox"
                          checked={constructionRequested||hasAdditionalVertices}
                          onChange={(e) => {
                            setPa2Result(null);
                            if (!e.target.checked) {
                              void skipAdditionalVertices();
                            } else {
                              setConstructionSkipped(false);
                              setPa2Mode(true);
                            }
                          }} />
                          Preciso construir vértices adicionais</label>
                        {pa2Mode && <label className="pecas-field">
                          <span>Método de posicionamento</span>
                          <select value={constructionMethod} onChange={e => {
                            const m = e.target.value as "PA1" | "PA2" | "PT8" | "PS4" | "PB1" | "PS1";
                            chooseMethod(m); setPendingMethod(m);
                          }}>
                            <option value="PA1">PA1 — Paralela (tipo V)</option>
                            <option value="PA2">PA2 — Interseção (tipo V)</option>
                            <option value="PT8">PT8 — Alinhamento (tipo M/P)</option>
                            <option value="PS1">PS1 — Aerofotogrametria</option>
                            <option value="PS4">PS4 — Sensores orbitais (tipo V, pré-restituição)</option>
                            <option value="PB1">PB1 — Base cartográfica com precisão conhecida</option>
                          </select>
                        </label>}
                        {constructionMethod==="PS1"&&<section style={{display:"grid",gap:12}}>
                          <h4>PS1 · Aerofotogrametria</h4>
                          {([["ps1_ortho","Ortomosaico GeoTIFF"],["ps1_dtm","MDT numérico"],["ps1_report","Relatório de acurácia PDF"]] as const).map(([kind,label])=><label key={kind} className="pecas-field"><span>{label} {ps1Assets[kind]?"· Anexado":""}</span><input type="file" disabled={ps1Busy} accept={kind==="ps1_report"?".pdf":".tif,.tiff"} onChange={e=>{const f=e.target.files?.[0];if(f)void uploadPs1(kind,f);}}/></label>)}
                          <label className="pecas-field"><span>Resíduos independentes (CSV: ID;DE;DN;DH em metros)</span><input type="file" accept=".csv,.txt" onChange={async e=>{const f=e.target.files?.[0];if(f){const checkpoints=await f.text();setPs1Form(old=>({...old,checkpoints}));}}}/><small>{ps1Form.checkpoints?"Resíduos importados":"Importe o CSV do relatório"}</small></label>
                          <label className="pecas-field"><span>Trecho após o vértice</span><select value={ps1Form.start} onChange={e=>setPs1Form(old=>({...old,start:e.target.value}))}><option value="">Selecione</option>{topconBoundary.map(p=><option key={p.name} value={p.sigef_vertex_code}>{p.sigef_vertex_code}</option>)}</select></label>
                          <label className="pecas-field"><span>Categoria</span><select value={ps1Form.category} onChange={e=>setPs1Form(old=>({...old,category:e.target.value}))}><option value="ARTIFICIAL">Artificial</option><option value="NATURAL">Natural</option></select></label>
                          <label className="pecas-field"><span>Referencial do MDT</span><select value={ps1Form.vertical_kind} onChange={e=>setPs1Form(old=>({...old,vertical_kind:e.target.value}))}><option value="ELLIPSOIDAL">Elipsoidal</option><option value="NORMAL">Normal</option></select></label>
                          {(["vertical_reference","report_reference","gsd_m","pec_reference"] as const).map((key,i)=><label className="pecas-field" key={key}><span>{["Referência vertical","Página / referência do relatório","GSD (m)","Referência PEC/PCD"][i]}</span><input value={ps1Form[key]} onChange={e=>setPs1Form(old=>({...old,[key]:e.target.value}))}/></label>)}
                          <h4>Vértices marcados · {ps1Points.length}</h4><p>Clique nas feições do ortomosaico. Os sigmas e as cotas serão calculados na conclusão.</p>
                          {ps1Points.map((p,i)=><div key={i} style={{border:"1px solid #cbd9cf",padding:8,borderRadius:8,display:"grid",gap:5}}><input aria-label="Código do vértice" value={p.name} onChange={e=>setPs1Points(old=>old.map((v,j)=>j===i?{...v,name:e.target.value}:v))}/><small>{p.longitude.toFixed(8)}, {p.latitude.toFixed(8)}</small><button type="button" className="pecas-secondary" onClick={()=>setPs1Points(old=>old.filter((_,j)=>j!==i))}>Remover</button></div>)}
                          {ps1Form.vertical_kind==="NORMAL"&&<div className="pecas-card"><h4>Conversão vertical IBGE em lote</h4><button type="button" className="pecas-secondary" disabled={!ps1Points.length} onClick={()=>downloadBlob(new Blob([ps1Points.map(p=>[p.name,p.latitude.toFixed(8),p.longitude.toFixed(8)].join(" ")).join("\n")+"\n"],{type:"text/plain"}),"PS1_hgeoHNOR2020_entrada.txt")}>Gerar lista de coordenadas IBGE</button><label className="pecas-field"><span>Retorno do hgeoHNOR2020 (TXT)</span><input type="file" accept=".txt" onChange={async e=>{const f=e.target.files?.[0];if(f){const ibge_output=await f.text();setPs1Form(old=>({...old,ibge_output}));}}}/></label><small>{ps1Form.ibge_output?"Fatores importados; correspondência conferida no servidor.":"Importe o retorno oficial para todos os V."}</small></div>}
                          <label className="pecas-check"><input type="checkbox" checked={ps1Form.reviewed} onChange={e=>setPs1Form(old=>({...old,reviewed:e.target.checked}))}/>Confirmo como RT a compatibilidade do GSD e PEC/PCD, independência e representatividade dos pontos, correspondência do relatório, datum e precisão vertical, SIRGAS2000 e identificação dos limites.</label>
                          {ps1Notice&&<p role="alert" className="pecas-warning">{ps1Notice}</p>}
                        </section>}
                        {pa2Mode && constructionMethod === "PB1" && <section aria-label="Vetorização PB1 base cartográfica oficial" style={{display:"grid",gap:12}}>
                          <div className="ps4-redesign-intro">
                            <div><small className="ps4-eyebrow">PB1 · BASE CARTOGRÁFICA COM PRECISÃO CONHECIDA</small>
                              <h4>Vetorização na base oficial</h4>
                              <p style={{margin:0}}>MDT numérico obrigatório para cotas; RGB facultativo. Posição preliminar sujeita à revisão da fonte.</p>
                            </div>
                            <span className="ps4-step-state">Rascunho técnico</span>
                          </div>
                          <details className="ps4-flow-card">
                            <summary className="ps4-flow-summary"><span className="ps4-step-no">1</span>
                              <span className="ps4-step-heading"><strong>Carregar recortes oficiais</strong>
                                <small>Mosaico previamente montado em SIG e recortado; até 256 MiB por arquivo</small></span>
                              <span className="ps4-step-caret">⌄</span></summary>
                            <div className="ps4-flow-body">
                              <label className="pecas-field"><span>MDT Color / ORIXP · GeoTIFF facultativo</span>
                                <input type="file" accept=".tif,.tiff" disabled={pb1Busy} onChange={e=>{
                                  const file=e.target.files?.[0];if(file)void pb1Upload("pb1_color",file);
                                  e.target.value="";
                                }}/></label>
                              <div className="pecas-note">{pb1Raster
                                ?`RGB vinculado: ${pb1Raster.metadata?.width??"?"} × ${pb1Raster.metadata?.height??"?"} · SHA ${pb1Raster.sha256.slice(0,16)}…`
                                :"Nenhum RGB anexado. Traçado preliminar disponível com MDT; fonte planimétrica exige conferência."}</div>
                              <label className="pecas-field"><span>MDT cinza · GeoTIFF numérico obrigatório</span>
                                <input type="file" accept=".tif,.tiff" disabled={pb1Busy} onChange={e=>{
                                  const file=e.target.files?.[0];if(file)void pb1Upload("pb1_dtm",file);
                                  e.target.value="";
                                }}/></label>
                              <div className="pecas-note">{pb1Dtm
                                ?`MDT vinculado: ${pb1Dtm.metadata?.width??"?"} × ${pb1Dtm.metadata?.height??"?"} · SHA ${pb1Dtm.sha256.slice(0,16)}…`
                                :"Sem MDT: a criação de vértices permanece bloqueada."}</div>
                              <p className="pecas-note">O sistema não exige que o nome do arquivo corresponda
                                ao código INOM/MI. A localização é verificada pelas coordenadas reais do GeoTIFF,
                                e não pelo nome da folha.</p>
                              {pb1Busy&&<p role="status">Processando o produto georreferenciado…</p>}
                            </div>
                          </details>
                          <details className="ps4-flow-card" open>
                            <summary className="ps4-flow-summary"><span className="ps4-step-no">2</span>
                              <span className="ps4-step-heading"><strong>Digitalizar os vértices V</strong>
                                <small>Selecione a feição; a cota será amostrada no MDT</small></span>
                              <span className="ps4-step-state">{pb1Draft.length} V</span><span className="ps4-step-caret">⌄</span>
                            </summary>
                            <div className="ps4-flow-body">
                              {!pb1Dtm&&<p className="ps4-analysis-note">Importe o MDT numérico para habilitar a criação de V.</p>}
                              {pb1Candidate&&<div className="pecas-card">
                                <strong>Ponto selecionado na fonte oficial</strong>
                                <p>Latitude {pb1Candidate.latitude.toFixed(8)}° · longitude {pb1Candidate.longitude.toFixed(8)}°</p>
                                <button type="button" className="pecas-primary" disabled={pb1Busy}
                                  onClick={()=>void pb1AddPoint()}>Confirmar V PB1 e amostrar MDT</button>
                                <button type="button" className="pecas-secondary" onClick={()=>setPb1Candidate(null)}>Cancelar</button>
                              </div>}
                              <div className="ps4-v-table-wrap"><table className="ps4-v-table">
                                <thead><tr><th>Ordem</th><th>Vértice</th><th>Latitude</th><th>Longitude</th><th>Cota MDT original (m)</th><th>Ação</th></tr></thead>
                                <tbody>{pb1Draft.map((v,i)=><tr key={v.name}>
                                  <td>{i+1}</td><td className="ps4-v-code"><input aria-label={"Código SIGEF do vértice "+v.name} value={v.sigef_vertex_code??v.name} onChange={e=>{const code=e.target.value.toUpperCase();setPb1Draft(old=>old.map((p,j)=>j===i?{...p,sigef_vertex_code:code}:p));setPb1ClosureConfirmed(false);}}/><small>ID IBGE: {v.name}</small></td>
                                  <td className="ps4-v-coord">{v.latitude.toFixed(8)}</td>
                                  <td className="ps4-v-coord">{v.longitude.toFixed(8)}</td>
                                  <td>{v.source_elevation_m===null?"Pendente":v.source_elevation_m.toFixed(3)}</td>
                                  <td><button className="ps4-v-row-action" type="button" onClick={()=>{
                                    setPb1Draft(old=>old.filter((_,j)=>i!==j));setPb1ClosureConfirmed(false);
                                  }}>Remover</button></td>
                                </tr>)}</tbody>
                              </table></div>
                              <p className="pecas-note">A cota é o valor original do MDT, não a altitude elipsoidal h.
                                Sem verificação do datum vertical e modelo de conversão, h e sigma-h permanecem pendentes.</p>
                            </div>
                          </details>
                          <details className="ps4-flow-card" open>
                            <summary className="ps4-flow-summary"><span className="ps4-step-no">3</span>
                              <span className="ps4-step-heading"><strong>Fechar perímetro M–V–M</strong>
                                <small>O fechamento preliminar não certifica a precisão</small></span>
                              <span className="ps4-step-state">{pb1Ready?"Fechado":"Pendente"}</span><span className="ps4-step-caret">⌄</span>
                            </summary>
                            <div className="ps4-flow-body">
                              <label className="pecas-field"><span>Marco GNSS inicial do segmento substituído</span>
                                <select value={pb1Start} onChange={e=>{setPb1Start(e.target.value);setPb1ClosureConfirmed(false);}}>
                                  <option value="">Selecione o marco inicial</option>
                                  {topconBoundary.map(v=><option key={v.name} value={v.name}>{v.name}</option>)}
                                </select>
                              </label>
                              <p className="pecas-note">Marco final consecutivo: <strong>{pb1End||"—"}</strong></p>
                              <p role="status">{pb1Closure.message.replace(/PS4/g,"PB1")}</p>
                              
                              <label style={{display:"flex",alignItems:"flex-start",gap:8,whiteSpace:"normal"}}><input type="checkbox" checked={pb1LocalHeight} onChange={e=>{setPb1LocalHeight(e.target.checked);setPb1AppliedSignature("");}}/> <span>Estimar h por ajuste local MDT × GNSS quando o datum não for comprovado (prévia; mínimo de quatro marcos).</span></label>
                              {pb1Partial&&<div className="pecas-note" role="status" aria-live="polite">
                                <strong>{pb1AppliedSignature===pb1Signature?"Parcela aplicada e salva · ":""}{pb1Partial.points.length} vértices processados</strong><p>Alturas h calculadas: {pb1Partial.points.filter(p=>p.h_ellipsoidal_m!=null).length}/{pb1Partial.points.length} · Fatores IBGE disponíveis: {pb1Partial.points.filter(p=>p.conversion_factor_m!=null).length}/{pb1Partial.points.length} · Precisão completa declarada: {pb1Partial.sigma_origin==="DECLARED"?pb1Partial.points.filter(p=>p.sigma_e_m!=null&&p.sigma_n_m!=null&&p.sigma_h_m!=null).length:0}/{pb1Partial.points.length}</p>{pb1Partial.points.some(p=>p.h_ellipsoidal_m===null)&&<p className="pecas-warning">h pendente: confira o tipo de altitude original, o datum, o modelo e a referência documental do MDT. Para HN, importe também o retorno IBGE compatível.</p>}
                                {pb1Partial.local_height_model&&<p>Modelo local exploratório: {pb1Partial.local_height_model.count} marcos · correção média {pb1Partial.local_height_model.offset_m.toFixed(3)} m · RMSE de validação cruzada {pb1Partial.local_height_model.rmse_loo_m.toFixed(3)} m. Não comprova datum ou PEC.</p>}
                                <p>Precisão horizontal: {pb1Partial.horizontal_sigma_m?.toFixed(3)??"Pendente"} m · {pb1Partial.sigma_origin==="PEC_REFERENCE_ISOTROPIC_ESTIMATE"?"Estimativa de referência PEC (isotropia presumida)":pb1Partial.sigma_origin==="DECLARED"?"Parâmetros declarados":"Sem parâmetros disponíveis"}</p>
                                <div className="ps4-v-table-wrap"><table className="ps4-v-table"><thead><tr><th>Vértice</th><th>MDT</th><th>h</th><th>σE</th><th>σN</th><th>σh</th><th>Pendências</th></tr></thead><tbody>{pb1Partial.points.map(p=><tr key={p.vertex_id}><td>{p.vertex_id}</td>{[p.source_value_m,p.h_ellipsoidal_m,p.sigma_e_m,p.sigma_n_m,p.sigma_h_m].map((v,i)=><td key={i}>{v?.toFixed(3)??"—"}</td>)}<td style={{whiteSpace:"normal",minWidth:180}}>{p.pending_reasons?.join(" ")||"Revisão técnica do RT"}</td></tr>)}</tbody></table></div>
                              </div>}
                              <button type="button" className="pecas-primary" disabled={!pb1Closure.valid||!pb1Dtm||actionBusy||pb1Busy}
                                onClick={()=>void processPb1Partial(true)}>{pb1Busy?"Processando…":pb1AppliedSignature===pb1Signature?"Reprocessar e atualizar parcela":"Concluir construção e aplicar à parcela"}</button>
                              {pb1AppliedSignature===pb1Signature&&<button type="button" className="pecas-secondary" disabled={pb1Busy} onClick={()=>{setPa2Mode(false);setStage(1);setPremiumStep(STEP_AREAS);}}>Avançar para áreas e vértices</button>}
                              {pb1Notice&&<p role="status" style={{whiteSpace:"normal"}}>{pb1Notice}</p>}
                              <p className="pecas-note">Pendências de precisão e altimetria não impedem a peça preliminar; a ODS definitiva permanece bloqueada.</p>
                            </div>
                          </details>
                          <details className="ps4-flow-card">
                            <summary className="ps4-flow-summary"><span className="ps4-step-no">i</span>
                              <span className="ps4-step-heading"><strong>Base selecionada e folhas</strong>
                                <small>Reutiliza automaticamente o catálogo; edite apenas diferenças do raster</small></span>
                              <span className="ps4-step-caret">⌄</span></summary>
                            <div className="ps4-flow-body">
                              <CartographicCatalog selectedId={pb1Source.catalog_profile?.id??""} onSelect={p=>{
                                setPb1Source(old=>sourceFromCatalog(p,old));
                                setPb1TechnicalResult(null);setPb1Partial(null);setPb1AppliedSignature("");
                              }}/>
                              {pb1Source.catalog_profile&&<div className="pecas-note" style={{whiteSpace:"normal",overflowWrap:"anywhere"}}>
                                <strong>Origem selecionada:</strong> {pb1Source.catalog_profile.producer||pb1Source.catalog_profile.name}
                                {" · "}1:{Number(pb1Source.scale||25000).toLocaleString("pt-BR")}
                                {" · "}{pb1Source.catalog_profile.horizontal_crs||"SRC a verificar"}
                                <p style={{margin:"6px 0 0"}}>Datum informado no cadastro: {pb1Source.vertical_datum||"não informado"}.
                                Tipo do raster: {pb1Source.vertical_kind||"não confirmado"}.
                                {pb1Source.catalog_profile.pec?" Classe declarada: "+pb1Source.catalog_profile.pec+".":""}
                                {" "}Os dados cadastrais são reutilizados; a exatidão do raster depende das evidências técnicas.</p>
                              </div>}
                              <Pb1SheetLookup geometry={pb1LookupGeometry} autoLookup
                                onSheetsFound={sheets=>{
                                  const intersecting=sheets.filter(row=>row.area_overlap);
                                  const list=(intersecting.length?intersecting:sheets)
                                    .map(row=>row.inom+(row.mi?" · MI "+row.mi:"")).join("; ");
                                  if(list)setPb1Source(old=>({...old,sheet:list}));
                                }}/>
                              <p className="pecas-note" style={{whiteSpace:"normal"}}><strong>Folhas da área:</strong> {pb1Source.sheet||"Aguardando identificação automática INOM/MI"}</p>
                              <details className="pecas-card" style={{padding:12}}>
                                <summary style={{cursor:"pointer",fontWeight:600}}>Corrigir metadados específicos do raster (se necessário)</summary>
                                <p style={{fontSize:12}}>O cadastro fornece os valores abaixo. Altere apenas se a folha ou o raster tiver especificação diferente.</p>
                              <label className="pecas-field"><span>Folhas INOM / MI cobertas pelo mosaico (uma ou mais)</span>
                                <input value={pb1Source.sheet} placeholder="Ex.: 0244-1-NE; 0244-1-NO"
                                  onChange={e=>setPb1Source(o=>({...o,sheet:e.target.value}))}/></label>
                              <p className="pecas-note">As folhas são preenchidas pelo botão “Identificar folhas da parcela”.
                                O código INOM/MI não depende do nome dos dois TIFFs.</p>
                              <label className="pecas-field"><span>Fonte e edição do produto oficial (independe do nome do arquivo)</span>
                                <input value={pb1Source.product} placeholder="Ex.: Exército/GEA · base cartográfica 1:25.000 · ORIXP 2,5 m"
                                  onChange={e=>setPb1Source(o=>({...o,product:e.target.value}))}/></label>
                              <label className="pecas-field"><span>Escala original do produto</span><select value={pb1Source.scale??""} onChange={e=>{setPb1Source(o=>({...o,scale:e.target.value}));setPb1TechnicalResult(null);}}><option value="">Não identificada</option>{PB1_SCALE_OPTIONS.map(v=><option key={v} value={v}>{v==="Outra"?v:"1:"+Number(v).toLocaleString("pt-BR")}</option>)}</select></label>
                              <label className="pecas-field"><span>Classificação planimétrica declarada</span><select value={pb1Source.pec??""} onChange={e=>{setPb1Source(o=>({...o,pec:e.target.value}));setPb1TechnicalResult(null);}}><option value="">Não comprovada</option>{PB1_PEC_OPTIONS.map(v=><option key={v}>{v}</option>)}</select></label>
                              {pb1Source.pec&&PB1_PEC_MM[pb1Source.pec]&&Number(pb1Source.scale)>0&&<p className="pecas-note">Referência normativa PEC tradicional: PEC {(PB1_PEC_MM[pb1Source.pec][0]*Number(pb1Source.scale)/1000).toLocaleString("pt-BR")} m; erro-padrão {(PB1_PEC_MM[pb1Source.pec][1]*Number(pb1Source.scale)/1000).toLocaleString("pt-BR")} m. Não são sigmas medidos dos vértices.</p>}
                              <label className="pecas-field"><span>Documento comprobatório da exatidão planimétrica</span>
                                <input value={pb1Source.accuracy_reference} placeholder="Informe documento e classe efetivamente comprovados"
                                  onChange={e=>{setPb1Source(o=>({...o,accuracy_reference:e.target.value}));setPb1TechnicalResult(null);}}/></label>
                              <div className="pecas-note">
                                <strong>Referencial horizontal identificado:</strong> {pb1Dtm?.metadata?.crs_authority
                                  ||pb1Raster?.metadata?.crs_authority||"Não identificado"}.
                                <strong> Referencial vertical:</strong> {pb1Dtm?.metadata?.vertical_crs_name
                                  ||"não declarado no GeoTIFF — confirmar com a documentação oficial"}.
                                SIRGAS 2000 / UTM define coordenadas horizontais e não comprova
                                por si só se as elevações são normais, ortométricas ou elipsoidais.
                              </div>
                              <label className="pecas-field"><span>Tipo de altitude original do MDT</span><select value={pb1Source.vertical_kind??""} onChange={e=>{setPb1Source(o=>({...o,vertical_kind:e.target.value}));setPb1TechnicalResult(null);}}><option value="">Não identificado</option>{PB1_KIND_OPTIONS.map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
                              <label className="pecas-field"><span>Datum vertical declarado</span><select value={PB1_DATUM_OPTIONS.includes(pb1Source.vertical_datum)?pb1Source.vertical_datum:pb1Source.vertical_datum?"custom":""} onChange={e=>{setPb1Source(o=>({...o,vertical_datum:e.target.value==="custom"?o.vertical_datum:e.target.value}));setPb1TechnicalResult(null);}}><option value="">Não identificado</option>{PB1_DATUM_OPTIONS.map(v=><option key={v}>{v}</option>)}<option value="custom">Personalizado / anteriormente informado</option></select></label>
                              <label className="pecas-field"><span>Referencial vertical informado (editável; não confundir com UTM)</span>
                                <input value={pb1Source.vertical_datum} placeholder="Não presumir HN, H ou h sem metadados"
                                  onChange={e=>{setPb1Source(o=>({...o,vertical_datum:e.target.value}));setPb1TechnicalResult(null);}}/></label>
                              <label className="pecas-field"><span>Modelo altimétrico original da fonte</span><select value={pb1Source.source_model??""} onChange={e=>{setPb1Source(o=>({...o,source_model:e.target.value}));setPb1TechnicalResult(null);}}><option value="">Não identificado</option>{PB1_MODEL_OPTIONS.map(v=><option key={v} value={v}>{v==="NONE"?"Não se aplica (altura elipsoidal)":v}</option>)}</select></label>
                              <label className="pecas-field"><span>Documento comprobatório do referencial vertical</span><input value={pb1Source.vertical_reference??""} onChange={e=>{setPb1Source(o=>({...o,vertical_reference:e.target.value}));setPb1TechnicalResult(null);}} placeholder="Ficha técnica ou metadados"/></label>
                              <p className="pecas-note">As escolhas são declarações de origem, não aprovação de exatidão. O modelo original pode diferir do modelo de conversão atual.</p>
                              {pb1Raster?.metadata?.embedded_source_tags &&
                                Object.keys(pb1Raster.metadata.embedded_source_tags).length>0 &&
                                <p className="pecas-note"><strong>Metadados de origem extraídos do RGB:</strong>{" "}
                                  {Object.values(pb1Raster.metadata.embedded_source_tags).join(" · ")}
                                  <button type="button" className="pecas-secondary" style={{marginLeft:8}}
                                    onClick={()=>setPb1Source(old=>({...old,product:
                                      Object.values(pb1Raster.metadata!.embedded_source_tags!).join(" · ")}))}>
                                    Usar descrição do TIFF
                                  </button>
                                </p>}
                              <p className="pecas-note">O nome do TIFF pode ser livre, inclusive o da folha predominante.
                                Informe todas as folhas abrangidas pela área e mantenha os créditos e metadados
                                da base original. Envie o mosaico já montado e recortado no SIG em GeoTIFF
                                com SRC incorporado; arquivos .tfw isolados não definem o datum.
                                Esses campos descrevem a fonte; não constituem validação automática.
                                O responsável técnico deverá conferir a escala, a exatidão e a compatibilidade com o limite.</p>
                              </details>
                            </div>
                          </details>
                          <details className="ps4-flow-card" id="pb1-technical-step">
                            <summary className="ps4-flow-summary"><span className="ps4-step-no">i</span><span className="ps4-step-heading"><strong>Precisão e altimetria (avançado)</strong><small>MDT original, fatores individuais e revisão técnica</small></span></summary>
                            <div className="ps4-flow-body">
                              <div className="pecas-note">
                                <strong>Diagnóstico altimétrico local — MDT × GNSS</strong>
                                <p>Compara cotas do raster com h confirmada e HN disponível dos marcos. Não identifica automaticamente o datum.</p>
                                <button type="button" className="pecas-secondary" disabled={pb1Busy||!pb1Dtm} onClick={()=>void runPb1Diagnostic()}>Comparar MDT com marcos GNSS</button>
                                {pb1Diagnostic&&<>
                                  <div className="ps4-v-table-wrap"><table className="ps4-v-table"><thead><tr><th>Marco</th><th>h GNSS</th><th>HN IBGE</th><th>MDT</th><th>MDT − HN</th></tr></thead><tbody>{pb1Diagnostic.rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{r.h_gnss_m?.toFixed(3)??"—"}</td><td>{r.hn_ibge_m?.toFixed(3)??"—"}</td><td>{r.mdt_m?.toFixed(3)??r.error??"—"}</td><td>{r.residual_hn_m?.toFixed(3)??"—"}</td></tr>)}</tbody></table></div>
                                  {([["h",pb1Diagnostic.vs_h],["HN",pb1Diagnostic.vs_hn]] as const).map(([label,m])=>m&&<p key={label}>MDT − {label}: n={m.count} · média {m.mean_m.toFixed(3)} m · RMSE {m.rmse_m.toFixed(3)} m · desvio-padrão {m.sample_std_m?.toFixed(3)??"—"} m · máximo absoluto {m.max_abs_m.toFixed(3)} m.</p>)}
                                  <p>Diagnóstico exploratório. Confirme a documentação, a altura do marco sobre o terreno e a independência dos controles.</p>
                                </>}
                              </div>
                              <p className="pecas-note">Referencial vertical e documentação: utilize os dados técnicos da base acima. Informe os desvios padrão fundamentados na documentação.</p>
                              {([["sigma_e_m","Sigma E (m)"],["sigma_n_m","Sigma N (m)"],["source_sigma_m","Sigma da elevação MDT (m)"]] as const).map(([key,label])=><label key={key} className="pecas-field"><span>{label}</span><input value={pb1Technical[key]} onChange={e=>{setPb1Technical(o=>({...o,[key]:e.target.value}));setPb1Partial(null);setPb1TechnicalResult(null);}}/></label>)}
                              {<label className="pecas-field">
                                <span>Retorno do IBGE hgeoHNOR2020 (saida.txt)</span>
                                <input type="file" accept=".txt,text/plain" onChange={async e=>{
                                  const file=e.target.files?.[0];if(!file)return;
                                  setPb1IbgeOutput("");setPb1IbgeFilename("");setPb1TechnicalResult(null);
                                  try{
                                    if(file.size>1000000)throw new Error("Arquivo excede 1 MB.");
                                    setPb1IbgeOutput(await file.text());setPb1IbgeFilename(file.name);
                                    setPb1Technical(o=>({...o,factor_reference:"IBGE hgeoHNOR2020 · "+file.name}));
                                    setPb1Notice("Arquivo carregado. Os fatores serão conferidos e salvos na conclusão da construção.");
                                  }catch(err){setPb1Notice(err instanceof Error?err.message:"Falha ao ler arquivo.");}
                                }}/>
                                {pb1IbgeFilename&&<span>{pb1IbgeFilename} <button type="button" onClick={()=>{setPb1IbgeOutput("");setPb1IbgeFilename("");setPb1TechnicalResult(null);}}>Remover</button></span>}
                              </label>}
                              
                              <button type="button" className="pecas-secondary" disabled={!pb1Draft.length} onClick={()=>{
                                const blob=new Blob([pb1Draft.map(p=>p.name+" "+p.latitude.toFixed(8)+" "+p.longitude.toFixed(8)).join("\n")+"\n"],{type:"text/plain"});
                                const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download="PB1_vertices_IBGE.txt";link.click();URL.revokeObjectURL(url);
                              }}>Exportar ID LAT LON dos V para IBGE</button>
                              {!pb1Ready&&<p className="pecas-note">Selecione o segmento e conclua a construção para executar o cálculo.</p>}
                              {!pb1Dtm&&<p className="pecas-note">Vincule o MDT numérico na etapa 1.</p>}
                              
                              
                              {pb1TechnicalResult&&<div className="pecas-note"><strong>Precisão horizontal resultante: {pb1TechnicalResult.horizontal_sigma_m.toFixed(3)} m</strong><p>{pb1TechnicalResult.meets_numeric_threshold?"Dentro do limiar numérico declarado":"Excede o limiar numérico declarado"} · {pb1TechnicalResult.limit_m} m. Sem aprovação automática.</p><div className="ps4-v-table-wrap"><table className="ps4-v-table"><thead><tr><th>V</th><th>Cota original</th><th>h (m)</th><th>σh (m)</th></tr></thead><tbody>{pb1TechnicalResult.points.map(p=><tr key={p.vertex_id}><td>{p.vertex_id}</td><td>{p.source_value_m.toFixed(3)}</td><td>{p.h_ellipsoidal_m.toFixed(3)}</td><td>{p.sigma_h_m?.toFixed(3)??"—"}</td></tr>)}</tbody></table></div></div>}
                              <p className="pecas-note">Os dados informados serão utilizados ao concluir a construção. A documentação e a compatibilidade do método ainda exigem revisão RT.</p>
                            </div>
                          </details>
                          {pb1Notice&&<div role="status" className="pecas-note">{pb1Notice}</div>}
                        </section>}
                        {pa2Mode && constructionMethod === "PS4" && <section aria-label="Restituição orbital PS4">
                          <h4>PS4 — Delimitação de feição natural na imagem</h4>
                          
                          <div className="ps4-redesign-intro">
                            <div><span className="ps4-eyebrow">PS4 · FLUXO EM CINCO ETAPAS</span>
                              <h4>Sensores orbitais</h4>
                              <p>Construa a geometria de forma independente. A aferição posicional é uma etapa técnica posterior.</p></div>
                            <div className="ps4-state-pills">
                              <span className={ps4Ready ? "ps4-pill ps4-pill--ok" : "ps4-pill"}>{ps4Ready ? "Traçado fechado" : "Traçado em edição"}</span>
                              <span className={ps4ApprovalConfirmed ? "ps4-pill ps4-pill--ok" : "ps4-pill ps4-pill--danger"}>{ps4ApprovalConfirmed ? "RT aprovou PS4" : "Acurácia pendente"}</span>
                            </div>
                          </div>
                          {!ps4ApprovalConfirmed && <div className="ps4-alert-red" role="alert">
                            <strong>PS4 ainda é preliminar</strong>
                            <p>A restituição na imagem não comprova precisão horizontal. A avaliação da imagem e a conferência do RT são independentes do fechamento geométrico. A ODS oficial permanece sujeita aos controles técnicos.</p>
                          </div>}

                          <details className={"ps4-flow-card ps4-flow-card--normal"} open>
                            <summary className="ps4-flow-summary">
                              <span className="ps4-step-no">1</span>
                              <span className="ps4-step-heading"><strong>Escolher cena orbital</strong><small>Selecionar ou reutilizar o recorte CBERS-4A</small></span>
                              <span className="ps4-step-state">{ps4RasterAsset ? "Recorte pronto" : "Selecionar cena"}</span>
                              <span className="ps4-step-caret" aria-hidden="true">⌄</span>
                              
                            </summary>
                            <div className="ps4-flow-body">
                              <details className="geo97-cbers-panel" open>
                            <summary>INPE · CBERS-4A WPM — cenas, thumbnails e enquadramento automático</summary>
                            {ps4RasterAsset && <div className="geo96-next-step" role="status">
                              <strong>RECORTE JÁ EXISTENTE NESTA PEÇA — não é necessário importar novamente.</strong>
                              <p>GeoTIFF armazenado: {ps4RasterAsset.metadata?.width ?? "?"} ×
                                {ps4RasterAsset.metadata?.height ?? "?"} pixels ·
                                {(ps4RasterAsset.size_bytes/1024/1024).toFixed(2)} MB ·
                                SHA-256 {ps4RasterAsset.sha256.slice(0,16)}…</p>
                              <p>Você pode utilizar o recorte atual para marcar vértices V provisórios.
                                Para substituí-lo, selecione outra imagem, confirme a operação e aguarde
                                a importação completa. O raster anterior permanece preservado se a nova
                                importação falhar. A certificação exige relatório e aprovação RT.</p>
                            </div>}
                            <p className="pecas-note">Escolha a imagem com base no enquadramento do imóvel.
                              As cenas RGB disponíveis são carregadas no mapa após a seleção.
                              A coleção L4 oferece metadados/miniaturas; sua composição multibanda
                              ainda depende de um renderizador específico.</p>
                            <InpeCbersSceneSearch geometry={displaySituationGeometry}
                              geometryKey={displaySituationKey}
                              selectedScene={ps4SceneId}
                              onPrepareScene={async (scene, collection, bounds) => {
                                if (ps4RasterAsset && !window.confirm(
                                  "Já existe um recorte salvo nesta peça. Deseja solicitar outro? " +
                                  "O anterior será excluído SOMENTE após o novo arquivo ser recebido e vinculado com sucesso. " +
                                  "Os vértices PS4 anteriores deverão ser novamente conferidos."
                                )) throw new Error("Importação cancelada; recorte existente preservado.");
                                if (scene !== ps4SceneId && ps4Draft.length &&
                                  !window.confirm("Importar outra cena removerá os vértices V anteriores. Confirma?")) {
                                  throw new Error("Troca de cena cancelada.");
                                }
                                // Não apagar os V atuais ANTES de a substituição ser validada.
                                // A API rejeita recortes duplicados ou concorrentes (409).
                                const id = await onSavePiece(editableMemorial.trim(), draftForSave());
                                const response = await fetch(
                                  `${getApiUrl()}/technical-pieces/${id}/ps4/inpe/prepare`,
                                  {
                                    method:"POST",credentials:"include",
                                    headers:{"Content-Type":"application/json"},
                                    body:JSON.stringify({
                                      item_id:scene,
                                      collection,
                                      bbox:[bounds.west,bounds.south,bounds.east,bounds.north],
                                    }),
                                  },
                                );
                                const result = await response.json().catch(() => null);
                                if (!response.ok) {
                                  const reason = result?.detail;
                                  throw new Error(typeof reason === "string"
                                    ? reason : "Recorte CBERS não foi gerado.");
                                }
                                const jobId = String(result?.job?.id ?? "");
                                if (!jobId) throw new Error("O servidor não retornou o identificador do recorte CBERS.");
                                setPs4Status({kind:"info",message:"Recorte CBERS enfileirado. Aguardando o worker GDAL..."});
                                let completed = false;
                                for (let attempt = 0; attempt < 96; attempt += 1) {
                                  await new Promise(resolve => window.setTimeout(resolve, 2500));
                                  const check = await fetch(
                                    `${getApiUrl()}/technical-pieces/${id}/ps4/inpe/jobs/${jobId}`,
                                    {credentials:"include",cache:"no-store"},
                                  );
                                  const outcome = await check.json().catch(() => null);
                                  if (!check.ok) throw new Error(
                                    typeof outcome?.detail === "string" ? outcome.detail :
                                    "Não foi possível consultar o andamento do recorte."
                                  );
                                  const status = String(outcome?.job?.status ?? "");
                                  if (status === "READY") { completed = true; break; }
                                  if (status === "FAILED" || status === "CANCELLED") {
                                    throw new Error(String(outcome?.job?.message || "Importação CBERS não concluída."));
                                  }
                                  if (attempt % 4 === 0) {
                                    setPs4Status({kind:"info",message:
                                      String(outcome?.job?.message || "Preparando recorte orbital...")});
                                  }
                                }
                                if (!completed) throw new Error(
                                  "O recorte continua no servidor. Reabra a peça para consultar o resultado."
                                );
                                setPs4Draft([]);
                                setPs4ClosureConfirmed(false);
                                setPs4ConfirmedSignature("");
                                setPs4Quality(undefined);
                                setOfficialOverlap(undefined);
                                setPs4Candidate(null);
                                setPs4ApprovalConfirmed(false);
                                setPs4OrthoReport({
                                  scene_id:scene,reference:"",rms_m:null,reviewed_by_rt:false,
                                });
                                setPs4SceneId(scene);
                                setPs4Armed(true);
                                setPs4ImportRevision(value=>value+1);
                                setPs4Status({kind:"info",message:
                                  "Recorte CBERS da cena "+scene+
                                  " importado. Falta conferir o relatório e a acurácia absoluta pelo RT."});
                              }}
                              onSelectScene={scene=>{
                                if (scene!==ps4SceneId && ps4Draft.length>0 &&
                                  !window.confirm("Trocar de cena remove os pontos V deste rascunho para evitar misturar imagens. Deseja continuar?"))return;
                                if(scene!==ps4SceneId){
                                  setPs4Draft([]);setPs4ClosureConfirmed(false);
                                  setPs4ConfirmedSignature("");setPs4Candidate(null);
                                  setPs4Quality(undefined);setOfficialOverlap(undefined);
                                }
                                setPs4SceneId(scene);setPs4Armed(true);
                                if(scene!==ps4OrthoReport.scene_id)
                                  setPs4OrthoReport({scene_id:scene,reference:"",rms_m:null,reviewed_by_rt:false});
                                setPs4Status({kind:"success",message:
                                  "Cena "+scene+" ativada para vetorização. Os pontos V serão vinculados a esta cena."});
                              }}/>
                            <div className="geo96-next-step" role="status">
                              Cena no mapa: <strong>{ps4SceneId}</strong>.
                              {ps4Armed?" Vetorização habilitada.":" Selecione a cena acima antes de criar novos V."}
                            </div>
                            {!ps4Armed&&<button type="button" className="pecas-primary"
                              onClick={()=>{setPs4Armed(true);setPs4Status({
                                kind:"info",message:"Cena atual confirmada. Clique no mapa para criar V."});
                              }}>Usar cena atual para iniciar vetorização</button>}
                          </details>
                          
                            </div>
                          </details>

                          <details className={"ps4-flow-card ps4-flow-card--normal"} open>
                            <summary className="ps4-flow-summary">
                              <span className="ps4-step-no">2</span>
                              <span className="ps4-step-heading"><strong>Marcar vértices V</strong><small>Digitalização sobre a feição natural da cena</small></span>
                              <span className="ps4-step-state">{ps4Draft.length + " V"}</span>
                              <span className="ps4-step-caret" aria-hidden="true">⌄</span>
                              
                            </summary>
                            <div className="ps4-flow-body">
                              <div style={{ border: "1px solid #b8cfc5", borderRadius: 10, padding: 12,
                            background: "#f6faf8", display: "grid", gap: 9 }}>
                            <strong>Fluxo guiado PS4 — 3 etapas</strong>
                            <div aria-label="Andamento da restituição PS4" style={{ display:"flex", gap:8, flexWrap:"wrap" }}>
                              <span style={{ fontWeight: 700 }}>1. Marcar V {ps4Draft.length >= 2 ? "✓" : "•"}</span>
                              <span>→</span>
                              <span style={{ fontWeight: 700 }}>2. Fechar perímetro {ps4Ready ? "✓" : "•"}</span>
                              <span>→</span>
                              <span style={{ fontWeight: 700 }}>3. Salvar e revisar</span>
                            </div>
                            <p style={{ margin: 0 }}>{ps4Draft.length < 2
                              ? "Clique na imagem para adicionar pelo menos dois vértices V na sequência da feição."
                              : !ps4Ready
                                ? "Os pontos V já estão ligados. Selecione agora o segmento entre dois marcos para fechar a prévia do imóvel."
                                : "Prévia fechada em azul: confira a geometria, salve o rascunho e retorne à peça."}</p>
                            <div role={ps4Status.kind === "error" ? "alert" : "status"}
                              aria-live="polite" style={{ borderRadius: 8, padding: "9px 11px",
                                background: ps4Status.kind === "error" ? "#fff1ed" : "#e8f3ed",
                                color: ps4Status.kind === "error" ? "#942d19" : "#12513b" }}>
                              {ps4Status.message}
                            </div>
                            <div className="ps4-v-panel-head"><strong>Vértices V provisórios</strong><span className="ps4-v-count">{ps4Draft.length} vértice(s)</span></div>
                            {ps4Draft.length > 0 && <div className="ps4-v-actions">
                              <button type="button" className="pecas-secondary"
                                onClick={() => {
                                  const last = ps4Draft[ps4Draft.length - 1];
                                  setPs4Draft(old => old.slice(0,-1));
                                  setPs4ClosureConfirmed(false);
                                  setPs4Status({kind:"info",message:`Último vértice ${last.name} desfeito. A prévia de fechamento precisa ser confirmada novamente.`});
                                }}>Desfazer último V</button>
                              <button type="button" className="pecas-secondary"
                                onClick={() => {
                                  if (!window.confirm("Remover todos os pontos V deste rascunho PS4?")) return;
                                  setPs4Draft([]);
                                  setPs4ClosureConfirmed(false);
                                  setPs4Candidate(null);
                                  setPs4Status({kind:"info",message:"Rascunho PS4 limpo. Marque o primeiro vértice na imagem."});
                                }}>Limpar traçado V</button>
                            </div>}
                          </div>
                          {ps4Candidate && <div className="pecas-card" role="group" aria-label="Nomear vértice PS4">
                            <p>Posição clicada: {ps4Candidate.latitude.toFixed(8)}°, {ps4Candidate.longitude.toFixed(8)}°.</p>
                            <label className="pecas-field"><span>Código do novo vértice V</span>
                              <input value={ps4CandidateName} onChange={e => setPs4CandidateName(e.target.value)}
                                aria-label="Código do novo vértice PS4" />
                            </label>
                            <p className="pecas-note">Numeração sugerida somente dentro desta peça.
                              A reserva de códigos por usuário credenciado ainda depende de serviço transacional.</p>
                            <label className="pecas-check"><input type="checkbox"
                              checked={ps4ConfirmFeature} onChange={e => setPs4ConfirmFeature(e.target.checked)} />
                              Confirmo que identifiquei visualmente a feição natural nesta cena.
                            </label>
                            <button type="button" className="pecas-primary" onClick={addPs4DraftPoint}>
                              Adicionar V ao rascunho
                            </button>
                            <button type="button" className="pecas-secondary" onClick={() => {
                              setPs4Candidate(null);
                              setPs4Status({kind:"info",message:"Ponto candidato cancelado. Nenhum vértice foi criado."});
                            }}>
                              Cancelar ponto
                            </button>
                          </div>}
                          {ps4Notice && <p role="status" className="pecas-note">{ps4Notice}</p>}
                          <div className="ps4-v-panel">
                            <div className="ps4-v-panel-head"><strong>Vértices digitalizados</strong><span className="ps4-v-count">{ps4Draft.length} V</span></div>
                            {ps4Draft.length > 0 ? <div className="ps4-v-table-wrap">
                            <table className="ps4-v-table" aria-label="Vértices V provisórios"><thead><tr><th scope="col">Ordem</th><th scope="col">Código provisório</th><th scope="col">Latitude (°)</th><th scope="col">Longitude (°)</th><th scope="col">Ação</th></tr></thead>
                              <tbody>{ps4Draft.map((point, index) => <tr key={point.name}>
                                <td>{String(index+1).padStart(2,"0")}</td>
                                <td><span className="ps4-v-code">{point.name}</span></td>
                                <td className="ps4-v-coord">{point.latitude.toFixed(8)}</td>
                                <td className="ps4-v-coord">{point.longitude.toFixed(8)}</td>
                                <td><button type="button" className="ps4-v-row-action" aria-label={"Remover vértice " + point.name}
                                  onClick={() => {
                                    setPs4Draft(old => old.filter((_, i) => i !== index));
                                    setPs4ClosureConfirmed(false);
                                    setPs4Status({kind:"info",message:`Vértice ${point.name} removido. Confira e feche novamente a poligonal.`});
                                  }}>
                                  Remover
                                </button></td>
                              </tr>)}</tbody>
                            </table>
                          </div> : <p className="ps4-v-help">Nenhum vértice V criado. Marque uma feição no mapa para começar.</p>}
                            <p className="ps4-v-help">Use “Salvar peça” para guardar o traçado. A atribuição definitiva do código SIGEF depende de validação e unicidade.</p>
                          </div>

                            </div>
                          </details>

                          <details className={"ps4-flow-card ps4-flow-card--normal"}>
                            <summary className="ps4-flow-summary">
                              <span className="ps4-step-no">3</span>
                              <span className="ps4-step-heading"><strong>Fechar poligonal M–V–M</strong><small>Substituição de um segmento entre marcos GNSS</small></span>
                              <span className="ps4-step-state">{ps4Ready ? "Consistente" : "Pendente"}</span>
                              <span className="ps4-step-caret" aria-hidden="true">⌄</span>
                              
                            </summary>
                            <div className="ps4-flow-body">
                              <div className="pecas-card" style={{ marginTop: 12 }} aria-label="Fechar prévia da poligonal">
                            <h4>Etapa 2 · Fechar prévia da poligonal</h4>
                            <p>O imóvel já tem os marcos de divisa. Selecione qual <strong>segmento entre marcos consecutivos</strong>
                              deve ser substituído pela sequência V. O sistema conecta o primeiro e último V aos respectivos
                              marcos, conserva os demais limites e fecha a poligonal para revisão, sem alterar o perímetro oficial.</p>
                            <label className="pecas-field"><span>Segmento natural a substituir (início → fim)</span>
                              <select aria-label="Segmento entre marcos para PS4"
                                value={ps4Start} onChange={e => {
                                  setPs4Start(e.target.value);
                                  setPs4ClosureConfirmed(false);
                                  setPs4Status({kind:"info",message:"Segmento selecionado. Confira se os pontos V seguem do marco inicial ao final antes de confirmar."});
                                }}>
                                <option value="">Selecione o segmento...</option>
                                {topconBoundary.map((p,i) => {
                                  const end = topconBoundary[(i+1)%topconBoundary.length];
                                  return <option key={p.name} value={p.name}>
                                    {p.sigef_vertex_code || p.name} → {end.sigef_vertex_code || end.name}
                                  </option>;
                                })}
                              </select>
                            </label>
                            <p className="pecas-note">Ordem adotada: {ps4Start
                              ? (topconBoundary.find(p=>p.name===ps4Start)?.sigef_vertex_code || ps4Start) +
                                " → " + ps4Draft.map(p=>p.name).join(" → ") + " → " +
                                (topconBoundary.find(p=>p.name===ps4End)?.sigef_vertex_code || ps4End)
                              : "nenhum segmento selecionado"}</p>
                            {ps4Start && <p className={ps4Closure.valid ? "pecas-note" : "pecas-warning"}
                              role={ps4Closure.valid ? "status" : "alert"}>{ps4Closure.message}</p>}
                            <label className="pecas-check"><input type="checkbox"
                              disabled={!ps4Closure.valid}
                              checked={ps4ClosureConfirmed && ps4Closure.valid}
                              onChange={e => {
                                setPs4ClosureConfirmed(e.target.checked);
                                setPs4ConfirmedSignature(e.target.checked ? ps4Signature : "");
                                setPs4Status(e.target.checked
                                  ? {kind:"success",message:"Prévia de poligonal fechada! Confira o contorno azul no mapa. Ainda pendente de validação técnica PS4."}
                                  : {kind:"info",message:"Prévia de fechamento desmarcada. Selecione o segmento e confirme."});
                              }}/>
                              Confirmo a sequência dos V e a ligação com esses dois marcos (somente prévia).
                            </label>
                            <button type="button" className="pecas-primary" disabled={!ps4Ready}
                              onClick={() => setPs4Status({kind:"success",message:
                                "Fechamento revisado geometricamente. Próximo: Concluir, salvar e voltar à peça; depois revisar a planta provisória."})}>
                              Verificar prévia fechada
                            </button>
                            <p className="pecas-note">Contorno azul tracejado = poligonal proposta, não certificada.
                              A precisão PS4 e os dados oficiais do perímetro ainda dependem de revisão do RT.</p>
                          </div>
                          
                            </div>
                          </details>

                          <details className={"ps4-flow-card ps4-flow-card--danger"}>
                            <summary className="ps4-flow-summary">
                              <span className="ps4-step-no">4</span>
                              <span className="ps4-step-heading"><strong>Avaliação de acurácia</strong><small>Separada da restituição; não impede salvar rascunho</small></span>
                              <span className="ps4-step-state">{ps4ApprovalConfirmed ? "Conferida pelo RT" : "Pendente"}</span>
                              <span className="ps4-step-caret" aria-hidden="true">⌄</span>
                              
                            </summary>
                            <div className="ps4-flow-body">
                              <Ps4RasterDiagnosticCard pieceId={loadedPieceId}
                              rasterSha256={ps4RasterAsset?.sha256 ?? null}
                              vertices={ps4Draft} sceneId={ps4SceneId} />
                            <Ps4CheckpointAnalysis pieceId={loadedPieceId}
                              sceneId={ps4SceneId}
                              rasterSha256={ps4RasterAsset?.sha256 ?? null}
                              marks={topconBoundary.filter(p=>p.name.includes("-M-") || p.name.startsWith("M")).map(p=>({
                                name: p.name, longitude: p.longitude, latitude: p.latitude,
                              }))}
                              lastImageClick={ps4CheckPoint}
                              capturing={ps4CheckCapture}
                              onCapture={enabled=>{setPs4CheckCapture(enabled);setPs4CheckPoint(null);}} />
                            <div className="ps4-analysis-note" role="status">
                              <strong>Processamento próprio ativo · análise visual e geométrica</strong>
                              <p>O sistema calcula indicadores de contraste, textura e cobertura sobre o GeoTIFF real. Esses indicadores ajudam a avaliar o material, mas não fornecem acurácia absoluta. RMS/EMQ posicional e sigmas permanecem pendentes.</p>
                            </div><details className="geo97-cbers-panel">
                            <summary>Via complementar · relatório ou pontos independentes (opcional)</summary>
                            <div className="geo97-ortho-rms">
                              <h4>Via principal · RMS do relatório de ortorretificação (INCRA 3.4.2)</h4>
                              <p className="pecas-note">Pontos GNSS independentes são facultativos.
                                O credenciado deve verificar o relatório de ortorretificação da imagem
                                efetivamente selecionada e a identificabilidade do limite.</p>
                              <label className="pecas-field"><span>Identificador do relatório / fornecedor / data</span>
                                <input value={ps4OrthoReport.reference}
                                  placeholder="Referência verificável do relatório de ortorretificação"
                                  onChange={e=>setPs4OrthoReport(p=>({...p,scene_id:ps4SceneId,
                                    reference:e.target.value,reviewed_by_rt:false}))}/></label>
                              <label className="pecas-field"><span>RMS horizontal absoluto declarado (m)</span>
                                <input inputMode="decimal" type="number" step="0.001" min="0"
                                  value={ps4OrthoReport.rms_m??""}
                                  onChange={e=>setPs4OrthoReport(p=>({...p,scene_id:ps4SceneId,
                                    rms_m:e.target.value===""?null:Number(e.target.value),
                                    reviewed_by_rt:false}))}/></label>
                              <label className="pecas-check">
                                <input type="checkbox" checked={ps4OrthoReport.reviewed_by_rt}
                                  disabled={ps4OrthoReport.scene_id!==ps4SceneId ||
                                    !ps4OrthoReport.reference.trim() ||
                                    ps4OrthoReport.rms_m===null || !Number.isFinite(ps4OrthoReport.rms_m) ||
                                    ps4OrthoReport.rms_m<0}
                                  onChange={e=>setPs4OrthoReport(p=>({...p,reviewed_by_rt:e.target.checked}))}/>
                                RT conferiu a origem, a cena correspondente, o RMS e a feição natural
                              </label>
                              <p className="pecas-note" role="status">
                                {ps4OrthoReport.scene_id===ps4SceneId && ps4OrthoReport.reviewed_by_rt
                                  ? ps4OrthoReport.rms_m!==null && ps4OrthoReport.rms_m<=3
                                    ? "RMS informado dentro de 3 m e revisão RT registrada; confirmar demais requisitos técnicos antes de qualquer certificação."
                                    : "RMS informado superior a 3 m. Não atende à referência horizontal de limite natural."
                                  : "RMS posicional absoluto ainda não conferido para esta cena. PS4 permanece preliminar."}
                              </p>
                            </div>
                            <h4>Via complementar · pontos GNSS independentes (opcional)</h4>
                            <p className="pecas-note">A ortorretificação L4 e o GSD de 2 m NÃO
                              comprovam precisão absoluta de até 3 m. Utilize pontos independentes,
                              bem distribuídos, com coordenadas observadas na imagem e GNSS de referência.</p>
                            <label className="pecas-field"><span>Origem do levantamento independente / relatório</span>
                              <input value={ps4QualitySource} placeholder="Ex.: Relatório GNSS de controle nº..., data e RT"
                                onChange={e=>{setPs4QualitySource(e.target.value);setPs4Quality(undefined);}}/>
                            </label>
                            <label className="pecas-field"><span>CSV de pontos de checagem da cena (graus decimais)</span>
                              <input type="file" accept=".csv,.txt" onChange={e=>{
                                const file=e.currentTarget.files?.[0];
                                if(file)void importPs4AccuracyControls(file);
                                e.currentTarget.value="";
                              }}/></label>
                            <p className="pecas-note">Colunas: ID;LON_IMAGEM;LAT_IMAGEM;LON_CONTROLE;LAT_CONTROLE.
                              Critério INTERNO de triagem: ao menos 20 pontos distribuídos
                              em quatro quadrantes, RMSE e percentil 90 até 3 m.
                              Isso não substitui avaliação de acurácia pelo RT nem confirma norma SIGEF.</p>
                            {ps4QualityError&&<p className="pecas-warning" role="alert">{ps4QualityError}</p>}
                            {ps4Quality&&<div className="geo96-next-step" role="status">
                              <strong>Diagnóstico: {ps4Quality.status==="INSUFICIENTE"?
                                "Amostragem insuficiente":"Exige revisão do responsável técnico"}</strong>
                              <p>Controles: {ps4Quality.checkpoints} · quadrantes: {ps4Quality.quadrant_count}/4 ·
                                RMSE horizontal: {ps4Quality.rmse_m.toFixed(3)} m ·
                                P90: {ps4Quality.p90_m.toFixed(3)} m ·
                                máximo: {ps4Quality.max_m.toFixed(3)} m.</p>
                              <p>{ps4Quality.preliminary_criterion_met?
                                "Triagem interna atendida. Ainda falta a validação técnica documentada.":
                                "Triagem não atendida. Não utilizar a cena como fonte de precisão comprovada."}</p>
                            </div>}
                          </details>
                          <details className="ps4-documentary-toggle"><summary>Via documental legada · anexar relatório (opcional nesta fase de estudo)</summary><Ps4EvidencePanel
                            pieceId={loadedPieceId}
                            refreshRevision={ps4ImportRevision}
                            sceneId={ps4SceneId}
                            vertices={ps4Draft}
                            rmsFromWorkspace={ps4OrthoReport.rms_m}
                            onApprovalChange={setPs4ApprovalConfirmed}
                            onRasterChange={setPs4RasterAsset}
                            onReportChange={setPs4ReportAttached}
                            onEnsurePieceSaved={() => onSavePiece(
                              editableMemorial.trim(), draftForSave()
                            )}
                            onSceneChange={scene => {
                              if (scene !== ps4SceneId && ps4Draft.length &&
                                !window.confirm(
                                  "Trocar a cena invalida os vértices V associados à anterior. Deseja removê-los?"
                                )) return;
                              if (scene !== ps4SceneId) {
                                setPs4Draft([]); setPs4ClosureConfirmed(false);
                                setPs4ConfirmedSignature(""); setPs4Candidate(null);
                                setPs4ApprovalConfirmed(false); setOfficialOverlap(undefined);
                              }
                              setPs4SceneId(scene);
                              setPs4Armed(true);
                              setPs4Status({kind:"info", message:
                                "Cena do relatório vinculada ao mapa: " + scene +
                                ". Salve a peça antes de solicitar a aprovação."});
                            }}
                          />
                          <p>Marque pontos sucessivos na imagem INPE carregada ou no recorte privado.
                            O GeoTIFF manual e o relatório PDF NÃO são pré-requisitos para DESENHAR
                            os pontos V como rascunho. Para validar tecnicamente o PS4, os documentos,
                            a precisão absoluta e a conferência do RT continuam obrigatórios.
                            A prévia é PRELIMINAR e não substitui a validação SIGEF.</p>
                          <div className={ps4Ready?"geo96-next-step":"pecas-note"} role="status">
                            <strong>{ps4Ready
                              ? "Construção PS4 concluída: traçado M–V–M fechado e pronto para peça preliminar."
                              : "Construção PS4 em andamento: selecione cena, vetorize e confirme fechamento."}</strong>
                            <p>A conclusão da vetorização não é uma certificação SIGEF.
                              O PDF preliminar pode ser gerado mesmo sem laudo RMS, sempre com indicação
                              explícita das limitações. A ODS preenchida para SIGEF só poderá ser
                              liberada após validar os requisitos técnicos separadamente.</p>
                          </div>
                          <div className={ps4OrthoReport.reviewed_by_rt &&
                            ps4OrthoReport.scene_id===ps4SceneId &&
                            ps4OrthoReport.rms_m!==null &&
                            ps4OrthoReport.rms_m<=3?"geo96-next-step":"pecas-note"}
                            role="status">
                            {ps4OrthoReport.reviewed_by_rt &&
                              ps4OrthoReport.scene_id===ps4SceneId &&
                              ps4OrthoReport.rms_m!==null &&
                              ps4OrthoReport.rms_m<=3
                              ? "RMS documental informado e conferido pelo RT. A aceitação técnica exige revisão da documentação, da cena e do limite natural."
                              : "Comprovação de acurácia pendente somente para uso técnico certificável: relatório de ortorretificação e revisão RT. A construção preliminar continua disponível."}
                          </div>
                          <p><strong>Cena em edição:</strong> {ps4SceneId} ·
                            {ps4Armed?" vetorização habilitada":" escolha a cena antes de clicar"}.</p>
                          </details>
                            </div>
                          </details>

                          <details className={"ps4-flow-card ps4-flow-card--normal"}>
                            <summary className="ps4-flow-summary">
                              <span className="ps4-step-no">5</span>
                              <span className="ps4-step-heading"><strong>Salvar e revisar</strong><small>Persistir os vértices provisórios e retornar à peça</small></span>
                              <span className="ps4-step-state">{ps4Ready ? "Pronto para salvar" : "Rascunho"}</span>
                              <span className="ps4-step-caret" aria-hidden="true">⌄</span>
                              
                            </summary>
                            <div className="ps4-flow-body">
                              <p>O arquivo da peça guarda os V provisórios sem confundi-los com posicionamento certificável. O processamento da cena e a conferência RT serão executados separadamente.</p>
                              <button type="button" className="pecas-primary" disabled={actionBusy}
                                onClick={() => void runAction(async () => {
                                  await onSavePiece(editableMemorial.trim() ? editableMemorial : "", draftForSave());
                                  setSavedPieceNotice("Vértices V provisórios salvos. Acurácia PS4 ainda pendente.");
                                })}>{actionBusy ? "Salvando..." : "Salvar rascunho dos vértices V"}</button>
                            </div>
                          </details>
                        </section>}
                        {pa2Mode && constructionMethod !== "PS4" && constructionMethod !== "PB1" && constructionMethod !== "PS1" && <>
                          {(constructionMethod === "PA1" || constructionMethod === "PA2") && <label className="pecas-field">
                            <span>Procedimento de construção {constructionMethod}</span>
                            <select value={pa2Variant} onChange={(event) => {
                              setPa2Variant(event.target.value as typeof pa2Variant);
                              setPa2Witnesses([]); setPa2Result(null); setMapHint(null); setPa2Error("");
                            }}>
                              <option value="CHAIN">Paralela a uma cadeia de pontos P (vários segmentos)</option>
                              <option value="OFFSET_LINES">Interseção de duas paralelas a pontos medidos (sem clique)</option>
                            </select>
                          </label>}
                          {offsetMode && <section aria-label="Interseção de paralelas" style={{display:"grid",gap:10}}>
                            <p>Cada reta passa por dois pontos medidos por GNSS (por exemplo, pontos P na margem)
                              e pode ser deslocada por um afastamento perpendicular. Com afastamento 0, a reta é
                              o próprio alinhamento. O V é a interseção das duas retas, calculada só por geometria,
                              sem clique no mapa.</p>
                            {paLines.map((line, index) => <fieldset key={index} className="pecas-card" style={{display:"grid",gap:8}}>
                              <legend><strong>Reta {index + 1}</strong></legend>
                              {(["a", "b"] as const).map((key) => <label key={key} className="pecas-field">
                                <span>{key === "a" ? "Ponto A" : "Ponto B"}</span>
                                <select value={line[key]} onChange={(e) => {
                                  const value = e.target.value;
                                  setPaLines((old) => old.map((l, i) => i === index ? { ...l, [key]: value } : l));
                                  setPa2Result(null);
                                }}>
                                  <option value="">Selecione</option>
                                  {topconPreview.points.filter((p) => p.point_role !== "CONTROL").map((p) => <option key={p.name} value={p.name}>
                                    {p.name}
                                  </option>)}
                                </select>
                              </label>)}
                              {(() => {
                                const set = (patch: Partial<PaLine>) => { setPaLines((old) => old.map((l, k) => k === index ? { ...l, ...patch } : l)); setPa2Result(null); };
                                const field = (label: string, key: keyof PaLine, placeholder = "") => <label className="pecas-field"><span>{label}</span>
                                  <input type="number" step="any" value={String(line[key] ?? "")} placeholder={placeholder}
                                    onChange={(e) => set({ [key]: e.target.value } as Partial<PaLine>)} /></label>;
                                return <>
                                  <label className="pecas-check">
                                    <input type="checkbox" checked={Boolean(line.perPoint)} onChange={(e) => set({ perPoint: e.target.checked })} />
                                    Afastamento diferente em cada ponto (ex.: barco ancorado a distâncias diferentes da margem)
                                  </label>
                                  {line.perPoint && <label className="pecas-field"><span>Como o afastamento foi medido</span>
                                    <select value={line.direction ?? "PERPENDICULAR"} onChange={(e) => set({ direction: e.target.value as PaLine["direction"] })}>
                                      <option value="PERPENDICULAR">Menor distância até a margem (perpendicular a ela)</option>
                                      <option value="AZIMUTH">Distância e azimute geodésico medidos</option>
                                    </select></label>}
                                  <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(240px,1fr))",gap:8}}>
                                    {field(line.perPoint ? "Afastamento em " + (line.a || "A") + " (m)" : "Afastamento perpendicular (m)", "offset")}
                                    {field(line.perPoint ? "σ do afastamento em " + (line.a || "A") + " (m)" : "Desvio-padrão do afastamento (m)", "offsetSigma", "0 se definido por documento")}
                                    {line.perPoint && field("Afastamento em " + (line.b || "B") + " (m)", "offsetB")}
                                    {line.perPoint && field("σ do afastamento em " + (line.b || "B") + " (m)", "offsetSigmaB", "precisão da trena/distanciômetro")}
                                    {line.perPoint && line.direction === "AZIMUTH" && <>
                                      {field("Azimute em " + (line.a || "A") + " (°)", "azA")}
                                      {field("Azimute em " + (line.b || "B") + " (°)", "azB")}
                                      {field("σ dos azimutes (°)", "azSigma")}
                                    </>}
                                    {(!line.perPoint || line.direction !== "AZIMUTH") && <label className="pecas-field"><span>Lado do afastamento</span>
                                      <select value={line.side} onChange={(e) => set({ side: e.target.value as PaLine["side"] })}>
                                        <option value="LEFT">Esquerda de A → B</option>
                                        <option value="RIGHT">Direita de A → B</option>
                                      </select></label>}
                                  </div>
                                </>;
                              })()}
                            </fieldset>)}
                            <label className="pecas-check">
                              <input type="checkbox" checked={pa2ConfirmedCrs}
                                onChange={(e) => { setPa2ConfirmedCrs(e.target.checked); setPa2Result(null); }} />
                              Confirmo que os pontos estão no mesmo referencial SIRGAS2000,
                              na zona e hemisfério indicados pelo processamento.
                            </label>
                            <button type="button" className="pecas-primary"
                              disabled={pa2Busy || !paLines.every(paLineReady)}
                              onClick={() => void calculatePaOffsetLines()}>
                              {pa2Busy ? "Calculando..." : "Calcular V (" + constructionMethod + ")"}
                            </button>
                            {pa2Result?.operation === "OFFSET_LINES_INTERSECTION" && <p>
                              <strong>Precisão horizontal propagada:</strong>{" "}
                              {pa2Result.sigma_horizontal_m != null
                                ? pa2Result.sigma_horizontal_m.toLocaleString("pt-BR", { maximumFractionDigits: 4 }) + " m"
                                : "não calculada (falta desvio-padrão de algum ponto ou afastamento)"}
                              {pa2Result.height_m != null && <><br/><strong>h atribuída (média dos 4 pontos, Manual 3.3.2):</strong>{" "}
                                {pa2Result.height_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m
                                {pa2Result.sigma_h_m != null ? " · σh " + pa2Result.sigma_h_m.toLocaleString("pt-BR", { maximumFractionDigits: 4 }) + " m" : ""}</>}
                            </p>}
                          </section>}
                          {chainMode && <section aria-label="Paralelas a cadeias de pontos P" style={{display:"grid",gap:10}}>
                            <p>Clique no mapa nos pontos P na ordem do caminhamento. Os segmentos são ligados
                              automaticamente. Depois informe o afastamento e o lado: os V são as interseções das
                              paralelas de segmentos consecutivos. O cálculo é feito no plano local SGL (Manual, item 3.8 b),
                              com σE e σN propagados. A h de cada V é a média das h dos pontos de referência (Manual, item 3.3).
                              Clique de novo no último ponto para desfazê-lo. Crie quantas paralelas precisar.</p>
                            <label className="pecas-check">
                              <input type="checkbox" checked={pa2ConfirmedCrs}
                                onChange={(e) => { setPa2ConfirmedCrs(e.target.checked); setPaChains((old) => old.map((c) => ({ ...c, result: null }))); }} />
                              Confirmo que os pontos estão no mesmo referencial SIRGAS2000,
                              na zona e hemisfério indicados pelo processamento.
                            </label>
                            {paChains.map((chain, index) => {
                              const active = chain.id === activeChainId;
                              const r = chain.result;
                              return <fieldset key={chain.id} className="pecas-card"
                                style={{display:"grid",gap:8,borderColor:active?"#0e7490":undefined,borderWidth:active?2:undefined}}>
                                <legend><strong>Paralela {index + 1}</strong>{active ? " · recebendo cliques" : ""}</legend>
                                <p style={{margin:0}}><strong>Pontos:</strong> {chain.points.length ? chain.points.join(" → ") : "nenhum ainda"}
                                  {chain.points.length > 1 ? " (" + (chain.points.length - 1) + " segmento(s))" : ""}</p>
                                {chain.points.length > 1 && [chain.points[0], chain.points[chain.points.length - 1]].some(isCornerMark) &&
                                  <p className="pecas-note" style={{margin:0}}>
                                    {[chain.points[0], chain.points[chain.points.length - 1]].filter(isCornerMark).join(" e ")} {[chain.points[0], chain.points[chain.points.length - 1]].filter(isCornerMark).length > 1 ? "são cantos fixos" : "é canto fixo"}:
                                    não recebem paralela e ligam-se aos V por segmento reto.</p>}
                                <div style={{display:"flex",flexWrap:"wrap",gap:8}}>
                                  {!active && <button type="button" className="pecas-secondary" onClick={() => setActiveChainId(chain.id)}>Selecionar no mapa</button>}
                                  <button type="button" className="pecas-secondary" disabled={!chain.points.length}
                                    onClick={() => updatePaChain(chain.id, { points: chain.points.slice(0, -1) })}>Desfazer último ponto</button>
                                  <button type="button" className="pecas-secondary" disabled={chain.points.length < 2}
                                    onClick={() => updatePaChain(chain.id, { points: [...chain.points].reverse() })}>Inverter sentido</button>
                                  <button type="button" className="pecas-secondary" onClick={() => deletePaChain(chain)}>
                                    {chain.insertedNames.length ? "Excluir paralela e desfazer inserção" : "Excluir paralela"}</button>
                                </div>
                                <label className="pecas-field"><span>Método de determinação dos vértices da divisa</span>
                                  <select value={chain.fieldMethod ?? "PA1"} disabled={chain.insertedNames.length > 0}
                                    onChange={(e) => { const v = e.target.value as "PA1" | "PT5" | "PT6";
                                      updatePaChain(chain.id, v === "PA1" ? { fieldMethod: v } : { fieldMethod: v, offsetFrom: "", offsetPerPoint: true, offsetSource: "MEDIDO",
                                        offsets: Object.fromEntries(chain.points.map((n) => [n, chain.offsets?.[n] ?? chain.offset])) }); }}>
                                    <option value="PA1">PA1 — Paralela: mesmo afastamento em todos os pontos (vértice V)</option>
                                    <option value="PT5">PT5 — Irradiação: distância + direção medidas em cada ponto (vértice P)</option>
                                    <option value="PT6">PT6 — Interseção linear: distâncias a dois pontos P (vértice P)</option>
                                  </select>
                                  <small>MTGIR 2ª ed.: a paralela (3.3.1) tem afastamento único. Com distância diferente em cada ponto, use
                                    a irradiação (3.2.6) ou a interseção linear (3.2.7); pela Tabela 7 o vértice da margem passa a ser tipo P.</small></label>
                                {(chain.fieldMethod === "PT5" || chain.fieldMethod === "PT6") && (() => {
                                  const pt5 = chain.fieldMethod === "PT5";
                                  const mode = chain.dirMode ?? "PERPENDICULAR";
                                  const last = chain.points.length - 1;
                                  const rows = chain.points.map((n, i) => ({ n, i })).filter(({ n, i }) => !((i === 0 || i === last) && isCornerMark(n)));
                                  const nb = (i: number) => chain.points[i === last ? i - 1 : i + 1] ?? "—";
                                  const set = (key: "offsets" | "offsetSigmas" | "directions" | "seconds" | "secondSigmas", n: string, v: string) =>
                                    updatePaChain(chain.id, { [key]: { ...(chain[key] ?? {}), [n]: v } } as Partial<PaChain>);
                                  const cell = (key: "offsets" | "offsetSigmas" | "directions" | "seconds" | "secondSigmas", n: string, label: string) =>
                                    <td><input type="number" step="any" aria-label={label + " em " + n} value={chain[key]?.[n] ?? ""}
                                      onChange={(e) => set(key, n, e.target.value)} style={{ width: 90 }} /></td>;
                                  return <div style={{display:"grid",gap:8}}>
                                    <label className="pecas-field"><span>Lado da divisa (no sentido dos cliques)</span>
                                      <select value={chain.side} onChange={(e) => updatePaChain(chain.id, { side: e.target.value as PaChain["side"] })}>
                                        <option value="LEFT">Esquerda</option><option value="RIGHT">Direita</option></select></label>
                                    {pt5 && <label className="pecas-field"><span>Como a direção foi observada em campo?</span>
                                      <select value={mode} onChange={(e) => updatePaChain(chain.id, { dirMode: e.target.value as PaChain["dirMode"] })}>
                                        <option value="PERPENDICULAR">90° em relação ao P vizinho (prisma ortogonal ou esquadro)</option>
                                        <option value="ANGLE">Ângulo horário medido a partir do P vizinho (ré)</option>
                                        <option value="AZIMUTH">Azimute medido em cada ponto (bússola, trena laser com bússola)</option>
                                      </select></label>}
                                    {pt5 && <label className="pecas-field"><span>σ da direção (graus) — obrigatório</span>
                                      <input type="number" min="0" step="any" value={chain.angleSigma ?? ""} placeholder="ex.: 0,5"
                                        onChange={(e) => updatePaChain(chain.id, { angleSigma: e.target.value })} />
                                      <small>Referência para conferir: estação total ≈ 0,002°; prisma ortogonal/esquadro ≈ 0,1° a 0,5°; bússola ≈ 1° ou mais.
                                        A 100 m, 1° de erro desloca o ponto ≈ 1,75 m (limite natural: 3,00 m).</small></label>}
                                    <div className="pecas-table-wrap"><table className="pecas-table">
                                      <thead><tr><th>Ponto (estação)</th><th>Distância até a margem (m)</th><th>σ (m)</th>
                                        {pt5 && mode !== "PERPENDICULAR" && <th>{mode === "AZIMUTH" ? "Azimute (°)" : "Ângulo a partir da ré (°)"}</th>}
                                        {pt5 && mode !== "AZIMUTH" && <th>Ré</th>}
                                        {!pt5 && <><th>P vizinho</th><th>Distância da margem ao P vizinho (m)</th><th>σ (m)</th></>}</tr></thead>
                                      <tbody>{rows.map(({ n, i }) => <tr key={n}><td>{n}</td>
                                        {cell("offsets", n, "Distância")}{cell("offsetSigmas", n, "σ da distância")}
                                        {pt5 && mode !== "PERPENDICULAR" && cell("directions", n, mode === "AZIMUTH" ? "Azimute" : "Ângulo")}
                                        {pt5 && mode !== "AZIMUTH" && <td>{nb(i)}</td>}
                                        {!pt5 && <><td>{nb(i)}</td>{cell("seconds", n, "Distância ao P vizinho")}{cell("secondSigmas", n, "σ da distância ao P vizinho")}</>}
                                      </tr>)}</tbody></table></div>
                                    <small>Distância 0 = o próprio ponto P é o vértice. {pt5
                                      ? "A ré é o P seguinte da cadeia (no último ponto, o anterior). Anote em campo a direção de cada ponto: só a distância não basta para a irradiação."
                                      : "Cada vértice da margem é a interseção das duas distâncias medidas (ao ponto e ao P vizinho); altitude = média dos dois pontos (MTGIR 3.2.7)."}</small>
                                    <OffsetSigmaHelper distance={rows[0] ? (chain.offsets?.[rows[0].n] ?? "") : ""}
                                      onApply={(v) => updatePaChain(chain.id, { offsetSigmas: Object.fromEntries(rows.map(({ n }) => [n, v])),
                                        ...(pt5 ? {} : { secondSigmas: Object.fromEntries(rows.map(({ n }) => [n, v])) }) })} />
                                  </div>;
                                })()}
                                {(chain.fieldMethod ?? "PA1") === "PA1" && (() => {
                                  const first = chain.points[0], last = chain.points[chain.points.length - 1];
                                  const canStart = chain.points.length >= 3 && isCornerMark(first);
                                  const canEnd = chain.points.length >= 3 && isCornerMark(last);
                                  if (!canStart && !canEnd) return null;
                                  return <label className="pecas-field"><span>Origem do afastamento</span>
                                    <select value={chain.offsetFrom || ""} onChange={(e) => updatePaChain(chain.id, { offsetFrom: e.target.value as PaChain["offsetFrom"] })}>
                                      <option value="">Informado (documento ou medição em campo)</option>
                                      {canStart && <option value="START">Calculado do marco {first} (distância e σ automáticos)</option>}
                                      {canEnd && <option value="END">Calculado do marco {last} (distância e σ automáticos)</option>}
                                    </select></label>;
                                })()}
                                {r?.offset_from_mark && <p style={{margin:0}}><strong>Afastamento do marco {r.offset_from_mark.mark}:</strong>{" "}
                                  {r.offset_from_mark.offset_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m à {r.offset_from_mark.side === "LEFT" ? "esquerda" : "direita"}
                                  {r.offset_from_mark.offset_sigma_m != null ? " · σ " + r.offset_from_mark.offset_sigma_m.toLocaleString("pt-BR", { maximumFractionDigits: 3 }) + " m" : ""}
                                  {" "}(distância perpendicular ao alinhamento {r.offset_from_mark.line.join("–")})</p>}
                                {(chain.fieldMethod ?? "PA1") === "PA1" && <div style={{display:"grid",gridTemplateColumns:"minmax(0,1fr)",gap:10}}>
                                  {!chain.offsetFrom && <>
                                  <label className="pecas-check" style={{gridColumn:"1/-1"}}>
                                    <input type="checkbox" checked={!chain.offsetPerPoint}
                                      onChange={(e) => updatePaChain(chain.id, e.target.checked ? { offsetPerPoint: false }
                                        : { offsetPerPoint: true,
                                            offsets: Object.fromEntries(chain.points.map((n) => [n, chain.offsets?.[n] ?? chain.offset])),
                                            offsetSigmas: Object.fromEntries(chain.points.map((n) => [n, chain.offsetSigmas?.[n] ?? (chain.offsetSigma === "0" ? "" : chain.offsetSigma)])) })} />
                                    Mesmo afastamento para todos os pontos (desmarque se cada ponto tem a sua medida)
                                  </label>
                                  {!chain.offsetPerPoint && <label className="pecas-field"><span>Afastamento (m)</span>
                                    <input type="number" min="0" step="any" value={chain.offset}
                                      onChange={(e) => updatePaChain(chain.id, { offset: e.target.value })} /></label>}
                                  <label className="pecas-field"><span>Lado (no sentido dos cliques)</span>
                                    <select value={chain.side} onChange={(e) => updatePaChain(chain.id, { side: e.target.value as PaChain["side"] })}>
                                      <option value="LEFT">Esquerda</option><option value="RIGHT">Direita</option>
                                    </select></label>
                                  <label className="pecas-field"><span title="Incerteza da distância da paralela (ex.: os 25 m). Entra no σ dos V calculados junto com o σ dos pontos P.">Como o afastamento foi obtido?</span>
                                    <select value={chain.offsetSource ?? (chain.offsetSigma === "0" ? "DOC" : chain.offsetSigma === "" ? "" : "MEDIDO")}
                                      onChange={(e) => { const v = e.target.value as "" | "DOC" | "MEDIDO";
                                        updatePaChain(chain.id, { offsetSource: v, offsetSigma: v === "DOC" ? "0" : "" }); }}>
                                      <option value="">Selecione</option>
                                      <option value="DOC">Definido em lei ou documento (σ = 0)</option>
                                      <option value="MEDIDO">Medido em campo ou na imagem (informar σ)</option>
                                    </select></label>
                                  {!chain.offsetPerPoint && (chain.offsetSource ?? (chain.offsetSigma !== "" && chain.offsetSigma !== "0" ? "MEDIDO" : "")) === "MEDIDO" && <label className="pecas-field"><span>σ da medição do afastamento (m) — obrigatório</span>
                                    <input type="number" min="0" step="any" value={chain.offsetSigma} placeholder="ex.: 0,05"
                                      onChange={(e) => updatePaChain(chain.id, { offsetSigma: e.target.value })} /></label>}
                                  {!chain.offsetPerPoint && (chain.offsetSource ?? (chain.offsetSigma !== "" && chain.offsetSigma !== "0" ? "MEDIDO" : "")) === "MEDIDO" &&
                                    <OffsetSigmaHelper distance={chain.offset} onApply={(v) => updatePaChain(chain.id, { offsetSigma: v })} />}
                                  {chain.offsetPerPoint && (() => {
                                    const measured = (chain.offsetSource ?? "") === "MEDIDO";
                                    const last = chain.points.length - 1;
                                    const rows = chain.points.filter((n, i) => !((i === 0 || i === last) && isCornerMark(n)));
                                    const first = rows[0];
                                    return <div style={{gridColumn:"1/-1",display:"grid",gap:6}}>
                                      {measured && <OffsetSigmaHelper distance={first ? (chain.offsets?.[first] ?? "") : ""}
                                        onApply={(v) => updatePaChain(chain.id, { offsetSigmas: Object.fromEntries(rows.map((n) => [n, v])) })} />}
                                      <div className="pecas-table-wrap"><table className="pecas-table">
                                        <thead><tr><th>Ponto</th><th>Afastamento medido (m)</th>{measured && <th>σ da medição (m)</th>}</tr></thead>
                                        <tbody>{rows.map((n) => <tr key={n}><td>{n}</td>
                                          <td><input type="number" min="0" step="any" aria-label={"Afastamento em " + n} value={chain.offsets?.[n] ?? ""}
                                            onChange={(e) => updatePaChain(chain.id, { offsets: { ...(chain.offsets ?? {}), [n]: e.target.value } })} /></td>
                                          {measured && <td><input type="number" min="0" step="any" aria-label={"σ do afastamento em " + n} value={chain.offsetSigmas?.[n] ?? ""}
                                            onChange={(e) => updatePaChain(chain.id, { offsetSigmas: { ...(chain.offsetSigmas ?? {}), [n]: e.target.value } })} /></td>}
                                        </tr>)}</tbody></table></div>
                                      {first && <button type="button" className="pecas-secondary" style={{justifySelf:"start"}}
                                        onClick={() => updatePaChain(chain.id, {
                                          offsets: Object.fromEntries(rows.map((n) => [n, chain.offsets?.[first] ?? ""])),
                                          offsetSigmas: Object.fromEntries(rows.map((n) => [n, chain.offsetSigmas?.[first] ?? ""])) })}>
                                        Usar o valor de {first} em todos os pontos</button>}
                                      <small>Cada V fica à distância medida no seu ponto, perpendicular aos segmentos que chegam a ele.
                                        Afastamento 0 = o próprio ponto P é o vértice da divisa (não precisa de σ).
                                        Com valores diferentes a linha não é paralela: justifique o código de posicionamento no relatório.</small>
                                    </div>;
                                  })()}
                                  </>}
                                  <label className="pecas-field"><span>Pontas da paralela</span>
                                    <select value={chain.endMode} onChange={(e) => updatePaChain(chain.id, { endMode: e.target.value as PaChain["endMode"] })}>
                                      <option value="PERPENDICULAR">V perpendicular ao primeiro e ao último ponto</option>
                                      <option value="NONE">Sem V nas pontas (ligar a outra reta)</option>
                                    </select></label>
                                </div>}
                                <button type="button" className="pecas-primary"
                                  disabled={paChainBusy === chain.id || chain.points.length < 2 || (!chain.offsetFrom && !chain.offsetPerPoint && !chain.offset.trim())}
                                  onClick={() => void calculatePaChain(chain)}>
                                  {paChainBusy === chain.id ? "Calculando..." : chain.fieldMethod === "PT5" ? "Calcular os vértices P (PT5 Irradiação)"
                                    : chain.fieldMethod === "PT6" ? "Calcular os vértices P (PT6 Interseção linear)" : "Calcular V da paralela (" + constructionMethod + ")"}
                                </button>
                                {chain.points.length < 2 && <p className="pecas-note" style={{margin:0}}>
                                  {active ? "Clique no mapa, em sequência, nos pontos desta paralela (pelo menos dois; inclua os P que serão o próprio vértice, com afastamento 0)."
                                    : "Esta paralela tem menos de dois pontos. Clique em \"Selecionar no mapa\" e continue clicando os pontos nela; não crie uma paralela nova para cada ponto."}</p>}
                                {chain.error && <p role="alert" className="pecas-warning">{chain.error}</p>}
                                {r && <div role="status" style={{display:"grid",gap:6}}>
                                  <div style={{overflowX:"auto"}}><table className="pecas-table">
                                    <thead><tr><th>#</th><th>Apoio</th><th>E (m)</th><th>N (m)</th><th>σE</th><th>σN</th><th>σHz</th><th>h (m)</th><th>σh</th><th>Deflexão</th></tr></thead>
                                    <tbody>{r.vertices.map((v) => {
                                      const f = (x: number | null, d = 3) => x == null ? "—" : x.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
                                      return <tr key={v.sequence}><td>{v.sequence}</td><td>{v.support_point}{v.is_support_point ? " (o próprio ponto)" : ""}</td>
                                        <td>{f(v.easting_m)}</td><td>{f(v.northing_m)}</td><td>{f(v.sigma_e_m)}</td><td>{f(v.sigma_n_m)}</td>
                                        <td style={{color:v.sigma_horizontal_m!=null&&v.sigma_horizontal_m>0.5?"#b42318":undefined}}>{f(v.sigma_horizontal_m)}</td>
                                        <td title={"Média de " + (v.reference_points ?? []).join(", ")}>{f(v.height_m)}</td><td>{f(v.sigma_h_m)}</td><td>{f(v.turn_angle_deg, 1)}°</td></tr>;
                                    })}</tbody>
                                  </table></div>
                                  {r.warnings.map((w, i) => <p key={i} className="pecas-note" style={{margin:0}}>{w}</p>)}
                                  <label className="pecas-check">
                                    <input type="checkbox" checked={chain.replace} onChange={(e) => updatePaChain(chain.id, { replace: e.target.checked }, true)} />
                                    Substituir no perímetro os pontos {chain.points.filter((n) => n !== r.anchor_start && n !== r.anchor_end).join(", ")} pelos {r.vertex_type === "P" ? "vértices calculados" : "V calculados"}
                                  </label>
                                  {!chain.replace && <label className="pecas-field">
                                    <span>Inserir os V após qual vértice de limite?</span>
                                    <select value={pa2InsertAfter} onChange={(event) => setPa2InsertAfter(event.target.value)}>
                                      <option value="">Selecione o segmento do perímetro</option>
                                      {topconBoundary.map((point) => <option key={point.name} value={point.name}>
                                        Após {point.sigef_vertex_code || point.name} — parcela {point.parcel_number}
                                      </option>)}
                                    </select>
                                  </label>}
                                  {chain.insertedNames.length === 0 && (() => { const co = chainOverlap[chain.id];
                                    return <div className="pecas-card" style={{display:"grid",gap:6,fontSize:13}}>
                                      <strong>Sobreposições com estes {r.vertex_type === "P" ? "vértices" : "V"} (antes de inserir)</strong>
                                      {!co && <small>Ainda não checado.</small>}
                                      {co?.busy && <small role="status">Checando nas bases (SIGEF, SNCI, glebas, áreas protegidas)…</small>}
                                      {co?.error && <small className="pecas-warning">{co.error}</small>}
                                      {co && !co.busy && !co.error && co.items.length === 0 && <small style={{color:"#1d6b4f"}}>Nenhuma sobreposição que impeça ou exija atenção.</small>}
                                      {co?.items.map((i, k) => <small key={k} style={{color: i.severity === "BLOQUEIA" ? "#a32020" : "#8a5a00"}}>
                                        {i.severity === "BLOQUEIA" ? "Impede: " : "Aviso grave: "}{i.message}</small>)}
                                      {co?.suggestion != null && <div style={{display:"flex",flexWrap:"wrap",gap:8,alignItems:"center"}}>
                                        <span>Maior afastamento único sem sobreposição: <strong>{co.suggestion.toLocaleString("pt-BR", { maximumFractionDigits: 3 })} m</strong> (folga de 10 cm).</span>
                                        <button type="button" className="pecas-primary" style={{padding:"2px 10px"}} disabled={Boolean(paChainBusy)}
                                          onClick={() => { const next = { ...chain, offset: co.suggestion!.toFixed(3) };
                                            updatePaChain(chain.id, { offset: next.offset }, true); void calculatePaChain(next); }}>
                                          Usar em todos os P e recalcular</button></div>}
                                      <button type="button" className="pecas-secondary" style={{justifySelf:"start",padding:"2px 10px"}}
                                        disabled={Boolean(co?.busy)} onClick={() => void checkChainOverlap(chain, r)}>Checar sobreposições de novo</button>
                                    </div>; })()}
                                  {chain.insertedNames.length > 0 ? <>
                                    <p style={{margin:0}}><strong>Inseridos:</strong> {chain.insertedNames.join(", ")}</p>
                                    {paInsertedDiffers(chain) && <button type="button" className="pecas-primary"
                                      onClick={() => { const err = updateInsertedPaChain(chain, r); if (err) updatePaChain(chain.id, { error: err }, true);
                                        else setSavedPieceNotice("V da paralela " + (index + 1) + " atualizados no perímetro, com os mesmos nomes e códigos. Rode a análise de sobreposições de novo."); }}>
                                      Atualizar os V no perímetro (mantém nomes e códigos)</button>}
                                    <button type="button" className="pecas-secondary" onClick={() => undoPaChainInsertion(chain)}>
                                      Desfazer inserção (volta os pontos originais)</button>
                                  </> : <button type="button" className="pecas-secondary" disabled={!pa2ConfirmedCrs}
                                    onClick={() => insertPaChain(chain)}>
                                    {"Inserir " + r.vertices.length + (r.vertex_type === "P" ? " vértices P (" + r.method + ")" : " V") + " no perímetro"}
                                  </button>}
                                </div>}
                              </fieldset>;
                            })}
                            <div style={{display:"flex",flexWrap:"wrap",gap:8}}>
                              <button type="button" className="pecas-secondary" onClick={() => addPaChain()}>
                                + Nova paralela
                              </button>
                              {paChains.length > 0 && <button type="button" className="pecas-secondary"
                                style={{borderColor:"#b42318",color:"#b42318"}}
                                onClick={() => { if (window.confirm("Excluir todas as paralelas e desfazer todas as inserções no perímetro?")) resetAllPaChains(); }}>
                                Excluir todas as paralelas e recomeçar
                              </button>}
                            </div>
                          </section>}
                          {!offsetMode && !chainMode && <>
                          <p>No mapa à direita, selecione os marcos diretamente posicionados.
                            O clique no terreno é um indicador visual de posição e nunca
                            substitui a distância ou o afastamento medido em campo.</p>
                          {constructionMethod !== "PA2" && <>
                            <label className="pecas-field"><span>
                              {constructionMethod === "PA1" ? "Afastamento perpendicular medido (m)"
                                : "Distância medida a partir do primeiro marco (m)"}
                            </span>
                              <input type="number" min="0" step="any"
                                value={constructionDistance}
                                onChange={e => { setConstructionDistance(e.target.value); setPa2Result(null); }} />
                            </label>
                            <label className="pecas-field"><span>Direção geométrica</span>
                              <select value={constructionSide} onChange={e => {
                                setConstructionSide(e.target.value as typeof constructionSide);
                                setPa2Result(null);
                              }}>
                                {constructionMethod === "PA1" ? <>
                                  <option value="LEFT">Esquerda de A → B</option>
                                  <option value="RIGHT">Direita de A → B</option>
                                </> : <>
                                  <option value="FORWARD">No sentido A → B</option>
                                  <option value="BACKWARD">No sentido contrário</option>
                                </>}
                              </select>
                            </label>
                            {mapHint && <p>Posição aproximada clicada: {mapHint.latitude.toFixed(7)}°,
                              {" "}{mapHint.longitude.toFixed(7)}°. Informe a distância medida,
                              pois o clique não define coordenada para certificação.</p>}
                          </>}
                          <p><strong>Alinhamento A:</strong> {pa2Witnesses[0] || "—"}
                            {" → "}{pa2Witnesses[1] || "—"}
                            {constructionMethod === "PA2" && pa2Variant === "INTERSECTION" && <>
                              {" · "}<strong>Alinhamento B:</strong> {pa2Witnesses[2] || "—"}
                              {" → "}{pa2Witnesses[3] || "—"}
                            </>}</p>
                          <label className="pecas-check">
                            <input type="checkbox" checked={pa2ConfirmedCrs}
                              onChange={(e) => { setPa2ConfirmedCrs(e.target.checked); setPa2Result(null); }} />
                            Confirmo que os marcos estão no mesmo referencial SIRGAS2000,
                            na zona e hemisfério indicados pelo processamento.
                          </label>
                          <button type="button" className="pecas-primary"
                            disabled={pa2Busy || !verticalCalculated ||
                              pa2Witnesses.length !== (constructionMethod === "PA2" && pa2Variant === "INTERSECTION" ? 4 : 2) ||
                              (constructionMethod === "PA2" && pa2Variant === "SUPPORT_LINE" && !mapHint) ||
                              (constructionMethod !== "PA2" &&
                                (!Number.isFinite(Number(constructionDistance)) || constructionDistance === ""))}
                            onClick={() => void calculatePa2()}>
                            {pa2Busy ? "Calculando..." : "Calcular " + constructionMethod}
                          </button>
                          {constructionMethod === "PT8" && <label className="pecas-check">
                            <input type="checkbox" checked={pt8PointConfirmed}
                              onChange={event => setPt8PointConfirmed(event.target.checked)} />
                            Confirmo em campo a caracterização do ponto como vértice do tipo P
                            (PT8 não pode gerar um vértice do tipo V).
                          </label>}
                          </>}
                          {pa2Result && <div role="status">
                            {pa2Result.physical_altitude_m != null && <p>
                              <strong>Altitude física interpolada:</strong>{" "}
                              {pa2Result.physical_altitude_m.toLocaleString("pt-BR",
                                { minimumFractionDigits: 2, maximumFractionDigits: 4 })} m
                              {" "}({pa2Result.physical_altitude_type}).
                              A altura elipsoidal h será determinada separadamente.
                            </p>}
                            {pa2Result.sigma_e_m != null && pa2Result.sigma_n_m != null
                              ? <p>Sigmas sugeridos pelos marcos: σE =
                                  {pa2Result.sigma_e_m.toLocaleString("pt-BR")} m,
                                  σN = {pa2Result.sigma_n_m.toLocaleString("pt-BR")} m.
                                  Sujeitos a conferência da metodologia e do RT.</p>
                              : <p className="pecas-note">
                                  Os marcos de apoio não possuem sigmas individuais suficientes
                                  para calcular as sugestões. Reimporte os desvios-padrão de
                                  coordenadas ajustadas do TOPCON.</p>}

                            <p><strong>{pa2Result.vertex_type} preliminar:</strong> E {pa2Result.easting_m.toLocaleString("pt-BR", {maximumFractionDigits:4})} m
                              {" · "}N {pa2Result.northing_m.toLocaleString("pt-BR", {maximumFractionDigits:4})} m
                              {pa2Result.angle_deg_acute != null &&
                                <>{" · "}Ângulo agudo {pa2Result.angle_deg_acute.toLocaleString("pt-BR")}°</>}</p>
                            {pa2Result.warnings.map((warning, i) => <p key={i} className="pecas-note">{warning}</p>)}
                            <label className="pecas-field">
                              <span>Inserir V após qual vértice de limite?</span>
                              <select value={pa2InsertAfter} onChange={(event) => setPa2InsertAfter(event.target.value)}>
                                <option value="">Selecione o segmento do perímetro</option>
                                {topconBoundary.map((point) => <option key={point.name} value={point.name}>
                                  Após {point.name} — parcela {point.parcel_number}
                                </option>)}
                              </select>
                            </label>
                            <button type="button" className="pecas-secondary"
                              disabled={!pa2ConfirmedCrs || (constructionMethod === "PT8" && !pt8PointConfirmed) ||
                                !pa2InsertAfter || !Number.isFinite(pa2Result.latitude)}
                              onClick={addProvisionalPa2}>
                              {constructionMethod === "PT8"
                                ? "Adicionar P provisório e renomear na tabela"
                                : "Adicionar V provisório e renomear na tabela"}
                            </button>
                            <p className="pecas-note">h e sigmas não são estimados sem método altimétrico,
                              matriz de covariância e revisão do responsável técnico.
                              O vértice permanecerá com pendências de exportação.
                              O resultado físico e as sugestões de precisão serão mantidos no rascunho.</p>
                          </div>}
                          {pa2Error && <p role="alert" className="pecas-warning">{pa2Error}</p>}
                        </>}
                      </div>


            </div>
            <div className={constructionMethod === "PS4" || constructionMethod === "PB1" || constructionMethod === "PS1" ? "ps4-map-column" : undefined} style={{ overflow: "auto", minHeight: 0 }}>
              <div className="pecas-card">
                  <h4>Mapa ampliado — {constructionMethod}</h4>
                  {(() => { const cid = activeChainId || paChains[paChains.length - 1]?.id || ""; const layers = chainOverlap[cid]?.layers ?? [];
                    const groups = [...new Set(layers.map((l) => l.group))];
                    return groups.length > 0 && <div style={{display:"flex",flexWrap:"wrap",gap:"4px 14px",fontSize:12,margin:"4px 0"}}>
                      <strong style={{width:"100%"}}>Camadas da prévia (marque para ver no mapa)</strong>
                      {groups.map((g) => { const color = layers.find((l) => l.group === g)!.color;
                        return <label key={g} style={{display:"inline-flex",gap:4,alignItems:"center"}}>
                          <input type="checkbox" checked={!hiddenGroups[g]} onChange={(e) => setHiddenGroups((h) => ({ ...h, [g]: !e.target.checked }))} />
                          <span style={{width:12,height:12,background:color,display:"inline-block",borderRadius:2}} />{g}</label>; })}
                    </div>; })()}
                  <Pa2WitnessMap
                    areaLayers={(chainOverlap[activeChainId || paChains[paChains.length - 1]?.id || ""]?.layers ?? []).filter((l) => !hiddenGroups[l.group])}
                    polygonGeometry={displaySituationGeometry}
                    polygonKey={displaySituationKey}
                    points={[...topconPreview.points.filter(point => point.point_role !== "CONTROL").map(point => ({
                      ...point,
                      label: topconBoundary.find(p => p.name === point.name)?.sigef_vertex_code || point.name,
                    })),
                      ...topconBoundary.filter(point =>
                        !topconPreview.points.some(p => p.name === point.name))
                        .map(point => ({
                          name: point.name,
                          label: point.sigef_vertex_code || point.name,
                          longitude: point.longitude, latitude: point.latitude,
                          virtual: true,
                        }))]}
                    selected={chainMode ? (paChains.find((c) => c.id === activeChainId)?.points ?? []) : pa2Witnesses}
                    method={constructionMethod}
                    pb1Raster={constructionMethod==="PB1" && pb1Raster && pb1PieceId
                      ?{pieceId:pb1PieceId,sha256:pb1Raster.sha256,
                        footprint:pb1Raster.metadata?.wgs84_extent}:null}
                    pb1Dtm={constructionMethod==="PB1" && pb1Dtm && pb1PieceId
                      ?{pieceId:pb1PieceId,sha256:pb1Dtm.sha256,
                        footprint:pb1Dtm.metadata?.wgs84_extent}:null}
                    ps4SceneId={ps4SceneId}
                    ps4ReportAttached={ps4ReportAttached}
                    ps4Raster={constructionMethod==="PS1" ? (ps1Id&&ps1Assets.ps1_ortho?{pieceId:ps1Id,sha256:ps1Assets.ps1_ortho.sha256,footprint:ps1Assets.ps1_ortho.metadata?.wgs84_extent}:null) : loadedPieceId && ps4RasterAsset?.kind === "raster"
                      ? {pieceId:loadedPieceId, sha256:ps4RasterAsset.sha256,
                         footprint:ps4RasterAsset.metadata?.wgs84_extent}
                      : null}
                    ps4Points={constructionMethod==="PS1"?ps1Points:constructionMethod==="PB1"?pb1Draft:ps4Draft}
                    ps4Candidate={constructionMethod==="PS1"?null:constructionMethod==="PB1"?pb1Candidate:ps4Candidate}
                    ps4CheckCapture={constructionMethod==="PB1"?false:ps4CheckCapture}
                    ps4ClosureGeometry={constructionMethod==="PS1"?null:constructionMethod==="PB1"?(pb1Ready?pb1Closure.geometry:null):ps4PreviewGeometry}
                    onPs4Click={point => {
                       if(constructionMethod==="PS1"){
                         if(!ps1Assets.ps1_ortho||ps1Busy)return;
                         const prefix=(rtProfile?.incra_code??"").trim().toUpperCase();
                         if(!/^[A-Z0-9]{3,12}$/.test(prefix)){setPs1Notice("Informe o código INCRA no perfil profissional.");return;}
                         setPs1Points(old=>{let n=1;const used=new Set([...old.map(p=>p.name),...topconBoundary.map(p=>p.sigef_vertex_code)]);while(used.has(prefix+"-V-"+String(n).padStart(4,"0")))n++;return [...old,{...point,name:prefix+"-V-"+String(n).padStart(4,"0")}];});
                         return;
                       }
                       if(constructionMethod==="PB1"){
                         if(!pb1Dtm){setPb1Notice("Importe o MDT cinza numérico antes de capturar V.");return;}
                         setPb1Candidate(point);
                         setPb1Notice("Ponto selecionado. Confirme a inclusão e a amostragem no MDT.");
                         return;
                       }
                       if (ps4CheckCapture) {
                         setPs4CheckPoint(point);setPs4CheckCapture(false);
                         setPs4Status({kind:"info",message:"Ponto de imagem capturado para confronto GNSS. Confirme a feição na etapa 4."});
                         return;
                       }
                      if(!ps4Armed){
                        setPs4Status({kind:"error",message:"Selecione uma cena INPE e clique em iniciar vetorização antes de marcar V."});
                        return;
                      }
                      setPs4Candidate(point);
                      setPs4CandidateName(ps4SuggestedName());
                      setPs4ConfirmFeature(false);
                      setPs4Notice("");
                      setPs4Status({ kind: "info", message: "Ponto localizado na imagem. Confirme a feição e o nome antes de adicionar V." });
                    }}
                    supportLineMode={constructionMethod === "PA2" && pa2Variant === "SUPPORT_LINE"}
                    chainMode={chainMode}
                    overlayLines={chainMode ? paChains.flatMap((c) => {
                      const lines: Array<{ label: string; coords: Array<[number, number]>; computed?: boolean }> = [];
                      if (c.id !== activeChainId) {
                        const coords = c.points.map((n) => topconPreview.points.find((p) => p.name === n))
                          .filter((p): p is TopconPoint => Boolean(p && Number.isFinite(p.longitude) && Number.isFinite(p.latitude)))
                          .map((p) => [p.longitude as number, p.latitude as number] as [number, number]);
                        lines.push({ label: "", coords });
                      }
                      if (c.result) lines.push({ label: "", computed: true, coords: c.result.vertices
                        .filter((v) => v.longitude != null && v.latitude != null)
                        .map((v) => [v.longitude as number, v.latitude as number] as [number, number]) });
                      return lines;
                    }) : []}
                    overlayPoints={chainMode ? paChains.flatMap((c, ci) => (c.result?.vertices ?? []).map((v) => ({
                      name: (c.insertedNames[v.sequence - 1] || "V" + (ci + 1) + "." + v.sequence),
                      longitude: v.longitude, latitude: v.latitude,
                    }))) : []}
                    intersection={pa2Result}
                    hint={mapHint} onPositionHint={point => {
                      setMapHint(point); setPa2Result(null);
                      const a = topconPreview.points.find(p => p.name === pa2Witnesses[0]);
                      const b = topconPreview.points.find(p => p.name === pa2Witnesses[1]);
                      if (constructionMethod !== "PA2" && a && b && Number.isFinite(a.longitude)
                          && Number.isFinite(a.latitude) && Number.isFinite(b.longitude)
                          && Number.isFinite(b.latitude)) {
                        const cosine = Math.cos((a.latitude as number) * Math.PI / 180);
                        const dx = ((b.longitude as number) - (a.longitude as number)) * cosine;
                        const dy = (b.latitude as number) - (a.latitude as number);
                        const px = (point.longitude - (a.longitude as number)) * cosine;
                        const py = point.latitude - (a.latitude as number);
                        if (constructionMethod === "PA1") {
                          setConstructionSide(dx * py - dy * px >= 0 ? "LEFT" : "RIGHT");
                        } else setConstructionSide(dx * px + dy * py >= 0 ? "FORWARD" : "BACKWARD");
                      }
                    }}
                    onPick={name => {
                      if (!topconPreview.points.some(point => point.name === name)) {
                        setPa2Error("Selecione como testemunhos os marcos diretamente posicionados no TOPCON.");
                        return;
                      }
                      if (chainMode) { pickChainPoint(name); return; }
                      pickPa2Witness(name);
                    }} />
                  {constructionMethod !== "PS4" && constructionMethod !== "PB1" && constructionMethod !== "PS1" ? <>
                    <button type="button" className="pecas-secondary"
                      onClick={() => { setPa2Witnesses([]); setPa2Result(null); setPa2Error(""); }}>
                      Limpar testemunhos selecionados
                    </button>
                    <p className="pecas-note">Clique nos marcos no mapa e amplie o zoom para
                      conferir o alinhamento. O local clicado não equivale a levantamento de campo,
                      nem fornece altura elipsoidal ou precisão topográfica.</p>
                  </> : <p className="pecas-note">
                    Os pontos PS4 são registros provisórios de restituição visual,
                    sem h ou desvio-padrão homologado. Salve a peça para guardar este traçado.
                  </p>}
                </div>
            </div>
          </div>
        </div>
      )}
        </div>
      </div>
    </section>
  );
}

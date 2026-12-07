/**
 * W19 P9-1: the screen's side of the chat visual grammar (a ```visual block of JSON, version 1).
 *
 * ONE SCHEMA, READ HERE AND BY THE SERVER: `contracts/visual_spec_v1.json` (keys, enums, limits, palette). Nothing in this file
 * copies a list from it. THE SERVER DECIDES (backend/app/visual_spec.py): it cleans the block, turns what cannot be drawn into a
 * table, and CODE works out every value a chart draws (`visual_checks[].v1.drawn`, matched by the hash of the block's body). This
 * file only GUARDS: a block or a drawn record whose shape is not the schema's is not drawn (the caller shows its data or the AI's
 * own words instead). Nothing here is HTML: every string is drawn by React as text.
 */
import SCHEMA from "../../../../../../contracts/visual_spec_v1.json";
import type { VisualCheck } from "../../../../types/api";
import { blockHash } from "../visualSpec";

type Obj = Record<string, unknown>;

export const LIMITS = SCHEMA.limits;
const KEYS = SCHEMA.keys as Record<string, readonly string[]>;
const ENUMS = SCHEMA.enums as Record<string, readonly string[]>;
const FORBIDDEN = new Set<string>(SCHEMA.forbidden_keys);
export const PALETTE: readonly string[] = SCHEMA.palette;
/** A series colour: always from the fixed palette by index, never from the spec. */
export const colour = (i: number) => PALETTE[((Math.trunc(i) % PALETTE.length) + PALETTE.length) % PALETTE.length];

export type Cell = string | number | null;
export interface Field { name: string; type: string; unit?: string; basis: string; formula?: { op: string; of: string[] } }
interface Envelope { v: 1; title?: string; sources: number[]; notes?: string[] }
export interface ChartV1 extends Envelope { kind: "chart"; data: { fields: Field[]; rows: Cell[][] }; layers: Obj[] }
export interface GraphNode { id: string; label: string; group?: string; shape?: "round" | "diamond" | "box" }
export interface GraphEdge { from: string; to: string; label?: string; style?: "dashed" | "solid" }
export interface GraphGroup { id: string; label: string; parent?: string }
export interface GraphV1 extends Envelope {
  kind: "graph"; nodes: GraphNode[]; edges: GraphEdge[]; groups?: GraphGroup[]; layout: "layered" | "tree" | "radial" | "grid"; direction: "LR" | "TB";
}
export interface TableV1 extends Envelope {
  kind: "table"; columns: { name: string; unit?: string; align?: string }[]; rows: Cell[][]; row_sources?: number[][];
}
export interface ScheduleV1 extends Envelope { kind: "gantt" | "timeline"; data: Obj }
export type SpecV1 = ChartV1 | GraphV1 | TableV1 | ScheduleV1;

const isObj = (v: unknown): v is Obj => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
/** Text no longer than `max` CHARACTERS, counted as the server counts them (code points, so an emoji is one, not two). */
export const textLength = (s: string) => { let n = 0; for (const _ of s) n++; return n; };
const isText = (v: unknown, max = LIMITS.text): v is string => typeof v === "string" && (v.length <= max || textLength(v) <= max);
const isCell = (v: unknown): v is Cell => v === null || isNum(v) || isText(v);
const onlyKeys = (o: Obj, kind: string) => Object.keys(o).every((k) => KEYS[kind].includes(k));
const inEnum = (v: unknown, name: string) => typeof v === "string" && ENUMS[name].includes(v);
const list = (v: unknown, max: number): v is unknown[] => Array.isArray(v) && v.length <= max;
const ints = (v: unknown) => list(v, LIMITS.sources) && v.every((n) => Number.isInteger(n) && (n as number) >= 1 && (n as number) <= 999);

/** No forbidden key at any depth, no deeper than the limit (checked without recursion). */
function safeTree(root: unknown): boolean {
  const stack: [unknown, number][] = [[root, 1]];
  while (stack.length) {
    const [v, d] = stack.pop()!;
    if (Array.isArray(v) || isObj(v)) {
      if (d > LIMITS.depth) return false;
      if (isObj(v) && Object.keys(v).some((k) => FORBIDDEN.has(k))) return false;
      for (const x of Array.isArray(v) ? v : Object.values(v)) stack.push([x, d + 1]);
    } else if (typeof v === "number" && !Number.isFinite(v)) return false;
    else if (typeof v === "string" && !isText(v)) return false;
  }
  return true;
}

function envelopeOk(o: Obj, kind: string): boolean {
  return o.v === 1 && onlyKeys(o, kind) && (o.title === undefined || isText(o.title)) && ints(o.sources ?? [])
    && (o.notes === undefined || (list(o.notes, LIMITS.notes) && o.notes.every((n) => isText(n))));
}

function rowsOk(rows: unknown, width: number): rows is Cell[][] {
  return list(rows, LIMITS.rows) && rows.every((r) => Array.isArray(r) && r.length === width && r.every(isCell));
}

/** The block, when its shape is the schema's; null otherwise (then it is not drawn). */
export function parseVisual(raw: string): SpecV1 | null {
  if (new TextEncoder().encode(raw).length > LIMITS.bytes) return null;
  let o: unknown;
  try {
    o = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isObj(o) || !safeTree(o) || typeof o.kind !== "string" || !SCHEMA.kinds.includes(o.kind) || !envelopeOk(o, o.kind)) return null;
  if (o.kind === "chart") {
    const d = o.data;
    if (!isObj(d) || !onlyKeys(d, "data") || !list(d.fields, LIMITS.fields) || !d.fields.length) return null;
    const fieldsOk = d.fields.every((f) => isObj(f) && onlyKeys(f, "field") && isText(f.name) && inEnum(f.type, "field_type") && inEnum(f.basis, "basis"));
    const layersOk = list(o.layers, LIMITS.layers) && o.layers.every((l) => isObj(l) && onlyKeys(l, "layer") && inEnum(l.mark, "mark"));
    return fieldsOk && layersOk && rowsOk(d.rows, d.fields.length) ? (o as unknown as ChartV1) : null;
  }
  if (o.kind === "graph") {
    if (!list(o.nodes, LIMITS.nodes) || !list(o.edges, LIMITS.edges) || (o.groups !== undefined && !list(o.groups, LIMITS.groups))) return null;
    const ids = new Set<string>();
    for (const n of o.nodes) {
      if (!isObj(n) || !onlyKeys(n, "node") || !isText(n.id) || !isText(n.label) || ids.has(n.id) || (n.shape !== undefined && !inEnum(n.shape, "shape"))) return null;
      ids.add(n.id);
    }
    const edgesOk = o.edges.every((e) => isObj(e) && onlyKeys(e, "edge") && ids.has(e.from as string) && ids.has(e.to as string)
      && (e.label === undefined || isText(e.label)) && (e.style === undefined || inEnum(e.style, "edge_style")));
    const groupsOk = ((o.groups ?? []) as unknown[]).every((g) => isObj(g) && onlyKeys(g, "group") && isText(g.id) && isText(g.label));
    return edgesOk && groupsOk && inEnum(o.layout, "layout") && inEnum(o.direction, "direction") ? (o as unknown as GraphV1) : null;
  }
  if (o.kind === "table") {
    if (!list(o.columns, LIMITS.columns) || !o.columns.every((c) => isObj(c) && onlyKeys(c, "column") && isText(c.name))) return null;
    if (o.row_sources !== undefined && !(list(o.row_sources, LIMITS.rows) && o.row_sources.every(ints))) return null;
    return rowsOk(o.rows, o.columns.length) ? (o as unknown as TableV1) : null;
  }
  return isObj(o.data) ? (o as unknown as ScheduleV1) : null;
}

// ------------------------------------------------------------------------------------------------ the server's record

/** y0..y is where code drew the mark; `value` is a stacked part as stated and `share` its percent of its total (by code). */
export interface Pt { x: string | number | null; y: number | null; y0?: number | null; size?: number; label?: string; value?: number; share?: number }
export interface DrawnSeries { name: string; color: number; points: Pt[] }
export interface DrawnLayer { mark: string; axis: "left" | "right"; stacked: boolean; series: DrawnSeries[] }
export interface Axis { domain: [number, number]; title: string; unit: string | null }
export interface DrawnCartesian {
  frame: "cartesian"; horizontal: boolean;
  x: { scale: "band"; domain: string[]; title: string; unit: string | null } | { scale: "linear"; domain: [number, number]; title: string; unit: string | null };
  y: { left: Axis; right: Axis | null };
  layers: DrawnLayer[];
}
export interface DrawnArc { frame: "arc"; hole: boolean; unit: string | null; title: string; total: number; slices: { label: string; value: number | null; share: number | null; color: number }[] }
export interface DrawnHeat { frame: "heat"; xs: string[]; ys: string[]; cells: { x: string; y: string; v: number | null }[]; domain: [number, number]; unit: string | null; title: string; x_title: string; y_title: string }
export type Drawn = DrawnCartesian | DrawnArc | DrawnHeat;
export interface Label { code: string; text: string }

const optText = (v: unknown) => v === null || v === undefined || isText(v);
const pair = (v: unknown): v is [number, number] => Array.isArray(v) && v.length === 2 && isNum(v[0]) && isNum(v[1]);
const axisOk = (a: unknown) => isObj(a) && pair(a.domain) && optText(a.title) && optText(a.unit);
const MAX_POINTS = LIMITS.rows * LIMITS.layers;

function pointOk(p: unknown): boolean {
  return isObj(p) && (p.x === null || isNum(p.x) || isText(p.x)) && (p.y === null || isNum(p.y))
    && (p.y0 === undefined || p.y0 === null || isNum(p.y0)) && (p.size === undefined || isNum(p.size))
    && (p.label === undefined || isText(p.label)) && (p.value === undefined || isNum(p.value)) && (p.share === undefined || isNum(p.share));
}

/** The drawn chart of the server's record, when its shape is right; null otherwise (then the data is shown as a table). */
export function guardDrawn(d: unknown): Drawn | null {
  if (!isObj(d) || !inEnum(d.frame, "frame")) return null;
  if (d.frame === "arc") {
    return isNum(d.total) && list(d.slices, LIMITS.categories) && d.slices.every((s) => isObj(s) && isText(s.label)
      && (s.value === null || isNum(s.value)) && (s.share === null || isNum(s.share)) && Number.isInteger(s.color)) ? (d as unknown as DrawnArc) : null;
  }
  if (d.frame === "heat") {
    const cats = (v: unknown) => list(v, LIMITS.categories) && v.every((x) => isText(x));
    return cats(d.xs) && cats(d.ys) && pair(d.domain) && list(d.cells, LIMITS.rows) && d.cells.every((c) => isObj(c) && isText(c.x) && isText(c.y) && (c.v === null || isNum(c.v)))
      ? (d as unknown as DrawnHeat) : null;
  }
  const x = d.x;
  const y = d.y;
  if (!isObj(x) || !isObj(y) || !axisOk(y.left) || !(y.right === null || axisOk(y.right))) return null;
  if (!(x.scale === "band" ? list(x.domain, LIMITS.categories) && x.domain.every((c) => isText(c)) : x.scale === "linear" && pair(x.domain))) return null;
  let total = 0;
  const layersOk = list(d.layers, LIMITS.layers) && d.layers.every((l) => isObj(l) && inEnum(l.mark, "mark") && inEnum(l.axis, "axis")
    && list(l.series, LIMITS.series) && l.series.every((s) => isObj(s) && isText(s.name) && Number.isInteger(s.color)
      && list(s.points, MAX_POINTS) && (total += s.points.length) <= MAX_POINTS && s.points.every(pointOk)));
  return layersOk ? (d as unknown as DrawnCartesian) : null;
}

/** The server's record of this exact block body (by hash), or null: then nothing on the screen says "checked by code". */
export function recordFor(raw: string, checks: readonly VisualCheck[] | undefined): VisualCheck | null {
  if (!checks?.length) return null;
  const key = blockHash(raw);
  return checks.find((c) => c && c.hash === key) ?? null;
}

/** The record's plain-word labels (what code cleaned, worked out or could not check), when well formed. One that is not is never
 * dropped silently: a plain line says a note of the server could not be shown. */
export function recordLabels(rec: VisualCheck | null): Label[] {
  const labels = rec?.v1?.labels;
  if (!Array.isArray(labels)) return [];
  const ok = labels.filter((l): l is Label => isObj(l) && isText(l.code, 40) && isText(l.text, LIMITS.label_text));
  return ok.length === labels.length ? ok
    : [...ok, { code: "label_unreadable", text: `${labels.length - ok.length} note(s) from the server about this visual could not be shown: to be checked.` }];
}

/** A cell as a reader sees it. */
export const cellText = (c: Cell) => (c === null ? "" : typeof c === "number" ? formatNum(c) : c);

export function formatNum(n: number): string {
  if (Number.isInteger(n)) return n.toLocaleString("en-GB");
  return Number(n.toPrecision(6)).toLocaleString("en-GB", { maximumFractionDigits: 6 });
}

/** Text cut to what fits on the drawing, with a visible "…" when cut; the full text goes in a tooltip and the data table. */
export function fit(s: string, max: number = LIMITS.label_show): { shown: string; cut: boolean } {
  return s.length > max ? { shown: `${s.slice(0, Math.max(1, max - 1))}…`, cut: true } : { shown: s, cut: false };
}

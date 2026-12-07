/**
 * The structured blocks a chat answer may carry (tables, charts, diagrams): their parsing and the number check.
 *
 * NOTHING HERE IS HTML. A block is plain data that React draws as text and SVG; a malformed one parses to `null` and the caller
 * shows the AI's own words instead (`fallback`), never a half-drawn picture.
 *
 * EVERY NUMBER STAYS TRACEABLE. A chart carries the source numbers it was made from (`sources`, the answer's [S1] numbers);
 * `numbersMissing` compares each number of the chart with the numbers printed in those sources' passages. A number that is
 * not there does not stop the chart: the block is labelled "AI-made, to be checked" instead.
 */

export type ChartKind = "bar" | "line" | "pie" | "scatter";
export const CHART_KINDS: readonly ChartKind[] = ["bar", "line", "pie", "scatter"];

export interface ChartSeries {
  name: string;
  /** bar, line, pie: one value per label; null is a gap (drawn as nothing, never as 0) */
  values: (number | null)[];
  /** scatter: [x, y] pairs */
  points: [number, number][];
}

export interface ChartSpec {
  type: ChartKind;
  title: string;
  xLabel: string | null;
  yLabel: string | null;
  unit: string | null;
  labels: string[];
  series: ChartSeries[];
  /** the answer's source numbers this chart was made from (1-based, the [S1] numbers) */
  sources: number[];
}

export interface DiagramNode { id: string; label: string }
export interface DiagramEdge { from: string; to: string; label: string | null }
export interface DiagramSpec {
  title: string;
  direction: "LR" | "TB";
  nodes: DiagramNode[];
  edges: DiagramEdge[];
  sources: number[];
}

const MAX_POINTS = 200;
const MAX_NODES = 40;

function text(v: unknown, max = 120): string | null {
  return typeof v === "string" && v.trim() ? v.trim().slice(0, max) : null;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function sourceNumbers(v: unknown): number[] {
  if (!Array.isArray(v)) return [];
  return [...new Set(v.map((x) => (typeof x === "number" ? x : Number(String(x).replace(/^S/i, ""))))
    .filter((n) => Number.isInteger(n) && n >= 1 && n <= 999))];
}

function json(raw: string): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(raw);
    return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/** A chart spec from the model's JSON text; null when it is not a drawable chart. */
export function parseChart(raw: string): ChartSpec | null {
  const o = json(raw);
  if (!o) return null;
  const type = o.type as ChartKind;
  if (!CHART_KINDS.includes(type)) return null;
  if (!Array.isArray(o.series) || o.series.length === 0 || o.series.length > 8) return null;
  const labels = Array.isArray(o.labels) ? o.labels.map((l) => String(l).slice(0, 60)) : [];
  const series: ChartSeries[] = [];
  let total = 0;
  for (const s of o.series as unknown[]) {
    if (!s || typeof s !== "object") return null;
    const rec = s as Record<string, unknown>;
    const name = text(rec.name, 60) ?? "";
    if (type === "scatter") {
      if (!Array.isArray(rec.points)) return null;
      const points: [number, number][] = [];
      for (const p of rec.points) {
        if (!Array.isArray(p) || p.length !== 2) return null;
        const x = num(p[0]);
        const y = num(p[1]);
        if (x === null || y === null) return null; // a scatter point with a hole is not a point
        points.push([x, y]);
      }
      total += points.length;
      series.push({ name, values: [], points });
    } else {
      if (!Array.isArray(rec.values) || labels.length === 0 || rec.values.length !== labels.length) return null;
      const values = rec.values.map((v) => (v === null ? null : num(v)));
      if (rec.values.some((v, i) => v !== null && values[i] === null)) return null; // "12 bar" or NaN: not a number
      if (type === "pie" && values.some((v) => v !== null && v < 0)) return null;
      total += values.length;
      series.push({ name, values, points: [] });
    }
  }
  if (total === 0 || total > MAX_POINTS) return null;
  if (type === "pie" && series.length !== 1) return null;
  return {
    type,
    title: text(o.title) ?? "",
    xLabel: text(o.x_label, 60),
    yLabel: text(o.y_label, 60),
    unit: text(o.unit, 20),
    labels,
    series,
    sources: sourceNumbers(o.sources),
  };
}

/** A flow or block diagram: the JSON form, or a small mermaid-like text (`graph LR`, `A[Pump] -->|water| B[Tank]`). */
export function parseDiagram(raw: string): DiagramSpec | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const o = trimmed.startsWith("{") ? json(trimmed) : null;
  if (o) {
    if (!Array.isArray(o.nodes) || !Array.isArray(o.edges) || o.nodes.length === 0 || o.nodes.length > MAX_NODES) return null;
    const nodes: DiagramNode[] = [];
    for (const n of o.nodes as unknown[]) {
      const rec = n as Record<string, unknown> | null;
      const id = text(rec?.id, 40);
      const label = text(rec?.label, 80);
      if (!id || !label || nodes.some((x) => x.id === id)) return null;
      nodes.push({ id, label });
    }
    const edges: DiagramEdge[] = [];
    for (const e of o.edges as unknown[]) {
      const rec = e as Record<string, unknown> | null;
      const from = text(rec?.from, 40);
      const to = text(rec?.to, 40);
      if (!from || !to || !nodes.some((n) => n.id === from) || !nodes.some((n) => n.id === to)) return null;
      edges.push({ from, to, label: text(rec?.label, 40) });
    }
    return { title: text(o.title) ?? "", direction: o.direction === "TB" ? "TB" : "LR", nodes, edges, sources: sourceNumbers(o.sources) };
  }
  return parseMermaidLike(trimmed);
}

const NODE = String.raw`([A-Za-z0-9_]+)(?:\s*(?:\[([^\]]+)\]|\(([^)]+)\)|\{([^}]+)\}))?`;
const EDGE = new RegExp(String.raw`^\s*${NODE}\s*--+>\s*(?:\|([^|]*)\|\s*)?${NODE}\s*;?\s*$`);

function parseMermaidLike(raw: string): DiagramSpec | null {
  const lines = raw.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("%%"));
  let direction: "LR" | "TB" = "TB";
  const nodes = new Map<string, string>();
  const edges: DiagramEdge[] = [];
  let sources: number[] = [];
  for (const line of lines) {
    const head = /^(?:graph|flowchart)\s+(LR|RL|TD|TB|BT)\s*;?$/i.exec(line);
    if (head) {
      direction = /^(LR|RL)$/i.test(head[1]) ? "LR" : "TB";
      continue;
    }
    const src = /^sources?\s*:\s*(.+)$/i.exec(line);
    if (src) {
      sources = sourceNumbers(src[1].split(/[,\s]+/).filter(Boolean));
      continue;
    }
    const m = EDGE.exec(line);
    if (!m) return null;
    const [, a, a1, a2, a3, edgeLabel, b, b1, b2, b3] = m;
    for (const [id, label] of [[a, a1 ?? a2 ?? a3], [b, b1 ?? b2 ?? b3]] as const) {
      if (label || !nodes.has(id)) nodes.set(id, (label ?? nodes.get(id) ?? id).trim());
    }
    edges.push({ from: a, to: b, label: edgeLabel?.trim() || null });
  }
  if (nodes.size === 0 || nodes.size > MAX_NODES) return null;
  return { title: "", direction, nodes: [...nodes].map(([id, label]) => ({ id, label })), edges, sources };
}

// ---------------------------------------------------------------------------------------------------------- tables

export interface TableSpec { header: string[]; rows: string[][] }

const SEPARATOR = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

/** Does this line start a pipe table (a row line, then a separator line)? */
export function isTableStart(line: string, next: string | undefined): boolean {
  return line.includes("|") && next !== undefined && next.includes("-") && SEPARATOR.test(next);
}

function cells(line: string): string[] {
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|")) t = t.slice(0, -1);
  return t.split("|").map((c) => c.trim());
}

/** A table from its lines (header, separator, rows). Null when the shape is not a table. */
export function parseTable(lines: string[]): TableSpec | null {
  if (lines.length < 2 || !SEPARATOR.test(lines[1])) return null;
  const header = cells(lines[0]);
  if (header.length < 2 || header.every((h) => !h)) return null;
  const rows = lines.slice(2).map((l) => {
    const c = cells(l);
    while (c.length < header.length) c.push("");
    return c.slice(0, header.length);
  });
  return { header, rows };
}

/** A cell that is a number with at most a short unit ("12.5 bar", "1,200", "-3 °C"); else null. */
export function cellNumber(cell: string): number | null {
  const clean = cell.replace(/\[S\d+(?:\s*,\s*S?\d+)*\]/g, "").trim();
  const m = /^([-+]?\d[\d,]*(?:\.\d+)?)\s*(?:%|[A-Za-z°µ/²³.·-]{1,12})?$/.exec(clean);
  return m ? toNumber(m[1]) : null;
}

/** The sort key of a cell: its number when it is one, else its text. */
export function sortKey(cell: string): number | string {
  return cellNumber(cell) ?? cell.toLowerCase();
}

// ---------------------------------------------------------------------------------------------------------- the check

function toNumber(raw: string): number | null {
  const t = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(raw.replace(/^[-+]/, "")) ? raw.replace(/,/g, "") : raw.replace(/,/g, ".");
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

/** Every number printed in a passage, as numbers ("1,200" is 1200, "12.5" is 12.5). */
export function numbersIn(passage: string): number[] {
  const out: number[] = [];
  for (const m of passage.matchAll(/(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?/g)) {
    const n = toNumber(m[0]);
    if (n !== null) {
      out.push(n);
      if (n < 0) out.push(-n); // "-3" printed as a range dash ("3-5") still holds the 3
    }
  }
  return out;
}

const same = (a: number, b: number) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));

/** The numbers of `wanted` that are not printed in any of `passages`. Empty: every number was found. */
export function missingNumbers(wanted: number[], passages: readonly string[]): number[] {
  const printed = passages.flatMap(numbersIn);
  return [...new Set(wanted)].filter((w) => !printed.some((p) => same(p, w)));
}

/** The numbers a chart shows (its data, not its labels). A pie's shares are computed by the drawing, never stored here. */
export function chartNumbers(spec: ChartSpec): number[] {
  return spec.series.flatMap((s) => [...s.values.filter((v): v is number => v !== null), ...s.points.flat()]);
}

export type NumberCheck =
  | { state: "found" }
  | { state: "missing"; missing: number[] }
  | { state: "no_source" };

/** The check the block shows. `passages[i]` is source number i + 1. With no passage to look in (a general answer, a source number
 *  that does not exist) the state is "no_source": labelled, never "found". */
export function checkNumbers(wanted: number[], sourceNumbers: number[], passages: readonly string[]): NumberCheck {
  if (wanted.length === 0) return { state: "found" };
  const named = sourceNumbers.filter((n) => n >= 1 && n <= passages.length).map((n) => passages[n - 1]);
  if (named.length === 0) return { state: "no_source" };
  const missing = missingNumbers(wanted, named);
  return missing.length ? { state: "missing", missing } : { state: "found" };
}

/** The [S#] numbers written in a text ("[S1]", "[S1, S2]", "[S3 \"words\"]"). */
export function citedIn(s: string): number[] {
  const out: number[] = [];
  for (const m of s.matchAll(/\[S(\d+(?:\s*,\s*S?\d+)*)/g)) for (const d of m[1].matchAll(/\d+/g)) out.push(Number(d[0]));
  return sourceNumbers(out);
}

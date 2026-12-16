/**
 * The structured blocks a chat answer may carry (tables, charts, diagrams): their parsing and the number check.
 *
 * NOTHING HERE IS HTML. A block is plain data that React draws as text and SVG; a malformed one parses to `null` and the caller
 * shows the AI's own words instead (`fallback`), never a half-drawn picture.
 *
 * EVERY NUMBER STAYS TRACEABLE. A chart or diagram carries the source numbers it was made from (`sources`, the answer's [S1]
 * numbers). Its number check is the SERVER'S, stored with the message (`visual_checks`, backend/app/chat_visual_blocks.py) and
 * matched here by the SHA-256 of the block's body (`blockHash`); THE BLOCK TEXT IS NEVER READ FOR A CHECK (a "check" key in it is
 * ignored). A block with no matching server record says "AI-made, not checked". A table's numbers are checked here
 * (`checkNumbers`), the same rule: small numbers (0 to 10, and 100) prove nothing and are not counted. A number that is not found
 * does not stop the block: it is labelled "AI-made, to be checked" instead.
 */

import type { CalcItemCheck, VisualCheck } from "../../../types/api";

type Agreement = NonNullable<VisualCheck["agreement"]>;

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
  /** bar only: horizontal bars (long names) and stacked series (parts of one whole); absent = vertical, side by side */
  orientation?: "horizontal";
  stacked?: boolean;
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

/** The server's label rule (backend/app/chat_visual_blocks.py): a title, label or name is a short name - at most 40 characters
 *  and 6 words. A block with a longer one is not drawn (its words are shown as the AI's own, to be checked). */
export const LABEL_MAX = 40;
export const LABEL_WORDS = 6;
export function tooLong(v: unknown): boolean {
  if (v === null || v === undefined) return false;
  const s = String(v).trim();
  return s.length > LABEL_MAX || s.split(/\s+/).length > LABEL_WORDS;
}

// ---------------------------------------------------------------------------------------------------------- the fence rule

/** THE FENCE RULE, SHARED WORD FOR WORD WITH THE SERVER (backend/app/chat_visual_blocks.py: _NEWLINES, _SPACES, _BLOCK; both
 *  sides are tested on the same inputs, ./fenceCases.json). Line breaks become \n, every other space character a plain space. */
export const NEWLINES = /\r\n|[\r\u2028\u2029\u0085]/g;
export const SPACES = /[\t\v\f\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff]/g;
export const normaliseText = (text: string) => text.replace(NEWLINES, "\n").replace(SPACES, " ");
export const FENCE_OPEN = /^ *``` *([A-Za-z]*) *$/;
export const FENCE_CLOSE = /^ *``` *$/;
/** THE KINDS OF FENCED BLOCK that are drawn: the same list as the server's (`chat_visual_blocks.BLOCK_KINDS`; a backend test reads
 *  both). Any other fence is shown as the characters it is. "calc": a calculation code works out again (goal 6). */
export const BLOCK_KINDS = ["chart", "diagram", "gantt", "timeline", "visual", "calc"] as const;
export type BlockKind = (typeof BLOCK_KINDS)[number];
export const isBlockKind = (s: string): s is BlockKind => (BLOCK_KINDS as readonly string[]).includes(s);

// ---------------------------------------------------------------------------------------------------------- the server's check

/** SHA-256 (hex) of a text's UTF-8 bytes: the key the server gives a block's check (`chat_visual_blocks.block_hash`). */
export function sha256Hex(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const len = bytes.length;
  const padded = new Uint8Array((((len + 8) >> 6) + 1) << 6); // the message, 0x80 and an 8-byte length, in whole 64-byte blocks
  padded.set(bytes);
  padded[len] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(len / 0x20000000));
  view.setUint32(padded.length - 4, (len << 3) >>> 0);
  const w = new Uint32Array(64);
  const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));
  for (let off = 0; off < padded.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i++) {
      const t1 = (h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
      const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] += a; H[1] += b; H[2] += c; H[3] += d; H[4] += e; H[5] += f; H[6] += g; H[7] += h;
  }
  return [...H].map((x) => x.toString(16).padStart(8, "0")).join("");
}

/** The key of a block's server check: SHA-256 of its body exactly as it stands in the stored answer. */
export const blockHash = (body: string) => sha256Hex(body);

/** The server's check of this block body, or null when the server recorded none for it (then: "AI-made, not checked"). */
export function serverCheck(body: string, checks: readonly VisualCheck[] | undefined): NumberCheck | null {
  if (!checks?.length) return null;
  const key = blockHash(body);
  const c = checks.find((x) => x && x.hash === key);
  if (!c || !CHECK_STATES.includes(c.state)) return null;
  const boundary = c.state === "counted" && typeof c.boundary === "string" ? c.boundary : undefined;
  return { state: c.state, checked: c.checked ?? [], missing: c.missing ?? [], ignored: c.ignored ?? 0, ...(boundary ? { boundary } : {}) };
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
  if ([o.title, o.x_label, o.y_label, ...(Array.isArray(o.labels) ? o.labels : [])].some(tooLong)) return null;
  if (Array.isArray(o.series) && o.series.some((s) => s && typeof s === "object" && tooLong((s as Record<string, unknown>).name))) return null;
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
  // the server's bar options (`chat_visual_blocks._bar_options`): bar only; a stack of a negative value is not drawn
  if ((o.orientation !== undefined || o.stacked !== undefined) && type !== "bar") return null;
  if (![undefined, "vertical", "horizontal"].includes(o.orientation as string) || ![undefined, true, false].includes(o.stacked as boolean)) return null;
  if (o.stacked === true && series.some((s) => s.values.some((v) => v !== null && v < 0))) return null;
  return {
    ...(o.orientation === "horizontal" ? { orientation: "horizontal" as const } : {}),
    ...(o.stacked === true ? { stacked: true } : {}),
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
    const words = [o.title, ...(o.nodes as unknown[]).map((n) => (n as Record<string, unknown> | null)?.label),
      ...(o.edges as unknown[]).map((e) => (e as Record<string, unknown> | null)?.label)];
    if (words.some(tooLong)) return null;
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

/** A label cut to fit: split at spaces or hyphens into at most `lines` lines of `max` characters. A label that still does not fit is
 *  cut at the end WITH a "…" (`cut` is true); the full label is always given as a tooltip beside it and in the numbers list. */
export function wrapLabel(label: string, max: number, lines = 2): { lines: string[]; cut: boolean } {
  const words = label.split(/(?<=[\s-])/);
  const out: string[] = [];
  let cur = "";
  for (const w of words) {
    if (cur && (cur + w).trimEnd().length > max) {
      out.push(cur.trimEnd());
      cur = "";
    }
    cur += w;
  }
  if (cur.trim()) out.push(cur.trimEnd());
  const fixed = out.flatMap((l) => (l.length > max ? l.match(new RegExp(`.{1,${max}}`, "g")) ?? [l] : [l]));
  if (fixed.length <= lines) return { lines: fixed, cut: false };
  const kept = fixed.slice(0, lines);
  kept[lines - 1] = `${kept[lines - 1].slice(0, Math.max(1, max - 1))}…`;
  return { lines: kept, cut: true };
}

/** An axis title with its unit, the unit written once: "Pressure" and "bar" give "Pressure (bar)"; "Pressure (bar)" stays as it is. */
export function axisTitle(label: string, unit: string | null): string {
  if (!unit) return label;
  const u = unit.trim().toLowerCase();
  return label.toLowerCase().includes(`(${u})`) ? label : `${label} (${unit})`;
}

/** The server's chart/table agreement for a block (a chart's or a table's body), or null when none was recorded. */
export function serverAgreement(body: string, checks: readonly VisualCheck[] | undefined): Agreement | null {
  if (!checks?.length) return null;
  const key = blockHash(body);
  const a = checks.find((x) => x && x.hash === key)?.agreement;
  return a && (a.state === "agree" || a.state === "differ" || a.state === "not_compared") && Array.isArray(a.differences) ? a : null;
}

// ---------------------------------------------------------------------------------------------------------- tables

export interface TableSpec { header: string[]; rows: string[][] }

const SEPARATOR = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

/** A table's separator line ("|---|---|") or a horizontal rule ("---"): formatting, never text to show. */
export const isSeparatorLine = (line: string) => line.includes("-") && SEPARATOR.test(line);
/** A markdown horizontal rule line ("---", "***", "___"). */
export const isRuleLine = (line: string) => /^\s*([-*_])(\s*\1){2,}\s*$/.test(line);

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
  // a separator line among the rows is not a row; a row with extra cells keeps them in its last cell (nothing is dropped)
  const rows = lines.slice(2).filter((l) => !isSeparatorLine(l)).map((l) => {
    let c = cells(l);
    if (c.length > header.length) c = [...c.slice(0, header.length - 1), c.slice(header.length - 1).join(" | ")];
    while (c.length < header.length) c.push("");
    return c;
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


export type CheckState = "found" | "missing" | "no_source" | "small_only" | "no_numbers" | "counted";
export const CHECK_STATES: readonly CheckState[] = ["found", "missing", "no_source", "small_only", "no_numbers", "counted"];

/** A number check: the numbers found (only those that count), those not found, and how many small numbers were not counted. */
export interface NumberCheck {
  state: CheckState;
  checked: number[];
  missing: number[];
  ignored: number;
  /** "counted" only: the server's words for what the counts cover */
  boundary?: string;
}

/** Numbers that prove nothing when found: 0 to 10 (whole) and 100 are printed on almost every page. */
export const trivial = (n: number) => n === 100 || (n >= 0 && n <= 10 && Number.isInteger(n));

/** The check of a table's numbers (the same rule as the server's). `passages[i]` is source number i + 1. With no passage to look
 *  in the state is "no_source": labelled, never "found". Small numbers are neither evidence nor missing. */
export function checkNumbers(wanted: number[], sourceNumbers: number[], passages: readonly string[]): NumberCheck {
  const distinct = [...new Set(wanted)];
  const counted = distinct.filter((n) => !trivial(Math.abs(n)));
  const ignored = distinct.length - counted.length;
  const named = sourceNumbers.filter((n) => n >= 1 && n <= passages.length).map((n) => passages[n - 1]);
  if (named.length === 0) return { state: "no_source", checked: [], missing: [], ignored };
  if (distinct.length === 0) return { state: "no_numbers", checked: [], missing: [], ignored };
  const missing = missingNumbers(counted, named);
  const checked = counted.filter((n) => !missing.includes(n));
  return { state: missing.length ? "missing" : checked.length ? "found" : "small_only", checked, missing, ignored };
}

/** The [S#] numbers written in a text ("[S1]", "[S1, S2]", "[S3 \"words\"]"). */
export function citedIn(s: string): number[] {
  const out: number[] = [];
  for (const m of s.matchAll(/\[S(\d+(?:\s*,\s*S?\d+)*)/g)) for (const d of m[1].matchAll(/\d+/g)) out.push(Number(d[0]));
  return sourceNumbers(out);
}

// ---------------------------------------------------------------------------------------------------------- calculations (goal 6)

export interface CalcInput { name: string; value: number | string | null; unit: string }
export interface CalcSpecItem { label: string; op: string; inputs: CalcInput[]; result: { value: number | string | null; unit: string }; assumed: string[] }
export interface CalcSpec { items: CalcSpecItem[]; sources: number[] }
export interface CalcRecord { items: CalcItemCheck[]; counts: { total: number; agree: number; differ: number; not_checked: number }; rule: string | null }

const str = (v: unknown) => (typeof v === "string" ? v : "");
const val = (v: unknown): number | string | null => ((typeof v === "number" && Number.isFinite(v)) || typeof v === "string" ? v : null);

/** A ```calc block as the server rebuilt it (`chat_calc_check.parse_calc`): only its shape is read here, to show the AI's inputs and
 *  result. NOTHING HERE DECIDES A CHECK: the marks come from the server's record (`serverCalc`). Null when it is not a calc block. */
export function parseCalc(raw: string): CalcSpec | null {
  let o: unknown;
  try {
    o = JSON.parse(raw);
  } catch {
    return null;
  }
  if (Array.isArray(o)) o = { items: o };
  if (!o || typeof o !== "object" || !Array.isArray((o as { items?: unknown }).items)) return null;
  const rec = o as { items: unknown[]; sources?: unknown };
  if (rec.items.length === 0) return null;
  const items: CalcSpecItem[] = [];
  for (const it of rec.items) {
    if (!it || typeof it !== "object") return null;
    const r = it as Record<string, unknown>;
    if (!Array.isArray(r.inputs) || !r.result || typeof r.result !== "object") return null;
    const result = r.result as Record<string, unknown>;
    items.push({
      label: str(r.label),
      op: str(r.op),
      inputs: r.inputs.map((i) => (i && typeof i === "object" ? (i as Record<string, unknown>) : {})).map((i) => ({ name: str(i.name), value: val(i.value), unit: str(i.unit) })),
      result: { value: val(result.value), unit: str(result.unit) },
      assumed: Array.isArray(r.assumed) ? r.assumed.filter((a): a is string => typeof a === "string") : [],
    });
  }
  return { items, sources: sourceNumbers(rec.sources) };
}

const CALC_STATES = ["agree", "differ", "not_checked"];

/** The server's record of a ```calc block, found by the hash of its body and checked for shape (never trusted as typed); null when
 *  the server recorded none (then every calculation says "AI calculation, not checked"). */
export function serverCalc(body: string, checks: readonly VisualCheck[] | undefined): CalcRecord | null {
  if (!checks?.length) return null;
  const key = blockHash(body);
  const c = checks.find((x) => x && x.hash === key);
  const calc = c?.kind === "calc" ? c.calc : undefined;
  if (!calc || !Array.isArray(calc.items) || !calc.counts) return null;
  if (calc.items.some((i) => !i || !CALC_STATES.includes(i.state))) return null;
  const n = (v: unknown) => (typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : 0);
  return { items: calc.items, rule: typeof calc.rule === "string" ? calc.rule : null, counts: { total: n(calc.counts.total), agree: n(calc.counts.agree), differ: n(calc.counts.differ), not_checked: n(calc.counts.not_checked) } };
}

/** "N calculations: C checked by code (A match, D do not match), M not checked": the count of a block or an answer, with its total. */
export function calcCountWords(c: CalcRecord["counts"]): string {
  const checked = c.agree + c.differ;
  const parts = [`${c.agree} match${c.agree === 1 ? "" : "es"}`, ...(c.differ ? [`${c.differ} not matching`] : [])];
  return `${c.total} calculation${c.total === 1 ? "" : "s"}: ${checked} checked by code (${parts.join(", ")}), ${c.not_checked} not checked.`;
}

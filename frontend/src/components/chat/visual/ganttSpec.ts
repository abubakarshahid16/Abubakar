/**
 * Gantt charts and timelines of a chat answer (```gantt / ```timeline blocks of JSON): their parsing, the server's schedule check,
 * and the date arithmetic of the DRAWING only.
 *
 * THE SCHEMA MIRRORS THE SERVER (backend/app/chat_gantt.py: parse_gantt, parse_timeline): unknown keys, a date not written
 * YYYY-MM-DD, a finish before its start, a dependency on an unknown id or a cycle make the block not drawable (the AI's own words
 * are shown instead). NOTHING IS WORKED OUT HERE: a date code calculated, a float and the critical path come only from the
 * server's record of this block (`visual_checks[].schedule`, matched by the hash of the block's body). With no record the drawing
 * shows the dates the AI wrote, and nothing else, as "AI-made, not checked".
 */
import type { ScheduleCheck, ScheduleItemCheck, VisualCheck } from "../../../types/api";
import { blockHash, tooLong } from "./visualSpec";

export type DateBasis = "stated" | "calculated" | "owner assumption";
export const BASES: readonly DateBasis[] = ["stated", "calculated", "owner assumption"];

export interface GanttGroup { id: string; label: string; parent?: string }
export interface GanttTask {
  id: string; label: string; group?: string; start?: string; finish?: string; duration_days?: number; milestone?: boolean;
  depends?: string[]; baseline_start?: string; baseline_finish?: string; actual_start?: string; actual_finish?: string;
  date_basis: DateBasis; sources: number[];
}
export interface ScheduleAnchor { id: string; label: string; date: string; basis: DateBasis }
export interface GanttSpec { title: string; groups: GanttGroup[]; tasks: GanttTask[]; anchors: ScheduleAnchor[]; notes: string[]; sources: number[] }
export interface TimelineEvent { id: string; label: string; lane?: string; date?: string; date_basis: DateBasis; sources: number[] }
export interface TimelineSpec { title: string; lanes: { id: string; label: string }[]; events: TimelineEvent[]; anchors: ScheduleAnchor[]; notes: string[]; sources: number[] }

const MAX_TASKS = 80;
const MAX_GROUPS = 30;
const MAX_GROUP_DEPTH = 4;
const MAX_ANCHORS = 10;
const MAX_NOTES = 5;
const MAX_DEPENDS = 12;
const MAX_DURATION = 3650;
const MAX_EVENTS = 60;
const MAX_LANES = 12;
const TASK_DATES = ["start", "finish", "baseline_start", "baseline_finish", "actual_start", "actual_finish"] as const;
const TASK_KEYS = new Set(["id", "label", "group", "duration_days", "milestone", "depends", "date_basis", "sources", ...TASK_DATES]);

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const onlyKeys = (o: Obj, keys: Iterable<string>) => { const k = new Set(keys); return Object.keys(o).every((x) => k.has(x)); };

function json(raw: string): Obj | null {
  try {
    const v: unknown = JSON.parse(raw);
    return isObj(v) ? v : null;
  } catch {
    return null;
  }
}

/** A short label (the server's id rule: at most 40 characters and 6 words), or null. Used for ids and references only. */
function label(v: unknown): string | null {
  if (typeof v !== "string" && typeof v !== "number") return null;
  const s = String(v).trim();
  return s && !tooLong(s) ? s : null;
}

/** The server's schedule NAME rule (chat_gantt._name): a bar, group, milestone, event or lane name, the title or a note is the
 * document's own words; spaces folded, control characters removed, any words, only a length limit (8 Dec 2026: the screen kept the
 * old short-label rule after the server dropped it, so a chart the server had checked showed "could not be drawn"). */
export const NAME_MAX = 120;
export const TITLE_MAX = 160;
export const NOTE_MAX = 400;
function name(v: unknown, limit = NAME_MAX): string | null {
  if (typeof v !== "string" && typeof v !== "number") return null;
  // eslint-disable-next-line no-control-regex
  const s = String(v).replace(/[\u0000-\u001f\u007f]/g, " ").split(/\s+/).filter(Boolean).join(" ");
  return s && [...s].length <= limit ? s : null; // code points, as the server's len() counts
}

/** Day number (days since 1970-01-01, UTC) of a real calendar date written YYYY-MM-DD; null otherwise. */
export function dayOf(v: unknown): number | null {
  if (typeof v !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(v)) return null;
  const [y, m, d] = v.split("-").map(Number);
  const t = Date.UTC(y, m - 1, d);
  const back = new Date(t);
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== m - 1 || back.getUTCDate() !== d || y < 1900 || y > 2200) return null;
  return t / 86400000;
}

export const isoOf = (day: number) => new Date(day * 86400000).toISOString().slice(0, 10);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "3 Mar 2031" - a date as a reader says it (the ISO date is in every tooltip). */
export const showDate = (day: number) => { const d = new Date(day * 86400000); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };

function sources(v: unknown): number[] | null {
  if (v === undefined || v === null) return [];
  if (!Array.isArray(v)) return null;
  const out: number[] = [];
  for (const x of v) {
    const n = typeof x === "string" && /^[Ss]?\d{1,3}$/.test(x.trim()) ? Number(x.trim().replace(/^S/i, "")) : x;
    if (typeof n !== "number" || !Number.isInteger(n) || n < 1 || n > 999) return null;
    if (!out.includes(n)) out.push(n);
  }
  return out;
}

const basis = (v: unknown): DateBasis | null => (v === undefined || v === null ? "stated" : BASES.includes(v as DateBasis) ? (v as DateBasis) : null);
const optDate = (v: unknown) => v === undefined || v === null || dayOf(v) !== null;

function list<T extends { id: string }>(raw: unknown, max: number, keys: string[], item: (o: Obj) => T | null): T[] | null {
  if (raw === undefined || raw === null) return [];
  if (!Array.isArray(raw) || raw.length > max) return null;
  const out: T[] = [];
  for (const x of raw) {
    if (!isObj(x) || !onlyKeys(x, keys)) return null;
    const got = item(x);
    if (!got || out.some((o) => o.id === got.id)) return null;
    out.push(got);
  }
  return out;
}

function task(o: Obj): GanttTask | null {
  const id = label(o.id);
  const nm = name(o.label);
  const b = basis(o.date_basis);
  const src = sources(o.sources);
  const dur = o.duration_days;
  const deps = o.depends ?? [];
  if (!id || !nm || !b || !src || (o.group !== undefined && o.group !== null && !label(o.group))) return null;
  if (!TASK_DATES.every((k) => optDate(o[k]))) return null;
  if (dur !== undefined && dur !== null && (typeof dur !== "number" || !Number.isInteger(dur) || dur < 0 || dur > MAX_DURATION)) return null;
  if (o.milestone !== undefined && typeof o.milestone !== "boolean") return null;
  if (o.milestone && dur !== undefined && dur !== null && dur !== 0) return null;
  if (!Array.isArray(deps) || deps.length > MAX_DEPENDS || deps.some((d) => !label(d)) || new Set(deps.map((d) => String(d).trim())).size !== deps.length) return null;
  const t: GanttTask = { id, label: nm, date_basis: b, sources: src };
  if (o.group) t.group = String(o.group).trim();
  for (const k of TASK_DATES) if (typeof o[k] === "string") t[k] = o[k] as string;
  if (typeof dur === "number") t.duration_days = dur;
  if (o.milestone) t.milestone = true;
  if (deps.length) t.depends = (deps as unknown[]).map((d) => String(d).trim());
  const pairs: [string | undefined, string | undefined][] = [[t.start, t.finish], [t.baseline_start, t.baseline_finish], [t.actual_start, t.actual_finish]];
  if (pairs.some(([a, z]) => a && z && z < a)) return null;
  if (t.milestone && t.start && t.finish && t.start !== t.finish) return null;
  return t;
}

/** Task ids in dependency order; null on a cycle. */
export function topoOrder(tasks: readonly GanttTask[]): string[] | null {
  const ids = tasks.map((t) => t.id);
  const preds = new Map(tasks.map((t) => [t.id, (t.depends ?? []).filter((d) => ids.includes(d))]));
  const order: string[] = [];
  let left = ids;
  while (left.length) {
    const ready = left.filter((i) => (preds.get(i) ?? []).every((p) => order.includes(p)));
    if (!ready.length) return null;
    order.push(...ready);
    left = left.filter((i) => !ready.includes(i));
  }
  return order;
}

const anchor = (o: Obj): ScheduleAnchor | null => {
  const id = label(o.id); const nm = name(o.label); const b = basis(o.basis);
  return id && nm && b && dayOf(o.date) !== null ? { id, label: nm, date: o.date as string, basis: b } : null;
};

function common(o: Obj): { title: string; anchors: ScheduleAnchor[]; notes: string[]; sources: number[] } | null {
  const title = o.title === undefined || o.title === null || (typeof o.title === "string" && !o.title.trim()) ? "" : name(o.title, TITLE_MAX);
  const anchors = list(o.anchors, MAX_ANCHORS, ["id", "label", "date", "basis"], anchor);
  const raw = o.notes ?? [];
  const notes = (Array.isArray(raw) ? raw : [raw]).map((n) => name(n, NOTE_MAX)).filter((n): n is string => n !== null).slice(0, MAX_NOTES);
  const src = sources(o.sources);
  if (title === null || !anchors || !src) return null;
  return { title, anchors, notes, sources: src };
}

function groupsOk(groups: GanttGroup[]): boolean {
  const parent = new Map(groups.map((g) => [g.id, g.parent]));
  return groups.every((g) => {
    const seen = [g.id];
    for (let cur = g.parent; cur !== undefined; cur = parent.get(cur)) {
      if (!parent.has(cur) || seen.includes(cur) || seen.length >= MAX_GROUP_DEPTH) return false;
      seen.push(cur);
    }
    return true;
  });
}

/** A Gantt chart from the block's JSON; null when it is not one under the server's schema. */
export function parseGantt(raw: string): GanttSpec | null {
  const o = json(raw);
  if (!o || !onlyKeys(o, ["title", "groups", "tasks", "anchors", "notes", "sources", "check"])) return null;
  const c = common(o);
  const groups = list(o.groups, MAX_GROUPS, ["id", "label", "parent"], (g) => {
    const id = label(g.id); const nm = name(g.label);
    if (!id || !nm || (g.parent !== undefined && g.parent !== null && !label(g.parent))) return null;
    return g.parent ? { id, label: nm, parent: String(g.parent).trim() } : { id, label: nm };
  });
  const tasks = list(o.tasks, MAX_TASKS, [...TASK_KEYS], task);
  if (!c || !groups || !tasks || !tasks.length || !groupsOk(groups)) return null;
  const known = new Set([...tasks.map((t) => t.id), ...c.anchors.map((a) => a.id)]);
  if (c.anchors.some((a) => tasks.some((t) => t.id === a.id))) return null;
  if (tasks.some((t) => (t.group && !groups.some((g) => g.id === t.group)) || (t.depends ?? []).some((d) => d === t.id || !known.has(d)))) return null;
  if (!topoOrder(tasks)) return null;
  return { ...c, groups, tasks };
}

/** A timeline (dated events in lanes) from the block's JSON; null when it is not one under the server's schema. */
export function parseTimeline(raw: string): TimelineSpec | null {
  const o = json(raw);
  if (!o || !onlyKeys(o, ["title", "lanes", "events", "anchors", "notes", "sources", "check"])) return null;
  const c = common(o);
  const lanes = list(o.lanes, MAX_LANES, ["id", "label"], (l) => { const id = label(l.id); const nm = name(l.label); return id && nm ? { id, label: nm } : null; });
  const events = list(o.events, MAX_EVENTS, ["id", "label", "lane", "date", "date_basis", "sources"], (e) => {
    const id = label(e.id); const nm = name(e.label); const b = basis(e.date_basis); const src = sources(e.sources);
    if (!id || !nm || !b || !src || !optDate(e.date) || (e.lane !== undefined && e.lane !== null && !label(e.lane))) return null;
    return { id, label: nm, date_basis: b, sources: src, ...(e.lane ? { lane: String(e.lane).trim() } : {}), ...(e.date ? { date: e.date as string } : {}) };
  });
  if (!c || !lanes || !events || !events.length || events.some((e) => e.lane && !lanes.some((l) => l.id === e.lane))) return null;
  return { ...c, lanes, events };
}

/** The server's schedule record of this block body (matched by hash), or null: then nothing is "checked" or "calculated by code". */
export function serverSchedule(body: string, checks: readonly VisualCheck[] | undefined): ScheduleCheck | null {
  if (!checks?.length) return null;
  const key = blockHash(body);
  const s = checks.find((x) => x && x.hash === key)?.schedule;
  return s && isObj(s) && isObj(s.anchors) && Array.isArray(s.undated) && typeof s.convention === "string" ? s : null;
}

// ---------------------------------------------------------------------------------------------------------- the drawing's scale

export type Zoom = "day" | "week" | "month" | "quarter" | "year";
export const ZOOMS: readonly Zoom[] = ["day", "week", "month", "quarter", "year"];
export const PX_PER_DAY: Record<Zoom, number> = { day: 28, week: 8, month: 3, quarter: 1.2, year: 0.4 };

/** The zoom that fits a span of days on a chat card. */
export function autoZoom(span: number): Zoom {
  return span <= 21 ? "day" : span <= 90 ? "week" : span <= 270 ? "month" : span <= 700 ? "quarter" : "year";
}

/** The least room (pixels) between two tick labels at each zoom, so labels never run into each other. */
const MIN_GAP: Record<Zoom, number> = { day: 24, week: 44, month: 56, quarter: 52, year: 36 };

/** The tick days of the axis between two day numbers at a zoom, each with its label, over the WHOLE range: ticks are thinned
 *  by their distance in pixels (never cut off after a count), so the labels run as far as the bars do. */
export function ticks(from: number, to: number, zoom: Zoom): { day: number; label: string }[] {
  const out: { day: number; label: string }[] = [];
  const gap = MIN_GAP[zoom] / PX_PER_DAY[zoom];
  for (let day = from; day <= to; day++) {
    const d = new Date(day * 86400000);
    const [dd, mm] = [d.getUTCDate(), d.getUTCMonth()];
    const show = zoom === "day" || (zoom === "week" && d.getUTCDay() === 1) || (zoom === "month" && dd === 1)
      || (zoom === "quarter" && dd === 1 && mm % 3 === 0) || (zoom === "year" && dd === 1 && mm === 0);
    if (!show || (out.length && day - out[out.length - 1].day < gap)) continue;
    const label = zoom === "day" ? (dd === 1 || day === from ? `${dd} ${MONTHS[mm]}` : String(dd)) : zoom === "week" ? `${dd} ${MONTHS[mm]}` : zoom === "month" ? `${MONTHS[mm]} ${d.getUTCFullYear()}`
      : zoom === "quarter" ? `Q${mm / 3 + 1} ${d.getUTCFullYear()}` : String(d.getUTCFullYear());
    out.push({ day, label });
  }
  return out;
}

// ---------------------------------------------------------------------------------------------------------- what each item says

export type ItemCheck = ScheduleItemCheck;

/** The basis the AI gave a date, in plain words. */
export function basisWords(b: string): string {
  return b === "stated" ? "stated in the source" : b === "calculated" ? "to be worked out by code" : b === "owner assumption" ? "owner-provided assumption" : b;
}

/** How code's working is named: plain "calculated by code" only from checked inputs. */
export function howWords(c: ScheduleItemCheck | undefined): string {
  return c?.from_unchecked ? "worked out by code from an unchecked input" : c?.from_assumption ? "worked out by code from an owner-provided assumption" : "calculated by code";
}

/** The plain words of an item's check (from the server's record only). */
export function checkWords(c: ScheduleItemCheck | undefined): { text: string; warn: boolean } {
  if (!c) return { text: "AI-made, not checked", warn: true };
  switch (c.status) {
    case "stated_found": return { text: "found in the source", warn: false };
    case "stated_not_found": return { text: `not found in the source: ${c.not_found.join(", ")}`, warn: true };
    case "calculated": return { text: "worked out by code", warn: false };
    case "calculated_from_assumption": return { text: "worked out by code from an owner-provided assumption: an assumption, to be checked", warn: true };
    case "calculated_unchecked": return { text: `worked out by code from an unchecked input${c.not_found.length ? ` (not found in the source: ${c.not_found.join(", ")})` : ""}: AI, not checked`, warn: true };
    case "calculated_by_ai": return { text: "worked out by the AI, not by code: to be checked", warn: true };
    case "owner_assumption": return { text: "owner assumption", warn: false };
    case "no_source": return { text: "no source named: to be checked", warn: true };
    default: return { text: "no date stated", warn: false };
  }
}

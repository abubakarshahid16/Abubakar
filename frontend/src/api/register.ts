/**
 * The document register (owner, 2 Dec 2026): the type buttons and one page of rows, one document's register record with its
 * history, and an engineer's correction. Kept out of the shared client (in the first load): only the Documents screen calls these,
 * and it loads when opened. Sorting, filtering and paging happen on the server; a button's count is the number of rows its list
 * holds (the server counts both from the same rows).
 */
import { request, type ShapeCheck } from "./core";

export const REGISTER_FIELDS = ["number", "title", "revision", "type", "discipline", "originator", "status", "date"] as const;
export type RegisterField = (typeof REGISTER_FIELDS)[number];
export type RegisterSort = RegisterField | "state" | "name" | "uploaded_at" | "best";

export interface RegisterFlag {
  /** not_applicable: the field is not on this kind of paper (a TQ has no issue status), never a failed read (W32). */
  /** by_date: a standard with an issue date and no revision, the date is its edition. */
  state: "not_read" | "not_yet" | "not_applicable" | "not_found" | "waiting" | "by_date" | "piece";
  words: string;
  why: string;
  /** A value seen but not taken (a number quoted on the first page outside its Document No. line). */
  seen?: string | null;
}

/** Another paper with the same document number. Which one governs is a person's decision: nothing here says it. */
export interface SameNumber {
  document_id: string;
  name: string;
  revision: string | null;
  date: string | null;
  uploaded_at: string | null;
}

/** What a paper may still need from a person, in the page's order. */
export const REGISTER_NEEDS = ["role", "same_number", "kind", "number", "title", "revision", "not_read_yet", "for_review"] as const;
export type RegisterNeedId = (typeof REGISTER_NEEDS)[number];
export interface RegisterNeed {
  id: RegisterNeedId;
  /** The papers in need: the length of the list it opens. */
  count: number;
  /** The papers it can be said of. */
  of: number;
  /** same_number only: how many different numbers those papers carry. */
  numbers: number | null;
  /** role only: how many of them the app has a suggestion for. */
  suggested?: number | null;
}

export interface RegisterRow {
  document_id: string;
  name: string;
  uploaded_at: string;
  role: string | null;
  number: string | null;
  title: string | null;
  revision: string | null;
  type: string | null;
  type_words: string;
  discipline: string | null;
  originator: string | null;
  status: string | null;
  date: string | null;
  state: "current" | "superseded" | null;
  state_words: string | null;
  superseded_by: string | null;
  duplicate_of: string[];
  /** Which part of the contract it is; the higher revision held of the same part; other files of the same part and revision. */
  part?: string | null;
  older_than?: { document_id: string; revision: string | null } | null;
  also_held?: string[];
  same_number?: SameNumber[];
  /** What tells the papers of one number apart, in words, as far as the app could see. */
  same_number_why?: string | null;
  /** The copies of this paper set aside for it, each with the words that differ ("" when none do). */
  copies?: { id: string; filename: string; difference: string; set_at: string }[];
  /** What the app takes this paper to be for, and why; a person confirms it. */
  role_suggestion?: { role: string; label: string; reason: string } | null;
  /** The page's lists this paper stands on: the server's one answer, never worked out again here. */
  needs?: RegisterNeedId[];
  teams: string[];
  button: string;
  flags: Partial<Record<RegisterField, RegisterFlag>>;
  where: Partial<Record<RegisterField, string>>;
}

export interface RegisterButton {
  id: string;
  label: string;
  count: number;
  hidden_by_team: number;
}

export interface RegisterType {
  id: string;
  label: string;
  button: string;
}

export interface RegisterPage {
  enabled: boolean;
  buttons: RegisterButton[];
  button: string;
  total: number;
  offset: number;
  limit: number;
  rows: RegisterRow[];
  teams: string[];
  teams_on: string[];
  types: RegisterType[];
  boundary: string;
  /** Counted over the same rows as the buttons, before the button or the need narrows them. Absent on an older server. */
  needs?: RegisterNeed[];
  /** No paper has every word of the search, so these have all but one. Absent on an older server. */
  partial_match?: boolean;
  /** Then: each missing word, and from how many of these papers it is missing. */
  missing_words?: { word: string; papers: number }[];
  /** Mistyped words and the printed words they were read as. Absent on an older server. */
  read_as?: { typed: string; read: string }[];
}

export interface RegisterHistoryEntry {
  field: string;
  field_words: string;
  old_value: string | null;
  new_value: string | null;
  by: string;
  by_person: boolean;
  changed_at: string;
}

export interface RegisterRecord {
  row: RegisterRow;
  history: RegisterHistoryEntry[];
  types: RegisterType[];
  may_edit: boolean;
}

export interface RegisterQuery {
  button?: string;
  needs?: RegisterNeedId | null;
  sort?: RegisterSort;
  direction?: "asc" | "desc";
  limit?: number;
  offset?: number;
  q?: string;
  team?: string[];
  filters?: Partial<Record<RegisterField | "state", string>>;
}

const isPage: ShapeCheck = (b) =>
  !!b && typeof b === "object" && Array.isArray((b as RegisterPage).buttons) && Array.isArray((b as RegisterPage).rows);
const isRecord: ShapeCheck = (b) =>
  !!b && typeof b === "object" && !!(b as RegisterRecord).row && Array.isArray((b as RegisterRecord).history);

export function registerQueryString(q: RegisterQuery): string {
  const p = new URLSearchParams();
  if (q.button && q.button !== "all") p.set("button", q.button);
  if (q.needs) p.set("needs", q.needs);
  if (q.sort) p.set("sort", q.sort);
  if (q.direction) p.set("direction", q.direction);
  if (q.limit) p.set("limit", String(q.limit));
  if (q.offset) p.set("offset", String(q.offset));
  if (q.q?.trim()) p.set("q", q.q.trim());
  for (const t of q.team ?? []) p.append("team", t);
  for (const [k, v] of Object.entries(q.filters ?? {})) if (v && v.trim()) p.set(k, v.trim());
  const s = p.toString();
  return s ? `?${s}` : "";
}

const readPage = (q: RegisterQuery) => request<RegisterPage>(`/register${registerQueryString(q)}`, undefined, isPage);

/** One page of the register. A server from before the "best match" order refuses it (422): it is asked again, the newest first. */
export async function registerPage(q: RegisterQuery) {
  const r = await readPage(q);
  return !r.ok && q.sort === "best" && r.error.code === "invalid_parameter" ? readPage({ ...q, sort: "uploaded_at", direction: "desc" }) : r;
}

export const registerRecord = (id: string) =>
  request<RegisterRecord>(`/register/${encodeURIComponent(id)}`, undefined, isRecord);

export const correctRegisterField = (id: string, field: RegisterField, value: string) =>
  request<{ document_id: string; field: string; value: string | null; changed: boolean }>(
    `/register/${encodeURIComponent(id)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ field, value }) },
  );

/**
 * v2.1 landing (switch on): the pure rules behind the first page.
 *
 * - `landingRowsOf`: one row per contractor document (and per document a
 *   run names whose record is missing, so no run is dropped silently),
 *   newest activity first (L4).
 * - `rowChip`: the plain status chip (L3). Built on the inbox's own state
 *   rules (`inboxStateOf`), so the two lists never disagree. It carries no
 *   count: `countsLine` says the server's totals as what the review found.
 * - `allRunsOf`: every run, newest started first, for "All reviews you may open (N)" (L5).
 * - `matchesName`: the search box (L4).
 */
import type { DocumentRecord, ReviewRunSummary } from "../../../../types/api";
import { groupRunsByDocument, runStatusLabel } from "../../reviewFormat";
import type { ReviewKind } from "../workspaceRoute";
import { type InboxState, type ReadyCounts, foundLine, inboxStateOf } from "../../inbox/inboxState";

export interface LandingRow {
  documentId: string;
  filename: string;
  latest: ReviewRunSummary | null;
  /** Every run of this document, newest first (latest included). */
  runs: ReviewRunSummary[];
  state: InboxState;
  /** The newest moment anything happened to this document (ISO), or null. */
  activityAt: string | null;
  /** The paper has no role recorded (a null role, never a default): the page says how it will be reviewed. */
  noRole?: boolean;
  /** The contractor sent it for review (its recorded role): these stand first. */
  submittal?: boolean;
  /** When the paper was added (ISO). */
  addedAt?: string | null;
  /** How many papers of the list carry this very title, when more than one does. */
  alike?: number;
}

/** One plain line for a paper with no role recorded. Nothing sets the role: the review treats it as a contractor paper. */
export const NO_ROLE_LINE = "Nobody has said what it is for yet: it is reviewed as a contractor’s paper";

function time(value: string | null | undefined): number | null {
  if (!value) return null;
  const t = Date.parse(value);
  return Number.isNaN(t) ? null : t;
}

/** The newest of the given moments, as given (ISO), or null. */
function newest(values: (string | null | undefined)[]): string | null {
  let best: string | null = null;
  let bestT = -Infinity;
  for (const v of values) {
    const t = time(v);
    if (t !== null && t > bestT) { best = v!; bestT = t; }
  }
  return best;
}

/** A run's newest activity: started, finished, final code recorded, or signed. */
export function runActivityAt(run: ReviewRunSummary): string | null {
  return newest([run.created_at, run.completed_at, run.decided_at, run.crs_issued_at]);
}

export function landingRowsOf(documents: DocumentRecord[], runs: ReviewRunSummary[]): LandingRow[] {
  const byId = new Map<string, LandingRow>();
  for (const doc of documents) {
    byId.set(doc.id, {
      documentId: doc.id, filename: doc.filename, latest: null, runs: [],
      state: inboxStateOf(undefined), activityAt: newest([doc.uploaded_at, doc.indexed_at]),
      noRole: !doc.document_role,
      submittal: doc.document_role === "CONTRACTOR_SUBMITTAL",
      addedAt: doc.uploaded_at,
    });
  }
  for (const group of groupRunsByDocument(runs)) {
    const existing = byId.get(group.documentId);
    const all = [group.latest, ...group.earlier];
    byId.set(group.documentId, {
      documentId: group.documentId,
      filename: existing?.filename ?? group.latest.submittal_filename ?? "(unnamed document)",
      latest: group.latest,
      runs: all,
      state: inboxStateOf(group.latest),
      activityAt: newest([existing?.activityAt, ...all.map(runActivityAt)]),
      noRole: existing?.noRole,
      submittal: existing?.submittal,
    });
  }
  return markAlike([...byId.values()].sort(byActivity));
}

/** What the Dashboard's board counts as a review of another paper: one that is finished or under way. */
const ON_THE_BOARD = new Set(["completed", "running", "queued"]);
/** `/review?of=submittal|review`: the papers one row of the Dashboard's board counts, no other. */
export function rowsOf(rows: readonly LandingRow[], only: ReviewKind | null | undefined): LandingRow[] {
  if (!only) return [...rows];
  return rows.filter((row) => (only === "submittal" ? row.submittal : !row.submittal && ON_THE_BOARD.has(row.latest?.status ?? "")));
}

export type LandingGroupId = "submittals" | "reviewed" | "library";
/** What the contractor sent, then every other paper that has a review (or whose start failed), then the papers nobody asked to review. */
export function groupsOf(rows: readonly LandingRow[], startFailed: (documentId: string) => boolean): Array<{ id: LandingGroupId; rows: LandingRow[] }> {
  const groupOf = (row: LandingRow): LandingGroupId => (row.submittal ? "submittals" : row.latest || startFailed(row.documentId) ? "reviewed" : "library");
  return (["submittals", "reviewed", "library"] as const).map((id) => ({ id, rows: rows.filter((row) => groupOf(row) === id) }));
}

/** Marks the papers of one title, so that a row can say that it is not the same paper drawn twice. */
export function markAlike(rows: LandingRow[]): LandingRow[] {
  const key = (r: LandingRow) => r.filename.trim().toLowerCase();
  const seen = new Map<string, number>();
  for (const r of rows) seen.set(key(r), (seen.get(key(r)) ?? 0) + 1);
  return rows.map((r) => (seen.get(key(r))! > 1 ? { ...r, alike: seen.get(key(r)) } : r));
}

function byActivity(a: LandingRow, b: LandingRow): number {
  const ta = time(a.activityAt);
  const tb = time(b.activityAt);
  if (ta !== tb) {
    if (ta === null) return 1; // unknown dates last
    if (tb === null) return -1;
    return tb - ta;
  }
  return a.filename.localeCompare(b.filename);
}

/** The search box: the file name holds every word typed, in any order and case. */
export function matchesName(filename: string, query: string): boolean {
  const name = filename.toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => name.includes(word));
}

export type ChipTone = "attention" | "ready" | "done" | "moving" | "failed" | "quiet";

export interface Chip {
  text: string;
  tone: ChipTone;
}

/** L3: the status chip, from the run's own state. When the server says some
 *  findings need the engineer (`needs_you` > 0), the finished review says
 *  "Waiting for you" in the attention tone, never a calm green. Otherwise
 *  the honest wording stays ("Review ready", or a final code recorded).
 *  The chip never says how many comments are left to decide: no server
 *  sends that number (#1171 review, item 1), and the landing never guesses
 *  it from findings, which the sheet groups into fewer rows (A-1126). */
export function rowChip(state: InboxState, run: ReviewRunSummary | null = null, counts: ReadyCounts | null = null): Chip {
  switch (state.kind) {
    case "not_reviewed":
      return { text: "Not reviewed", tone: "quiet" };
    case "queued":
      return { text: "Waiting to start", tone: "moving" };
    case "running":
      return { text: state.words ? `Running: ${state.words}` : "Running", tone: "moving" };
    case "ready": {
      if (needsYouOf(counts) > 0) return { text: "Waiting for you", tone: "attention" };
      if (run?.engineer_final_code) return { text: "Final code recorded, not signed", tone: "ready" };
      return { text: "Review ready", tone: "ready" };
    }
    case "signed":
      return { text: "Signed", tone: "done" };
    case "failed":
      return { text: `Failed: ${state.reason || "no reason was recorded"}`, tone: "failed" };
    case "cancelled":
      return { text: "Cancelled", tone: "quiet" };
    case "other":
      return { text: runStatusLabel(state.status) || state.status, tone: "quiet" };
  }
}

/** The server's "needing your judgement" total, or 0 when not known. */
function needsYouOf(counts: ReadyCounts | null | undefined): number {
  const n = counts?.needs_you;
  return typeof n === "number" && Number.isFinite(n) && n > 0 ? n : 0;
}

/** Whether "Open CRS" may be offered: the latest review has finished
 *  (not waiting, running, failed or cancelled). */
export function hasFinishedReview(row: LandingRow): boolean {
  return row.latest !== null && (row.state.kind === "ready" || row.state.kind === "signed");
}

/** The landing's "Found by the review: ..." words are the inbox's own. */
export { foundLine };

/** The line beside a finished review's chip; nothing in any other state. */
export function countsLine(state: InboxState, counts: ReadyCounts | null): string {
  if (state.kind !== "ready") return "";
  return foundLine(counts);
}

/** L5: every run with its file name, newest started first. */
export interface RunListItem {
  run: ReviewRunSummary;
  filename: string;
  activityAt: string | null;
}

export function allRunsOf(documents: DocumentRecord[], runs: ReviewRunSummary[]): RunListItem[] {
  const names = new Map(documents.map((d) => [d.id, d.filename]));
  return runs
    .map((run) => ({
      run,
      filename: names.get(run.submittal_document_id) ?? run.submittal_filename ?? "(unnamed document)",
      activityAt: runActivityAt(run),
    }))
    .sort((a, b) => {
      const ta = time(a.run.created_at);
      const tb = time(b.run.created_at);
      if (ta !== tb) {
        if (ta === null) return 1;
        if (tb === null) return -1;
        return tb - ta;
      }
      return b.run.review_run_id.localeCompare(a.run.review_run_id);
    });
}

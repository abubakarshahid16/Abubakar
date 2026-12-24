/**
 * The general review's calls (order 14, piece C): the stored review of a paper as the results page draws it, its Excel file, and the
 * paper's history of reviews (piece D's route). Reads only; every file is the TEAM copy: there is no contractor copy and no sign-off.
 */
import type { GeneralMeasured } from "../components/review/general/MeasuredBadge";
import { BASE, failureOf, markSession, request, type Result } from "./core";

export interface GeneralLine {
  n: number;
  /** On a comment or a point to confirm: the numbers of the points inside it (absent on an older answer). */
  lines?: number[];
  field: string;
  page: number | null;
  label: string;
  shown_label: string;
  comment: string;
  quote: string;
  item_id: string;
  standard: string;
  /** The server's one wording for the rule book cell: the book, a listed contract paper, or "engineering knowledge, no held rule book". */
  rule_book?: string;
  /** The page cell: the page, or "no page (checklist item)". */
  page_words?: number | string;
  /** The source as shown (the two stored wordings for no held rule book read the same). */
  source_shown?: string;
  clause: string;
  /** The rule book the line rests on, when it is ONE book the reader may open (the server leaves it out otherwise). */
  book_document_id?: string | null;
  source: string;
  topic?: string;
  code_note?: string;
  quote_unverified?: boolean;
  /** What code compared, in words ("345 psig <= 22.2 barg: false"); empty when code compared nothing. */
  compared?: string;
  compare_kind?: string;
  /** The comment card (code-decided, from the server; absent on an older answer): how serious, a short title, and the parts of the card. */
  severity?: Severity;
  /** How the finding is known, shown beside its class ("Verified by code", ...); null or absent on a review signed before it. */
  basis?: string | null;
  title?: string;
  paper_says?: string;
  rule_says?: string;
  we_ask?: string;
  applies_to?: { page: number | null; field: string; quote: string; /** Every page the field stands on (one chip per field). */ pages?: number[]; /** Every member's quote with its own page. */ quotes?: { page: number | null; quote: string }[]; /** The valve tag or sheet in the field's last bracket. */ tag?: string; /** What the paper says there, "<field>: blank" for a blank value. */ value?: string }[];
  /** "compared by code", or the mark when it is an AI reading. */
  proven?: string;
  /** Set when the two readers of this comment differ: shown as a small tag, never part of the comment's text. */
  readers?: { first: string; second: string; reason: string } | null;
  /** The AI chose which two values of the paper to compare and code compared them: said as a small tag, never in the comment text. */
  paired?: boolean;
  /** Parts the paper answers that were cut out of the comment (team only): the page and the full text before the cut. */
  cut?: { page: number; pages?: number[]; before: string }[];
  /** The engineer's latest decision on this comment (append-only on the server); null when undecided. */
  decision?: CommentDecision | null;
  /** "company" when the COMPANY issued the paper: the ask is an internal contract gap (its own words say so), not "We ask" the contractor. */
  audience?: "company";
  /** One issue of a comment the review grouped: its group (the group's first line), its place in it and how many issues it holds. */
  issue_group?: { n: number; index: number; of: number };
  /** On a card that lists several fields (values left blank): the server's note shown beside its Edit box. */
  edit_note?: string;
  /** The team's notes on this row from the record of issues (one point raised on several lines, or a possible repeat of another row). */
  issue_flags?: string[];
  /** Code's checks on this row (team): the card shows only the ones it has words for (`CardFlags`). */
  flags?: string[];
}

export type DecisionState = "accept" | "edit" | "reject";
/** Which file of a general review: the team file, the contractor copy, or the client's seven-column comment sheet. */
export type SheetCopy = "team" | "contractor" | "crs";

/** The engineer's sign-off of the review (server's answer): not signed / signed / changed since the sign-off. */
export interface SignoffStatus {
  state: "not_signed" | "signed" | "changed";
  undecided: { part: "comment" | "confirmation"; n: number; title: string }[];
  undecided_count: number;
  /** The four configured review codes: the engineer chooses one, nothing is proposed by the machine. */
  codes: string[];
  can_sign: boolean;
  /** The admin capability ("super user"): only that reader signs, and fetches the contractor copy, until engineer accounts are named. */
  may_sign: boolean;
  may_sign_words: string | null;
  signed: { by: string; at: string; code: string; statement: string | null; copy_statement: string; rough_draft?: string | null } | null;
  /** False for a rough draft from the local model: each comment is decided one by one (no "Accept the rest"). */
  bulk_accept?: boolean;
  /** The server's sentence for a rough draft (why there is no "Accept the rest"); null otherwise. */
  rough_draft_words?: string | null;
  /** The server's sentence when the COMPANY issued the paper: no contractor copy is offered; null or absent otherwise. */
  no_contractor_copy?: string | null;
}

export interface SignoffRefusal { message: string; blockers: { part: string; n: number; title?: string; why?: string }[] }

export interface CommentDecision {
  state: DecisionState;
  words: string;
  text: string | null;
  reason: string | null;
  by: string;
  at: string;
  revisions: number;
  sentence?: string;
  /** The server's label when an edited text leaves out fields the card lists (a label, never a block). */
  warning?: string;
}

/** The classes of a comment, most severe first (decided by code on the server; a review signed before 2 Dec 2026 keeps the first
 *  three and "Please confirm"). */
export type Severity = "Must fix" | "Should fix" | "Check a value" | "Missing information" | "Clarification question" | "Recommendation" | "Please confirm";

/** One model or code call of the run, as the server recorded it. `usd` null: the cost of this call was not read. */
export interface GeneralCall {
  step: string;
  model: string;
  usd: number | null;
  seconds?: number | null;
  ok?: boolean;
  code?: string;
  /** "claude_mcp" for a call answered through the Claude app (subscription: no cost, no token count reported). */
  engine?: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
}

export interface GeneralCompleteness {
  ok: boolean;
  page: number;
  database: number;
  file_rows: number;
  sentence: string | null;
  /** All three counts are 0: nothing was compared, so it is not a pass (the server's own flag; 27 Nov 2026, R5). */
  nothing_to_compare?: boolean;
}

/** One part (a Schedule) of the contract package: what the review did with it. A page counts as read only if text came back for it. */
/** One other paper listed before the start and what the review did with it (absent on a run without the record). */
export interface GeneralListedPaper {
  name: string;
  title: string | null;
  /** "used" (given to the reviewer) or "listed, not used". */
  status: string;
  reason: string;
  pages_given: number | null;
  pages_held: number | null;
  /** Why these pages were given, and "The other N pages of <paper> were not read." (used papers; the name is hidden for a viewer who may not open it). */
  pages_how?: string;
  not_read?: string;
  /** Comments that cite it with a quote code found; absent when not used. */
  comments?: number | null;
  quotes_not_found?: number | null;
  /** Requests that carried it, and its characters in all of them (what was really sent). */
  requests?: number | null;
  chars_sent?: number | null;
}

export interface GeneralReference {
  part: string;
  title: string | null;
  status: string;
  reason: string;
  questions: number | null;
  settled: number | null;
  pages_read: number | null;
  pages_held: number | null;
  compared: number | null;
  differs: number | null;
}

/** What goes to the contractor (`aim_review_contractor.counts_of`): the same numbers and words as the team file and the client sheet. */
export interface IssuedCounts {
  points: number; in_file: number; not_issued: number; rows: number; comments: number; confirmations: number; waiting: number;
  /** "N points reviewed, M in the contractor's file, K not issued: ... R rows for the contractor: C comments and Q please-confirm questions." */
  sentence: string;
  /** "R rows for the contractor: C comments and Q please-confirm questions". */
  rows_words: string;
}

/** The lines that were one point raised more than once and are joined into one comment (absent when none is): counts only. */
export interface IssueJoins {
  lines: number; issues: number; words: string;
  /** Of those, the lines (and comments) the AI judged one point (step 4; absent when none). */
  ai_lines?: number; ai_issues?: number;
}

export interface GeneralReview {
  /** Present only when some comment joins several lines of one point. */
  issue_joins?: IssueJoins;
  paper_document_id: string;
  run_id: string;
  method: string;
  mark: string;
  status: "completed" | "stopped";
  stop_reason?: string | null;
  /** A stop caused by the Claude account itself (no credit, usage limit) in plain words, to be said at the TOP of the page. */
  stop_words?: string | null;
  identity: { kind: string | null; equipment_type: string | null; subject: string | null; equipment_words?: string;
    /** How the kind was settled ("decided by the review's AI, to be checked" / "confirmed by <who>") and, when the library's stored labels disagree, a small note. */
    kind_status?: string | null; library_labels_note?: string | null };
  /** Who the paper is for: a paper the COMPANY issued has no contractor. The words every sentence about "the vendor" or "the contractor" uses. */
  audience?: "contractor" | "company";
  audience_words?: { asked: string; for: string; rows: string };
  /** Checklist items the papers given do not answer (a label on a finished run), and the status line that says so. */
  items_not_judged?: number;
  /** The server's sentence for them, and for a call answered through the Claude app (cost and size words). */
  items_not_judged_words?: string | null;
  app_cost_words?: string;
  status_line?: string | null;
  counts: {
    points: number; comments: number; by_label: Record<string, number>; by_shown_label?: Record<string, number>; boundary: string;
    /** Comments whose points all only ask the vendor to confirm a stated value: counted apart, not sent (18 Nov 2026). */
    confirmations?: number;
    /** The points inside the comments for the contractor, and inside the confirmations: comment_lines + confirmation_lines = the points that qualified for the contractor. */
    comment_lines?: number;
    confirmation_lines?: number;
    /** The summary tiles: how many comments (and confirmations) of each severity. */
    by_severity?: Partial<Record<Severity, number>>;
    /** How many points code decided (Pass or Fail, compared by code), out of all points; null for a review with no points. */
    decided_by_code?: { count: number; of: number; sentence: string } | null;
    /** What goes to the contractor, the one count every file states (CRS output audit A9): rows = comments + please-confirm
     *  questions; absent on a review signed before it. */
    issued?: IssuedCounts;
  };
  comments: GeneralLine[];
  /** The confirmations not included (absent on an older answer). */
  confirmations?: GeneralLine[];
  /** Team only (the learner, switch off by default): comments an engineer rejected before on the same rule and kind of paper,
   *  not raised again, each with its note. Never sent. */
  rejected_before?: (GeneralLine & { rejected_before: { note: string; day: string; reason: string } })[];
  points: GeneralLine[];
  books: { id: string; title: string; why: string }[];
  books_not_readable?: number;
  /** The documents listed before the start (besides the paper) and how many the run used; null for a run with no stored list. */
  documents_listed?: { listed: number; used: number; gave?: number; sentence: string } | null;
  not_held: { name: string; why: string }[];
  /** Books the paper needs that the library holds and keeps out of reviews. `reason` (waiting for confirmation, or replaced) only for a
   *  reader who may open the book. Absent on an older answer. */
  books_kept_out?: { name: string; why: string; reason: string | null }[];
  /** Project document numbers and cut-off fragments the paper cites: not rule books, listed apart (absent on an older answer). */
  project_documents_cited?: { name: string; why: string; kind: "project_document" | "cut_off" | "described" | "form" | "material" }[];
  /** The parts of the contract package a contract review read (a Schedule), and what was done with each; absent for other papers. */
  references?: GeneralReference[];
  /** The other papers listed before the start (not rule books): how many were given to the reviewer, and each with its reason. */
  listed_papers?: { listed: number; used: number; cited: number; requests?: number; sentence: string; papers: GeneralListedPaper[] } | null;
  unlisted_books: { count: number; sentence: string | null };
  checklist: { key: string | null; items: number | null; always_items?: number; always_of?: number; reused: boolean | null; built_from: string | null };
  /** Piece G: the measured score of this paper's kind (found of 10 on planted test copies against the current target, 9; it was 7); null when no kind is named. */
  measured?: GeneralMeasured | null;
  /** The engine the run's own calls name; `local` true for a rough draft from the local model (absent on an older answer). */
  engine?: { local?: boolean; /** Which AI wrote each step, from the run's own calls (the server's sentence; absent on an older answer). */ written_by?: { sentence?: string | null; /** Each step and the AI that wrote it ("Claude (m) through the Claude app", "code"). */ steps?: { step: string; words: string }[] | null } | null } | null;
  cost: { usd: number | null; note?: string };
  /** A checking step whose answer was not applied to this sheet, in plain words (a failed AI step is shown in the run). */
  /** One row per step; a counted local set-aside, one row per cause (`count` set). */
  steps_not_applied?: { step: string; why: string; sentence: string; count?: number }[];
  /** Pages (or Word pictures) with no text and no picture reading: a page counts as read only when text or a reading came back. */
  pages_not_read?: { where: string; why: string; sentence: string }[];
  /** "all_read" only when the check ran and every page had text or a picture reading; "not_recorded" for an older review or a check that did not run. */
  pages_not_read_record?: "listed" | "all_read" | "not_recorded";
  /** Pages READ but with no point of this review on them (nothing on them was checked); null when every read page has a point. */
  pages_without_points?: { pages: number[]; sentence: string } | null;
  /** Every call of the run, in order: the "How this review was made" view groups them by step. */
  calls?: GeneralCall[];
  seconds?: number | null;
  created_at?: string | null;
  finished_at?: string | null;
  completeness: GeneralCompleteness;
  /** The engineer's sign-off state of this run (absent on an older answer). */
  signoff?: SignoffStatus;
  /** False when an earlier-engine review of the paper is newer: the page then draws the older sections. */
  is_latest?: boolean;
  /** rule 5: how many other reviews of this paper used rule books this person cannot open (absent when none). */
  other_reviews_not_shown?: string;
}

export interface HistoryRun {
  run_id: string;
  version: "general" | "earlier version";
  part: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  points: number | null;
  /** The newest run that FINISHED (server's own mark, at most one): a newer running, stopped or failed run is never "the latest". */
  latest?: boolean;
  files: { label: string; url: string }[];
  /** rule 5: this review used a rule book this person cannot open; only its frame is shown. */
  not_shown?: string;
}
export interface PaperHistory { paper_document_id: string; boundary: string; runs: HistoryRun[] }

/** The review audit (`aim_review_audit.audit`): what code can decide about one finished review. */
export type AuditStatus = "PASS" | "FAIL" | "WARN" | "CANNOT CHECK" | "INFO";
export interface AuditCheck { id: string; group: string; name: string; status: AuditStatus; words: string; evidence: Record<string, unknown> }
export interface ReviewAudit {
  run_id: string;
  counts: Record<AuditStatus, number>;
  checks: AuditCheck[];
  failing: { id: string; name: string; words: string }[];
  withheld: number;
  summary: string;
}

const isObject = (b: unknown): b is Record<string, unknown> => typeof b === "object" && b !== null;
const paper = (documentId: string) => `/reviews/papers/${encodeURIComponent(documentId)}`;

const JSON_HEADERS = { "Content-Type": "application/json" };

export const generalReview = {
  /** Accept every comment and confirmation that has no decision yet (each its own, append-only, decision). */
  acceptRest: (documentId: string, runId: string) =>
    request<{ run_id: string; accepted: number }>(`${paper(documentId)}/general/accept-rest`,
      { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ run_id: runId }) }, (b) => isObject(b) && typeof b.accepted === "number"),
  /** Sign the review off with the engineer's own choice of the review code. A 409 carries the reason and the comments in the way. */
  signOff: (documentId: string, body: { run_id: string; review_code: string; statement?: string }) =>
    request<{ run_id: string; signoff: SignoffStatus }>(`${paper(documentId)}/general/signoff`,
      { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) }, (b) => isObject(b) && isObject(b.signoff)),
  /** Accept, edit or reject ONE comment (or confirmation). Only a signed-in user who may read the paper; the answer is the comment's
   *  latest decision. Edit needs the engineer's text, reject a one-line reason (the server refuses otherwise, in its own words). */
  decide: (documentId: string, body: { run_id: string; comment: number; part: "comment" | "confirmation"; state: DecisionState; text?: string; reason?: string }) =>
    request<{ run_id: string; comment: number; part: string; decision: CommentDecision }>(
      `${paper(documentId)}/general/decision`,
      { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) },
      (b) => isObject(b) && isObject(b.decision),
    ),
  /** The standing review audit of one finished general review (read-only): each check PASS / FAIL / WARN / CANNOT CHECK / INFO. */
  audit: (runId: string) =>
    request<ReviewAudit>(`/reviews/runs/${encodeURIComponent(runId)}/audit`, undefined,
      (b) => isObject(b) && isObject(b.counts) && Array.isArray(b.checks) && Array.isArray(b.failing)),
  /** Which method the Review button runs now (piece E's route): "general" or "earlier". */
  method: () => request<{ method: "general" | "earlier" }>("/reviews/method", undefined, (b) => isObject(b) && typeof b.method === "string"),
  /** The paper's latest finished general review (or the one asked for). A 404 means: this paper has none. */
  get: (documentId: string, runId?: string) =>
    request<GeneralReview>(
      `${paper(documentId)}/general${runId ? `?run_id=${encodeURIComponent(runId)}` : ""}`,
      undefined,
      (b) => isObject(b) && Array.isArray(b.points) && Array.isArray(b.comments) && isObject(b.counts) && isObject(b.completeness),
    ),
  /** The paper's reviews, newest first, each marked "general" or "earlier version" (piece D's route). */
  history: (documentId: string) =>
    request<PaperHistory>(`${paper(documentId)}/history`, undefined, (b) => isObject(b) && Array.isArray(b.runs)),
  /** One file of a general review: the team file, the contractor copy, or "crs" the client's seven-column comment sheet. The server refuses
   *  it (409, with the sentence) unless page, database and rows agree. */
  sheet: async (documentId: string, runId?: string, copy: SheetCopy = "team", roughDraftOk = false): Promise<Result<{ blob: Blob; filename: string }>> => {
    let response: Response;
    try {
      const headers = new Headers();
      markSession(headers);
      response = await fetch(`${BASE}${paper(documentId)}/general/sheet?${runId ? `run_id=${encodeURIComponent(runId)}&` : ""}copy=${copy}${roughDraftOk ? "&rough_draft_ok=true" : ""}`, { headers });
    } catch (e) {
      return { ok: false, disconnected: true, error: { code: "internal", message: e instanceof Error ? e.message : "Network request failed." } };
    }
    if (!response.ok) return failureOf(response);
    const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "");
    try {
      return { ok: true, data: { blob: await response.blob(), filename: match?.[1] ?? "general-review.xlsx" } };
    } catch (e) {
      return { ok: false, disconnected: true, error: { code: "internal", message: e instanceof Error ? e.message : "The download was interrupted." } };
    }
  },
};

/** One cell of a sheet as the file holds it. */
export type SheetCell = string | number | boolean | null;

/** One tab of a CRS file: the lines above its table, the table's header and rows, and the columns the file hides when it opens. */
export interface SheetTab {
  name: string;
  lines: SheetCell[][];
  headers: SheetCell[];
  rows: SheetCell[][];
  hidden: number[];
}

/** A CRS file as the app shows it ("Open"): read back from the very bytes the download gives, so it is never a copy the download would
 *  refuse. `statement` is the first sheet's count sentence ("N points reviewed, N in this file"). */
export interface SheetView {
  filename: string;
  copy: SheetCopy;
  statement: string | null;
  sheets: SheetTab[];
}

const isSheetView = (b: unknown): boolean =>
  isObject(b) && typeof b.filename === "string" && Array.isArray(b.sheets)
  && b.sheets.every((s) => isObject(s) && typeof s.name === "string" && Array.isArray(s.lines) && Array.isArray(s.headers) && Array.isArray(s.rows));

/** The same file as `generalReview.sheet`, as rows for the screen. Same refusals: 409 with the sentence, 403, 404. */
export function sheetView(documentId: string, runId?: string, copy: SheetCopy = "team", roughDraftOk = false): Promise<Result<SheetView>> {
  const q = new URLSearchParams({ ...(runId ? { run_id: runId } : {}), copy, ...(roughDraftOk ? { rough_draft_ok: "true" } : {}) });
  return request<SheetView>(`${paper(documentId)}/general/sheet/view?${q}`, undefined, isSheetView);
}

/** Fetch the file and hand it to the browser. Returns the server's own sentence on a refusal, or null when handed over. */
export async function downloadGeneralSheet(documentId: string, runId?: string, copy: SheetCopy = "team", roughDraftOk = false): Promise<string | null> {
  return (await downloadGeneralSheetWithCode(documentId, runId, copy, roughDraftOk)).message;
}

/** The same, with the server's error code beside its sentence (`confirm_required` asks the reader's word first). */
export async function downloadGeneralSheetWithCode(
  documentId: string, runId?: string, copy: SheetCopy = "team", roughDraftOk = false,
): Promise<{ message: string | null; code: string | null }> {
  const result = await generalReview.sheet(documentId, runId, copy, roughDraftOk);
  if (!result.ok) return { message: result.error.message, code: result.error.code ?? null };
  const message = handOver(result.data);
  return { message, code: null };
}

function handOver(data: { blob: Blob; filename: string }): string | null {
  const url = URL.createObjectURL(data.blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = data.filename;
  link.click();
  URL.revokeObjectURL(url);
  // A browser may hold a download while its tab is in the background, and then nothing seems to happen (first-time user, 19 Nov): say it.
  if (typeof document !== "undefined" && document.visibilityState === "hidden") {
    return "This tab is in the background, so the browser may not have saved the file. Bring this tab to the front and press Download again.";
  }
  return null;
}

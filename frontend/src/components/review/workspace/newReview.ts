/**
 * OWNER: builder D. New review in three clicks, and "Review again".
 *
 * `startNewReview(file, onPhase)` runs, in this order, existing calls only:
 *   0. who may   - only an administrator may mark a document as one from a
 *      contractor, so a non-administrator is told so BEFORE anything is
 *      uploaded (the `isAdmin` option, else `auth.me()`).
 *   1. uploading - Uploader's XHR path (`uploadOne`), with its percent;
 *      disciplines are the uploader's own default when sign-in is on
 *      (`api.uploadDisciplines`), none when it is off.
 *   2. marking   - `markAsContractorSubmittal` (the one TODO ADAPTER). A file
 *      that is ALREADY in the library is never re-marked: its current role is
 *      read, and only one already marked as a contractor submittal goes on.
 *      Any other role (a standard, a contract document...) or a role that
 *      cannot be read stops here with nothing changed.
 *      A file already in the library as a contractor submittal is asked
 *      about first (`loadPriorDecision`: signed / final code / nothing
 *      changed), exactly as New review on a row; yes goes on
 *      (`continueNewReview`), Cancel starts nothing.
 *   3. waiting   - `api.document(id)` until the document is read in, with a
 *      time cap so the screen never waits forever.
 *   4. choosing  - the pre-start step (`StartReviewStep`): engine, the list of what will leave, then `POST /api/reviews/start`.
 *   then `watchRun(runId, filename)` so the finished notice can say so.
 *
 * Any step that fails stops there with plain words and NO review is started.
 * A refusal from the review API is put in plain words by `startRefusal`
 * (already running, administrators only, document not readable); any other
 * refusal is shown exactly as the API worded it.
 */
import { api, auth, classification, reviews as reviewsApi } from "../../../api/client";
import { hasAdminCapability } from "../../Shell";
import { uploadOne } from "../../uploadOne";
import { type RoleSuggestion, roleSuggestionOf, roleSuggestionSwitch, suggestionWords } from "../../../api/roleSuggestion";
import { ROLE_OPTIONS } from "../../classification/roleOptions";
import type { ApiError, ReviewRunSummary } from "../../../types/api";
import { groupRunsByDocument } from "../reviewFormat";
import type { NewReviewOutcome, NewReviewPhase } from "./contract";
import { priorDecisionWords } from "./priorDecisionWords";
import { watchGeneration } from "./reviewWatch";

/** How often the document is re-read while it is being read in. */
export const READ_IN_POLL_MS = 3_000;
/** The longest the screen waits for the document to be read in. */
export const READ_IN_CAP_MS = 10 * 60_000;

/** Document statuses that mean the text is in and a review can read it
 *  (the backend's own rule: `status IN ('ready','partially_searchable')`). */
const READ_IN = new Set(["ready", "partially_searchable"]);
/** Finished statuses that mean it will never be read in. */
const CANNOT_READ: Record<string, string> = {
  failed: "This document could not be read, so it cannot be reviewed.",
  no_searchable_content: "No text could be found in this document, so it cannot be reviewed.",
  stored_not_indexed: "This kind of file is kept but not read (for example a spreadsheet), so it cannot be reviewed.",
  stopped: "Reading of this document was stopped. Read it again from the Documents page, then review it.",
  split_into_parts: "This file held several documents and was split into them. Review each one from the list.",
};

export const NOT_ADMIN_MESSAGE =
  "Your file was uploaded, but only an administrator can mark it as a document from a contractor. "
  + "Ask an administrator to mark it, then start the review from the list. No review was started.";

/** Said BEFORE anything is uploaded, so a non-administrator never leaves an
 *  unmarked file behind. */
export const NOT_ADMIN_BEFORE_UPLOAD_MESSAGE =
  "Only an administrator can start a review from a new file. It must be marked as a contractor document first. "
  + "Ask an administrator to upload it. Nothing was uploaded and no review was started.";

export const ADMIN_UNKNOWN_MESSAGE =
  "Could not check whether you may start a new review, so nothing was uploaded. Try again in a moment.";

/** The role the submittal must already hold for a re-dropped file to go on. */
const SUBMITTAL_ROLE = "CONTRACTOR_SUBMITTAL";
const CONTRACT_ROLE = "CONTRACT_DOCUMENT";

/** A role in plain words, from the one list that names roles
 *  (`MetadataEditor.ROLE_OPTIONS`): "a company standard". */
function roleInPlainWords(role: string | null | undefined): string {
  if (!role) return "a document with no use chosen";
  const label = ROLE_OPTIONS.find((o) => o.value === role)?.label;
  if (!label) return `a document used as "${role}"`;
  // "Company standard" -> "company standard", but "CRS template" stays.
  const lowered = /^[A-Z][a-z]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label;
  return `${/^[aeiou]/i.test(lowered) ? "an" : "a"} ${lowered}`;
}

export function alreadyInLibraryMessage(role: string | null | undefined): string {
  return `This file is already in the library as ${roleInPlainWords(role)}. It was not changed and no review was started. `
    + "Open it on the Documents page if you want to review it.";
}

/** The bulk role write names a document it did not touch as `not_found`,
 *  which means "unknown OR you may not read it" (the same answer on purpose).
 *  Only an administrator gets that far, so it is never about being an admin. */
export const MARK_UNREADABLE_MESSAGE =
  "Your file was uploaded, but it was not marked as a contractor document. It was not found, or you cannot open it. "
  + "No review was started.";

export const UPLOADED_UNREADABLE_MESSAGE =
  "The uploaded document could not be found, or you cannot open it. No review was started.";

/* Refusals of a review start, in plain words. */
export const REVIEW_ADMIN_ONLY_MESSAGE = "Only an administrator can start a review.";
export const REVIEW_DOCUMENT_UNREADABLE_MESSAGE =
  "This document could not be found, or you cannot open it. No review was started.";
export const REVIEW_REFUSED_UNKNOWN_MESSAGE =
  "The review could not be started. Only an administrator can start one, and only of a document they may read.";
export const ALREADY_RUNNING_MESSAGE = "A review of this document is already running.";

/** Said when the signed-in person changed (signed out, or someone else
 *  signed in) while a new review was on its way: nothing more is sent. */
export const SIGNED_OUT_MESSAGE = "You signed out, so this new review was stopped. Nothing more was sent.";

/** Said when the person changed just after the server took the review: it
 *  was started, so it is never called "stopped"; it is not watched here. */
export const SIGNED_OUT_AFTER_START_MESSAGE =
  "You signed out after the review started. It keeps running: open it from the list when you sign in.";

/** True once the signed-in person differs from when the task began. */
type Changed = () => boolean;

function changedSince(): Changed {
  const generation = watchGeneration();
  return () => watchGeneration() !== generation;
}

export const ROLE_UNREADABLE_MESSAGE =
  "This file is already in the library, but what it is marked as could not be checked. It was not changed and no review was started. "
  + "Open it on the Documents page if you want to review it.";

/** Optional knobs: whether the caller is an administrator (when the screen
 *  already knows; otherwise it is asked), and for tests a fake clock and sleep. */
export interface NewReviewOptions {
  isAdmin?: boolean;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  pollMs?: number;
  capMs?: number;
}

const realSleep = (ms: number) => new Promise<void>((resolve) => { window.setTimeout(resolve, ms); });

async function uploadDisciplines(): Promise<{ ok: true; disciplines: string[] } | { ok: false; message: string }> {
  const r = await api.uploadDisciplines();
  if (!r.ok) return { ok: false, message: "Could not find out who the upload may be shared with, so nothing was uploaded." };
  if (!r.data.required) return { ok: true, disciplines: [] };
  if (r.data.default.length === 0) {
    return {
      ok: false,
      message: "Ask an administrator to add you to a discipline. Without one, nobody could see your file.",
    };
  }
  return { ok: true, disciplines: r.data.default };
}

/** Only an administrator may mark a document (the role write is admin
 *  only), so this is asked before the upload. Unknown means no. */
async function mayStartNewReview(options: NewReviewOptions): Promise<{ ok: true } | { ok: false; message: string }> {
  if (options.isAdmin === true) return { ok: true };
  if (options.isAdmin === false) return { ok: false, message: NOT_ADMIN_BEFORE_UPLOAD_MESSAGE };
  const r = await auth.me();
  if (!r.ok) return { ok: false, message: ADMIN_UNKNOWN_MESSAGE };
  return hasAdminCapability(r.data) ? { ok: true } : { ok: false, message: NOT_ADMIN_BEFORE_UPLOAD_MESSAGE };
}

/** A file already in the library is reviewed only if it is ALREADY a
 *  contractor submittal. Nothing is ever re-marked: dropping a standard here
 *  must not quietly take it out of the standards set. */
async function checkDuplicateRole(
  documentId: string,
): Promise<{ ok: true } | { ok: false; message: string; offerMark?: OfferMark }> {
  const r = await api.document(documentId);
  if (!r.ok) {
    if (!r.disconnected && r.error.code === "not_found") return { ok: false, message: UPLOADED_UNREADABLE_MESSAGE };
    return { ok: false, message: ROLE_UNREADABLE_MESSAGE };
  }
  const role = r.data.document_role;
  if (role === SUBMITTAL_ROLE) return { ok: true };
  // A contract document is never offered the one-click re-mark as a contractor submittal (order 14 lane E, R99, rule 1).
  if (role === CONTRACT_ROLE) return { ok: false, message: alreadyInLibraryMessage(role) };
  // The role WAS read and is not a contractor submittal: nothing is changed
  // here, but the screen may offer the administrator a confirmed re-mark
  // (`markAndReview`). Never automatic.
  return { ok: false, message: alreadyInLibraryMessage(role), offerMark: { documentId, role: role ?? null } };
}

/** v2.1 L10: a file already in the library under another role. The drop zone
 *  offers an administrator "Mark as contractor submittal and review" (one
 *  confirm); this names the document and the role it holds now. */
export interface OfferMark {
  documentId: string;
  role: string | null;
  /** Order 14 lane E (switch on): the suggested role of a new upload, shown before anything is marked. */
  suggestion?: RoleSuggestion;
}

/** v2.1: a dropped file that is already in the library as a contractor
 *  submittal is asked about first, by the same rule as "New review" on a
 *  row (`loadPriorDecision`): its latest review is signed, carries the
 *  engineer's final code, or nothing changed since. Nothing is started
 *  until the reader says yes (`continueNewReview`). */
export interface AskFirst {
  documentId: string;
  filename: string;
  prior: PriorDecision;
}

/** `startNewReview`'s answer: the contract's, plus the re-mark offer when a
 *  duplicate holds another role, or the ask-first question when a duplicate
 *  submittal's latest review is signed, coded or unchanged. */
export type StartNewReviewResult =
  | NewReviewOutcome
  | { ok: false; message: string; offerMark: OfferMark }
  | { ok: false; message: string; askFirst: AskFirst };

/** Said instead of the re-mark offer when the paper reads as a contract (order 14 lane E, R99). */
export const CONTRACT_NOT_MARKED_MESSAGE = "It is not marked as a document from a contractor from here and no review was started: "
  + "say what it is for on the Documents page.";

/** The suggestion says the paper is a contract: its suggested role, the role its contents read as, or its kind. */
export function readsAsContract(s: RoleSuggestion): boolean {
  return s.role === CONTRACT_ROLE || s.kind_says === CONTRACT_ROLE || s.kind === "contract";
}

/** The confirm question for the re-mark offer, in plain words. */
export function markOfferWords(offer: OfferMark): string {
  if (offer.suggestion) {
    return `${suggestionWords(offer.suggestion)} Confirm: mark it as a document from a contractor and start the review? `
      + "Or change what it is used as on the Documents page.";
  }
  return `This file is ${roleInPlainWords(offer.role)} in the library. Mark it as a document from a contractor and start the review? `
    + "It will then be treated as a contractor submittal everywhere, not as what it is marked as now.";
}

/** Said when reading a document in takes longer than READ_IN_CAP_MS. */
export const READ_IN_SLOW_MESSAGE = "The document is taking longer than usual to read, so no review was started yet. "
  + "Start it from the list once the document is ready.";

/** Waits until the document is read in, or says why it will not be.
 *  (Also used by the missing standards panel after an upload.) */
export async function waitUntilReadIn(
  documentId: string, options: NewReviewOptions, changed: Changed = () => false,
): Promise<{ ok: true } | { ok: false; message: string }> {
  const sleep = options.sleep ?? realSleep;
  const now = options.now ?? Date.now;
  const pollMs = options.pollMs ?? READ_IN_POLL_MS;
  const capMs = options.capMs ?? READ_IN_CAP_MS;
  const started = now();
  for (;;) {
    if (changed()) return { ok: false, message: SIGNED_OUT_MESSAGE };
    const r = await api.document(documentId);
    if (r.ok) {
      const status = r.data.status;
      if (READ_IN.has(status)) return { ok: true };
      const reason = CANNOT_READ[status];
      if (reason) return { ok: false, message: reason };
    } else if (!r.disconnected && r.error.code === "not_found") {
      return { ok: false, message: UPLOADED_UNREADABLE_MESSAGE };
    }
    // Still being read in, or a passing failure: try again until the cap.
    if (now() - started >= capMs) {
      return { ok: false, message: READ_IN_SLOW_MESSAGE };
    }
    await sleep(pollMs);
  }
}

export async function startNewReview(
  file: File,
  onPhase: (phase: NewReviewPhase) => void,
  options: NewReviewOptions = {},
): Promise<StartNewReviewResult> {
  const fail = (message: string): NewReviewOutcome => {
    onPhase({ kind: "error", message });
    return { ok: false, message };
  };

  // Who was signed in when this began; checked before every later call.
  const changed = changedSince();
  const may = await mayStartNewReview(options);
  if (!may.ok) return fail(may.message);
  if (changed()) return fail(SIGNED_OUT_MESSAGE);

  onPhase({ kind: "uploading", percent: 0 });
  const who = await uploadDisciplines();
  if (!who.ok) return fail(who.message);
  if (changed()) return fail(SIGNED_OUT_MESSAGE);
  const suggesting = (await roleSuggestionSwitch()).enabled;
  const progress = (percent: number, preparing?: boolean) => onPhase({ kind: "uploading", percent, preparing });
  const uploaded = suggesting
    ? await uploadOne(file, who.disciplines, progress, "review")
    : await uploadOne(file, who.disciplines, progress);
  if (uploaded.phase === "error") return fail(uploaded.message);
  if (uploaded.phase !== "done") return fail("The upload did not finish.");
  if (uploaded.awaitingGrant) {
    return fail("Your file was uploaded. An administrator must give access to it before it can be reviewed. No review was started.");
  }
  const documentId = uploaded.duplicateOf || uploaded.documentId || "";
  if (!documentId) return fail("The upload finished but the document could not be identified, so no review was started.");
  if (changed()) return fail(SIGNED_OUT_MESSAGE);

  if (uploaded.duplicateOf) {
    // Already in the library: read its role, never write one (so no
    // "Marking..." line either).
    const held = await checkDuplicateRole(documentId);
    if (changed()) return fail(SIGNED_OUT_MESSAGE);
    if (!held.ok) {
      fail(held.message);
      return held.offerMark ? { ok: false, message: held.message, offerMark: held.offerMark } : { ok: false, message: held.message };
    }
    // The same "asks first" rule as New review on a row: a signed, coded or
    // unchanged latest review is asked about before anything starts.
    const prior = await loadPriorDecision(documentId);
    if (changed()) return fail(SIGNED_OUT_MESSAGE);
    if (prior.kind !== "none") {
      onPhase({ kind: "idle" });
      const message = priorDecisionWords(prior);
      return { ok: false, message, askFirst: { documentId, filename: file.name, prior } };
    }
  } else if (suggesting) {
    // Order 14 lane E: the role is SUGGESTED, never set silently. Once the file is read in, its suggestion is shown and
    // the administrator confirms it (the existing "mark and review" step) or changes it on the Documents page.
    const read = await waitUntilReadIn(documentId, options, changed);
    if (!read.ok) return fail(read.message);
    const cls = await classification.ofDocument(documentId);
    if (changed()) return fail(SIGNED_OUT_MESSAGE);
    const suggestion = cls.ok ? roleSuggestionOf(cls.data.document_kind_evidence) : null;
    if (suggestion && readsAsContract(suggestion)) {
      // R99 (rule 1): a paper whose kind says contract is never offered the one-click "mark as a contractor submittal".
      const message = `${suggestionWords(suggestion)} ${CONTRACT_NOT_MARKED_MESSAGE}`;
      onPhase({ kind: "error", message });
      return { ok: false, message };
    }
    const offer: OfferMark = { documentId, role: null, suggestion: suggestion ?? { role: null, basis: "none" } };
    const message = markOfferWords(offer);
    onPhase({ kind: "error", message });
    return { ok: false, message, offerMark: offer };
  } else {
    onPhase({ kind: "marking" });
    const marked = await markAsContractorSubmittal(documentId);
    if (!marked.ok) return fail(marked.message);
    if (changed()) return fail(SIGNED_OUT_MESSAGE);
  }

  return readInThenChoose(documentId, file.name, onPhase, options, changed);
}

/** The reader said yes to the ask-first question for a dropped file already
 *  in the library: wait until read in, start and watch, as any new review. */
export async function continueNewReview(
  ask: AskFirst,
  onPhase: (phase: NewReviewPhase) => void,
  options: NewReviewOptions = {},
): Promise<NewReviewOutcome> {
  return readInThenChoose(ask.documentId, ask.filename, onPhase, options, changedSince());
}

/** Steps 3 and 4: wait until read in, start, watch. Shared by a new upload
 *  and by the confirmed re-mark of a duplicate (`markAndReview`). */
async function readInThenChoose(
  documentId: string,
  filename: string,
  onPhase: (phase: NewReviewPhase) => void,
  options: NewReviewOptions,
  changed: Changed,
): Promise<NewReviewOutcome> {
  const fail = (message: string): NewReviewOutcome => {
    onPhase({ kind: "error", message });
    return { ok: false, message };
  };
  onPhase({ kind: "waiting" });
  const readIn = await waitUntilReadIn(documentId, options, changed);
  if (!readIn.ok) return fail(readIn.message);
  if (changed()) return fail(SIGNED_OUT_MESSAGE);

  // THE ONE START: the paper is read in; the engine choice and the list of what will leave this Mac come NEXT, on the pre-start step
  // (`StartReviewStep`), not here. Nothing is started by an upload.
  onPhase({ kind: "ready" });
  return { ok: true, documentId, filename };
}

/**
 * v2.1 L10: the administrator CONFIRMED "Mark as contractor submittal and
 * review" for a file already in the library under another role. Reuses the
 * existing role write (`markAsContractorSubmittal` -> classification.setRoleBulk,
 * administrators only), then waits, starts and watches like a new upload.
 * Only ever called after that confirm; `startNewReview` itself never re-marks.
 */
export async function markAndReview(
  offer: OfferMark,
  filename: string,
  onPhase: (phase: NewReviewPhase) => void,
  options: NewReviewOptions = {},
): Promise<NewReviewOutcome> {
  const changed = changedSince();
  const may = await mayStartNewReview(options);
  if (!may.ok) {
    onPhase({ kind: "error", message: may.message });
    return { ok: false, message: may.message };
  }
  if (changed()) {
    onPhase({ kind: "error", message: SIGNED_OUT_MESSAGE });
    return { ok: false, message: SIGNED_OUT_MESSAGE };
  }
  onPhase({ kind: "marking" });
  const marked = await markAsContractorSubmittal(offer.documentId);
  if (!marked.ok) {
    onPhase({ kind: "error", message: marked.message });
    return { ok: false, message: marked.message };
  }
  return readInThenChoose(offer.documentId, filename, onPhase, options, changed);
}

/**
 * TODO ADAPTER (the one place to swap in a future endpoint): there is no
 * "upload as contractor submittal" endpoint. Today this uses
 * `classification.setRoleBulk`, which is ADMIN ONLY: a non-admin gets a 404
 * that says nothing about the document, so a 404 here means "you may not do
 * this". The bulk write answers 207 with the untouched documents named in
 * `failed` (unknown or not readable, never "not an admin": the admin gate
 * already let the caller in), so `ok` alone is not success. Called for a NEW
 * upload, or (v2.1 L10) for a file already in the library only after the
 * administrator confirmed the re-mark (`markAndReview`).
 */
export async function markAsContractorSubmittal(documentId: string): Promise<{ ok: true } | { ok: false; message: string }> {
  const r = await classification.setRoleBulk({ document_ids: [documentId], document_role: "CONTRACTOR_SUBMITTAL" });
  if (!r.ok) {
    if (r.disconnected) return { ok: false, message: r.error.message };
    if (r.error.code === "not_found") return { ok: false, message: NOT_ADMIN_MESSAGE };
    return { ok: false, message: `Your file was uploaded, but it could not be marked as a document from a contractor: ${r.error.message}` };
  }
  // 207: the write went through the admin gate, so the caller IS an
  // administrator; the document named in `failed` is unknown or unreadable.
  const failed = Array.isArray(r.data.failed) ? r.data.failed : [];
  if (failed.length > 0) {
    return { ok: false, message: MARK_UNREADABLE_MESSAGE };
  }
  return { ok: true };
}

/** A refused review start, in plain words.
 *
 * - Already running (409, "... already queued or running (<run id>)"): said
 *   plainly, with the running review's id when the API named it, so the
 *   screen can offer to open it. The raw id is never shown.
 * - 404 `not_found`: the route is administrators only AND answers 404 for a
 *   document the caller may not read, with the same words for both. Who the
 *   caller is (`auth.me`) tells the two apart; when that cannot be read,
 *   both reasons are said.
 * - Anything else: the API's own words.
 */
export async function startRefusal(
  r: { disconnected: boolean; error: ApiError },
): Promise<{ message: string; runningRunId: string | null }> {
  if (r.disconnected) return { message: r.error.message, runningRunId: null };
  const words = r.error.message ?? "";
  if (/already (?:queued or )?running/i.test(words)) {
    const id = /already (?:queued or )?running \(([^)\s]+)\)/i.exec(words)?.[1] ?? null;
    return { message: ALREADY_RUNNING_MESSAGE, runningRunId: id };
  }
  if (r.error.code === "not_found") {
    const who = await auth.me();
    if (!who.ok) return { message: REVIEW_REFUSED_UNKNOWN_MESSAGE, runningRunId: null };
    return {
      message: hasAdminCapability(who.data) ? REVIEW_DOCUMENT_UNREADABLE_MESSAGE : REVIEW_ADMIN_ONLY_MESSAGE,
      runningRunId: null,
    };
  }
  return { message: words, runningRunId: null };
}

/** What a new review would be started on top of: the document's newest
 *  review, if it is signed (`crs_issued_at`) or carries the engineer's final
 *  code. A new review is a new row, so that review stays as it is, but the
 *  reader is asked first. `unknown` when the runs could not be read. */
export type PriorDecision =
  | { kind: "none" }
  | { kind: "signed"; finalCode: string | null }
  | { kind: "final_code"; finalCode: string }
  /** v2.1 L2: the readiness check says nothing the last finished review
   *  used has changed, so a new one would most likely say the same. */
  | { kind: "nothing_changed" }
  | { kind: "unknown" };

export function priorDecisionOf(documentId: string, runs: ReviewRunSummary[]): PriorDecision {
  const latest = groupRunsByDocument(runs.filter((run) => run.submittal_document_id === documentId))[0]?.latest;
  if (!latest) return { kind: "none" };
  const finalCode = latest.engineer_final_code || null;
  if (latest.crs_issued_at) return { kind: "signed", finalCode };
  if (finalCode) return { kind: "final_code", finalCode };
  return { kind: "none" };
}

/** Reads the document's runs (`reviewsApi.reviewRuns(documentId)`) for
 *  `priorDecisionOf`, unless the caller already holds them (`runs`, the
 *  landing page's list: no extra request). Never throws; a failed runs read
 *  is `unknown`.
 *
 *  v2.1 L2: when the newest review is neither signed nor coded, the
 *  readiness check (`reviewsApi.readiness`) is asked whether anything
 *  changed since; `nothing_changed: true` asks first too. Readiness is only
 *  a hint (a new review never overwrites the old one), so a failed readiness
 *  read does not stop the start: it answers `none`. */
export async function loadPriorDecision(documentId: string, runs?: ReviewRunSummary[]): Promise<PriorDecision> {
  let known: ReviewRunSummary[];
  if (runs) {
    known = runs;
  } else {
    try {
      const r = await reviewsApi.reviewRuns(documentId);
      if (!r.ok) return { kind: "unknown" };
      known = r.data.runs;
    } catch {
      return { kind: "unknown" };
    }
  }
  const prior = priorDecisionOf(documentId, known);
  if (prior.kind !== "none") return prior;
  if (!known.some((run) => run.submittal_document_id === documentId)) return prior;
  try {
    const ready = await reviewsApi.readiness(documentId);
    if (ready.ok && ready.data.nothing_changed === true) return { kind: "nothing_changed" };
  } catch {
    // A hint only: see above.
  }
  return prior;
}

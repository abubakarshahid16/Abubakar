// Shared API types. Hand-written, source of truth for the UI, except the
// blocks re-exported from ./generated/, which are written from the backend's
// Pydantic models by scripts/gen_contract_types.py (order 119.1). Backend
// mirrors the hand-written ones in Pydantic models.

import type {
  ApprovalStatus, ComplianceStatus, ReviewCategory, ReviewDisposition, ReviewFinding, ReviewSeverity,
  ReviewStatus,
} from "./generated/review_findings";
import type { ReviewRunSummary } from "./generated/review_runs";

// ---------- documents ----------

/** Ingestion order: the keyword index is built BEFORE embedding, so a document
 *  answers questions from `partially_searchable` onward. Embedding then
 *  upgrades it from keyword-only to hybrid in the background. */
export type DocStatus =
  | "queued"
  | "extracting"
  | "chunking"
  | "indexing_keyword"
  | "partially_searchable"   // keyword search works, vectors still arriving
  | "ready"                  // keyword + vector both complete
  | "no_searchable_content"  // finished, but nothing is searchable - NOT ready
  // A workbook: stored and previewable, DELIBERATELY never indexed. Not a
  // failure and not a document that is still working - a CRS template is a
  // form to be filled, not corpus content, so nothing in it should ever come
  // back as the answer to an engineering question. Terminal.
  | "stored_not_indexed"
  // A person stopped the reading. The file stays stored and can be read again,
  // from where it stopped. Terminal until then, and not searchable.
  | "stopped"
  // WP008: a merged PDF split into its documents. Kept as the original, not
  // indexed: each part is its own document. Terminal.
  | "split_into_parts"
  | "failed";

/** The five roles a document can play in a submittal review.
 *
 *  NOT ACCESS CONTROL (CLAUDE.md rule 5): a role says what a document is FOR;
 *  the grant tables say who may read it. */
export type DocumentRole =
  | "CONTRACTOR_SUBMITTAL"
  | "COMPANY_STANDARD"
  | "CONTRACT_DOCUMENT"
  | "SPECIFICATION"
  | "SUPPORTING_DOCUMENT"
  | "CRS_TEMPLATE";

/** Where a DOCUMENT stands in the review workflow.
 *
 *  DERIVED from the latest review run, never stored. `not_reviewed` is a REAL
 *  ANSWER and not a null: "has this been reviewed" has a definite answer for
 *  every document, and it is no.
 *
 *  Mirrors `review_runs.status` on the backend - kept in sync with
 *  `backend/app/schemas.py`'s `DocumentReviewStatus`. `queued` and
 *  `cancelled` were missing here (2026-09-28): the backend sets both on a
 *  real run, and the mismatch broke `GET /api/documents` for every document,
 *  not just the one in that state, the moment any run reached either value.
 *
 *  Named apart from `ReviewStatus` (line 181) deliberately: that one is where
 *  a single FINDING stands in the guided-review workflow (`open`,
 *  `resolved`...). Two different questions about two different things, and
 *  collapsing them into one name is how a finding's state ends up rendered on
 *  a document card. */
export type DocumentReviewStatus =
  | "not_reviewed"
  | "pending"
  | "queued"
  | "running"
  | "cancelled"
  | "completed"
  | "failed"
  /** A general review that ended early (P8, 27 Nov 2026): never "Review complete". */
  | "stopped";

/** A document can answer questions in these states - never block on embedding. */
export const ANSWERABLE: DocStatus[] = ["partially_searchable", "ready"];

/** A doc is only browsable-as-complete when status === "ready". */
export const isReady = (d: DocumentRecord) => d.status === "ready";

export interface DocumentReading {
  /** null: not counted, never 0. */
  pages_total: number | null;
  pages_read: number | null;
  /** null: not counted, never 0. */
  pictures_total: number | null;
  pictures_read: number | null;
  /** "picture": per picture. "page": pages holding pictures, for a file read per page. */
  picture_unit: "picture" | "page";
  /** "part": reading parts of a Word file with no page marks, never pages. */
  page_unit: "page" | "part";
  page_source: "markers" | "partial" | "none" | null;
  word_saved_pages: number | null;
  /** Listed gaps in the body; headers and footers are not among them. */
  body_gaps: number;
  /** In headers and footers: inside `not_read_listed`, outside the pictures total. */
  furniture_pictures: number;
  not_read_listed: number;
  unaccounted: number;
  ready: boolean;
  fully_read: boolean;
  line: string;
}

export interface DocumentRecord {
  id: string;
  filename: string;          // the name SHOWN: a person's correction if one was made, else the automatic name
  /** the name a person chose to show; null = none chosen (WP011) */
  display_name?: string | null;
  /** the automatic name, never changed by a rename (WP011) */
  automatic_name?: string | null;
  sha256: string;
  size_bytes: number;
  page_count: number | null; // null until the manifest is read
  pages_done: number;
  /** chunks search can actually see (retrievable only) */
  chunk_count: number;
  /** every chunk row, including ones kept only for inspection */
  chunk_count_total: number;
  /** The disciplines this document is granted to - its CATEGORY, as the
   *  access model defines it (plan line 1010: discipline IS the grant). An
   *  empty list is meaningful and must render as such: the document is held by
   *  no discipline and only an administrator can read it - "general", in the
   *  owner's words. Never a placeholder for an empty list. Required, not
   *  optional, so a missing field is a contract error rather than a silent
   *  "uncategorised". */
  disciplines: string[];
  /** how many retrievable chunks have vectors so far */
  embedded_count: number;
  status: DocStatus;
  /** Pages with no usable extractable text - candidates for recognition.
   *  NOT the same as recognised_pages: some of these are simply blank. */
  needs_ocr_pages: number;
  /** Pages OCR actually read text from. A COUNT, never a badge: a 546-page
   *  document with 12 recognised pages must not be presented as "OCR'd".
   *  State the fraction - "12 of 546 pages read by OCR". */
  recognised_pages: number;
  /** "flow" for a Word document: no fixed pages, so its "pages" are reading
   *  units and a citation is the chunk's `locator` ("4.2 > para 3"). Absent or
   *  null for a PDF, which is cited by page. */
  pagination?: "flow" | null;
  /** What was read, with its denominator; absent with the switch off or before it was
   *  decided. `ready` with listed gaps is never fully read (`reading_state`). */
  reading?: DocumentReading;
  /** pages whose mathematics did not survive extraction; see the page image */
  equation_pages: number;
  error: ApiError | null;
  /** Pages search cannot see AT ALL - not a quiet count. The Documents screen
   *  said "3 excluded" for chunks and said nothing about a dropped page that
   *  held an entire clause. */
  pages_excluded?: number;
  pages_excluded_characters?: number;
  /** Excluded pages carrying numbered clause headings AND real prose. Should
   *  always be zero; if it is not, real content was almost certainly dropped.
   *  Render as an ALERT, never a count. */
  pages_excluded_with_clause_headings?: number;
  uploaded_at: string;       // ISO 8601
  indexed_at: string | null;
  /** This document's classification, carried on the LIST so the Documents
   *  page makes one request, not one per document. Same shape as
   *  `GET /documents/{id}/classification`. Absent on any other route. */
  classification?: DocumentClassification | null;
  /** ---------------------------------- AI submittal review, phase 2
   *  Every one of these is NULL on every document classified before this
   *  workflow existed - all 19 in the live corpus at the time of writing.
   *  NULL RENDERS AS NOTHING: never 0, never "Unknown", never a dash that
   *  reads like a recorded value. */
  document_role?: DocumentRole | null;
  document_number?: string | null;
  /** The human title, which is NOT the filename. Null means none recorded and
   *  the UI falls back to the filename rather than inventing one. */
  title?: string | null;
  revision?: string | null;
  equipment_type?: string | null;
  project?: string | null;
  /** The document id that replaced this one. Null means this one is current. */
  superseded_by?: string | null;
  /** rule 5: replaced by a document the caller cannot open; its id is left out. */
  superseded_by_unreadable?: boolean;
  /** Derived from the latest review run. Absent only from an older backend. */
  review_status?: DocumentReviewStatus;
  /** When the newest COMPLETE review finished (one that did not stop early); null when there is none. Derived. */
  last_complete_review_at?: string | null;
  /** WP008: on a merged PDF, its split into parts. Null on every other document. */
  split?: MergedSplit | null;
  /** WP008: on a part of a merged PDF, where it sits in the merged file: its page n is the merged file's
   *  page first_page + n - 1. Absent when the reader may not open the merged file. */
  part_of?: MergedPartOf | null;
}

export interface MergedSplit {
  method: "outline" | "footer";
  /** read in whole; a person may choose to split it */
  offer?: boolean;
  /** this reader may accept the offer: an administrator or the uploader */
  may_split?: boolean;
  /** parts the library already holds where a reader of this file may not read them */
  parts_held_other_access?: number;
  /** this reader may stop the split under way: an administrator or the person who accepted it */
  may_withdraw?: boolean;
  /** why the last split stopped; the file stayed one searchable document */
  error?: string | null;
  parts_total: number;
  parts_done: number;
  parts_added: number;
  parts_already_held: number;
  finished: boolean;
}

export interface MergedPartOf {
  parent_id: string;
  parent_filename: string;
  first_page: number;
  last_page: number;
  method: "outline" | "footer" | "gap";
  incomplete_note?: string | null;
}

// ---------- standards library (phase 3A) ----------

/** One clause of a standard, resolving to the chunk it was read from. */
export interface StandardClause {
  clause: string;
  /** Null for a top-level clause - a real answer, not a missing one. */
  parent_clause: string | null;
  depth: number;
  title: string | null;
  page: number;
  chunk_id: string;
}

/** What kind of thing a requirement states (phase 3B). Mirrors the backend's
 *  `schemas.RequirementType` exactly. Nothing is invented for text the parser
 *  did not understand: an obligation with no recognisable limit is a
 *  `statement`, never a `numeric_limit` carrying a null value. */
export type RequirementType = "numeric_limit" | "statement" | "table_value"
  | "applicability_trigger" | "relative_limit" | "table_row" | "definition"
  | "table_range" | "range_limit" | "nominal_value" | "cross_field_limit";

/** One carve-out of a requirement, as `requirements_3b.parse_exceptions`
 *  records it. `applies_to` is always written; the limit keys only when the
 *  exception states a limit of its own. Stored as JSON, so every key is read
 *  defensively - a malformed entry renders as nothing. */
export interface RequirementException {
  applies_to?: string | null;
  operator?: string | null;
  value?: number | null;
  unit?: string | null;
  raw_value?: string | null;
  raw_unit?: string | null;
}

/** One atomic requirement, with its resolving citation.
 *
 *  The phase-3B structured fields below are MACHINE-EXTRACTED from the quoted
 *  clause and stay a guess until `confirmed_by` is set. Half a numeric limit
 *  is worse than none: a row carrying `value: 90` with no operator reads as a
 *  limit and is not one - so every one of them is nullable and null renders
 *  as nothing. */
export interface StandardRequirement {
  id: string;
  standard_document_id: string;
  /** NULL when the parser could not identify one. NEVER guessed and never
   *  inherited from the preceding clause - an inherited number is a citation
   *  that resolves to the wrong place. Render it as "clause not identified". */
  clause: string | null;
  page: number | null;
  chunk_id: string | null;
  requirement_text: string;
  /** The verbatim span. Separate from requirement_text because 3B will
   *  normalise one and must not lose the other. */
  source_text: string | null;
  category: string | null;
  /** 'extracted' until a human confirms it: a guess stays labelled a guess. */
  extraction_method: string | null;
  /** A HEURISTIC, not a probability. It decides whether a row is presented as
   *  a requirement or as one awaiting verification, and nothing else. */
  confidence: number | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  needs_verification: boolean;
  // ------------------------------------------------------------ phase 3B
  /** Always present in the response (the backend defaults every one), and
   *  null on every row extracted before phase 3B. */
  requirement_type: RequirementType | null;
  /** What is being limited. From a table this is the column header the
   *  document wrote; from a sentence it is null rather than guessed. */
  field: string | null;
  /** "<=", ">=", "<", ">" as the backend writes them. Null when none. */
  operator: string | null;
  /** The NORMALISED number, or null. NULL WHEN THE UNIT IS UNKNOWN - never 0,
   *  which would read as a limit of zero. */
  value: number | null;
  /** The canonical unit, or null when the spelling is not recognised. */
  unit: string | null;
  /** Exactly as the document wrote it - still quotable when un-normalisable. */
  raw_value: string | null;
  raw_unit: string | null;
  /** ON `table_value` ROWS THIS IS THE TABLE'S ROW LABEL, NOT A CONDITION
   *  (see backend `conditions.py`). On every other type it is the
   *  circumstance the requirement holds under, parsed conservatively and null
   *  when unclear. */
  condition: string | null;
  /** Carve-outs with their own limits. Empty means none recorded. */
  exceptions: RequirementException[];
  discipline: string | null;
  /** The table row a `table_value` came from. */
  table_row: number | null;
  /** "column_header" when the unit was printed only in the table's column
   *  header. Null otherwise. */
  unit_from?: string | null;
  /** "text_quality" when the text looks garbled or mirrored. Show it as the
   *  reason the row awaits verification. Null renders as nothing. */
  needs_verification_reason?: string | null;
  /** Every page a repeated table cell was read from. */
  evidence_pages?: { page: number | null; chunk_id: string }[];
  /** False when the cited chunk is gone - re-extract. Shown rather than the
   *  row being silently dropped. */
  citation_resolves: boolean;
  created_at: string;
  updated_at: string;
}

/** GET /api/standards/search: which standards the words find, best match first (ids of rows the caller may read). `partial_match`: none
 *  has every word, these have all but one. `read_as`: mistyped words and the printed words they were read as.
 *  `also`: equal words looked for too ("painting", "coating"); an older server does not send it. */
export interface StandardSearch {
  ids: string[];
  partial_match: boolean;
  read_as: { typed: string; read: string }[];
  also?: { typed: string; read: string }[];
}

export interface StandardSummary {
  id: string;
  filename: string;
  status: DocStatus;
  page_count: number | null;
  uploaded_at: string;
  title: string | null;
  /** The title the cover page prints, where none is stored; shown, never stored. Absent on an older server. */
  shown_title?: string | null;
  document_number: string | null;
  revision: string | null;
  effective_date: string | null;
  /** What the standard's own cover page says. Evidence, never rewritten. */
  discipline: string | null;
  /** The canonical spelling, derived from `discipline`. A screen shows this
   *  and keeps the raw one in a tooltip WHEN THEY DIFFER; an unmapped value
   *  equals the raw one, so there is nothing to show. */
  discipline_canonical?: string | null;
  superseded_by: string | null;
  /** rule 5: replaced by a document the caller cannot open; its id is left out. */
  superseded_by_unreadable?: boolean;
  /** Excluded from SELECTION for new reviews, and still fully readable and
   *  citable. Two different questions. */
  superseded: boolean;
  /** 0 means NONE EXTRACTED. It never means "none required", and it never
   *  renders as readiness. */
  requirement_count: number;
  awaiting_verification: number;
  /** true while it waits for an administrator to confirm it. */
  held_for_confirmation?: boolean | null;
  /** What the paper itself is, in the Documents page's own words: a paper used as a standard can be a company procedure. */
  kind?: string | null;
  /** A drawing, or a form for one kind of equipment, of a set of standards; empty for a standard to read. */
  set_kind?: string | null;
}

export interface StandardExtraction {
  document_id: string;
  chunks_read: number;
  requirements: number;
  awaiting_verification: number;
}

/** One sheet of a read-only workbook preview. */
export interface WorkbookSheet {
  name: string;
  /** POPULATED ROWS ONLY, row-major. Ragged rows are normal - a sheet is not
   *  a rectangle. An empty cell is an empty string and renders as NOTHING,
   *  never as 0. */
  rows: string[][];
  /** The preview stopped short of this sheet's full extent. Stated rather
   *  than applied silently: a preview that quietly stops at row 500 lies
   *  about what the file holds. */
  truncated?: boolean;
}

export interface WorkbookPreview {
  sheets: WorkbookSheet[];
  truncated?: boolean;
}

export interface DocumentPage {
  items: DocumentRecord[];
  total_matching: number;
  limit: number;
  offset: number;
}

/** A large upload sent in parts (`POST /api/uploads`, owner order of 2 Dec 2026): which parts arrived, so
 *  the page continues after a dropped connection or a reload, and the upload's answer once it is finished. */
export interface UploadProgress {
  id: string;
  name: string;
  size: number;
  /** The size of every part but the last. */
  chunk_bytes: number;
  total_chunks: number;
  /** Part numbers stored, from 0. */
  received: number[];
  received_bytes: number;
  finished: boolean;
  result: UploadAccepted | null;
}

export interface UploadPartStored {
  part: number;
  already_had: boolean;
  received_count: number;
}

export interface UploadCancelled {
  cancelled: boolean;
}

/** `POST /api/documents/{id}/stop-reading` and `/read-again`. */
export interface ReadingControl {
  document_id: string;
  status: "stopped" | "stopping" | "extracting";
  message: string;
}

export interface UploadAccepted {
  /** ABSENT when the bytes duplicate a document this caller may not read
   *  (#79). `ingest` dedupes by sha256 and returns the EXISTING row, so
   *  returning it would disclose that document's filename, status and page
   *  count to someone with no grant for it - and suppressing `duplicate_of`
   *  alone would move the leak here rather than close it. Render the
   *  `awaiting_grant` message when this is missing; never a placeholder
   *  record. */
  document?: DocumentRecord;
  job_id: string;
  /** Set when sha256 already exists and no job started - and null when the
   *  caller may not read that document. The id is derived from the content
   *  hash, so stating it would confirm the content as well as the existence. */
  duplicate_of: string | null;
  /** The upload was accepted and there is nothing for this caller to see
   *  until an administrator grants it. About the CALLER's request, never
   *  about the corpus: it does not distinguish a duplicate from anything
   *  else, so it is not an existence oracle. */
  awaiting_grant?: boolean;
}

/** GET /api/documents/upload-disciplines (#609).
 *
 *  Who a new upload may be made visible to. An upload with an identity must
 *  name at least one of `choices` (sent as repeated `disciplines` form
 *  fields); the API refuses one with none, because a document no discipline
 *  can see is invisible in every engineer's review and chat. */
export interface UploadDisciplines {
  /** False only with authentication off, where every caller reads every
   *  document and no discipline is asked for. */
  required: boolean;
  /** An engineer's own disciplines; every discipline for an administrator. */
  choices: string[];
  /** The uploader's own disciplines: what the upload form starts with. */
  default: string[];
}

/** DELETE /api/documents/{id}
 *
 *  Typed because it was not. The conversation-delete response was a COPY of
 *  this shape with the field names left alone, so it returned a conversation
 *  TITLE under a key called `filename` - and a client reading it built a wrong
 *  model of what it had deleted. The mistake was invisible because a title
 *  looks exactly as plausible under that key as a filename does.
 *
 *  Both routes were `request<unknown>` on the client, which is why nothing
 *  caught it: there was no shape to drift FROM. */
export interface DeletedDocument {
  deleted: string;
  filename: string;
  rows_removed: Record<string, number>;
  files_removed: number;
}

/** DELETE /api/conversations/{id} - a conversation has a TITLE. */
export interface DeletedConversation {
  deleted: string;
  title: string;
  rows_removed: Record<string, number>;
  /** No files_removed: a conversation deletes no files, and a truthful-looking
   *  0 for something that never applies is how a field stops meaning
   *  anything. */
}

// ---------- engineering review workflow ----------

/** Order 133: the review finding, its scope decision and its unions. GENERATED from `backend/app/schemas.py` (order 133): edit the backend
 *  model, then run `python scripts/gen_contract_types.py`; CI fails on drift. */
export * from "./generated/review_findings";

/** One standard on a run's list, with the reason it is there, verbatim. */
/** One labelled line of the CRS header block, rows 3-7 of the sheet.
 *
 * The label travels with the value because the wording is the CLIENT's, down
 * to the double space in "CONTRACTOR  Transmittal No.:". A screen that
 * re-typed it would be showing its own words over their document.
 */
export interface CrsHeaderField {
  label: string;
  value: string;
}

/**
 * One comment row of the CRS, exactly as the workbook writes it.
 *
 * `contractor_response` and `final_resolution` are ALWAYS empty strings. They
 * belong to the contractor, and they are carried rather than omitted because
 * the sheet has seven columns whether or not anyone has answered yet.
 */
/** The contractor's per-comment response codes (industry CRS practice). */
export type CrsResponseCode =
  | "Accepted" | "Accepted with comment" | "Rejected" | "Clarification needed";

/** One numbered CRS comment after a status change or a recorded reply. */
export interface CrsComment {
  ref: string;
  seq: number;
  status: string;
  status_by?: string | null;
  status_at?: string | null;
  status_note?: string | null;
  /** null when the contractor's reply stated no code - never guessed. */
  response_code?: string | null;
  response_text?: string | null;
  response_by?: string | null;
  response_at?: string | null;
  response_source?: string | null;
}

export interface CrsCommentEvent {
  at: string;
  by?: string | null;
  /** "numbered", "response", "open" or "closed". */
  event: string;
  detail?: string | null;
}

export interface CrsCommentHistory {
  ref: string;
  events: CrsCommentEvent[];
}

/** What importing a returned CRS did. Every row with an Item No is in
 *  exactly one count. */
export interface CrsReplyImport {
  rows_read: number;
  updated: number;
  updated_without_code: number;
  no_response: number;
  not_a_crs_number: number;
  other_submittal: number;
  unknown_number: number;
  rows: { row: number; item: string; outcome: string }[];
}

export interface CrsPreviewRow {
  /** The permanent comment number "CRS-<submittal no>-001" once an engineer
   *  has made the comment theirs (never reused, kept across re-exports, re-runs
   *  and an unchanged resubmittal), else the row's position 1..N. */
  item_no: number | string;
  /** The permanent number alone; "" on an unnumbered row. */
  crs_ref?: string;
  /** What kind of row this is ("non_compliant", "needs_engineer_review",
   *  "carried_forward", ...). Never printed; read so the screen can mark a
   *  comment carried forward from an earlier review. */
  row_kind?: string;
  /** The digest reference, e.g. "RF-4A2C1B". Printed as the first line of
   *  `comment` ONLY on an unnumbered row; a numbered row's item_no is the one
   *  ID a contractor quotes back. */
  row_ref: string;
  document_name: string;
  page_section: string;
  comment: string;
  comment_by: string;
  contractor_response: string;
  /** The COMPANY's column (only the reviewer closes a comment): "Open" or
   *  "Closed" on a numbered comment, "" on an unnumbered draft. */
  final_resolution: string;
  /** CRS quick wins: the standard and clause the comment rests on, in the
   *  "Standard Reference" column after the client's seven. */
  standard_reference?: string;
  /** #725 F7: worst severity of the grouped findings (critical, major, minor, observation).
   *  Order 139 part 2: the "Priority" column replaced it in the printed sheet;
   *  it stays on the row and is no longer printed. */
  severity?: string;
  /** Order 139 part 2: the row's rank (1 out of limit, 2 missing value, 3
   *  engineer to check, 4 engineer's comment, 5 carried forward). Null or
   *  absent from a caller that sent no rank. */
  priority?: number | null;
  /** Order 139 part 2: the rank's word as this copy prints it in the
   *  "Priority" column; "" when no rank is sent (never a guess). */
  priority_label?: string;
  status?: string;
  rank_word?: string;
  /** Order 139 part 2: the row reached the sheet with no comment text; the
   *  internal copy prints a sentence saying so in COMPANY Comments. */
  comment_missing?: boolean;
  /** Owner order 2f: an unconfirmed AI engineering check item's text, shown
   *  in the "AI Review Comments" column of the internal copy only. */
  ai_review_comment?: string;
  /** R30: the chain behind the row (value and page read, clause, result,
   *  why), in the "Reasoning (internal)" column of the internal copy only;
   *  always "" in the issue copy. */
  reasoning?: string;
  /** rule_trust (#947): who stands behind the rule the comment rests on, in
   *  words; "" on an unlabelled row and always in the issue copy. */
  rule_trust?: string;
}

/**
 * The Comment Resolution Sheet as a browser can render it.
 *
 * THE SAME CONTENT AS THE .xlsx, FROM THE SAME BUILDER. The preview route and
 * the download compose through one function on the server, so what an
 * engineer reads on screen is what the client receives - a preview that could
 * disagree with the delivered file would be worse than no preview at all.
 */
/** Owner order 2f: one of the engineer's internal notes - never a contractor comment. */
export interface CrsReviewNote {
  note: string;
  standard: string;
  count: number | null;
  detail: string;
}

/** Owner order section 3: what a review of a submittal can use, before it
 *  is run. Every count is about this caller's documents. */
export interface ReviewReadiness {
  submittal_document_id: string;
  pages_total: number | null;
  /** #1017: null when the page ledger is not one to count on (`ledger_state`). */
  pages_read: number | null;
  /** Order 165: pages read with no checklist field found; not in `pages_read`. */
  pages_read_no_field?: number[];
  unread_pages: number[];
  /** #1017: current / missing / stale / not_as_submittal. A read never rebuilds
   *  the ledger; `ledger_note` says what does when it is not current. */
  ledger_state?: "current" | "missing" | "stale" | "not_as_submittal";
  ledger_note?: string | null;
  /** Keyed by page number (a string - a JSON object key always is): why that
   *  page did not read into fields. Present for every page in `unread_pages`;
   *  absent only for a page the ledger never wrote a reason for. */
  unread_page_reasons: Record<string, string>;
  standards_cited: number;
  standards_held: string[];
  standards_missing: string[];
  last_run_id: string | null;
  /** True only when a completed run exists and nothing it used changed. */
  nothing_changed: boolean;
  changes: string[];
}

/** Whether the vision reader (Claude, page images) can be used right now.
 *  A closed state and fixed plain words - never a key, a document or an
 *  exception message. Mirrors schemas.VisionReaderStatus. */
export type VisionReaderState =
  | "READY" | "GEOMETRY_OFF" | "PROVIDER_OFF" | "EGRESS_OFF" | "KEY_MISSING"
  | "BUDGET_REACHED" | "KEY_INVALID" | "RATE_LIMITED" | "NETWORK_BLOCKED"
  | "HOST_REFUSED" | "UNEXPECTED";

export interface VisionReaderStatus {
  state: VisionReaderState;
  ready: boolean;
  reason: string;
  fix: string;
  detail: string | null;
  checked_at: string;
}

/** #791: one step of a review run, as stored when the run finished
 *  (`GET /api/reviews/runs/{id}/trace`). */
export interface ReviewTraceStep {
  /** READ, CLEAN, EQUIPMENT, STANDARDS, CHECKLIST, RULES, DECIDE, COVERAGE, CRS, CODE. */
  step: string;
  summary: string;
  /** "ok", "warning" (something looks wrong) or "failed" (could not be built). */
  status: "ok" | "warning" | "failed" | string;
  warning: string | null;
  counts: Record<string, number | null>;
  /** One line per value, item or row - internal, carries document values. */
  items: string[];
  /** When the step's phase of the review job started and how long it took. */
  timing: { started_at: string; seconds: number } | null;
}

/** #791 parts 1-3: a review run step by step, and its AI use. */
export interface ReviewTrace {
  review_run_id: string;
  document: string | null;
  steps: ReviewTraceStep[];
  /** Per AI step, its own stored status ("plain", "model", counts). */
  ai: Record<string, { plain?: string; model?: string | null; [key: string]: unknown }>;
  /** "stored when the review finished", or built now under the caller's access. */
  source: string;
  stored_at?: string | null;
}

export interface CrsPreview {
  title: string;
  subtitle: string;
  header: CrsHeaderField[];
  columns: string[];
  rows: CrsPreviewRow[];
  /** Empty when the run has no recommendation - rendered as nothing, never
   *  as a placeholder code. */
  recommended_code: string;
  recommended_code_reason: string;
  /** B10: "Decided by the reviewing engineer." or the not-yet-decided notice; "" when no code. */
  recommended_code_status?: string;
  /** #633: set when part of the review could not be checked; the sheet must
   *  never look complete. "" / absent when nothing is known to be unchecked. */
  incomplete_notice?: string;
  /** One short line on a decided version 2 rule, on both copies; empty when none decided. */
  rulebook_v2_note?: string;
  unchecked_parts?: string[];
  recommended_code_label: string;
  /** "internal" (with "AI Review Comments") or "issue" (to the contractor). */
  crs_copy?: "internal" | "issue";
  /** 2f: the "Review notes" sheet; empty in the contractor's copy. */
  review_notes?: CrsReviewNote[];
  /** Order 139 part 2: rows left off this copy because they had no comment
   *  text (issue copy only; 0 when none). */
  rows_withheld_no_text?: number;
  /** #1503 (CRS_EXPORT_QUALITY_STRICT_ENABLED, internal copy): what the file's
   *  Internal sheet says. Empty otherwise. */
  internal_preview?: {
    rows?: { item_no: number | string; row_ref: string; reasoning: string; rule_trust: string }[];
    considered?: { standard: string; status: string; method: string; reason: string }[];
  };
}

/** Order 133: a run's standards list (`GET /api/reviews/runs/{id}/standards`). GENERATED from `backend/app/schemas.py` (order 133): edit the backend
 *  model, then run `python scripts/gen_contract_types.py`; CI fails on drift. */
export * from "./generated/run_standards";

/** Order 95 piece 1 (#1111): `GET /api/reviews/runs/{id}/summary`, the run as
 *  the CRS-first Sheet shows it. GENERATED from `backend/app/api/run_summary.py`
 *  (order 119.1): edit the backend model, then run
 *  `python scripts/gen_contract_types.py`; CI fails on drift. */
export * from "./generated/run_summary";

/** Order 133: a review run as the runs list shows it, its job and its AI
 *  numbers. GENERATED from `backend/app/schemas.py` and
 *  `backend/app/api/run_summary.py` (`ReviewRunList`): edit the backend model,
 *  then run `python scripts/gen_contract_types.py`; CI fails on drift. The
 *  backend keeps the fields below as `dict`; the screen's shapes for them are
 *  these named types (`Module.ts_types` in the generator). */
export * from "./generated/review_runs";

/** `ReviewRunSummary.by_status`: status to count, out of `findings_total`. */
export type StatusCounts = Partial<Record<ComplianceStatus, number>>;

/** `ReviewRunSummary.completeness`. */
export interface ReviewRunCompleteness {
  fields_read?: number;
  fields_estimated?: number;
  pages?: number;
  extraction_coverage?: number | null;
  completeness?: number | null;
  sufficient?: boolean;
}

/** `ReviewRunSummary.standards_change` (2e). */
export interface StandardsChange { previous_run_id: string; added: string[]; removed: string[] }

/** `ReviewRunSummary.clause_coverage` (PF4, #884). */
export interface RunClauseCoverageSummary {
  applicable: number; counts: Record<string, number>; checked_share: number | null;
  adds_up: boolean; line: string;
}

/** `ReviewRunSummary.coverage_pair` (plan change 6 B): risk and coverage from the one
 *  function; null with ONE_CHECKED_DEFINITION_ENABLED off. The words are the server's. */
export interface RunCoveragePair {
  line: string; checklist_line: string; boundary: string;
  decided: number; applicable: number | null; unknown: number | null;
}

/** `ReviewRunSummary.applicability` (#453). */
export interface RunApplicability {
  submittal_equipment: string[]; equipment_source: string | null;
  checked_general: number; checked_matching: number;
  kept_equipment_unknown: number; not_applied: number;
  /** Order 142: why the equipment type is unsure (the engineer confirms it), or null. */
  equipment_unsure?: string | null;
}

/** `ReviewRunSummary.ai_check_status` (2026-09-27). */
export interface AiCheckStatus {
  ran: boolean;
  complete: boolean;
  calls_made: number;
  requested_items: number;
  proposed_items: number;
  kept_items: number;
  rejected: Record<string, number>;
  reason: string | null;
  cost_usd: number | null;
  plain: string;
}

/** #645: a check the AI proposed for a clause sentence and code verified,
 *  waiting for the engineer. Never used for a verdict until accepted. */
export interface ClauseCheckDraft {
  id: string;
  requirement_id: string;
  standard_document_id: string;
  clause: string | null;
  page: number | null;
  source_text: string | null;
  field: string;
  operator: string | null;
  value: string;
  unit: string | null;
  condition: string | null;
  quote: string;
  model: string | null;
  status: "draft" | "accepted" | "rejected" | "replaced";
  decided_at: string | null;
  new_requirement_id: string | null;
}

/** Order 133: the CRS issue gate and its decisions. GENERATED from `backend/app/schemas.py` (order 133): edit the backend
 *  model, then run `python scripts/gen_contract_types.py`; CI fails on drift. */
export * from "./generated/crs_issue";

/** PF5 (#885): one contractor copy exactly as issued (backend
 *  schemas.CrsIssuedCopy). Read only. */
export interface CrsIssuedCopy {
  id: string;
  review_run_id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  issued_by: string;
  issued_at: string;
}

/** PF5 (#885): a run's issued copies, newest first. */
export interface CrsIssuedCopyList {
  copies: CrsIssuedCopy[];
}

/** PF4 (#884): a run's applicable rules, each in exactly one state. */
export interface ClauseCoverage {
  review_run_id: string;
  recorded: boolean;
  note: string | null;
  applicable: number | null;
  counts: Record<string, number> | null;
  checked_share: number | null;
  adds_up: boolean | null;
  line: string;
  rows: {
    requirement_id: string; state: string; reason_code: string; reason: string;
    note: string | null; standard_document_id: string | null; clause: string | null;
  }[];
}

export interface ClauseCheckDecisionResult {
  id: string;
  decision: string;
  status: string;
  new_requirement_id: string | null;
}

/** #785: one side of a finding in the side-by-side view, as the server
 *  resolved it. `box` names what is boxed (quote, value_position,
 *  source_line, value_once, label, clause_text, clause_heading) or null;
 *  `reason` says why the side cannot be shown. */
export interface EvidenceSide {
  document_id: string | null;
  filename: string | null;
  page: number | null;
  box: string | null;
  reason: string | null;
}

/** #505: an evidence side plus how well its SCANNED page was read; `scan` is
 *  null for a page with a text layer. */
export interface EvidenceSideScanned extends EvidenceSide {
  scan: ScanQuality | null;
}

/** #505: the recogniser's own confidence for a scanned page, grouped (clear,
 *  mixed, poor) or named (not_checked, not_yet_read, could_not_read). Never a
 *  measured accuracy; `low_conf_boxes` is out of `box_count`. */
export interface ScanQuality {
  tier: string;
  words: string;
  mean_conf: number | null;
  low_conf_boxes: number | null;
  box_count: number | null;
}

/** #785: `GET /api/reviews/findings/{id}/evidence`. */
export interface FindingEvidence {
  finding_id: string;
  submittal: EvidenceSideScanned;
  standard: EvidenceSideScanned;
}

/** Which pages of a submittal were read into fields, and why the rest were
 *  not (master order B3). `pages_total` null = no page accounted for. */
export interface PageCoverage {
  pages_total: number | null;
  fact_pages: number[];
  pages_not_read_into_fields: number[];
  /** Page number (as a string key) to the recorded or derived reason. */
  not_read_reasons: Record<string, string | null>;
  facts_source?: string | null;
  /** The ledger's per-state page counts (`page_ledger.coverage`): OCR state
   *  (`done`, `pending`, `failed`, `not_required`), native text state and
   *  facts state. Absent on a run stored before the ledger kept them. */
  ocr?: Record<string, number>;
  /** The ledger's per-state search-index counts (`index_status`). */
  index?: Record<string, number>;
  native?: Record<string, number>;
  facts?: Record<string, number>;
  pages_read_only_by_page_reader?: number[];
  /** Order 165: pages the code readers and the AI reader both read and found no
   *  checklist field on - read, but not in `fact_pages` (pages fields were read
   *  from). Absent on a run stored before this. */
  pages_read_no_field?: number[];
  /** #1473/#1550: present only on a run stored with PAGE_READ_BY_READING_ENABLED.
   *  "Not read" then means no reading came back for the page - the meaning the
   *  CRS footer and the issue gate count; `pages_not_read_into_fields` is then
   *  the pages no datasheet field was taken from, never called "not read". */
  pages_read?: number[];
  pages_not_read?: number[];
  pages_not_read_why?: Record<string, string>;
  /** PF3 (#883): the pages the configured AI reader did not read, and why. */
  pages_ai_not_read?: number[];
  ai_not_read_reasons?: Record<string, string>;
  reading?: {
    status: string; pages_total: number | null; incomplete_pages: number[];
    reasons: Record<string, boolean>; failed_pages?: Record<string, string>; notes?: string[];
  } | null;
  /** An AI review whose page record was copied from an earlier review of the same paper: that review and when it was made. Absent when this run's own record stands. */
  carried_from_run?: string | null;
  carried_from_at?: string | null;
}

/** The four DEFAULT codes of master plan section 15. The labels a run offers
 *  come from `ReviewRunSummary.review_codes` (configured server-side); these
 *  are the fallback when a response carries none. */
export const REVIEW_CODES = [
  "Approved",
  "Approved with Comments",
  "Rejected / Revise and Resubmit",
  "Manual Review Required",
] as const;

export interface ReviewDashboard {
  submittals_total: number;
  submittals_awaiting_review: number;
  standards_available: number;
  standards_referenced_total: number;
  standards_referenced_missing: number;
  reviews_running: number;
  reviews_awaiting_decision: number;
  /** The papers counted there, newest review first. A server from before 24 Dec 2026 does not send it. */
  awaiting_document_ids?: string[];
  /** Papers whose newest review is a general review an engineer has signed off (done; not in `reviews_awaiting_decision`). */
  reviews_signed?: number;
  reviews_total: number;
  /** Papers that have a review: the denominator of the review cards (latest review of each paper). */
  papers_with_a_review?: number;
  earlier_runs_not_counted?: number;
  needs_attention: number;
  needs_attention_reasons: Record<string, number>;
  recent: ReviewRunSummary[];
}

export interface PairRejection {
  requirement_key: string;
  fact_key: string;
  requirement_id: string | null;
  fact_id: string | null;
  rejected_by: string | null;
  rejected_at: string;
  reason: string | null;
}

export interface ReviewFindingEvent {
  id: string;
  finding_id: string;
  event_type: "created" | "updated";
  changes: Record<string, unknown>;
  actor_user_id: string | null;
  created_at: string;
}

export interface ReviewTemplate {
  id: string;
  name: string;
  version: string;
  description: string;
  discipline: string | null;
  deliverable_type: string | null;
  governing_sources: string[];
  categories: string[];
  severity_levels: string[];
  approval_terms: string[];
  required_sections: string[];
  active: boolean;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReviewFindingCreate {
  document_id: string;
  baseline_document_id?: string | null;
  template_id?: string | null;
  discipline?: string | null;
  confidence?: "low" | "medium" | null;
  category: ReviewCategory;
  severity: ReviewSeverity;
  requirement: string;
  finding: string;
  required_action: string;
  governing_sources?: string[];
  unresolved_evidence?: string[];
  response_text?: string | null;
  /** B10: a finding is created unreviewed; disposition is an engineer's later act. */
  disposition?: null;
  citation_ids?: string[];
  owner_user_id?: string | null;
  due_date?: string | null;
  status?: ReviewStatus;
  approval_status?: "pending";
  escalation_level?: number;
}

export interface ReviewFindingUpdate {
  owner_user_id?: string | null;
  due_date?: string | null;
  severity?: ReviewSeverity;
  required_action?: string;
  response_text?: string | null;
  disposition?: ReviewDisposition | null;
  status?: ReviewStatus;
  approval_status?: ApprovalStatus;
  escalation_level?: number;
  /** Owner order section 3: Edit. Saving it confirms the comment. */
  engineer_comment?: string;
  /** B10: no approved_by / approved_at - the server records the caller. */
  /** #962: why a finding of a run is rejected (approval_status "rejected"); kept with the decision. */
  reason?: string;
  reason_code?: string;
}

export type DeliverableStatus = "planned" | "in_progress" | "submitted" | "under_review" | "approved" | "rejected" | "superseded";
export interface Deliverable {
  id: string;
  wbs_code: string;
  parent_id: string | null;
  title: string;
  deliverable_type: string;
  revision: string;
  status: DeliverableStatus;
  document_id: string | null;
  owner_user_id: string | null;
  planned_date: string | null;
  due_date: string | null;
  submitted_at: string | null;
  approved_at: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  /** The last accept / reject decision, while the status still says so: when, by whom (a name) and why. */
  decision?: "accepted" | "rejected" | null;
  decided_at?: string | null;
  decided_by_name?: string | null;
  decision_reason?: string | null;
}
export type StakeholderRole = "owner" | "reviewer" | "approver" | "informed";
export interface DeliverableStakeholder {
  deliverable_id: string;
  user_id: string;
  role: StakeholderRole;
  email: string;
  display_name: string | null;
}
export interface DeliverableStakeholderAssignment { user_id: string; role: StakeholderRole; }
export interface WbsWorkspace { node: Deliverable; children: Deliverable[]; documents: { id: string }[]; reviews: ReviewFinding[]; escalations: DeliverableAlert[]; }
export interface DeliverableCreate {
  wbs_code: string;
  parent_id?: string | null;
  title: string;
  deliverable_type: string;
  revision?: string;
  status?: DeliverableStatus;
  document_id?: string | null;
  owner_user_id?: string | null;
  planned_date?: string | null;
  due_date?: string | null;
  submitted_at?: string | null;
  approved_at?: string | null;
}
export type DeliverableUpdate = Partial<DeliverableCreate>;

export interface DeliverableAlert {
  deliverable_id: string;
  wbs_code: string;
  title: string;
  due_date: string;
  days_overdue: number;
  escalation_level: number;
  severity: "minor" | "major" | "critical";
}
export interface ManagementSummary {
  deliverables_total: number;
  deliverables_by_status: Record<string, number>;
  review_findings_total: number;
  /** Whose findings the figures count, in words. */
  findings_boundary?: string;
  findings_by_severity: Record<string, number>;
  findings_by_status: Record<string, number>;
  escalated_findings: number;
  overdue_alerts: number;
  alerts: DeliverableAlert[];
}
export interface EscalationRule {
  level: number;
  trigger_days: number;
  recipient_role: string;
  action: string;
  enabled: boolean;
}

export type ComparisonType = "baseline_vs_submittal" | "requirements_vs_submittal" | "revision_delta" | "discipline_coordination";
export interface ReviewBaselineRule { id: string; submittal_doc_type: string | null; submittal_discipline: string | null; baseline_doc_type: string; baseline_discipline: string | null; priority: number; active: boolean; created_at: string; }
export interface BaselineSelection { document_id: string; rule_id: string | null; automatic: boolean; }
export interface ExpectedDeliverable { id: string; wbs_code: string; deliverable_type: string; title: string; required: boolean; deliverable_id: string | null; status: DeliverableStatus | null; state: "registered" | "missing"; origin: "manual" | "inferred"; source_document_id?: string | null; source_name?: string | null; source_page?: number | null; source_title?: string | null;
  /** The sentence of the paper that asks for it; null when it is not known. */
  asks?: string | null; }
export type RiskType = "schedule" | "review" | "dependency" | "compliance";
export interface Risk { id: string; risk_type: RiskType; title: string; description: string; severity: string; status: string; deliverable_id: string | null; document_id: string | null; owner_user_id: string | null; due_date: string | null; source_finding_id: string | null; created_at: string; updated_at: string; finding_count?: number; }
// One page of the register and the total it is a page of (order 88a).
export interface RiskPage { risks: Risk[]; total: number; limit: number; offset: number; }
export interface StructuredSearchResult { id: string; kind: "deliverable" | "finding" | "risk" | "stakeholder"; label: string; wbs_code: string | null; document_id: string | null; }
export interface ReviewTraceability { finding: ReviewFinding; document: { id: string; filename: string }; baseline: { filename: string } | null; citations: string[]; events: ReviewFindingEvent[]; deliverables: Deliverable[]; owner: { user_id: string; email: string; display_name: string | null } | null; action: string; }

// ---------- jobs ----------

export type JobStage = "extract" | "chunk" | "embed" | "index";
export type JobState = "running" | "paused" | "done" | "failed";

export interface JobRecord {
  id: string;
  document_id: string;
  stage: JobStage;
  state: JobState;
  pages_total: number | null;
  pages_done: number;
  last_completed_batch: number | null; // resume point
  retries: number;
  error: ApiError | null;
  started_at: string;
  updated_at: string;
}

// ---------- retrieval ----------

export type ChunkKind = "prose" | "table" | "toc" | "frontmatter" | "index" | "references"
  | "revision_history" | "header_footer" | "tracked_change" | "comment" | "unsupported_script";

export interface ChunkRecord {
  id: string;
  ordinal: number;
  page_start: number;
  page_end: number;
  section: string | null;
  /** Word documents: where the chunk sits ("4.2 > para 3"); null for a PDF. */
  locator?: string | null;
  kind: ChunkKind;
  token_count: number;
  content_hash: string;
  /** true when search can find it: body text, or a passage that is not body
   *  text (contents, front matter, a header, a short fragment) and carries a
   *  `search_label`. false for a genuine duplicate and the like. */
  retrievable: boolean;
  /** searchable but not body text: what it is ("contents page", "short fragment") */
  search_label?: string | null;
  /** why the quality gate rejected it, when it did */
  quality_flags: string | null;
  text: string;
}

export interface PageRecord {
  page_no: number;
  char_count: number;
  needs_ocr: boolean;
  /** the maths on this page did not survive extraction - show the page image */
  equation_heavy: boolean;
  batch_no: number;
  preview: string;
}

export interface PagesResponse {
  total: number;
  limit: number;
  offset: number;
  pages: PageRecord[];
}

/** GET /api/documents/{id}/excluded - nothing is dropped without a record. */
export interface ExclusionRecord {
  scope: "page" | "chunk";
  /** Non-zero means the dropped text carried numbered clause headings AND
   *  real prose - body text, not furniture. An exclusion carrying this almost
   *  certainly threw real content away, which is what happened to NORSOK
   *  page 11 and its entire Clause 8. Render as an ALERT, never a count. */
  clause_headings?: number;
  page_start: number | null;
  page_end: number | null;
  chunk_id: string | null;
  rule: string;
  reason: string | null;
  text_length: number;
  text_sample: string;
}

/** One rule's tally. Shared by the exclusion viewer and the dashboard. */
export interface ExclusionSummary {
  scope: string;
  rule: string;
  count: number;
  characters_dropped: number;
  /** excluded pages under this rule that carried clause headings */
  clause_heading_pages?: number;
}

export interface ExclusionsResponse {
  total: number;
  summary: ExclusionSummary[];
  limit: number;
  offset: number;
  excluded: ExclusionRecord[];
}

export interface WorkerStatus {
  alive: boolean;
  current_document: string | null;
  /** only proves the loop is spinning - not that work is moving */
  seconds_since_heartbeat: number;
  /** since a document last reached a terminal state - the honest signal */
  seconds_since_progress: number;
  documents_completed: number;
  /** non-terminal work waiting; a backlog must be visible on screen */
  pending_count: number;
  oldest_pending_age_seconds: number | null;
  /** not alive, OR no heartbeat, OR work pending with no progress */
  stalled: boolean;
  stalled_reasons: string[];
  /** a review is running on the worker's review lane; uploads are read beside it (busy, not stopped) */
  reviewing?: boolean;
  /** uploads waiting now because the review lane holds the local model; 0 when none waits */
  uploads_waiting_for_review?: number;
  /** WP008: a merged PDF's split under way, parts done of N; null when none */
  splitting?: { parts_done: number; parts_total: number } | null;
  /** response-safe only; tracebacks go to the local log */
  last_error: ApiError | null;
}

export interface ChunkPage {
  total_matching: number;
  limit: number;
  offset: number;
  chunks: ChunkRecord[];
}

export interface Passage {
  chunk_id: string;
  document_id: string;
  filename: string;
  page_start: number;
  page_end: number;
  section: string | null;
  /** Word documents: "4.2 > para 3", cited instead of a page. */
  locator?: string | null;
  text: string;              // exact source text, never paraphrased
  score: number;             // post-rerank
}

// ---------- answers (two-tier) ----------

/** Tier 1 = quoted source, no LLM. Tier 2 = generated prose. Never conflate.
 *  This is the request-side tier. The RESPONSE says `answer_type`, which is
 *  not the same set: an "extract" request can legitimately come back as
 *  insufficient_evidence, and the UI must render what came back rather than
 *  what it asked for. */
export type AnswerTier = "extract" | "generated";

/** What the server actually produced.
 *  - extract               a verbatim quotation from a document
 *  - generated             prose written by the local model, every claim cited
 *  - insufficient_evidence nothing credible was retrieved; there is no answer
 *  - model_unavailable     Tier 2 was asked for and the model could not be reached
 *  The UI must present a quotation and generated prose differently. */
export type AnswerType =
  | "extract"
  | "generated"
  | "insufficient_evidence"
  | "model_unavailable"
  /** the input was never a document question - a greeting, thanks, chitchat.
 *  Nothing was searched, so there is nothing to show as considered. */
  | "guidance"
  /** a non-sensitive aggregate from application metadata, not document text */
  | "metadata"
  /** chat redesign (2026-09-26): the model's GENERAL knowledge - never searched,
   *  never cited, always labelled "not from your documents" */
  | "general"
  /** chat redesign: a workflow-records search ("/records") */
  | "records"
  /** chat redesign: the reader pressed Stop; `answer` is what they were shown */
  | "cancelled"
  /** chat redesign PR 6: a web question, asked first - nothing was sent */
  | "web_consent"
  /** chat redesign PR 6: the one web search the reader approved */
  | "web"
  /** plan C3: a comparison, retrieved and cited per named side */
  | "comparison";

/** Chat redesign (2026-09-26): what kind of answer this is on the Chat screen. */
export type AnswerKind = "general" | "document" | "web" | "mixed" | "rewrite" | "action" | "records";

/** One numbered source chip under a chat answer. */
export interface ChatSource {
  n: number;
  kind: "document" | "web";
  document_id: string | null;
  display_name: string;
  document_number: string | null;
  page: number | null;
  page_end: number | null;
  clause: string | null;
  /** Word documents: "4.2 > para 3", shown instead of a page number. */
  locator?: string | null;
  text_source: string | null;
  ocr_min_conf: number | null;
  url: string | null;
  /** false: supplied to the model but not cited by it */
  cited: boolean;
  /** the exact words each verified point stood on (Claude lane) */
  quotes: string[];
  rows: Record<string, unknown>[];
  /** what the source is (`evidence_authority`): contract_requirement, engineering_standard, company_position_approved,
   *  contractor_proposal, correspondence_unapproved, ai_interpretation or unknown; absent on a turn stored before it */
  authority?: string | null;
  /** the same in plain words, shown beside the source */
  authority_words?: string | null;
}

/** Points found on the page - PRESENT ONLY WHERE LITERALLY TRUE. */
export interface ChatVerification {
  verified: number;
  total: number;
  method: string | null;
  /** W19 P9-3: the answer's section labels, decided by code and stored apart from its text: the ONLY source of a drawn label. */
  evidence_labels?: ChatEvidenceLabels | null;
}

/** W19 P9-3: one section's evidence label (backend/app/answer_sections.py). */
export interface ChatEvidenceSection {
  label: string;
  claimed: string | null;
  why: string | null;
  /** the line of the answer the label is drawn above */
  line: number;
  /** SHA-256 of that line, normalised as the screen reads it */
  anchor: string;
  /** the part's last line; not kept by answers written before 25 Dec 2026 */
  until?: number | null;
}

export interface ChatEvidenceLabels {
  sections: ChatEvidenceSection[];
  relabelled: number;
  unconfirmed: number;
  not_checked: number;
}

export interface ChatStep {
  label: string;
  count: number | null;
  done: boolean;
}

/** One picked paper in a comparison: what of it was read. Pages are page numbers. */
export interface ComparedDocument {
  label: string;
  document_id: string;
  name: string;
  revision: string | null;
  document_number: string | null;
  pages_total: number | null;
  pages_given: number;
  pages_left_out: number[];
  pages_cut: number[];
  pages_unread: number[];
  /** pages rebuilt from the searchable text: their numbers are approximate */
  pages_approximate?: number[];
  picture_readings: number;
  status: "compared" | "still being read" | "not readable";
}

/** One value printed after the same label in two or more papers, and what code decided. */
export interface ComparedValue {
  label: string;
  status: "same" | "different" | "cannot_compare";
  why: string | null;
  cells: { label: string; document_id: string; value: string; unit: string; page: number; quote: string; source: string }[];
}

export interface DocumentComparison {
  documents: ComparedDocument[];
  values: ComparedValue[];
  values_hidden: number;
  revisions: { document_number: string; documents: { label: string; document_id: string; revision: string | null }[] }[];
  same_file: string[][];
  points: { agree: number; differ: number; removed: number; removed_why: Record<string, number> };
  engine: string;
  sentence: string;
  /** the rows code really compared (the same or different), never the ones it could not compare */
  values_compared?: number;
}

/** ADDITIVE: every field optional, so a turn stored before them still renders. */
export interface VisualCheck {
  hash: string;
  /** "counted": every value of the chart equals the library's counts code gave this turn (`chat_library_counts.counted_check`) */
  state: "found" | "missing" | "no_source" | "small_only" | "no_numbers" | "counted";
  checked: number[];
  missing: number[];
  ignored: number;
  sources?: number[];
  /** "counted" only: what the counts cover, in the server's fixed words ("documents you can open: N") */
  boundary?: string;
  /** Chart against a table of the same answer, or a table's total row, compared by code (`chat_visual_blocks.reconcile`). A
   *  difference is only ever labelled ("figures do not agree"), never hidden. */
  agreement?: { state: "agree" | "differ" | "not_compared"; differences: string[]; more?: number; chart_rows: number; table_rows: number; compared: number; against?: string };
  /** the record belongs to a table (not a chart or diagram) */
  table?: boolean;
  /** W19: a ```gantt or ```timeline block's dates as CODE worked them out and checked (`chat_gantt.check`). The screen says
   *  "calculated by code" or "found in the source" only from here, never from the block text. */
  schedule?: ScheduleCheck;
  /** W19 P9-1: a ```visual block's server record (`visual_spec.checked`): what code cleaned or found, in plain words, and for a
   *  chart the values CODE worked out to draw (`chat_visual_calc`). The screen draws a chart only from here; its shape is checked
   *  by the screen's guard (`visual/v1/spec.ts`), never trusted as typed. */
  v1?: { kind: string; labels: { code: string; text: string }[]; drawn?: unknown };
  /** Goal 6: a ```calc block's record (`chat_calc_check.checked_block`): every calculation worked out again by CODE. The screen
   *  shows "Checked by code" only from here; its shape is checked by the screen's guard (`visualSpec.serverCalc`). */
  kind?: "calc";
  calc?: { items: CalcItemCheck[]; counts: { total: number; agree: number; differ: number; not_checked: number }; rule?: string };
}

/** One calculation of a ```calc block as code worked it out: agree, differ (code's value beside the AI's) or not checked (why). */
export interface CalcItemCheck {
  label: string;
  op: string;
  state: "agree" | "differ" | "not_checked";
  stated: number | string | null;
  /** the AI's result exactly as it wrote its digits ("35.0", not 35) */
  stated_text?: string | null;
  stated_unit: string;
  code_value: string | null;
  code_unit: string;
  code_exact: boolean | null;
  rounded: boolean;
  assumed: string[];
  reason: string | null;
}

/** One task's, event's or anchor's check: stated and found / stated and not found / worked out by code / owner assumption. */
export interface ScheduleItemCheck {
  status: "stated_found" | "stated_not_found" | "calculated" | "calculated_unchecked" | "calculated_from_assumption" | "calculated_by_ai" | "owner_assumption" | "no_source" | "no_values";
  found: string[];
  not_found: string[];
  looked_in: number[];
  /** gantt tasks: the dates code draws (stated, or worked out by code) */
  start?: string | null;
  finish?: string | null;
  duration_days?: number | null;
  basis?: string;
  calculated?: string[];
  /** a value code worked out from an input not found in a cited source (or from such a result): never plain "by code" */
  from_unchecked?: boolean;
  /** a value code worked out from an owner's assumed date (the task's own, an anchor's or a predecessor's) */
  from_assumption?: boolean;
  how?: string[];
  conflicts?: string[];
  ai_differs?: string[];
  total_float?: number;
  free_float?: number;
  critical?: boolean;
}

export interface ScheduleCheck {
  convention: string;
  anchors: Record<string, ScheduleItemCheck>;
  tasks?: Record<string, ScheduleItemCheck>;
  events?: Record<string, ScheduleItemCheck>;
  critical_path?: { state: "computed" | "not_computed"; from_unchecked?: boolean; from_assumption?: boolean;
    counted_from?: { date: string | null; what: string }; path?: string[]; project_days?: number; reason?: string; missing_duration: string[] };
  undated: string[];
}

export interface ChatPresentation {
  answer_kind?: AnswerKind | null;
  /** the one grey line above the answer: what was used, how long it took */
  used_line?: string | null;
  sources?: ChatSource[];
  verification?: ChatVerification | null;
  steps?: ChatStep[];
  suggestions?: string[];
  draft?: Record<string, unknown> | null;
  notices?: string[];
  /** Statements the evidence check did not show, kept to be opened and labelled "not verified" (`chat_presentation.unverified_points`). */
  unverified_points?: { text: string; reason: string; cut?: boolean }[];
  /** How many unverified statements are not listed (past the first 20). */
  unverified_more?: number;
  /** Which engine wrote the answer, from the server's record of the call (`chat_presentation.engine`); absent on an older turn. */
  engine?: { kind: "code" | "local" | "claude_app" | "claude_api"; model: string | null; words: string } | null;
  /** The ORIGINAL pages an answer to "show me the drawing" shows (`chat_original_pages`): the document, the page, why it was chosen. */
  page_pictures?: { document_id: string; page: number; name: string; why?: string }[];
  /** A whole-contract investigation running in the background (`chat_contract_jobs`): the screen follows it by `job_id`. */
  contract_job?: { job_id: string; state: "running" | "already" | "done" } | null;
  /** A question over the whole contract collection (`chat_contracts`): counts by code, of the contract documents the person may read. */
  contract_coverage?: {
    total: number; investigated: number; nothing_found: number; cited: number; batches: number; batches_done: number;
    pages_with_text: number; not_ready: number; left_out: number; no_text: number; not_reached: number; balanced: boolean;
  } | null;
  /** Several selected papers (`chat_coverage`): how many were read, counted by code from what the tools returned. */
  paper_coverage?: { selected: number; read: number | null; processing: number | null; not_read: string[]; sentence: string } | null;
  /** The in-app assistant: a question about the technical queries themselves, counted by code (`chat_queries`), with what each link needs. */
  query_records?: QueryRecords | null;
  /** The side panel's analyst (`chat_analyst`): what the records and papers mean together; quotes, counts and numbers checked by code. */
  quick?: QuickRecords | null;
  analysis?: Analysis | null;
  /** "Review these": the real Review offered for each selected paper (never a chat summary in its place). */
  review_offer?: { document_id: string; title: string; status: string }[];
  /** The papers this turn was asked with ("@ a document"): a reopened chat picks them again, so a follow-up keeps that scope. */
  picked?: { document_id: string; name: string }[];
  /** The server's number check of each chart/diagram block, keyed by the SHA-256 of the block's body (`chat_visual_blocks`).
   *  The screen shows a check ONLY from here, matched by hash; never from the block's own text. */
  visual_checks?: VisualCheck[];
  /** Two to twenty picked papers compared (`chat_documents_compare`): what was read of each, values compared by code, revisions. */
  document_comparison?: DocumentComparison | null;
  provider?: string | null;
  /** audit 101: "claude" when the reader chose Claude and the local model answered */
  requested_provider?: string | null;
  /** plain words: Claude was not used, and why */
  provider_note?: string | null;
  cost_usd?: number | null;
}

export interface ChatModelOption {
  id: "claude" | "local";
  label: string;
  model: string;
  available: boolean;
  /** why it is unavailable; never a key */
  reason: string | null;
  /** Claude only: "app" = the Claude app connected to this computer (subscription, no paid API); "api" = the Claude API */
  via?: "app" | "api" | null;
}

/** `GET /api/chat/contract-jobs/{id}` and `POST .../cancel`: a whole-contract investigation running in the background. */
export interface ContractJobStatus {
  job_id: string;
  state: "queued" | "running" | "done" | "failed" | "cancelled";
  batch: number;
  batches: number;
  documents_investigated: number;
  documents_total: number;
  label: string | null;
  error: string | null;
}

/** `POST /api/conversations/{id}/ask/{turn_id}/cancel`. */
export interface CancelledTurn {
  turn_id: string;
  cancelled: boolean;
}

export interface ChatModels {
  default: "claude" | "local";
  models: ChatModelOption[];
  /** chat redesign PR 6: whether "Web" may be offered, and why not */
  web_available?: boolean;
  web_reason?: string | null;
}

export interface AnswerPassage {
  chunk_id: string;
  document_id: string;
  filename: string;
  page_start: number;
  page_end: number;
  section: string | null;    // the clause, when the document numbers its clauses
  /** Word documents: "4.2 > para 3", cited instead of a page number. */
  locator?: string | null;
  text: string;              // exact source text, never paraphrased
  /** char offsets into `text` for the answering span, when one can be located */
  highlight: [number, number] | null;
  /** offsets of the chunk that actually MATCHED, inside the expanded passage.
   *  Retrieval works on the small chunk; the reader is shown the parent block. */
  match_span: [number, number] | null;
  /** how many chunks were joined to form this passage */
  chunks_joined: number;
  /** A table cannot be reflowed as prose: its column pairing is positional,
   *  so wrapping it destroys the only structure it has. Render one in a
   *  monospace grid that scrolls sideways rather than wrapping it. */
  kind: ChunkKind;
  score: number;
  identifier_hits: string[];
  /** Where these characters came from.
   *
   *  `"extracted"` - out of the PDF's own text layer. This CAN carry the
   *  "Quoted verbatim from the document" label, because it is literally true.
   *
   *  `"recognised"` - OCR read them off a page image. A guess about pixels,
   *  and it must NEVER carry the verbatim label: measured errors include
   *  `Pyblish` for "Publish" and `≦` where the document says `≤`. Render
   *  "Read by OCR from a scanned page" instead, with the page image EXPANDED
   *  rather than collapsed - a label that says "check it against the page"
   *  while the page is hidden is a label that expects to be ignored.
   *
   *  A chunk spanning one recognised page and one extracted page is
   *  `"recognised"`: a reader cannot tell which sentence came from where, so
   *  the label makes the weaker claim. */
  text_source: "extracted" | "recognised";
  /** Lowest OCR confidence across the chunk's recognised pages - the weakest
   *  evidence governs. null for extracted text. This is DATA, not a gate:
   *  nothing is hidden on the strength of it, and no threshold is set until
   *  there is labelled ground truth to set one from. */
  ocr_min_conf: number | null;
  /** Characters in this passage the document's script cannot contain.
   *
   *  PROOF of a substitution, not an opinion about one. Confidence is the
   *  model's opinion of itself: two passages can both sit at 0.95 and one of
   *  them contains 凤. A CJK ideograph in an English specification is
   *  evidence, and the dangerous member of the class is `≦`, which reads as
   *  `≤` to a skimming engineer.
   *
   *  ESCALATES the OCR label rather than replacing it - the reader's action is
   *  unchanged (check the page) but the reason is specific and much stronger.
   *  Never hides the passage. */
  ocr_alphabet_violations: number;
  /** The distinct offending characters, for showing the reader what they are. */
  ocr_alphabet_sample: string | null;
  /** An AI's reading of a picture (its section says "AI reading of the picture, to be checked"): a quote from it was checked
   *  against that reading, never against the document's own text. */
  ai_reading?: boolean;
}

/** Where a document stood in relation to the answer.
 *
 *  `credible_not_cited` is the one a reader acts on: a passage from this
 *  document cleared the credibility floor and the answer used others instead,
 *  because an answer takes only its highest-ranked passages. It is not a
 *  retrieval failure and must not be worded as one. */
export type DocumentCoverageStatus =
  | "answered"
  | "supporting"
  | "credible_not_cited"
  | "retrieved_not_credible"
  | "expected_not_shortlisted"
  | "expected_not_retrieved"
  | "searched_no_match";

export interface DocumentCoverage {
  document_id: string;
  filename: string;
  status: DocumentCoverageStatus;
  /** Carries a distinguishing term from the question. PRESENCE, NOT
   *  RELEVANCE - no completeness claim rests on this, and it must not be
   *  rendered as a relevance judgement. */
  expected: boolean;
  distinguishing_terms: string[];
  /** Reached the fused candidate pool. 0 is a real 0. */
  candidates: number;
  shortlisted: number;
  /** Null unless a passage from this document was scored in the final rerank
   *  batch. Never 0.0 as a stand-in - 0.0 sits above the -3.0 floor and would
   *  read as credible. Do not default it in the UI. */
  best_rerank_score: number | null;
  reason: string | null;
}

/** Which documents the question was about, and which the answer used.
 *
 *  Null on the AnswerResult for a refusal, deliberately: an incidence table
 *  under a refusal invites the reader to read it as evidence the corpus could
 *  have answered after all. */
export interface Coverage {
  /** What the completeness verdict rests on.
   *
   *  There is no `term_incidence` basis, by measurement rather than oversight:
   *  it made all twelve documents "expected" on the gold question this feature
   *  exists to measure, because "contain" is an ordinary English verb present
   *  in every one of them. */
  basis: "credible_uncited" | "single_document_scope" | "none";
  /** Documents that produced a credible passage. Null when no completeness
   *  claim is being made - never 0. */
  expected_documents: number | null;
  found_documents: number | null;
  searched_documents: number;
  /** `false` when a credible passage went unused. Otherwise NULL. NEVER true.
   *
   *  A NULL MUST RENDER AS NOTHING AT ALL - no tick, no green, no "complete"
   *  wording. Rendering a null as a checkmark converts "I did not check" into
   *  "I checked and it is fine", which is the single easiest way for this
   *  feature to become a lie. `complete === false` names the gap and the
   *  document; anything else says nothing. */
  complete: boolean | null;
  documents: DocumentCoverage[];
  note: string | null;
}

/** A source that did not fit the model's context window.
 *
 *  A numeric table costs about ONE TOKEN PER CHARACTER against a 1,536-token
 *  window, because the tokenizer splits digits individually - so three table
 *  passages need roughly 3,645 tokens and cannot fit. Before this field the
 *  runtime discarded the overflow inside llama.cpp and reported FEWER tokens
 *  evaluated than the window holds, which is indistinguishable from a small
 *  prompt. The answer was generated from what survived, citing sources it had
 *  never been shown.
 *
 *  THE UI MUST SAY SO, for the same reason it must say so for `truncated`. An
 *  answer built on two of three sources is not wrong, but a reader who thinks
 *  it saw three cannot judge it. */
export interface EvidenceRemoved {
  /** 1-based position in the sources as retrieved. */
  index: number;
  filename: string | null;
  page_start: number | null;
  action: "trimmed" | "dropped";
  characters_kept: number;
  characters_dropped: number;
}

/** What a client may know about itself.
 *
 *  ROLES, NEVER GRANTS. The document ids a user may see are deliberately
 *  absent: the scope is derived server-side on every request, and handing the
 *  client the list gives it something to check its guesses against. */
export interface Me {
  id: string;
  email: string;
  display_name: string;
  roles: string[];
  /** Server switch SESSION_EXPIRED_NOTICE_ENABLED: say so when a sign-in runs out. */
  session_expired_notice?: boolean;
}

/** Whether signing in is required here, and who is signed in.
 *
 *  The frontend calls `/api/auth/me` once at startup and the ANSWER decides
 *  the screen: a 401 means show the login form; `required: false` means
 *  authentication is off and there is nothing to sign in to.
 *
 *  `/api/health` deliberately does not carry this. Health is unauthenticated
 *  and was narrowed on purpose. */
export interface AuthStatus {
  required: boolean;
  user: Me | null;
  /** Whether the technical-query feature is switched on on the server (default off); the menu entry shows only when true. */
  technical_queries?: boolean;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LogoutResult {
  signed_out: boolean;
}

export interface LoginResult {
  /** A bearer token, for a tool. null when the login went into the HttpOnly
   *  cookie (`session: "cookie"`, the browser's way, order 164.2): the page
   *  never holds a token, and a reload keeps the user signed in. */
  token: string | null;
  user: Me;
  expires_in_seconds: number;
  /** Whether the technical-query feature is switched on here (default off); the menu entry follows it from the first screen. */
  technical_queries?: boolean;
}

export interface PasswordResetRequest {
  token: string;
  password: string;
}

export interface PasswordResetResult {
  reset: true;
}

// ---------------------------------------------------------------- progress

export interface ProgressStep {
  stage: string;
  at_seconds: number;
}

/** What the machine is doing, REPORTED BY THE WORK ITSELF - never inferred
 *  from a clock on the client.
 *
 *  There is deliberately no percentage. The length of a generation is unknown
 *  until it ends, so a bar would be an invention; a stage, a count and an
 *  elapsed time are all true. */
export interface Progress {
  stage: "retrieving" | "reranking" | "reading" | "generating" | "done";
  /** e.g. "3 passages" - a count, never a percentage. */
  detail: string | null;
  seconds: number;
  /** Every transition that actually happened, and when. */
  history: ProgressStep[];
}

// ---------------------------------------------------------------- analysis

/** One retrieved passage, as everything downstream cites it.
 *
 *  `evidence_id` is sha256 over the document, page span, section and quoted
 *  text - NOT a chunk id. Chunk ids change when a document is re-chunked, and
 *  a citation that moves when the chunker is retuned is not a citation. */
export interface EvidenceItem {
  evidence_id: string;
  document_id: string;
  filename: string;
  page_start: number;
  page_end: number;
  section: string | null;
  /** Verbatim. Render in serif on a quote rule, never as prose. */
  exact_span: string;
  text_source: "extracted" | "recognised";
  ocr_min_conf: number | null;
  ocr_alphabet_violations: number;
  /** Null unless scored in the final rerank batch. Never 0.0 as a stand-in -
   *  0.0 sits above the -3.0 floor and reads as credible. */
  relevance_score: number | null;
  /** WHICH SCALE the number is on. A rerank score and an RRF score are not
   *  comparable, so a bare number would invite exactly the comparison this
   *  system forbids. Null when nothing scored it. */
  relevance_score_type: "rerank" | null;
}

export interface DocumentedFinding {
  claim: string;
  citation_ids: string[];
  /** Nothing generated here is `user_stated`: a typed requirement is THE
   *  REQUIREMENT, not evidence, and never enters an evidence ledger. */
  source_kind: "document" | "user_stated";
  text_source: "extracted" | "recognised" | "mixed";
}

/** A sentence removed from generated prose, and why (B34), e.g. "value 300
 *  not in cited passage". Never part of the answer text; the UI shows it
 *  greyed, outside the answer, so a removed number is not read as a stated one. */
export interface RemovedSentence {
  sentence: string;
  reason: string;
}

export interface AnalysisSummaryResult {
  question: string;
  evidence_ledger: EvidenceItem[];
  /** #633: documents the question NAMED that could not be read; the answer
   *  did not examine them. */
  named_documents_not_read?: string[];
  /** The short answer when Claude opened the papers itself, as on the Chat page; `summary` is null then. */
  analysis?: Analysis | null;
  /** Null when synthesis did not run or was refused. Null renders as NOTHING -
   *  never an empty prose block. */
  summary: string | null;
  summary_truncated: boolean;
  summary_cited_evidence_ids: string[];
  documented_findings: DocumentedFinding[];
  rejected_citations: number[];
  evidence_removed: EvidenceRemoved[];
  refusal: string | null;
  removed: RemovedSentence[];
  not_implemented_sections: string[];
}

export type ClaimLabel = "agreement" | "addition" | "possible_conflict" | "unresolved";

export interface ClaimClusterOut {
  /** Human-readable, e.g. "thickness / um". */
  facet: string;
  /** `possible_conflict`, never `conflict`: documents carry no revision or
   *  approval status, so which supersedes the other cannot be known. */
  label: ClaimLabel;
  rows: Record<string, unknown>[];
  note: string | null;
}

export interface BaselineSelectionOut {
  kind: "document" | "document_section" | "stated_requirement";
  document_id: string | null;
  section: string | null;
  text: string | null;
}

export type GapItemStatus = "met" | "possible_gap" | "conflict" | "insufficient_evidence" | "beyond_requirement" | "not_applicable";

export interface GapItemOut {
  facet: string;
  status: GapItemStatus;
  baseline_citation_id: string | null;
  baseline_span: string;
  project_citation_ids: string[];
  note: string | null;
}

export interface GapAnalysisOut {
  /** `not_applicable` when the caller named no baseline. The system NEVER
   *  chooses one: picking the oldest document, or the one with "standard" in
   *  its name, would be an engineering judgement it has no basis for. */
  applicability: "applicable" | "not_applicable" | "insufficient_baseline";
  baseline: BaselineSelectionOut | null;
  items: GapItemOut[];
}

export interface AnalysisGapsResult {
  question: string;
  evidence_ledger: EvidenceItem[];
  /** #633: documents the question NAMED that could not be read; the answer
   *  did not examine them. */
  named_documents_not_read?: string[];
  claim_clusters: ClaimClusterOut[];
  gaps: GapAnalysisOut;
  not_implemented_sections: string[];
  /** true = the run stopped at its work budget (time, evidence or claim cap)
   *  and this is a PARTIAL result; `truncation_reason` says which limit (#606). */
  truncated?: boolean;
  truncation_reason?: string | null;
  /** documents whose acronym map was still being built in the background */
  acronym_map?: { documents_not_ready: number; complete: boolean } | null;
  /** an identical run was already going; this response shares its result */
  coalesced?: boolean;
}

export interface ConfidenceCheckOut {
  label: string;
  /** true = this check lowered confidence */
  fired: boolean | null;
}

export interface RecommendationOut {
  text: string;
  citation_ids: string[];
  basis: string;
  /** "high" is structurally unreachable, by the same rule that forbids
   *  `coverage.complete === true`. */
  confidence: "low" | "medium" | null;
  checks: ConfidenceCheckOut[];
}

export interface AnalysisRecommendationResult {
  question: string;
  evidence_ledger: EvidenceItem[];
  /** Null is not an empty recommendation. */
  recommendation: RecommendationOut | null;
  recommendation_refusal: string | null;
  /** What the checks removed from the advice. Present even when no
   *  recommendation survived. */
  removed: RemovedSentence[];
  public_market_findings: MarketFinding[];
  not_implemented_sections: string[];
}

export interface AnalysisRequest {
  question: string;
  limit?: number;
  comparison_type?: ComparisonType | null;
  document_id?: string | null;
  /** The caller's choice of authoritative document. Never chosen by the
   *  system. */
  baseline_document_id?: string | null;
  /** OPTIONAL, AND MAY ONLY NARROW. Absent or empty, every analysis route
   *  behaves exactly as it did before classification existed. Present, the
   *  caller's access scope is INTERSECTED with the matching documents, so a
   *  filter naming a type whose documents they may not read returns nothing
   *  rather than leaking one. `backend/app/main.py::_analysis_scope`. */
  scope?: ClassificationScope | null;
}

// ------------------------------------------------------------------- market

/** How a finding was checked. The full vocabulary, because a UI must be able
 *  to render each state - but see `MarketFinding.verification`: this build
 *  can only ever produce the last one. */
export type MarketVerification = "source_read" | "snippet_only" | "source_not_verified";

/** An ILLUSTRATIVE row: a bundled fixture, never a retrieved result.
 *
 *  `is_sample` is always true and is neither optional nor defaulted. A row
 *  that could omit it could be mistaken for a real finding, and the UI must
 *  never present one as a source. */
export interface MarketFinding {
  claim: string;
  /** Always `sample://` - a scheme that resolves nowhere, chosen so a row
   *  cannot become a real citation by being clicked. */
  url: string;
  publisher: string;
  published_at: string | null;
  retrieved_at: string;
  /** Pinned, not widened to MarketVerification: nothing in this build has
   *  been read, so no row may claim it was. */
  verification: "source_not_verified";
  is_sample: true;
}

export interface EgressState {
  web_search_enabled: boolean;
  allow_public_egress: boolean;
}

export interface MarketFindings {
  /** "SAMPLE DATA - NOT LIVE", in full. Render it; do not summarise it. */
  notice: string;
  egress: EgressState;
  findings: MarketFinding[];
  is_sample: true;
}

export interface MarketQueryRequest {
  query: string;
  country: string | null;
  freshness_days: number | null;
}

/** What WOULD be sent. `sent` is always false and nothing left the machine. */
export interface MarketQueryPreview {
  query: string;
  country: string | null;
  freshness_days: number | null;
  would_be_sent_to: null;
  sent: false;
  reason: string;
}

// ------------------------------- live public-market intelligence (flag off)
//
// THESE LIVE HERE, not in api/client.ts, and the reason is a defect that
// already happened. They were declared inside the frontend client, so there
// was no single source of truth for this contract - and when the backend
// renamed `payload` to `payloads`, `tsc` passed, all 23 panel tests passed,
// and the confirmation dialog rendered `undefined` where the outbound payload
// must appear. The tests mocked the backend using the frontend's own
// interface, so they proved the panel agreed with itself.
//
// The authority is backend/app/schemas.py: MarketPreview, MarketSearchResult,
// MarketRow, MarketPreviewPayload, MarketOutboundPayload. Change one, change
// both, in the same commit.

/** Which kind of source a row came from.
 *
 *  A CLOSED set, and the row's own words - never derived from the url, the
 *  publisher or anything else the UI can see. A reference row that reached a
 *  compliance screen wearing a market-search label is the defect this type
 *  exists to make impossible, so there is no fallback member and no optional
 *  marker: a row without one does not type-check. */
export type MarketProviderLabel =
  | "market search"
  | "published literature"
  | "reference - background only"
  /** The labelled fixtures served while live egress is off. Its OWN label
   *  rather than a borrowed one: samples were once labelled
   *  "reference - background only", which made the panel print "this row is
   *  not a market finding" over rows that are illustrative MARKET rows. Both
   *  sentences were true of a sample and the provenance was still wrong -
   *  no tier produced these, which is the point of them. */
  | "sample - illustrative only";

/** THE OBJECT THAT WOULD LEAVE THIS MACHINE, for one tier.
 *
 *  A CLOSED shape whose closure is load-bearing rather than tidy: everything
 *  in it is sent, so a field added here is a field added to what leaves.
 *  There is deliberately nothing that could carry a passage - no `context`,
 *  no `evidence`, no `surrounding_text`. */
export interface MarketOutboundPayload {
  /** The scrubbed phrase, and the ONLY free text that leaves the machine. */
  phrase: string;
  tier: string;
  provider_label: string;
  country: string | null;
  freshness_days: number | null;
}

export interface MarketPreviewPayload {
  tier: string;
  provider_label: string;
  payload: MarketOutboundPayload;
}

/** What WOULD be sent, per tier. This route performs NO egress and is safe to
 *  call on every keystroke.
 *
 *  `payloads` IS A LIST, one entry per CONFIGURED tier, in attempt order,
 *  BECAUSE THAT IS WHAT ACTUALLY LEAVES. A single payload could not be
 *  honest: a search builds one per tier, so showing one meant the user
 *  approved an object that was never sent while up to three others were.
 *  Render every entry, or the dialog is back to implying that one of them is
 *  the whole request.
 *
 *  `phrase` null means nothing safe survived and NO SEARCH IS POSSIBLE - not
 *  "send the raw text instead". A UI that falls back to the typed string here
 *  has broken the only guarantee that matters. */
export interface MarketPreview {
  phrase: string | null;
  payloads: MarketPreviewPayload[];
  /** Tiers this build could attempt, in order. Empty is a real state. */
  tiers_configured: string[];
  /** Tiers that cannot run here. Reported SEPARATELY from configured and from
   *  `tiers_attempted`, because nothing is ever sent to them - so a UI must
   *  not say one was "tried". */
  tiers_unconfigured: string[];
  /** tier id -> label. Sent so the UI never keeps its own copy of this
   *  mapping, which is how a reader ends up seeing "web" on one line and
   *  "market search" on the next. */
  tier_labels: Record<string, string>;
}

export interface MarketSearchRequest {
  phrase: string;
  country?: string | null;
  freshness_days?: number | null;
}

/** One public finding, or one labelled sample.
 *
 *  `published` is nullable and a null must render as NOTHING - not a dash, not
 *  "N/A", and never today's date, which would date an undated page.
 *  `retrieved` is when this machine fetched it and is always present. */
export interface MarketRow {
  text: string;
  provider_label: MarketProviderLabel;
  publisher: string;
  published: string | null;
  retrieved: string;
  url: string;
  /** The backend's own word for whether the page behind the row was read.
   *  Render as sent when it is not a word this build knows. */
  verification: string;
  /** true for the labelled fixtures served when the feature is off. */
  is_sample: boolean;
}

/** The outcome of a search. FOUR states, and they mean different things.
 *
 *   - `enabled` false with a `phrase`: the feature is off and `rows` are the
 *     labelled samples;
 *   - `enabled` true with `phrase` null: nothing safe survived the scrub, so
 *     no search was attempted. NOT a failure - the same state the preview
 *     reports, so both screens can use one form of words;
 *   - `failure` non-null: tiers were attempted and EVERY ONE failed. `rows` is
 *     empty and samples are never substituted - a fixture served after a
 *     failed live search is the one behaviour that turns this feature into a
 *     liability;
 *   - otherwise `rows` are real, and an empty `rows` is a real answer.
 *
 *  `tiers_attempted` against `tiers_answered` is what makes a dropped tier
 *  visible. Unconfigured tiers are in NEITHER: nothing was sent to them. */
export interface MarketSearchResult {
  enabled: boolean;
  phrase: string | null;
  rows: MarketRow[];
  /** Tiers actually CONTACTED. Never includes an unconfigured tier, so
   *  "tried and did not answer" stays a true sentence. */
  tiers_attempted: string[];
  tiers_answered: string[];
  tiers_unconfigured: string[];
  tier_labels: Record<string, string>;
  /** Set ONLY when every attempted tier failed. */
  failure: string | null;
}

// ------------------------------------------------------------------ reports

export interface ReportDocumentRow {
  document_id: string;
  /** as named when the report was generated */
  filename: string;
  sha256_prefix: string;
  /** Always null: no such column exists on documents. Render as "not
   *  recorded", never invent one. */
  revision: string | null;
  approval_status: string | null;
  passages_cited: number;
  text_source: "extracted" | "recognised" | "mixed" | null;
}

/** A report as a client may see it. `stored_path` is never serialised. */
export interface ReportRecord {
  recreation_available?: boolean;
  id: string;
  question: string | null;
  resolved_question: string | null;
  created_at: string;
  page_count: number;
  size_bytes: number;
  /** Hash of the PDF bytes. Proves the stored file is the one issued. NOT a
   *  reproducibility hash: a re-render on another build differs in producer
   *  string and ID array with identical content. */
  report_sha256: string;
  /** null under auth_mode="disabled" - there is no user to attribute it to */
  owner_username: string | null;
  documents: ReportDocumentRow[];
  /** Named on page 1 of the PDF as not included. */
  not_implemented_sections: string[];
  /** false when the PDF is not on this machine: listed, but it cannot be downloaded. Absent = available. */
  file_available?: boolean;
}

export interface ReportList {
  reports: ReportRecord[];
  /** Reports hidden because a cited document left the caller's scope. THAT
   *  something is hidden, never WHAT. */
  suppressed_count: number;
  total_matching?: number;
  limit?: number;
  offset?: number;
}

export interface ReportVerification {
  report_id: string;
  snapshot_intact: boolean;
  file_intact: boolean;
  /** How the cited documents differ NOW from when the report was generated.
   *  Reported, never silently resolved. */
  evidence_drift: string[];
}

export interface GenerateReport {
  message_id: string;
}

/** One named role's own count, within a multi-role CorpusFact. */
export interface CorpusFactBreakdownEntry {
  role: string | null;
  loaded: number;
  not_loaded: number;
  /** a COMPANY_STANDARD count, further split by standard family
   *  (SAES, ASME, API, ...), when more than one family is present */
  families: Record<string, number> | null;
}

/** A count of the library, from the database, under the caller's grants.
 *  `text` carries its own boundary - "272 company standards are loaded and
 *  readable by you" - so it cannot be shown without it. `role`/`loaded`/
 *  `not_loaded` are the combined total (role is null when more than one
 *  role was named together, or every role); `breakdown` names each role's
 *  own count when the question named more than one in the same breath. */
export interface CorpusFact {
  text: string;
  /** document_role counted; null means every role */
  role: string | null;
  loaded: number;
  /** in scope but still processing, or failed */
  not_loaded: number;
  kind: "count" | "list";
  source: "database";
  /** the question also asked about content, answered separately by retrieval */
  qualified: boolean;
  /** one entry per role, when the question named more than one */
  breakdown?: CorpusFactBreakdownEntry[] | null;
}

/** Plan C3: one named side of a comparison and what its OWN, separately
 *  retrieved search found - never what another side's search found. */
export interface ComparisonSide {
  /** the designation named in the question */
  name: string;
  document_ids: string[];
  /** this side's own answer_type - insufficient_evidence means its targeted
   *  search found nothing; not_in_library - the designation typed in the
   *  question matches no document the caller can read */
  answer_type: string | null;
  /** this side's own text, kept apart from the other sides' */
  text?: string | null;
  /** index into the answer's passages of this side's first source */
  source_start?: number;
  /** how many passages belong to this side */
  source_count?: number;
  /** whether a search was really run for this side (false: not readable) */
  searched?: boolean;
  /** #451: why this side "could not be checked" (answer_type
   *  "could_not_be_checked"): it failed, was stopped, was refused or could not
   *  be supported. NOT an absence: nothing may be inferred from it. */
  reason?: string | null;
}

/** Plan C3: a comparison's side breakdown, alongside the combined `answer`
 *  text. Present only on answer_type === "comparison". */
export interface Comparison {
  sides: ComparisonSide[];
  /** #451: true when at least one side could not be checked, so this is not a
   *  complete comparison */
  incomplete?: boolean;
  could_not_be_checked?: string[];
  /** issue #373: set when the app resolved a family phrase ("the welding
   *  standards") to the sides; membership is a guess until a person confirms */
  family?: ComparisonFamily | null;
}

/** Issue #373: the standards the app judged to belong to a family phrase. */
export interface ComparisonFamily {
  /** the reader's own descriptor words */
  label: string;
  /** the standards searched, one side each */
  searched: string[];
  /** how many readable standards matched; more than searched.length means
   *  the rest were not searched */
  judged: number;
  /** always true */
  membership_is_a_guess: boolean;
  /** the sentence written in code saying what was searched */
  note: string;
}

/** B8: whether the evidence answers the question. Decided by structure the
 *  code can check - never by the reranker score, never "high" confidence. */
export type AnswerabilityVerdict =
  | "supported" | "insufficient_evidence" | "conflicting_evidence"
  | "ambiguous_evidence" | "requires_another_document" | "requires_engineer_review"
  /** the answer lists clauses (or lines) for different conditions and the
   *  question named none: no single supported answer until the reader says */
  | "depends_on_condition";

export interface EvidenceRef {
  document_id: string | null;
  page_start: number | null;
  page_end: number | null;
  section: string | null;
}

export interface Answerability {
  verdict: AnswerabilityVerdict;
  reason: string;
  evidence: EvidenceRef[];
}

/** B6C: what the question was understood to be about (retrieval input only). */
export interface Understanding {
  retrieval_query: string;
  document_id: string | null;
  scope_reason: string | null;
  scope_ids: string[] | null;
  clause: string | null;
  clause_reason: string | null;
  ambiguous_documents: string[];
  notes: string[];
}

/** B6C: the answer's own text appears in more than one document. */
export interface ScopeAmbiguity {
  reason: string;
  documents: { document_id: string; filename: string | null }[];
}

/** Plan step 4: one clause competing to answer, and the condition it is
 *  written for (as the clause writes it, e.g. "larger than 2 inch"). */
export interface ConditionOption {
  chunk_id: string;
  document_id: string;
  filename: string | null;
  section: string | null;
  page_start: number | null;
  page_end: number | null;
  conditions: string[];
  /** within_passage only: the line written for this condition, as written */
  line?: string | null;
  /** within_passage only: [start, end] of that line in the passage text */
  highlight?: [number, number] | null;
}

/** Plan step 4: clauses near the top set different values for different
 *  conditions. "options": the question named none, so every clause is shown
 *  with its condition and the reader is asked which applies - none is picked
 *  for them. "matched": the question named one, and the one clause that holds
 *  under it answers instead of a higher-ranked clause. */
export interface ConditionChoice {
  mode: "options" | "matched";
  reason: string;
  /** the cases are lines (or table rows) of ONE passage: every option is the
   *  same chunk, each with its own `line` */
  within_passage?: boolean;
  kinds: string[];
  question_names: string[];
  options: ConditionOption[];
}

export interface AnswerResult extends ChatPresentation {
  /** chat redesign PR 6, web turns only: the whitelisted phrase that would
   *  be (or was) sent; null means nothing was safe to send */
  web_phrase?: string | null;
  /** chat redesign PR 6: the web lane could send at the time of asking */
  web_available?: boolean;
  /** chat redesign PR 6: the offered search has run */
  web_searched?: boolean;
  question: string;
  answer_type: AnswerType;
  /** null whenever answer_type is insufficient_evidence or model_unavailable */
  answer: string | null;
  /** why there is no answer */
  reason: string | null;
  /** extract only: the quoted passage. `answer` is this passage's text verbatim. */
  passage: AnswerPassage | null;
  /** extract only: the runners-up */
  supporting: AnswerPassage[];
  /** generated / refusals: the sources supplied to the model, or considered */
  passages: AnswerPassage[];
  /** 1-based indices into `passages`, validated server-side */
  cited: number[];
  /** citations the model invented; stripped from `answer` before it was returned */
  rejected_citations: number[];
  /** The generation stopped because it hit the output-token cap, not because
   *  the model finished.
   *
   *  THE UI MUST SAY SO. An answer that simply stops reads as broken whatever
   *  its citations say, and the reader cannot otherwise distinguish "the model
   *  finished", "it ran out of budget" and "it crashed". A half-written
   *  citation marker at the end - `[S2` with no closing bracket - has already
   *  been stripped server-side, because a broken citation is worse than a
   *  missing one and looks like a defect in the citation system rather than a
   *  length limit. */
  truncated: boolean;
  /** guidance only: which kind of non-question this was */
  input_kind: string | null;
  /** Sources trimmed or dropped so the evidence would fit the context
   *  window. Empty in the ordinary case: prose fits comfortably. */
  evidence_removed: EvidenceRemoved[];
  /** Report-only. Null for a refusal, and null for an answer produced without
   *  the cross-encoder (nothing was scored for credibility). */
  coverage: Coverage | null;
  /** Collection summary boundary, including each selected document's processing status. */
  summary_coverage?: {
    requested: number;
    processed: number;
    cited_documents: number;
    target_words: number | null;
    actual_words: number | null;
    documents: Array<{ document_id: string; filename: string; status: string;
      chunks_used: number; chunks_total: number; pages_total: number | null;
      pages_unread: number[]; pages_excluded: number[] }>;
  } | null;
  /** guidance only: real questions drawn from the loaded documents */
  examples: string[];
  /** B6C */
  understanding?: Understanding | null;
  /** B6C */
  scope_ambiguity?: ScopeAmbiguity | null;
  /** Plan step 4: which clause applies when clauses differ by condition */
  condition_choice?: ConditionChoice | null;
  /** B8 */
  answerability?: Answerability | null;
  /** The LIBRARY's answer, counted from the database. On a metadata answer it
   *  IS the answer; on any other answer_type the question also asked about
   *  content, and this is the separate database half of a two-part reply. */
  corpus?: CorpusFact | null;
  /** Plan C3: present on answer_type === "comparison" - each named side's own
   *  document ids and its own answer_type, so a side reported as "not found
   *  in the pages read" is shown as its own targeted search, never bundled
   *  into the other side's evidence. */
  comparison?: Comparison | null;
  /** Sentences in a generated answer whose count of documents was re-bounded
   *  to the passages retrieved - the model sees a few passages, never the
   *  library, so any such count is a count of them. */
  counts_bounded?: number;
  retrieval_mode: string;
  reranked: boolean;
  candidates_considered: number;
  model: string | null;
  prompt_tokens: number | null;
  output_tokens: number | null;
  seconds: number;
  timings: Record<string, number>;
}

// ---------- chat ----------
// Tier 2 takes ~50s on this hardware and is not streamed. The Explain button
// must warn before it is pressed rather than leaving the reader watching a
// spinner with no idea how long it will run.

export interface Conversation {
  id: string;
  title: string;
  document_id: string | null;  // set when the conversation is scoped to one doc
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationSummary extends Conversation {
  first_question: string | null;
}

export interface ConversationList {
  total: number;
  limit: number;
  offset: number;
  conversations: ConversationSummary[];
}

export interface Message extends ChatPresentation {
  id: string;
  conversation_id: string;
  ordinal: number;
  role: "user" | "assistant";
  /** the question as typed, or the answer. null on a refusal. */
  text: string | null;
  /** user rows: what retrieval actually ran, after follow-up resolution */
  resolved_question: string | null;
  /** user rows: terms carried in from earlier questions. Show these - the
   *  reader must never have their question silently rewritten. */
  carried_terms: string[];
  /** assistant rows */
  answer_type: AnswerType | null;
  reason: string | null;
  /** assistant rows: the extract answer this Tier 2 answer explains */
  explains_id: string | null;
  /** assistant rows: passages and citations, so reopening restores the panel */
  /** `withheld`: B9 - the turn cited a document the caller can no longer read;
   *  text and payload were replaced when the conversation was reopened. */
  payload: (Partial<AnswerResult> & { withheld?: boolean }) | null;
  created_at: string;
  /** chat redesign PR 5: the caller's own "Was this right?" (absent: not answered) */
  feedback?: boolean | null;
  /** chat redesign PR 5: the live comment filed from this answer, if any */
  filed_comment?: { finding_id: string; document_id: string; filed_at: string } | null;
}

/** "Was this right?" as stored. */
export interface ChatFeedback {
  message_id: string;
  helpful: boolean;
  note: string | null;
}

/** "Add to comment sheet": where the engineer's comment went. */
export interface FiledComment {
  finding_id: string;
  message_id: string;
  document_id: string;
  document_name: string;
  /** null: the document has no review run yet, so it is on no sheet */
  review_run_id: string | null;
  chat_comments_on_sheet: number;
  undo_until: string;
}

export interface WithdrawnComment {
  finding_id: string;
  withdrawn: boolean;
}

export interface ConversationDetail {
  conversation: Conversation;
  messages: Message[];
}

export interface AskRequest {
  /** A client-chosen id for polling `/api/progress/{id}` while this runs.
   *  Optional: without one the backend reports nothing and behaves as before. */
  progress_id?: string | null;
  question: string;
  tier: AnswerTier;
  document_id?: string | null;
  limit?: number;
  /** upgrade this assistant message to Tier 2 instead of asking anew. The
   *  reader pressing Explain is not asking a new question. */
  explain_of?: string | null;
  /** chat redesign: "local" narrows to the local engine; never widens */
  model?: "auto" | "claude" | "local" | null;
  /** chat redesign PR 5, "@ a document": answer from these only. Narrows. */
  document_ids?: string[] | null;
  /** The technical query open beside the assistant: what "it" and "this" mean. */
  query_id?: string | null;
  /** asked in the side panel: what code cannot count is answered by the analyst (`chat_analyst`) */
  analyst?: boolean;
  /** chat redesign PR 6: the Web switch. Only ever OFFERS a search. */
  web?: boolean;
}

export interface AskResult extends AnswerResult {
  conversation: Conversation;
  user_message: Message;
  assistant_message: Message;
  /** what retrieval ran; differs from `question` when a follow-up resolved */
  resolved_question: string;
  carried_terms: string[];
}

// ---------- dashboard ----------
// Every field here is measured. A value that has not been measured is null,
// and the screen is required to say so - never a zero standing in for
// unknown, never a last-known figure presented as current.

export interface CorpusMetrics {
  documents: number;
  /** WP008: merged PDFs split into their documents, kept as the original; not in `documents` nor `pages_declared` */
  merged_files_kept?: number;
  /** a paper held twice counts once: its copies, kept and set aside; not in any number here */
  copies_set_aside?: number;
  by_status: Partial<Record<DocStatus, number>>;
  /** from the PDF manifest */
  pages_declared: number;
  /** actually extracted; differs from declared while processing */
  pages_extracted: number;
  chunks_total: number;
  /** what search can actually see */
  chunks_retrievable: number;
  /** not body text (contents pages, headers, short fragments): searchable, shown apart with a label */
  chunks_searchable_labelled?: number;
  /** what no search can find: genuine duplicates and the like */
  chunks_excluded: number;
  chunks_indexed_keyword: number;
  chunks_embedded: number;
  /** Update 12: technical-query attachments nobody filed into the library, counted APART from every number above (corpus-wide views
   * only; null for a scoped view, which never holds them). */
  technical_query_attachments?: number | null;
  technical_query_attachment_passages?: number | null;
}

export interface StageThroughput {
  unit: string;
  samples: number;
  median: number;
  best: number;
  items_total: number;
  seconds_total: number;
}

export interface RetrievalLatency {
  unit: string;
  samples: number;
  p50: number | null;
  p95: number | null;
  worst: number;
}

export interface SystemMetrics {
  /** Since the previous call; on a 15s refresh that is a 15s average.
   *  null on the very first reading, which has no prior call to measure
   *  against - psutil returns exactly 0.0 there, and showing that would put
   *  "CPU 0%" on screen as a fact. */
  cpu_percent_since_last_call: number | null;
  /** The span the CPU figure actually covers. NOT the refresh interval - every
   *  caller of /api/metrics resets the window, so two open tabs halve it. null
   *  ONLY on the very first reading, which has no prior call to measure
   *  against; present but with a null percentage when the window was too short
   *  to average. The screen states this rather than the refresh interval,
   *  which it used to claim and which was often wrong. */
  cpu_window_seconds: number | null;
  cpu_logical_cores: number | null;
  cpu_physical_cores: number | null;
  ram_total_bytes: number;
  ram_used_bytes: number;
  /** Stated rather than left to be derived. The tile showed "15 GB / 16 GB"
   *  while the low-memory alert said "0.6 GB free": the same measurement,
   *  rounded, with the reader asked to subtract. */
  ram_free_bytes: number;
  ram_percent: number;
  process_rss_bytes: number;
  disk_total_bytes: number;
  disk_used_bytes: number;
  disk_free_bytes: number;
  disk_percent: number | null;
  data_dir_bytes: number;
}

export interface ModelStatus {
  embed_model: string;
  embed_model_present: boolean;
  reranker_model: string;
  reranker_present: boolean;
  answer_model: string;
  /** is Ollama running at all - "configured" and "running" are different */
  answer_model_reachable: boolean;
  answer_model_installed?: boolean;
  /** resident, so Tier 2 skips the cold load */
  answer_model_loaded: boolean;
  ollama_error: string | null;
}

/** The dense-search backend (backend/app/vector_store.py). Both backends are
 *  EXACT: which one runs changes latency, never which passages rank. */
export interface VectorStoreStatus {
  /** VECTOR_BACKEND as configured: auto | sqlite_vec | numpy */
  requested: string;
  active: "sqlite_vec" | "numpy";
  /** why the exact numpy fallback is active; null when sqlite-vec is */
  fallback_reason: string | null;
  sqlite_vec_version: string | null;
  exact: boolean;
  /** model file + passage input format a vector must carry to be searched */
  embedding_tag: string;
  /** the last run-time failure of the sqlite-vec index (answered from numpy) */
  last_error: string | null;
  /** corpus-wide counts: null (withheld) without the admin capability */
  current_vectors: number | null;
  /** vectors from another model or input format - not searched until
   *  re-embedded */
  stale_vectors: number | null;
}

export interface DocumentFailure {
  id: string;
  filename: string;
  error_code: string | null;
  error_message: string | null;
  uploaded_at: string;
}

export interface JobMetrics {
  by_state: Record<string, number>;
  running: number;
  failed_documents: number;
  failures: DocumentFailure[];
}

export interface MetricWarning {
  severity: "info" | "warning" | "error";
  code: string;
  document_id: string | null;
  message: string;
}

/** What "Free model memory" did (#666). `still_loaded` is read back from
 *  Ollama afterwards. `reachable: false` means Ollama could not be read and
 *  nothing was asked. */
export interface ModelsFreed {
  reachable: boolean;
  freed: string[];
  still_loaded: string[];
}

export interface Metrics {
  at: string;
  refresh_seconds: number;
  /** True when `corpus` and `exclusions` count the WHOLE corpus rather than
   *  only the documents this caller may read. An admin gets corpus-wide
   *  figures; everyone else gets their own. The screen MUST say which it is
   *  showing - a count with no stated boundary reads as total. */
  corpus_wide: boolean;
  corpus: CorpusMetrics;
  exclusions: ExclusionSummary[];
  jobs: JobMetrics;
  /** null for a stage that has never run measurably */
  throughput: Record<string, StageThroughput | null>;
  /** null until a question has actually been asked */
  retrieval: RetrievalLatency | null;
  /** The machine's own CPU, memory and disk. WITHHELD from any caller without
   *  the admin capability (#77) - host specifications are not a document, so
   *  document scoping could never have removed them.
   *
   *  `null`, not merely absent, and that is measured rather than assumed. The
   *  route declares `system: SystemMetrics | None` and sets no
   *  `response_model_exclude_none`, so Pydantic serialises `"system": null`
   *  even where the handler's dict omits the key - see the comment in
   *  backend/tests/test_metrics_host_telemetry.py, which explains why buying
   *  true key-absence was rejected: it would also strip `retrieval`,
   *  `cpu_percent_since_last_call`, `disk_percent` and `ollama_error`, every
   *  one of which the dashboard reads with an explicit null check and renders
   *  as "not measured yet".
   *
   *  This type said `SystemMetrics | undefined` and so could not describe the
   *  response the backend actually sends. Optional AND nullable: absent and
   *  null both mean withheld, and the renderer must treat them alike.
   *
   *  Render the block only when it is present and non-null; NEVER substitute
   *  zeros for a withheld block, which would state measurements that are
   *  false. */
  system?: SystemMetrics | null;
  models: ModelStatus;
  /** Which dense-search backend is active, and why when it is the fallback.
   *  Absent from an older backend. */
  vector_store?: VectorStoreStatus | null;
  worker: WorkerStatus;
  warnings: MetricWarning[];
}

// ---------- errors ----------

/** `internal` is reserved for genuine unexpected failure. A caller's mistake
 *  never reports as internal. Error bodies never carry a traceback or a path. */
export interface ApiError {
  code:
    // caller's fault
    | "not_found"
    | "invalid_parameter"
    | "unknown_parameter"
    | "confirm_required"
    // B38: a deletion would orphan review findings; repeat with
    // acknowledge_orphaned_findings=true to proceed on purpose.
    | "orphaning_refused"
    // authentication. These MUST exist here as well as in errors.py: the
    // union is compiler-enforced only for the codes it lists, so adding them
    // to the backend alone compiles cleanly and fails at runtime.
    | "unauthenticated"
    | "invalid_credentials"
    | "rate_limited"
    // signed in, but the action is for a super user only (a general review's sign-off and contractor copy)
    | "super_user_only"
    // the upload was not acceptable
    | "not_pdf"
    | "encrypted_pdf"
    | "too_large"
    | "duplicate"
    // a resumable upload: a part or the whole file did not match, parts are missing, or it is being finished
    | "upload_changed"
    | "upload_incomplete"
    | "upload_busy"
    | "upload_limit"
    // "Stop reading" of a document not being read, or "Read again" of one that was not stopped
    | "reading_not_stoppable"
    | "uploader_only"
    // WP011: renaming a document needs the library editor permission
    | "editor_only"
    // rule 5: a review that used a rule book the caller cannot open; its findings are not shown
    | "rule_book_not_readable"
    // a review sealed because a document it rests on was deleted: its frame only, read only
    | "record_sealed"
    // a document a general review is using right now: deleted only when the review ends
    | "document_in_review"
    // a review asked of a paper whose reading was stopped
    | "paper_stopped"
    // processing failed for an identifiable reason
    | "extract_failed"
    | "chunk_failed"
    | "embed_failed"
    | "model_unavailable"
    | "disk_full"
    | "no_searchable_content"
    // genuine, unexpected internal failure
    | "internal";
  message: string;
  document_id?: string | null;
  stage?: string | null;
  at?: string | null;
}

// ---------- request/response envelopes ----------

/** UI fetch state, used by every view. */
export type Loadable<T> =
  | { state: "loading" }
  | { state: "error"; error: ApiError }
  | { state: "disconnected" }
  | { state: "ready"; data: T };


/* ============================================================ classification
 *
 * THREE TYPES, ONE DISCIPLINE AXIS, AND A FILTER THAT CAN ONLY NARROW.
 *
 * Mirrors `backend/app/schemas.py` field for field. The market panel taught
 * this file's lesson the expensive way: the backend renamed `payload` to
 * `payloads`, tsc passed, 23 tests passed, and the one dialog the feature
 * exists for rendered `undefined`. So these names are copied from the Python,
 * not invented here, and a rename on either side must break the build.
 *
 * CLASSIFICATION IS NOT ACCESS CONTROL. `DocumentClassification.discipline`
 * says what a document IS ABOUT. The grants in `Document.disciplines` say who
 * MAY READ IT. They are different tables and the second one is the only one
 * that decides anything. See `backend/app/classification.py`.
 */

/** A subject row from the register. Carried because the backend sends it;
 *  the current screens deliberately do not surface subjects. */
export interface SubjectRow {
  id: string;
  name: string;
  kind: "system" | "facility" | "project_wide";
}

export interface ClassificationVocabulary {
  /** Null when no register has been loaded. NOT a version number to display
   *  as "v1" - it is whatever revision string the register carried. */
  register_revision: string | null;
  /** The three document types, in the register's own order. NEVER hardcode
   *  this list in a component: a register with different types must not
   *  render a filter for types that do not exist. */
  types: string[];
  disciplines: string[];
  subjects: SubjectRow[];
  /** Documents this caller can read that have no confirmed classification.
   *  SCOPED - it is a statement about documents. The vocabulary above is not
   *  scoped, because a discipline name is project structure, not evidence
   *  that a document exists. */
  needs_classification: number;
  /** Documents this caller can read with no register type AND no role:
   *  unknown, still awaiting a type (#1087). SCOPED, like the count above. */
  awaiting_type: number;
  /** Documents this caller can read with no register type and a role
   *  (standard, contract document, submittal ...). The register types only the
   *  deliverables it lists, so they are not waiting for a type. SCOPED.
   *  awaiting_type + not_in_register = the documents in scope with no type. */
  not_in_register: number;
}

export interface DocumentSubject {
  id: string;
  name: string;
  kind: string;
  suggested_by: string;
  confirmed_by: string | null;
}

/** How a classification got there. These names are copied from the Python
 *  (`SOURCE_REGISTER` / `SOURCE_PATTERN` / `SOURCE_NONE`, `classification.py`),
 *  not invented here, so a rename on either side must break the build.
 *  `register` is a title match against the client's own register and is the
 *  only tier that is client-authoritative; `pattern` is a filename/content
 *  guess and must render AS a guess until a person confirms it. `none` means
 *  nothing suggested anything. */
export type ClassificationSource = "register" | "pattern" | "none";

export interface DocumentClassification {
  document_id: string;
  /** NULL IS AN ANSWER, not a missing value: "nothing has classified this
   *  document". It renders as "awaiting a type", never as a guessed type and
   *  never as an empty chip. */
  doc_type: string | null;
  discipline: string | null;
  doc_class: string | null;
  register_id: string | null;
  suggested_by: ClassificationSource;
  confirmed_by: string | null;
  confirmed_at: string | null;
  /** THE ONLY FIELD THAT LICENSES A PLAIN CHIP. False means a human has not
   *  agreed with the machine yet. */
  confirmed: boolean;
  subjects: DocumentSubject[];
  // ------------------------------------ document-type router (W5b-02)
  /** What SORT of document this is (datasheet, procedure, letter...). Null is
   *  "the router could not tell": the engineer is asked, no kind is invented. */
  document_kind?: string | null;
  /** `suggested` is a guess; `needs_engineer` has no kind; `confirmed` is a
   *  person's decision. Null/absent: not routed yet. */
  document_kind_state?: "suggested" | "needs_engineer" | "confirmed" | null;
  /** Cue ids and scores only, never document text. */
  document_kind_evidence?: { scores?: Record<string, number>; evidence?: string[]; reason?: string } | null;
  /** Whether a review uses the stored equipment type: false for an unconfirmed type on a procedure, contract or similar
   *  paper whose own title does not name it (the header then shows none). Null/absent: not judged. */
  equipment_type_used?: boolean | null;
  // ------------------------------------ AI submittal review, phase 2
  // Null is "not recorded" for every one of these, and renders as nothing.
  document_role?: DocumentRole | null;
  document_number?: string | null;
  title?: string | null;
  revision?: string | null;
  effective_date?: string | null;
  project?: string | null;
  contractor_vendor?: string | null;
  equipment_type?: string | null;
  /** A flat tag list. An empty array means none recorded. */
  equipment_tags?: string[];
  service?: string | null;
  transmittal_number?: string | null;
  superseded_by?: string | null;
  /** rule 5: replaced by a document the caller cannot open; its id is left out. */
  superseded_by_unreadable?: boolean;
}

/** Set ONE role on MANY documents.
 *
 *  NOT the PUT above. That one replaces the whole record, so sending a role
 *  through it would clear the title, revision and project on every document in
 *  the selection. This writes the role column and nothing else. */
export interface BulkRoleUpdate {
  document_ids: string[];
  document_role: DocumentRole;
}

/** One document the bulk write did not touch.
 *
 *  `not_found` means "unknown id OR not yours" - deliberately the same answer,
 *  so the endpoint cannot be used to discover which documents exist. */
export interface BulkRoleFailure {
  document_id: string;
  reason: "not_found";
}

/** What a bulk role write actually did.
 *
 *  FAILURES ARE NAMED, NOT COUNTED, and the HTTP status is 207 rather than 200
 *  when `failed` is non-empty - so neither a client that reads only the body
 *  nor one that reads only the status can mistake a partial write for a whole
 *  one. `unchanged` is separate from `updated` because re-applying a role a
 *  document already holds is not a change, and counting it as one inflates
 *  every confirmation shown on screen. */
export interface BulkRoleResult {
  document_role: DocumentRole;
  requested: number;
  updated: string[];
  unchanged: string[];
  failed: BulkRoleFailure[];
}

/** A PUT REPLACES THE WHOLE RECORD. A field left out is CLEARED, not kept -
 *  the same rule `subject_ids` already follows, so an administrator removing a
 *  value can actually remove it. Send the full record. */
export interface ClassificationUpdate {
  doc_type?: string | null;
  discipline?: string | null;
  doc_class?: string | null;
  subject_ids?: string[];
  document_role?: DocumentRole | null;
  document_number?: string | null;
  title?: string | null;
  revision?: string | null;
  effective_date?: string | null;
  project?: string | null;
  contractor_vendor?: string | null;
  equipment_type?: string | null;
  equipment_tags?: string[];
  service?: string | null;
  transmittal_number?: string | null;
  superseded_by?: string | null;
}

export interface CoverageByType {
  type: string;
  /** NULL when no register is loaded. Null renders as nothing - never as 0,
   *  which would read as "the register says none exist". */
  in_register: number | null;
  uploaded: number;
  unconfirmed: number;
}

export interface CoverageByDiscipline {
  discipline: string;
  in_register: number | null;
  uploaded: number;
  unconfirmed: number;
}

export interface CoverageBySubject {
  subject: string;
  kind: string;
  uploaded: number;
  disciplines_spanned: number;
}

export interface ClassificationCoverage {
  register_loaded: boolean;
  register_revision: string | null;
  by_type: CoverageByType[];
  by_discipline: CoverageByDiscipline[];
  by_subject: CoverageBySubject[];
  needs_classification: number;
  /** The one "awaiting a type" count (no register type, no role): the Documents page and the Dashboard say this same number. */
  awaiting_type?: number;
  /** owner C.6: documents by kind, THE one count (the Documents page's buttons say the same numbers), in the buttons' order. */
  by_kind?: Array<{ kind: string; label: string; count: number }>;
  /** what `by_kind` covers, in one sentence */
  kind_boundary?: string | null;
  /** True only for a caller holding the admin capability. When true the
   *  counts cover every document; when false they cover this caller's
   *  grants. A count with no stated boundary reads as total, so the screen
   *  showing these MUST say which it is. */
  corpus_wide: boolean;
}

/** What the caller asks to be narrowed to. EMPTY ARRAYS MEAN "DO NOT FILTER"
 *  on that axis - not "match nothing". */
export interface ClassificationScope {
  types?: string[];
  disciplines?: string[];
  subject_ids?: string[];
  /** What the papers are, by the ids of `by_kind` above. */
  kinds?: string[];
}

/** What the backend actually applied, echoed back. The screen renders the
 *  count from HERE and never from its own arithmetic: the frontend does not
 *  know the intersection with the caller's grants, and a locally computed
 *  "62 of 96" was wrong in exactly the direction that hides a missing
 *  document. */
export interface AppliedScope {
  applied: boolean;
  types: string[];
  disciplines: string[];
  subject_ids: string[];
  kinds?: string[];
  documents_in_scope: number;
}

/** B11: one background job, visible only on documents the caller may read.
 *  `pages_*` are null when the stage does not count pages - never 0. */
export type BackgroundJobState = "queued" | "running" | "retrying" | "poisoned" | "done" | "failed" | "cancelled";
export interface BackgroundJob {
  id: string;
  document_id: string;
  stage: string;
  state: BackgroundJobState;
  priority: number;
  retries: number;
  error_code: string | null;
  pages_total: number | null;
  pages_done: number | null;
  next_attempt_at: string | null;
  started_at: string | null;
  updated_at: string | null;
  created_by: string | null;
  code_version: string | null;
  config_version: string | null;
}
export interface BackgroundJobList { jobs: BackgroundJob[] }

/** Where a missing standard is obtained: the publisher's own catalogue page,
 *  never a download. No url for a company standard or an unrecognised
 *  publisher. `standards_acquisition.where_to_obtain`. */
export interface StandardObtainPointer {
  publisher: string | null;
  url: string | null;
  note: string;
}

/** One place a missing standard was cited. */
export interface MissingStandardCitation {
  source_type: string;
  document_id: string;
  filename: string;
  clause?: string | null;
  page?: number | null;
}

/** GET /api/standards/missing: cited but not held, with where to get it.
 *  status: MISSING_LOCALLY (nothing recorded) | REQUESTED | OBTAINED. */
export interface MissingStandard {
  identifier: string;
  standard_family: string;
  licence_status: string;
  cited_by: MissingStandardCitation[];
  status: "MISSING_LOCALLY" | "REQUESTED" | "OBTAINED" | string;
  note: string | null;
  requested_by: string | null;
  requested_at: string | null;
  obtain: StandardObtainPointer;
}

/** One grouped "not compared" line (#598): N table values of one standard. */
export interface TableValuesNotCompared {
  standard_document_id: string;
  standard_name: string;
  count: number;
  table_count: number;
  line: string;
  tables: { page: number | null; count: number; examples: string[] }[];
}

/** One grouped "not applied" line (#453): N requirements about one subject. */
export interface RequirementsNotApplied {
  subject: string;
  submittal_equipment: string;
  count: number;
  line: string;
  standards: { standard_document_id: string; standard_name: string; count: number; clauses: string[] }[];
}

/** The outcome of an optional check on a run (AI engineering check, web
 *  standards check). `complete` false: it did not finish or could not run;
 *  `plain` says why. */
export interface RunCheckStatus {
  ran: boolean;
  complete: boolean;
  reason: string | null;
  plain: string;
}

/** One document type the router knows. */
export interface DocumentKindOption {
  id: string;
  label: string;
}
/** GET /api/document-kinds: the types, and how many of THE CALLER'S OWN
 *  documents are in each routing state. */
export interface DocumentKindVocabulary {
  kinds: DocumentKindOption[];
  counts: { total: number; suggested: number; needs_engineer: number; confirmed: number; not_routed: number };
}
/** #678: the three honest groups of requirements in a review run's scope. */
export interface RequirementSplitReason {
  reason: string;
  count: number;
}
export interface RequirementSplit {
  checked: number;
  applies_not_checked: number;
  does_not_apply: number;
  total: number;
  applies_not_checked_reasons: RequirementSplitReason[];
  does_not_apply_reasons: RequirementSplitReason[];
  /** #746: clauses not checked one by one because the equipment type's review
   *  checklist governs their standard (`requirement_split.build` `not_used`).
   *  Absent on a run stored before it was counted: "not recorded", never 0. */
  not_used?: number;
  /** Stored repeats ignored (the same standard and text counted once); null when unknown. */
  repeats_ignored: number | null;
  /** Share of the requirements that APPLY that were not checked; null when none apply. */
  unchecked_share: number | null;
  /** Owner order 2026-10-11: which reader read the sheet, as the run stored
   *  it (`datasheets.reader_summary`). Absent on a run made before the
   *  record; absent renders as "not recorded", never as "code readers only". */
  reader?: ReaderSummary | null;
  /** #645: the AI clause checks' counts (`ai_requirements.propose_checks`),
   *  every one out of `sentences`. Absent when the step did not run. */
  clause_checks?: ClauseChecksCounts | null;
}

/** What read a datasheet (`datasheets.reader_summary`): counts and page
 *  numbers, never a page's words. `engine` "off" = the AI reader was not
 *  asked and the code readers read every page; the rest is then absent. */
export interface ReaderSummary {
  engine: string;
  pages: number;
  model?: string | null;
  pages_read?: number;
  /** Page (as a string key) left to the code readers, and why. */
  code_only?: Record<string, string>;
  unavailable?: string | null;
  stopped?: string | null;
  timed_out?: number[];
  seconds?: number | null;
  cut_off?: number[];
  facts_written?: number;
  agreed?: number;
  conflicts?: number;
  ai_only?: number;
  refused_by_gate?: number;
  unconfirmed?: number;
  /** #918: page (string key) to the code readers that failed on it. */
  page_failures?: Record<string, string[]>;
  reading_notes?: string[];
}

/** #645: the AI clause checks' run report. Every count is out of `sentences`. */
export interface ClauseChecksCounts {
  sentences: number;
  asked: number;
  proposed: number;
  no_limit?: number;
  refused?: Record<string, number>;
  could_not_read?: number;
  not_asked_budget?: number;
  model?: string | null;
}

/** #725 F7: the CRS header's two transmittal numbers, as an engineer entered
 *  them on the run ("" = none entered; the sheet then prints nothing). */
export interface CrsTransmittals {
  company_transmittal: string;
  contractor_transmittal: string;
}

/** Order 164.1: one value the program read on a page, before an engineer
 *  confirms it. `conflict` = two readers read it differently (confirmed one at a
 *  time, never in bulk); `needs_check` = the review does not yet trust it. */
export interface PageFact {
  fact_id: string;
  field: string;
  value: string | null;
  unit: string | null;
  quote: string | null;
  confirmed: boolean;
  conflict: boolean;
  needs_check: boolean;
}

/** The values read on one page of a review's datasheet, with the boundary said. */
export interface PageFactList {
  review_run_id: string;
  page: number;
  facts: PageFact[];
  boundary: string;
}

/** What a batch confirmation did; every count is for this review run. */
export interface FactBatchConfirmation {
  review_run_id: string;
  confirmed: number;
  already_confirmed: number;
  held_before: number;
  held_after: number;
  status_before: Record<string, number>;
  status_after: Record<string, number>;
  boundary: string;
}

/** The AI reviewer contract (#1690). GENERATED from `backend/app/api/agent_review_schemas.py`: edit the backend
 *  model, then run `python scripts/gen_contract_types.py`; CI fails on drift. */
export * from "./generated/agent_review";

/** WP011: one rename of a document's shown name (never edited or removed). */
export interface DocumentNameChange {
  old_name: string;
  new_name: string;
  renamed_by: string | null;
  renamed_by_name?: string | null;
  renamed_at: string;
}

export interface DocumentNameHistory {
  document_id: string;
  shown_name: string;
  history: DocumentNameChange[];
}

export interface DocumentNameResult {
  document_id: string;
  name: string;
  changed: boolean;
}

/** The queries a chat answer counted and names (`chat_queries.py`). `view`: the TQ and CFC page's own filter nearest to the question, and
 *  `view_count` how many queries that filter holds (every kind together), which can differ from the answer's number. */
/** GET /api/assistant/findings: what the contractors' questions tell the business, counted by code. `ask` null: only the queries named. */
export interface AssistantFinding {
  key: string;
  title: string;
  means: string;
  decide: string;
  ask: string | null;
  queries: { id: string; ref: string; title: string }[];
  more: number;
}
export interface AssistantFindings {
  findings: AssistantFinding[];
  boundary: string | null;
}

/** GET /api/assistant/queries/{id}: the open query explained from its own record, for the person beside it. */
export interface AssistantQuery {
  id: string;
  ref: string;
  title: string;
  status: string;
  deadline: string | null;
  late: boolean;
  asks: string | null;
  asks_cut: boolean;
  reply: string | null;
  reply_cut: boolean;
  missing: string[];
  next: string;
}

/** GET /api/assistant/brief: the assistant's first screen. `on` false: the app keeps no technical queries. */
export interface AssistantBrief {
  on: boolean;
  figures: { key: string; name: string; count: number; detail: string; ask: string }[];
  first: string | null;
  first_ask: string | null;
  note: string | null;
  boundary: string | null;
  /** why `first` comes first */
  first_why?: string | null;
  /** The first step is one matter, the one the Dashboard names too, not a count. */
  first_one?: boolean;
  first_late?: boolean;
  /** what waits next, in one line each */
  also?: { text: string; ask: string; late: boolean }[];
  /** what is new since the person's last visit; empty: nothing; null: that visit is not known */
  changes?: string[] | null;
  /** questions that fit the page and the records of now */
  asks?: string[];
  /** the state of the page the person is on, or of the paper they have open */
  here?: { title: string; head: string; points: { text: string; to: string | null }[] } | null;
}

export interface AnalysisEvidence { n: number; name: string; quote: string; found: boolean; document_id?: string; page?: number | null; clause?: string; question?: { id: string; ref: string }; /** which words of a contractor question: only "asks" proves anything */ where?: "" | "asks" | "draft" | "record" }

export interface Analysis {
  headline: string;
  cards: { title: string; text: string; tag: string; tone: "risk" | "info" | "quiet"; questions: { id: string; ref: string; /** where it stands, by the app's own rows */ status?: string }[]; proven: boolean; /** the evidence it rests on, by its n */ sources?: number[]; /** a summary of several papers: the one this card is about */ paper?: { document_id: string; name: string }; on_record: number }[];
  why: string;
  /** one recommended step; `then`: what follows it */
  decide: { what: string; who: string; by?: string; why?: string; then?: string };
  against: string;
  limits: string;
  chart: { title: string; parts: { label: string; count: number; /** "1 approved, 1 awaiting approval" */ stand?: string }[] } | null;
  evidence: AnalysisEvidence[];
  /** what to watch across several papers read together */
  watch?: { text: string; sources: number[]; proven: boolean }[];
  /** the papers a person ticked, or a summary is about: pages opened, counted by code; `told`: false when the summary has no card for it */
  read?: { document_id: string; name: string; pages: number; of: number | null; told?: boolean }[];
  /** ticked papers that may not be read for this answer (never named) */
  left_out?: number;
  /** corrections people gave to earlier answers, that the AI had for this one */
  lessons?: { id: number; said: string; day: string }[];
  /** numbers in the answer that code found nowhere */
  unchecked: string[];
  /** Sums the app did again, only with numbers from the opened pages. */
  sums?: { result: string; sum: string; gives: string }[];
  /** stated numbers of questions that match no list of questions the answer names */
  uncounted?: string[];
  /** the app's own rule, shown when the answer speaks of approving or sending */
  check_first?: string | null;
  /** of all questions the answer names (`named` in all): those approved, sent, closed or with a reply on record */
  settled?: string[];
  named?: number;
  /** every question any sentence or list of the answer names: its short number and id */
  names?: Record<string, string>;
  seconds: number; papers: number; pages: number; questions: number; closed: number; drafts_out?: number;
}

/** A question the app knows whole, answered at once by code (`chat_quick.py`). */
export interface QuickRecords {
  parts: { head: string; points: { text: string; to: string | null }[] }[];
  next: { label: string; ask: string; note: string | null } | null;
  how: string[];
}

export interface QueryRecords {
  summary: string;
  rows: { id: string; ref: string; title: string; received: string | null; status: string; deadline: string | null; late: boolean; next_action: string; why?: string; short?: string }[];
  /** the sentences of the summary a reader must see before acting (absent in older answers) */
  caution?: string[];
  /** the lines about how it was counted, not needed at the first look */
  how?: string[];
  /** how many of each kind the answer names, counted by code */
  kinds?: { kind: string; count: number }[];
  /** how many of the first rows are shown open, each with why it comes first; 0: all of them (absent in older answers) */
  start?: number;
  more: number;
  view: string | null;
  view_count: number | null;
}

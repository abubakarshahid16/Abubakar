import { hasArrayField, request, type Result } from "./core";

/** One sentence of the letter: its words, its evidence number (null for a heading) and whether a check failed on it. */
export interface LetterPiece { t: string; n: number | null; flag: boolean;
  /** An item's heading sentence ("Free height – clarified."), on a line of its own (`technical_query_letter.item_heading`). */
  head?: boolean;
  /** Numbers in this sentence that stand on no page the AI read as text (`technical_query_run_notes`): said beside it while the checks are shown. */
  numbers?: string[];
  /** What it says was read from a picture of a page, so no words prove it: said beside it while the checks are shown. */
  picture?: boolean }
/** The evidence of one sentence of the letter (team only): rule 4's class, its sources with quotes and its check labels. */
export interface LetterEvidence { n: number; sentence: string; class: string; class_words: string; flag: boolean; in_letter: boolean; after?: number | null; why?: string | null; checks: string[]; quotes?: string[]; sources: Array<{ label?: string | null; document_id?: string | null; document?: string | null; source_kind?: string | null; page?: string | number | null; quote?: string | null; locator?: string | null; authority_words?: string | null }> }
/** A reply in two layers (`technical_query_letter.split`): the letter a senior engineer signs and, beside it, its evidence. */
export interface ReplyLetter { header: string | null; text: string; lines: LetterPiece[][]; evidence: LetterEvidence[]; flagged: number; checks?: string[];
  /** For COMPANY's engineer only: never in the letter, the contractor's form or an e-mail. */
  notes?: LetterPiece[][];
  /** Who asks whom, the frame the reply was written in ("Interface query from another project's contractor (read by the AI, to be checked)"; `technical_query_direction`); null for an older draft. */
  direction?: string | null }

/** One sentence of the reply a check could not confirm; `can_check` false: wrong as it stands, it is corrected. */
export interface CheckMail { at: string; state: "sending" | "sent" | "failed" | "uncertain"; kind: "ready" | "decide"; version: number | null; /** Its letter reads as the one of now (ticking a sentence makes a new version, not another letter). */ same_letter?: boolean; /** An approved reply that a person sent to be passed on, not a check. */ passed_on?: boolean; answers: { words: string; at: string }[] }

/** The button that sends a reply to COMPANY's own engineer: on, or the one reason that it is off and what to do about it. */
export interface CheckSend { can: boolean; why: string | null; go: "google" | "setting" | null; /** This person may ask Google for the permission right here. */ mailbox_id: string | null }
export interface CheckMailPreview { subject: string; html: string; attachment: string }

export interface CheckMailSetting {
  address: string | null; on: boolean; own_engineer: boolean; per_day: number;
  /** why nothing goes out now, in plain words */
  problem: string | null;
  mailbox_id: string | null; needs_permission: boolean; can_grant: boolean; sent_today: number; last_at: string | null;
  /** replies whose e-mail failed as often as it is tried */
  gave_up: number;
  /** replies never mailed: the paper reads like a claim or another letter, or its source is the client's register */
  left_out: number;
}

export interface HeldSentence { n: number; kinds: string[]; sentence: string; sources?: string[]; why?: string; can_check?: boolean }

export interface TechnicalQuery {
  id: string;
  subject: string;
  contractor_name: string | null;
  department: string | null;
  /** Read from the subject by code: TQ (technical query), CFC (conflict finding clarification) or IQ, the running number, the discipline code, the short title. */
  ref_type?: string | null;
  ref_number?: string | null;
  /** The query's number as the contractor wrote it (zeros and an IQ letter kept): the one the Word letter prints too. */
  ref_display?: string | null;
  discipline_code?: string | null;
  /** The contractor code inside the subject's number, read by the same code (shown beside an empty Contractor field). */
  contractor_code?: string | null;
  /** Which engines may write a draft now; Claude with the plain reason when it cannot (no credit, switched off). */
  /** `via` "mcp": the Claude app connected to this computer writes the reply (no Claude API cost); `note` says so in words. */
  /** `look_minutes`: with nothing ticked, the Claude app first looks through the documents, up to this many minutes. */
  draft_engines?: { claude?: { available: boolean; why?: string | null; via?: string | null; note?: string | null; look_minutes?: number | null; connected?: boolean | null; sign_in_ends?: string | null }; local?: { available: boolean } | null; claude_only?: boolean | null } | null;
  title_short?: string | null;
  /** What the query is about, in the contractor's own words, when its subject is only a number or a file name (worked out by the server). */
  about?: string | null;
  /** 1 when the subject carried no TQ, CFC or IQ number: kept, and flagged for a person. */
  needs_person?: number | null;
  /** In the list: who wrote the latest reply ("claude", "local": the older AI on this computer, "person"); null without a reply. */
  reply_by?: string | null;
  /** Worked out by the server at read time: the stored status says "drafting", nothing is queued or running, and a person is next. */
  waiting_on_person?: boolean | null;
  routing_source?: string | null;
  assignee_user_id: string | null;
  /** The email's own question, as received. */
  extracted_question: string | null;
  attachment_context?: Array<{ filename: string; page: number; text: string }>;
  /** A clean question the system proposes; a guess until an engineer confirms it. */
  proposed_question?: string | null;
  /** The questions the local model found in the attachment, one by one with their page. Proposals only: the engineer ticks and confirms. */
  proposed_questions?: Array<{ question: string; filename: string | null; page: number | null }>;
  /** "model_unavailable" when the local model could not propose any. */
  proposal_note?: string | null;
  /** Which attachment pages were read for questions, and which were not (a visible mark: nothing is cut without saying so). */
  attachment_reading?: Array<{ filename: string; pages_read: number; page_count: number | null; line: string }>;
  /** The newest "prepare evidence" job: it runs in the background, one at a time, and waits for a running review. */
  evidence_job?: { id: string; state: "queued" | "running" | "done" | "failed"; progress_done: number; progress_total: number; label: string | null; error: string | null } | null;
  /** How many contracts the evidence search covered: "Searched N of N contracts, hits in M." */
  evidence_coverage?: { searched: number; of: number; hits_in: number; failed: number; line: string; matching_passages?: number; key_terms?: number; /** The best passage's own reranker score: a number from the search, never a verdict. */ top_rerank_score?: number | null; /** What the form itself cites, looked up first: one plain line per citation (builders A and C). */ cited_first?: string[] | null } | null;
  confirmed_question?: string | null;
  confirmed_question_by?: string | null;
  confirmed_question_at?: string | null;
  status: string;
  resolution_reason?: string | null;
  priority: string;
  /** What COMPANY has written in the contractor's form already; the app never writes over it. */
  company_text?: string | null;
  received_at: string;
  due_at: string | null;
  /** The query's line in the correspondence inbox, worked out by the server. */
  inbox?: QueryInbox | null;
  extracted_question_main?: string | null;
  extracted_question_folded?: string | null;
  email_question_note?: string | null;
  messages?: Array<{ id: string; is_inbound?: number | boolean; internal_review?: boolean; body_main?: string; body_folded?: string; from_address: string; to_addresses: string[]; cc_addresses: string[]; sent_at: string | null; received_at: string; subject: string; body: string; raw_message_hash: string | null; attachments: Array<{ id: string; filename: string; media_type?: string | null; inline_picture?: number | boolean; picture_not_read?: boolean; size_bytes: number; document_id: string | null; filed_at?: string | null; scan_status: string; scan_detail?: string | null; parse_status: string }> }>;
  /** What a Claude draft may use, by the draft route's own rule (kept, current revision, not an attached file, readable): the contracts
   *  the engineer may tick, the held standards that go with them, and kept documents still waiting for their revision to be confirmed. */
  claude_documents?: { contracts: Array<{ document_id: string; name: string }>; standards: Array<{ document_id: string; name: string }>; waiting_revision: number } | null;
  evidence?: Array<{ id: string; document_id: string; page_start: number | null; /** The pages the quote check matched ("page 12", "pages 12-13"), read by the server. */ pages_label?: string; quote_page_start?: number | null; quote_page_end?: number | null; /** The clause heading the passage stands under ("6.1 Painting"), read by code; null when none was found. */ locator?: string | null; /** How many of the question's key terms the passage holds, out of `match_terms`; `match_ok` 1 when at least half. */ match_count?: number | null; match_terms?: number | null; match_ok?: number | null; /** Which source the passage comes from (owner, 26 Nov 2026): "contract document", "company standard", "standard" or "document", and its number or name. */ source_kind?: string | null; source_name?: string | null; /** What the source IS (owner, 2 Dec 2026, corrective action 2): "contract requirement", "engineering standard", "approved COMPANY position ...", "contractor's document, not a COMPANY requirement", ...; with its class id. */ authority?: string | null; authority_words?: string | null; /** False when found for an earlier wording of the question (builder A). */ for_current_question?: boolean | null; /** The request item the passage was found for, 1-based into `ready.items`; null for the whole request (builder A, 27 Nov 2026). */ item_no?: number | null; /** True when found for this wording but not given to the draft: not on the question's subject by a word check (goal 17). */ not_given_to_draft?: boolean | null; /** The number by which the query itself names this source's document (technical_query_named), else null. */ named_number?: string | null; /** The standard is held in two editions: whether the other one says the same, for the engineer (only beside a source the reply cites). */ other_edition?: string | null; exact_quote: string; evidence_state: string; supersession_state: string }>;
  /** True when the signed-in person holds the technical-query reviewer role. The server enforces it. */
  can_review?: boolean;
  drafts?: Array<{ id: string; version: number; answer: string; assumptions_json: string; unresolved_json: string; citations_json: string; model: string | null; /** The wording this draft answers (builder A, 26 Nov 2026). */ question?: string | null; /** True when a model wrote it, false when an engineer typed it. */ system?: boolean | null; /** Who wrote it, from its own record (`technical_query_writer`, `model_words`). */ written_by?: string | null; /** The reply in two layers: the clean letter and the evidence of each sentence (`technical_query_letter`). */ letter?: ReplyLetter | null;
    /** Read at the time of the request (nothing stored): true for the newest draft only; the older ones are replaced by it. */ is_current?: boolean; replaced_by_newer?: boolean;
    /** True when it was written for a different wording than the one used now; null when it does not say. */ for_earlier_wording?: boolean | null }>;
  /** The engineer's own wording, saved but not confirmed (builder A, 26 Nov 2026). */
  edited_question?: string | null;
  /** The wording the current evidence was found for. */
  evidence_question?: string | null;
  /** What the system works from and how far it has got (builder A, owner 26 Nov 2026: question, evidence and draft always ready). */
  ready?: {
    /** How many key words the current question holds (lead-5's 1f): a source scored against more was searched for a longer text. */
    question_terms?: number | null;
    question: string;
    question_source: "confirmed" | "edited" | "proposed" | "none";
    evidence: "ready" | "refreshing" | "none" | "failed";
    evidence_fresh: boolean;
    draft: "ready" | "refreshing" | "none" | "not_written" | "waiting_app";
    draft_fresh: boolean;
    draft_note?: string | null;
    /** The reply shown is an AI draft from before today's checks, and today's rewrite of it was stopped. */
    draft_old?: boolean | null;
    approval_hold?: string | null;
    marks?: string[];
    /** The reply was written before its search had finished (the evidence search, or the Claude app's look-through): said above it. */
    unfinished?: string[];
    /** A search runs, but the reply shown is not replaced by it (the query is no longer being drafted). */
    reply_stays?: boolean | null;
    /** What the contractor's form cites, one plain line each, and whether we hold it (builder A, 27 Nov 2026); empty when it cites nothing. */
    cited?: Array<{ line: string; held: boolean }>;
    /** The current wording's numbered requests, in order; [] for a single request (builder A, 27 Nov 2026). */
    items?: string[];
    /** COMPANY's usual cost / schedule sentence, offered beside the draft (never put in by code); `hint` when the request mentions money or time. */
    position?: { line: string; hint: string | null; reply_speaks?: boolean; proposed?: string | null; proposed_label?: string } | null;
  } | null;
  /** Of the numbered requests, how many have a kept source / any source not rejected, counted from the stored sources of the current wording;
   *  null when the request has no numbered items or no source carries an item number (nothing is then claimed). */
  item_sources?: { items: number; with_kept_source: number; with_found_source: number } | null;
  /** The sentences of the latest reply that hold its approval (`technical_query_checked`). */
  /** The checks by COMPANY's own engineer by e-mail, newest first (`technical_query_check_mail`). */
  check_mails?: CheckMail[];
  /** null: this person may not send it. */
  check_send?: CheckSend | null;
  /** Sentences of the letter that may show the contractor a way to a claim: a hint for a person, never proof. */
  claim_ways?: string[];
  reply_holds?: { draft_id: string; points: HeldSentence[] } | null;
  decisions?: Array<{ decision: string; comment: string | null; created_at: string }>;
  source_access_revoked?: boolean;
  /** True when the attachment text was left out because the signed-in person may not read that attachment. */
  attachment_text_hidden?: boolean;
  /** Other queries the request names, looked up with the caller's own visibility (technical_query_refs, builder A, 27 Nov 2026):
   *  `held` false = not held here; held with no query_id = held, but outside what the caller may open (subject and status withheld). */
  cross_refs?: Array<{ reference: string; held: boolean; query_id: string | null; status: string | null; subject: string | null }>;
}

export type InboxStatus = "In progress" | "Draft" | "Awaiting approval" | "Approved" | "Reply on record" | "Sent" | "Failed" | "Closed";

/** One query in the correspondence inbox (`technical_query_inbox.py`). Times are UTC as stored; every day is a Saudi day. */
export interface QueryInbox {
  /** The first e-mail. */
  received_at: string | null;
  /** The latest e-mail after the first; null when there is none. */
  follow_up_at: string | null;
  /** The newest of the two: the list's order. */
  latest_at: string | null;
  /** The day the query stands under. */
  day: string | null;
  status: InboxStatus;
  deadline: string | null;
  /** confirmed: a person set it; form: read from the contractor's form; uncertain: a person must confirm it; reading: not read yet. */
  deadline_state: "confirmed" | "form" | "uncertain" | "none" | "reading";
  deadline_note: string | null;
  /** Below 0: overdue. Null: no certain date, or nothing is owed any more. */
  days_left: number | null;
  next_action: string;
  /** A reply known from outside the app: a register or an e-mail records one, or COMPANY's text stands unsigned in the form. */
  /** Approved, but COMPANY's own text stands in the form and nobody has said which of the two goes out. */
  compare_first?: boolean;
  /** Approved, but its e-mail is held for another reason. */
  on_hold?: boolean;
  on_record?: { state: "replied" | "company_text"; replied_on: string | null; held: boolean; source: string } | null;
  /** Made to try the app: in no figure of work. */
  test?: boolean;
}

export interface TechnicalQueryFilters {
  status?: string;
  contractor?: string;
  department?: string;
  assignee_user_id?: string;
  received_from?: string;
  received_to?: string;
  evidence_state?: string;
  ref_type?: string;
  discipline?: string;
  number?: string;
  needs_person?: boolean;
}

export interface MailboxImportJob {
  id: string;
  kind: "import" | "poll";
  state: "queued" | "running" | "done" | "failed";
  total: number;
  done: number;
  failed: number;
  error: string | null;
  failures: Array<{ subject: string; reason: string }>;
  /** Messages imported (or already held): `done` less the listed messages that were not ones to import. */
  imported?: number;
  /** {reason: count} of listed messages that were not imported (sent from this mailbox, not under the label). */
  skipped?: Record<string, number>;
  /** The queries this mailbox's messages are in (replies and forwards with the same number join one query). */
  queries?: number | null;
  /** The messages of this mailbox stored now (any import or poll). */
  messages?: number | null;
  /** False for an import that ran before skipped messages were counted by reason. */
  reasons_recorded?: boolean;
}

/** The finished import in one sentence, every count with its boundary: "77 messages in 33 queries: 36 imported, 40 our replies, added to
 *  their query (sent by us), 1 failed." A listed message that was not imported is never called imported. */
export function importDoneWords(job: MailboxImportJob): string {
  if (job.reasons_recorded === false) {
    // an import that ran before the reasons were counted: never "imported N of N"; what is stored is said, and that the rest is unknown
    const stored = typeof job.messages === "number" ? job.messages : null;
    const where = typeof job.queries === "number" ? ` of ${job.queries} ${job.queries === 1 ? "query" : "queries"}` : "";
    const held = stored === null ? "" : `; ${stored} stored as messages${where}`;
    const rest = stored === null ? job.total : Math.max(0, job.total - stored);
    return `Import finished: processed ${job.total} messages${held}; the reason the other ${rest} were not stored was not recorded for this import (it ran before this was counted).`;
  }
  const parts = [`${job.imported ?? job.done} imported`];
  for (const [why, n] of Object.entries(job.skipped ?? {})) if (n > 0) parts.push(`${n} ${why}`);
  if (job.failed) parts.push(`${job.failed} failed`);
  const where = typeof job.queries === "number" ? ` in ${job.queries} ${job.queries === 1 ? "query" : "queries"}` : "";
  return `Import finished: ${job.total} messages${where}: ${parts.join(", ")}.`;
}

export interface TechnicalQueryMailbox {
  id: string;
  email: string;
  connection_state: string;
  label_id: string | null;
  last_checked_at?: string | null;
  status_note?: string | null;
  /** When the app gave up on an e-mail it could not read in, the newest first: each may be a query that is in no list. */
  given_up?: string[];
  /** New e-mails of the inbox that the app did not take in, because nothing in them names a query or a letter: a person decides. */
  not_taken?: Array<{ id: string; subject: string | null; received_at: string | null }>;
  import_job?: MailboxImportJob | null;
}

export type RoutingRuleType = "contractor_code" | "discipline" | "domain" | "address";
export interface RoutingRule { id: string; match_type: RoutingRuleType; match_value: string; contractor_name: string | null; department: string | null }
export interface GmailLabel { id: string; name: string; type: string }
export interface TechnicalQueryAssignee { id: string; display_name: string }

function queryPath(filters: TechnicalQueryFilters): string {
  const values = Object.entries(filters).filter(([, value]) => Boolean(value)).map(([key, value]) => [key, String(value)]);
  const params = new URLSearchParams(values as [string, string][]);
  return `/technical-queries${params.size ? `?${params}` : ""}`;
}

export type ReturnedDocument = {
  kind: "word" | "pdf" | "letter";
  approved: boolean;
  /** "AI draft, to be checked by an engineer" until an engineer approves; null after. */
  label: string | null;
  filename: string;
  /** Where the answer was written, in one plain sentence. */
  sentence: string;
  placed: "in_form" | "appended" | "letter";
  fallback: string | null;
  attachment_id: string | null;
  choices: Array<{ attachment_id: string; filename: string | null; kind: string }>;
  /** The way-back switch TQ_EML_EXPORT_ENABLED: false hides the whole reply-email block. */
  email_enabled: boolean;
  /** One plain line when the To address deserves a second look (no-reply address, or a later mail from someone else). */
  email_caution: string | null;
  email_ready: boolean;
  email_why_not: string | null;
  /** Held only because a reply is already on record outside the app: the person may say they looked at it. */
  email_on_record?: boolean;
  /** An open point holds the e-mail of this approved reply; `email_may_hold`: this person may put or settle one. */
  email_held?: boolean;
  email_may_hold?: boolean;
  email_how: string;
  reply_text: string | null;
  /** The reply email's one address: the original sender of this query (null: none usable). */
  email_to: string | null;
  /** Where that address comes from, in plain words. */
  email_to_from: string;
  /** Who the LATEST received email was copied to: shown, never put on the reply. */
  email_cc: string[];
  /** The contractor's e-mail as it will be, to read before the approval. */
  email_subject?: string | null;
  email_body?: string | null;
  email_in_thread?: boolean;
  /** The draft for internal engineering review: its own e-mail, status and permission. */
  review?: { to: null; to_words: string; subject: string; body: string; attachment: string; in_thread: boolean; permitted: boolean; locked: string; draft_id: string; status: string; sent_at: string | null } | null;
  /** The test copy to the connected mailbox itself; null or missing while TECHNICAL_QUERY_TEST_SEND_ENABLED is off (nothing is shown). */
  test_send?: TestSend | null;
};
/** One corrected Word file and what became of it. */
export type WordReplyResult = { filename: string; query_id: string | null; reference: string | null; state: "loaded" | "same" | "refused"; words: string };
export type TestSendResult = { state: string; words: string; at: string | null };
/** The one extra address a test copy may go to; `address` null: none is set. `problem`: why it is not used now. */
export type TestAddress = { address: string | null; set_by: string | null; set_at: string | null; problem: string | null };
/** Can a test copy of the approved reply be sent now, to which addresses, and why not. */
export type TestSend = {
  ready: boolean;
  why_not: string | null;
  /** The connected mailbox this query came from. */
  to: string | null;
  /** The stored test address; null or missing: none is set. The server accepts these two addresses and no other. */
  test_to?: string | null;
  subject: string;
  attachment: string;
  mailbox_id: string | null;
  draft_id: string;
  needs_permission: boolean;
  can_grant: boolean;
  /** The last result of this version for the mailbox, and for the test address. */
  last: TestSendResult | null;
  test_last?: TestSendResult | null;
  can_set_test_address?: boolean;
};
export type ReturnedDocumentView = { pages: string[]; total_pages: number; html: string | null; note: string | null; /** The page the reply was written on (1-based), when known: the viewer opens there. */ reply_page?: number | null };

/** The download address of the returned document, or of the reply email made from it (only after approval). */
export function returnedFileHref(id: string, attachmentId: string | null | undefined, what: "file" | "email" | "word" | "review"): string {
  const base = `/api/technical-queries/${encodeURIComponent(id)}/${what === "email" ? "reply-email.eml" : what === "review" ? "review-email.eml" : `returned-document/${what}`}`;
  return attachmentId ? `${base}?attachment_id=${encodeURIComponent(attachmentId)}` : base;
}

/** One place the letter rests on (`technical_query_deciding`): its page and the neighbours in full. `used`: the letter quotes it; `near`: the clause as the app finds it. */
export interface LetterClause { document_id: string; document: string; page: number; quotes: string[]; sentences: string[]; more_sentences: number; /** Empty when its words are not in the text (a drawing): its page is opened instead. */ pages: { page: number; pieces: { t: string; used: boolean; near: boolean }[] }[] }
export interface LetterClauses { draft_id: string | null; clauses: LetterClause[]; /** How many are shown at once. */ first: number; /** Sources in papers this person may not open. */ closed: number }
export const letterClauses = (id: string): Promise<Result<LetterClauses>> => request(`/technical-queries/${encodeURIComponent(id)}/letter-clauses`, undefined, hasArrayField("clauses"));

export const technicalQueriesApi = {
  list: (filters: TechnicalQueryFilters = {}): Promise<Result<{ items: TechnicalQuery[]; can_review?: boolean | null; /** The Saudi day the list was read on. */ today?: string | null }>> =>
    request(queryPath(filters), undefined, hasArrayField("items")),
  metrics: (filters: Omit<TechnicalQueryFilters, "status"> = {}): Promise<Result<Record<string, number>>> =>
    request(queryPath(filters).replace("/technical-queries", "/technical-queries/metrics")),
  mailboxes: (): Promise<Result<{ items: TechnicalQueryMailbox[] }>> =>
    request("/technical-queries/providers/gmail/mailboxes", undefined, hasArrayField("items")),
  startGmail: (): Promise<Result<{ authorization_url: string }>> =>
    request("/technical-queries/providers/gmail/oauth/start"),
  /** Google's page that asks for the send permission of one connected mailbox (the test copy to itself). */
  startGmailSend: (mailboxId: string): Promise<Result<{ authorization_url: string }>> =>
    request(`/technical-queries/providers/gmail/oauth/start?sending_for=${encodeURIComponent(mailboxId)}`),
  testAddress: (): Promise<Result<TestAddress>> => request("/technical-queries/test-address"),
  /** Administrator only. null clears it. */
  setTestAddress: (address: string | null, notContractor = false): Promise<Result<TestAddress>> =>
    request("/technical-queries/test-address", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ address, not_contractor: notContractor }) }),
  /** Finished replies go by themselves to COMPANY's own engineer. Administrator only. */
  checkMail: (): Promise<Result<CheckMailSetting>> => request("/technical-queries/check-mail"),
  setCheckMail: (body: { address: string | null; own_engineer: boolean; on: boolean; per_day: number }): Promise<Result<CheckMailSetting>> =>
    request("/technical-queries/check-mail", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  /** A test copy of the approved reply to the connected mailbox itself or the stored test address. The server refuses every other address. */
  sendTest: (id: string, body: { draft_id: string; mailbox_id: string; to: string; idempotency_key: string; attachment_id: string | null; send_again: boolean }): Promise<Result<TestSendResult & { sent: boolean }>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/send`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  /** The end of the Google connection: the app's own return page posts what Google sent, as a same-site request (so the sign-in cookie goes). */
  completeGmail: (body: { code?: string | null; state?: string | null; error?: string | null }): Promise<Result<{ result: "connected" | "admin_must_allow"; mailbox_id: string | null }>> =>
    request("/technical-queries/providers/gmail/oauth/complete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  gmailLabels: (mailboxId: string): Promise<Result<{ items: GmailLabel[] }>> =>
    request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/labels`, undefined, hasArrayField("items")),
  /** "Check now": queues one poll; answers at once. */
  prepareAllPlan: (): Promise<Result<PrepareAll>> => request(`/technical-queries/prepare-all`),
  prepareAllStart: (): Promise<Result<PrepareAll>> => request(`/technical-queries/prepare-all`, { method: "POST" }),
  /** Items the library treated as answered under an earlier rule, which an engineer may put back (counts nothing: only what the person may read). */
  reopenOffers: (): Promise<Result<{ items: ReopenOffer[]; boundary: string }>> => request(`/technical-queries/reopen-offers`, undefined, hasArrayField("items")),
  /** One click by an engineer: puts one such item back for review. A second click answers "nothing_to_do". */
  reopenForReview: (documentId: string): Promise<Result<{ result: "reopened" | "linked" | "nothing_to_do"; query_id: string | null }>> =>
    request(`/technical-queries/reopen/${encodeURIComponent(documentId)}`, { method: "POST" }),
  /** A person has looked in the mailbox at the e-mails the app could not read in. */
  givenUpSeen: (mailboxId: string, upTo: string): Promise<Result<{ items: TechnicalQueryMailbox[] }>> => request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/given-up-seen?up_to=${encodeURIComponent(upTo)}`, { method: "POST" }),
  /** A person says what such an e-mail is: a question to read in now, or none. */
  notTaken: (mailboxId: string, messageId: string, readItIn: boolean): Promise<Result<{ items: TechnicalQueryMailbox[] }>> =>
    request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/not-taken/${encodeURIComponent(messageId)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ read_it_in: readItIn }) }),
  importAgain: (mailboxId: string): Promise<Result<{ import_job: string }>> =>
    request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/import-again`, { method: "POST" }),
  checkNow: (mailboxId: string): Promise<Result<{ import_job: string }>> =>
    request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/check-now`, { method: "POST" }),
  activateGmailLabel: (mailboxId: string, labelId: string): Promise<Result<{ imported: number; connection_state: string; import_job?: string | null }>> =>
    request(`/technical-queries/providers/gmail/mailboxes/${encodeURIComponent(mailboxId)}/activate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label_id: labelId }) }),
  get: (id: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}`),
  assignees: (): Promise<Result<{ items: TechnicalQueryAssignee[] }>> =>
    request("/technical-queries/assignees", undefined, hasArrayField("items")),
  assign: (id: string, assigneeUserId: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/assignment`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ assignee_user_id: assigneeUserId }) }),
  triage: (id: string, fields: { contractor_name: string | null; department: string | null; priority: string; due_at: string | null }): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/triage`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(fields) }),
  /** A person confirms or corrects the response deadline; null takes it back, and the form's own date shows again. */
  setDeadline: (id: string, deadline: string | null): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/deadline`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ deadline }) }),
  /** Files a mailbox attachment into the library on purpose, with a role (until then it stays out of search, Chat and the review picker). */
  fileIntoLibrary: (id: string, attachmentId: string, role: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/attachments/${encodeURIComponent(attachmentId)}/file-into-library`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role }) }),
  /** Save the engineer's wording WITHOUT confirming it; the server finds the sources again and writes a new local draft (builder A). */
  saveQuestion: (id: string, question: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/question`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) }),
  confirmQuestion: (id: string, question: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/confirm-question`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) }),
  classifyEvidence: (id: string, evidenceId: string, evidenceState: string, supersessionState: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/evidence/${encodeURIComponent(evidenceId)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ evidence_state: evidenceState, supersession_state: supersessionState }) }),
  /** The cited sources kept and the others not used, in ONE request: all are saved or none is. */
  keepAndReject: (id: string, keep: readonly { id: string; supersession_state: string }[], reject: readonly { id: string; supersession_state: string }[]): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/evidence`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decisions: [
      ...keep.map((e) => ({ evidence_id: e.id, evidence_state: "verified", supersession_state: e.supersession_state })),
      ...reject.map((e) => ({ evidence_id: e.id, evidence_state: "rejected", supersession_state: e.supersession_state })),
    ] }) }),
  routingRules: (): Promise<Result<{ items: RoutingRule[] }>> =>
    request("/technical-queries/routing-rules", undefined, hasArrayField("items")),
  saveRoutingRule: (rule: Omit<RoutingRule, "id">): Promise<Result<{ items: RoutingRule[] }>> =>
    request("/technical-queries/routing-rules", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(rule) }),
  deleteRoutingRule: (id: string): Promise<Result<{ items: RoutingRule[] }>> =>
    request(`/technical-queries/routing-rules/${encodeURIComponent(id)}`, { method: "DELETE" }),
  prepareEvidence: (id: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/prepare-evidence`, { method: "POST" }),
  /** `engine: "claude"` sends only `documentIds` (the contract documents the engineer chose for this one query) and is refused while the server's draft engine is local. */
  generateDraft: (id: string, engine: "local" | "claude" = "local", documentIds: string[] = [], remark?: string): Promise<Result<TechnicalQuery>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/generate-draft`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ engine, document_ids: documentIds, in_line: engine === "claude" && !documentIds.length, ...(remark ? { remark } : {}) }) }),
  /** Stop the Claude app's investigation of a query now: the reply is written from what it found (`technical_query_agent`). */
  /** How far the Claude app's look-through of a query has got (counts only); `running` false when none runs. */
  investigation: (id: string): Promise<Result<{ running: boolean; requests: number; sources: number; seconds: number; reply_version?: number }>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/investigation`),
  stopInvestigation: (id: string): Promise<Result<{ stopped: boolean }>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/stop-investigation`, { method: "POST" }),
  /** The reply inside the contractor's own Word or PDF form (owner, 22 Dec 2026): what was made and where the answer is. */
  returnedDocument: (id: string, attachmentId?: string | null): Promise<Result<ReturnedDocument>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/returned-document${attachmentId ? `?attachment_id=${encodeURIComponent(attachmentId)}` : ""}`, undefined, hasArrayField("choices")),
  /** Pictures of that document's pages for the in-app viewer (or, with no converter on the computer, its words). */
  returnedDocumentView: (id: string, attachmentId?: string | null): Promise<Result<ReturnedDocumentView>> =>
    request(`/technical-queries/${encodeURIComponent(id)}/returned-document/view${attachmentId ? `?attachment_id=${encodeURIComponent(attachmentId)}` : ""}`, undefined, hasArrayField("pages")),
  /** A query entered by hand with its papers, so the feature works with no mailbox. */
  createByHand: (form: FormData): Promise<Result<{ item: TechnicalQuery; uploaded: number }>> =>
    request("/technical-queries/manual", { method: "POST", body: form }),
  /** A reviewer read one held sentence beside its source: a new version of the reply without that sentence's label. Nothing is approved. */
  checkSentence: (id: string, draftId: string, point: { n: number; sentence: string }): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/drafts/${encodeURIComponent(draftId)}/checked`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(point) }),
  lookedAtRecord: (id: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/on-record-looked`, { method: "POST" }),
  holdEmail: (id: string, why: string | null): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/email-hold`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ why }) }),
  createDraft: (id: string, answer: string, basedOn: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/drafts`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer, based_on: basedOn }) }),
  decide: (id: string, decision: string, draftId?: string, comment?: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/decisions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(comment ? { decision, draft_id: draftId, comment } : { decision, draft_id: draftId }) }),
  /** A corrected Word form: the server finds its query by the number printed in it and stores it as the newest reply. */
  loadWordReply: (file: File): Promise<Result<WordReplyResult>> => { const body = new FormData(); body.append("file", file); return request("/technical-query-word-replies", { method: "POST", body }); },
  checkMailPreview: (id: string): Promise<Result<CheckMailPreview>> => request(`/technical-queries/${encodeURIComponent(id)}/check-mail-preview`),
  /** Sends the reply on the page to the one stored address of COMPANY's own engineer. The server knows the address; none is given here. */
  sendCheckMail: (id: string, draftId: string, approved: boolean): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/check-mail-send`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ draft_id: draftId, approved }) }),
  /** The person sent the internal review e-mail from their own mail program: recorded once per version. */
  reviewSent: (id: string, draftId: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/review-sent`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ draft_id: draftId }) }),
  confirmResolution: (id: string): Promise<Result<TechnicalQuery>> => request(`/technical-queries/${encodeURIComponent(id)}/confirm-resolution`, { method: "POST" }),
};

type QueryAttachment = { filename: string; media_type?: string | null; inline_picture?: number | boolean; picture_not_read?: boolean; document_id: string | null; parse_status: string; scan_status: string; scan_detail?: string | null };

/** A picture shown inside the mail body (a signature logo): counted apart, never an attachment to read. */
export const isInlinePicture = (a: { inline_picture?: number | boolean }) => a.inline_picture === 1 || a.inline_picture === true;

/** Why an attachment of a query was NOT read, in plain words, or null when it was read (its paper is in and ready). Nothing is silently
 *  missing: a picture, a macro file, a Word file and an unread PDF are each named (lead-4, 26 Nov 2026). */
export function notReadWhy(a: QueryAttachment): string | null {
  const name = a.filename.toLowerCase();
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
  if (a.parse_status === "split") return "holds several queries: each one now has its own entry and its own pages";
  if (a.document_id && a.parse_status === "ready") return null;
  if (a.scan_status === "zip_opened") return null; // its files are listed beside it
  if (a.scan_status === "zip_not_opened") return `zip file, not opened: ${a.scan_detail ?? "it could not be read"}`;
  // a person stopped its reading (Documents page): said plainly, never "not read yet"
  if (a.document_id && a.parse_status === "stopped") return "this attachment was stopped before it was fully read";
  if (/^(xlsm|xltm|docm|dotm|pptm|potm|ppsm|xlam|ppam)$/.test(ext) || /macroenabled/i.test(a.media_type ?? "")) return "macro file, not opened";
  if ((a.media_type ?? "").startsWith("image/") || /^(png|jpe?g|gif|bmp|tiff?|webp|heic)$/.test(ext)) return "picture, not read";
  if (!a.document_id && a.scan_status === "static_check_unreadable" && /^[A-Z]/.test(a.scan_detail ?? "") && /^(docx|pdf|zip)$/.test(ext)) return `not stored and not read: ${(a.scan_detail ?? "").replace(/\.$/, "")}. Open the e-mail itself`;
  if (ext === "docx") {
    if (a.scan_status === "static_check_flagged") return "Word with active content, its text is not used";
    if (a.scan_status === "static_check_unreadable") return "Word, could not be checked";
    return a.parse_status === "failed" ? "Word, could not be read" : "Word, not read yet";
  }
  if (/^(doc|dotx|rtf|odt)$/.test(ext)) return `older Word format (.${ext}), not read: save it as .docx`;
  if (ext === "pdf") return a.parse_status === "failed" ? "PDF, could not be read" : a.scan_status === "static_check_flagged" ? "PDF with active content, its text is not used" : a.scan_status === "static_check_unreadable" ? "PDF, could not be checked" : "PDF, not read yet";
  return `${ext ? ext.toUpperCase() + " file" : "file"}, not read`;
}

/** "3 of 7 attachments read" over every message of the query (the boundary: this query's attachments), with each one not read and why. */
export function attachmentsRead(messages: Array<{ attachments: QueryAttachment[] }> | undefined): { line: string; notRead: Array<{ filename: string; why: string }> } | null {
  const every = (messages ?? []).flatMap((m) => m.attachments);
  const all = every.filter((a) => !isInlinePicture(a) && a.scan_status !== "zip_opened"); // an opened zip is its files, counted one by one
  const sketches = every.filter((a) => isInlinePicture(a) && a.picture_not_read); // no other query's mail holds them: they may belong to the question
  const pictures = every.filter(isInlinePicture).length - sketches.length;
  if (!every.length) return null;
  const notRead = all.flatMap((a) => { const why = notReadWhy(a); return why ? [{ filename: a.filename, why }] : []; });
  const unreadFiles = notRead.length;
  notRead.push(...sketches.map((a) => ({ filename: a.filename, why: "picture in the e-mail itself, not read" })));
  const read = all.length ? `${all.length - unreadFiles} of ${all.length} attachment${all.length === 1 ? "" : "s"} read` : "No attachments";
  const signs = pictures ? `; ${pictures} signature picture${pictures === 1 ? "" : "s"}, not attachments` : "";
  const drawn = sketches.length ? `; ${sketches.length} picture${sketches.length === 1 ? "" : "s"} in the e-mail itself, not read` : "";
  return { line: `${read}${drawn}${signs}`, notRead };
}

/** More than this many people on a mail's To and Cc are folded to one line, "To/Cc: 43 people" (lead-4, 26 Nov 2026). */
export const PEOPLE_SHOWN = 5;

/** The mail's To / Cc line: in full for a few people, else one count line with the full list kept for "show". */
export function peopleLine(to: string[], cc: string[]): { lines: string[]; folded: string | null } {
  const count = to.length + cc.length;
  if (count <= PEOPLE_SHOWN) return { lines: [`To: ${to.join(", ")}`, ...(cc.length ? [`CC: ${cc.join(", ")}`] : [])], folded: null };
  return { lines: [`To/Cc: ${count} people`], folded: [`To: ${to.join(", ")}`, ...(cc.length ? [`CC: ${cc.join(", ")}`] : [])].join("\n") };
}

/** Why no question was proposed from the attachment, in plain words; never silent (lead-4, 26 Nov 2026). `hasProposal`: the form's own
 *  question section was used instead. */
export function proposalNoteWords(note: string | null | undefined, hasProposal: boolean): string | null {
  const then = hasProposal
    ? "The question below is copied from the form. Please check it."
    : "Read the attached file below and type the question.";
  if (note === "model_unavailable") return `The AI did not answer, so it suggested no question from the attached file. ${then}`;
  if (note === "none_found") return `The AI found no separate question in the attached file. ${then}`;
  if (note === "not_on_page") return `The AI's questions were not word for word on the page, so none was kept. ${then}`;
  return null;
}

/** One QUERY offered for "Reopen for review" (all its items; `document_id` is the one sent back). */
export interface ReopenOffer { document_id: string; document_ids?: string[]; reference: string; subject: string | null; what_happened: "no_query_opened" | "query_closed" }

/** What the engineer is told happened to the item under the earlier rule. */
export function reopenHappened(offer: ReopenOffer): string {
  return offer.what_happened === "query_closed" ? "Its query was closed as answered." : "No query was opened for it.";
}

/** "Prepare evidence for all unprepared queries": counts only. */
export interface PrepareAll { unprepared: number; minutes_each?: number | null; waiting_or_running: number; queued_now?: number | null }

/** The sentence said BEFORE the round starts: how many, how long each (measured, or said to be not measured), one at a time. */
export function prepareAllWords(plan: PrepareAll): string {
  const each = typeof plan.minutes_each === "number" ? `about ${plan.minutes_each} min each (measured on the last prepared queries)` : "the time per query is not measured yet";
  return `${plan.unprepared} ${plan.unprepared === 1 ? "query is" : "queries are"} not prepared yet, or were prepared by older question rules with no confirmed question (their question is proposed again from the attached form): ${each}, one at a time in the background. Prepared queries and confirmed questions are kept.`;
}

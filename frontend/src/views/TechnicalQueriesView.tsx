import { cleanPageWords, firstPageOf, plainMarkdown, usefulLocator } from "./technicalQueryPlain";
import { InfoFold } from "../components/look/LookParts";
import { APP_AWAY, TOP_SOURCES, signInNote, appAway, draftAuthor, draftEngine, querySteps, sourceWhy, writtenLocally } from "./technicalQueryEngine";
import { LIST_FOUND, itemSourcesLine, splitDrafts, statusNote, groupByItem, leadParagraphs, matchWords, pageHeaderSplit, replyBeingRewritten, mailboxChip, problemChips, approvalHold, askWords, boldSplit, decisionFor, fromSubjectHint, historyWords, markedPieces, shortQuote, wordReplyWhyNot, plainMark, citedSplit, NONE_CONFIRMED, noneConfirmed, currentSources, honestMarks, plainStatus, queryHeadline, evenTag, replyChip, numberWidth, listSubject, queryTag, sharedSource, notInText, readableLines, readyLine, notWritten, staleSources, startingText, withRequest } from "./technicalQueryQuestion";
import { classification } from "../api/client";
import { confirmBody } from "../components/classification/metadataBody";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { formatWhen } from "../format/when";
import { NEW_LOOK } from "../look";
import { REFS_MARK, TechnicalQueryCrossRefs } from "./TechnicalQueryCrossRefs";
import { TechnicalQueryPosition, withPositionLine } from "./TechnicalQueryPosition";

import { TechnicalQueriesList } from "./TechnicalQueriesList";
import { DeadlineLine } from "./TechnicalQueryDeadline";
import { QUICK_VIEWS, inboxOf, quickMatch, recordWords, statusWords, type QuickView } from "./technicalQueryInbox";
import { Button, ButtonLink, Fold, LinkButton, Notice, Row, StatusChip, TextArea } from "../components/kit/Kit";
import { OnItsWay } from "../components/kit/KitInsight";
import { TechnicalQueryRemark } from "./TechnicalQueryRemark";
import { TechnicalQueryReopenNotice } from "./TechnicalQueryReopenNotice";
import { askAgain } from "../hooks/askAgain";
import { LookThrough } from "./TechnicalQueryLookThrough";
import { MadeFold, PointsToCheck, ReplyText, RevisionLines } from "./TechnicalQueryReadableParts";
import { HeldSentences } from "./TechnicalQueryHeldSentences";
import { DecidingClauses } from "./TechnicalQueryClauses";
import { WhatNow, mailOf, withAnswer, PLACES } from "./TechnicalQueryAtAGlance";
import { LetterWithEvidence, decideNotes } from "./TechnicalQueryLetter";
import { TechnicalQueryCheckMail } from "./TechnicalQueryCheckMail";
import { TechnicalQueryApprovalStatus } from "./TechnicalQueryApprovalStatus";
import { TechnicalQueryBulkApproval } from "./TechnicalQueryBulkApproval";
import type { ApprovalMode } from "../api/replyApproval";
import { RedraftLocalReplies } from "../components/RedraftLocalReplies";
import { TechnicalQueryWordReplies } from "./TechnicalQueryWordReplies";
import { TechnicalQueryReturnedDocument } from "./TechnicalQueryReturnedDocument";
import { LINK, SourceRefs, SourceText, pageHref, pageNumber, type SourceRef } from "./TechnicalQuerySourceLinks";
import { NO_EDIT, editOf, isTyped, replyOf, takenIn, type ReplyEdit } from "./technicalQueryEdit";
import { RUN_POINT, beforeSending, pointGroups, splitMarks } from "./technicalQueryReadable";
import { attachmentsRead, importDoneWords, isInlinePicture, notReadWhy, peopleLine, prepareAllWords, proposalNoteWords, type PrepareAll } from "../api/technicalQueries";
import { technicalQueriesApi, type GmailLabel, type RoutingRule, type RoutingRuleType, type Result, type TechnicalQuery, type TechnicalQueryAssignee, type TechnicalQueryMailbox } from "../api/client";

/** The states in which the engineer's own reply can be written (the server's add_draft rule). A reply that awaits approval can be replaced by
 *  the engineer's own typed reply too (lead-4, 27 Nov 2026): it becomes the new version awaiting approval; approving is unchanged. */
const EDITABLE = ["received", "triage", "drafting", "changes_requested", "awaiting_review"];

/** An engineer has approved the reply. */
const DECIDED = ["approved", "send_pending", "sent", "awaiting_confirmation", "resolved"];

/** A source's state and its document's revision, in words (H's review of the owner's file, Q2: a bare "unknown" ended the line). */
const SOURCE_STATE_WORDS: Record<string, string> = {
  verified: "kept", proposed: "suggested, not kept yet", needs_review: "needs review", rejected: "not used",
  conflicting: "conflicts with another source", ambiguous: "unclear",
};
const REVISION_WORDS: Record<string, string> = {
  current: "latest revision", superseded: "replaced by a later revision", unknown: "revision not confirmed",
};

/** Said beside every older reply: its quotes were checked when it was written, never again against the sources now. */
const EARLIER_DRAFT_QUOTES = "Earlier draft, quotes not re-checked.";

/** Where a cited quote stands: the pages the quote check matched ("page 12", "pages 12-13"), else the stored page. */
function citeWords(citation: { page: number; pages?: string }, evidence?: { pages_label?: string }): string {
  return citation.pages || evidence?.pages_label || (citation.page > 0 ? "page " + citation.page : "page not stated");
}

function evidenceWords(evidence: { pages_label?: string; page_start: number | null }): string {
  return evidence.pages_label ?? "page " + (evidence.page_start ?? "unknown");
}

/** The ONE page a cited source opens at: the page its label states (the quote check's), so the label and the button never differ. */
function citePage(citation: { page: number; pages?: string }, evidence?: { pages_label?: string; quote_page_start?: number | null }): number | null {
  return pageNumber(firstPageOf(citeWords(citation, evidence))) ?? pageNumber(evidence?.quote_page_start) ?? pageNumber(citation.page);
}

function draftCitations(raw: string | undefined): Array<{ label: string; document_id: string; page: number; page_end?: number; pages?: string; exact_quote: string }> {
  try {
    const value: unknown = JSON.parse(raw || "[]");
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

/** The routing rules, the codes in the document number first (lead-4, 26 Nov 2026); a domain or address is the fallback. */
const RULE_WORDS: Record<RoutingRuleType, string> = {
  contractor_code: "Contractor code in the number",
  discipline: "Discipline code",
  domain: "Company domain",
  address: "Exact address",
};

const SCAN_LABELS: Record<string, string> = {
  static_check_clean: "no macros or scripts found (not a virus scan)",
  static_check_flagged: "macros or scripts found: its text is not used",
  static_check_unreadable: "could not be checked",
  not_scanned: "not checked",
  zip_opened: "the files inside are listed here",
  pending: "not checked yet",
};

/** A mail's signature, legal notices and quoted earlier mail, folded behind "show" (the server decides the cut; the full text stays stored). */
function Folded({ text }: { text?: string | null }) {
  if (!text) return null;
  return (
    <details className="mt-1 text-xs text-slateish-500" data-testid="mail-folded">
      <summary className="cursor-pointer">show signature, notices and earlier mail</summary>
      <p className="mt-1 whitespace-pre-wrap">{text}</p>
    </details>
  );
}

/** How many found questions start in the question box; the rest are folded under "N more found", to be ticked (lead-4, 26 Nov 2026). */
export const BOX_FOUND = 6;

/** A source passage, short: about two lines with the ask's words marked, and the whole passage one click away (never cut unmarked). */
function Quote({ text: whole, words }: { text: string; words: string[] }) {
  // the page's own header (document number, "Page N of M Rev X") is shown apart, small, so the quote starts with the clause (A's walk)
  const split = pageHeaderSplit(whole);
  const text = split ? split.body : whole;
  const { short, cut } = shortQuote(text, 200);
  const pieces = (t: string) => markedPieces(t, words).map((p, i) => p.hit ? <strong key={i} data-testid="quote-mark" className="font-semibold text-slateish-100">{p.text}</strong> : <span key={i}>{p.text}</span>);
  return <>
    {split && <p data-testid="quote-page-header" className="text-xs text-slateish-400">From the page header: {split.header}</p>}
    <p data-testid="quote-short" className="text-slateish-300">{pieces(short)}{cut && <span aria-label="the quote goes on">{" \u2026"}</span>}</p>
    {cut && <details data-testid="quote-full" className="mt-1"><summary className="cursor-pointer text-xs font-semibold text-signal-300">Show the whole quote</summary><p className="mt-1 whitespace-pre-wrap text-slateish-300">{pieces(text)}</p></details>}
  </>;
}

/** What "Confirm source document" does, in one line beside it (owner's live walk, 27 Nov 2026, via lead-4). */
export const CONFIRM_SOURCE_HINT = "First check it is the latest revision. Then the reply may use its quotes.";

/** A source link's own words: the document's name (and kind) and the place, never only "page N" beside a raw address (owner, 27 Nov 2026).
 *  A source with no recorded name keeps "Open source". */
export function sourceLinkLabel(name?: string | null, kind?: string | null): string {
  return name || kind ? `${name || "Unnamed document"}${kind ? ` (${kind})` : ""}` : "Open source";
}

/** The kind of query in full, above its number and subject. */
const QUERY_KIND: Record<string, string> = { TQ: "Technical Query", CFC: "Conflict Finding Clarification (CFC)" };
/** The one look of a part's title: a line above it, no box. */
const PART_TITLE = "mt-8 border-t border-ink-600 pt-6 text-lg font-semibold text-slateish-100";
/** A question longer than this many characters can be made short. */
const LONG_QUESTION = 400;
/** How many original files are linked under the question before the rest fold. */
const ORIGINALS_SHOWN = 4;

/** The contractor's own files (the received e-mail when it brought none that can be opened), one press away from the question. */
function OriginalDocuments({ query }: { query: TechnicalQuery }) {
  const base = `/api/technical-queries/${encodeURIComponent(query.id)}`;
  const received = (query.messages ?? []).filter((m) => m.is_inbound !== 0 && m.is_inbound !== false);
  const attached = received.flatMap((m) => m.attachments).filter((a) => !isInlinePicture(a));
  const files = attached.filter((a) => a.document_id)
    .map((a) => ({ key: a.id, name: a.filename, href: `${base}/attachments/${encodeURIComponent(a.id)}/original` }));
  // a file that has no page of its own to open (split into its queries, not opened) is still inside the e-mail it came in
  const inMail = received.filter((m) => m.raw_message_hash && (!files.length || m.attachments.some((a) => !a.document_id && !isInlinePicture(a))))
    .map((m) => ({ key: m.id, name: `E-mail received ${formatWhen(m.received_at)}`, href: `${base}/messages/${encodeURIComponent(m.id)}/original.eml` }));
  const links = [...files, ...inMail];
  if (!links.length) return null;
  const row = (link: (typeof links)[number]) => <li key={link.key}><a className={LINK} href={link.href} target="_blank" rel="noreferrer">{link.name}</a></li>;
  return <div data-testid="original-documents" className="mt-3 text-base">
    <p className="font-semibold text-slateish-100">Original document{links.length === 1 ? "" : "s"}</p>
    <ul className="mt-1 space-y-1">{links.slice(0, ORIGINALS_SHOWN).map(row)}</ul>
    {links.length > ORIGINALS_SHOWN && <Fold title={`${links.length - ORIGINALS_SHOWN} more`}><ul className="space-y-1">{links.slice(ORIGINALS_SHOWN).map(row)}</ul></Fold>}
  </div>;
}

/** The count line's filter named in the address, if it is one the page knows. */
function readQuick(): QuickView | null {
  try {
    const show = new URL(window.location.href).searchParams.get("show");
    return show && (QUICK_VIEWS as readonly string[]).includes(show) ? (show as QuickView) : null;
  } catch { return null; }
}

/** The list is asked for again this often, so a new e-mail and a new day show by themselves; sooner while forms are still being read. */
const LIST_AGAIN_MS = 5 * 60 * 1000;
const FORMS_AGAIN_MS = 4000;

const NOTHING = "";

export function TechnicalQueriesView({ queryId, isAdmin = false, onShow }: { queryId?: string; isAdmin?: boolean; /** The query shown goes in the address; none: the inbox. */ onShow?: (queryId?: string) => void }) {
  const [items, setItems] = useState<TechnicalQuery[]>([]);
  const [today, setToday] = useState<string | null>(null); // the Saudi day, from the server
  const [selected, setSelected] = useState<TechnicalQuery | null>(null);
  const openId = useRef<string | undefined>(undefined);
  openId.current = selected?.id;
  const [error, setError] = useState<string | null>(null);
  /** Refusals that came while the person was on another query, by query: said when they open that query again. */
  const [lateErrors, setLateErrors] = useState<Record<string, string>>({});
  const [acting, setBusy] = useState(false);
  const [waitingFor, setWaitingFor] = useState<string[]>([]); // the queries whose reply Claude is writing: the others stay usable
  const busy = acting || (selected !== null && waitingFor.includes(selected.id));
  // which file the returned-document block offers: with the contractor's form shown, the older letter is only a separate extra
  const [returnedKind, setReturnedKind] = useState<string | null>(null);
  const [emailHeld, setEmailHeld] = useState<string | null | undefined>(undefined);
  const [usingAnswer, setUsingAnswer] = useState<{ draftId: string; n: number } | null>(null);
  const [edit, setEdit] = useState<ReplyEdit>(NO_EDIT);
  /** The editor of the reply is open under its title (owner, 23 Dec 2026: one visible "Edit the response"). */
  const [editingReply, setEditingReply] = useState(false);
  /** The engineer's words; when a newer reply was saved meanwhile it is shown, the words stay in the box, and the next press saves over it. */
  const saveReply = async (id: string) => {
    const saved = await technicalQueriesApi.createDraft(id, replyOf(edit), edit.base);
    if (saved.ok && openId.current === id) setEdit(editOf(saved.data.drafts?.at(-1)));
    if (!saved.ok && !saved.disconnected && /^A newer reply/.test(saved.error.message)) {
      const now = await technicalQueriesApi.get(id);
      if (now.ok && openId.current === id) { setSelected(now.data); setEdit((typed) => ({ ...typed, base: now.data.drafts?.at(-1)?.id ?? "" })); }
    }
    return saved;
  };
  const openEditor = () => { setEditingReply(true); window.setTimeout(() => { const box = document.getElementById("technical-query-answer"); box?.focus(); box?.scrollIntoView?.({ block: "center" }); }, 0); };
  const [questionDraft, setQuestionDraft] = useState("");
  const [contractorFilter, setContractorFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [assigneeFilter, setAssigneeFilter] = useState("");
  const [fromFilter, setFromFilter] = useState("");
  const [toFilter, setToFilter] = useState("");
  const [evidenceFilter, setEvidenceFilter] = useState("");
  const [rules, setRules] = useState<RoutingRule[] | null>(null);
  const [ruleType, setRuleType] = useState<RoutingRuleType>("contractor_code");
  const [ruleValue, setRuleValue] = useState("");
  const [ruleContractor, setRuleContractor] = useState("");
  const [ruleDepartment, setRuleDepartment] = useState("");
  const [triageContractor, setTriageContractor] = useState("");
  const [triageDepartment, setTriageDepartment] = useState("");
  const [triagePriority, setTriagePriority] = useState("normal");
  const [triageDue, setTriageDue] = useState("");
  const [visibleTotal, setVisibleTotal] = useState<number | null>(null);
  const [mailboxes, setMailboxes] = useState<TechnicalQueryMailbox[]>([]);
  const [canManageGmail, setCanManageGmail] = useState(false);
  const [canReview, setCanReview] = useState(false); // from the list answer: the caller is a technical-query reviewer
  // how replies are approved (owner, 22 Dec 2026): the mode the bulk approval read from the server; null while switched off
  const [approvalMode, setApprovalMode] = useState<ApprovalMode | null>(null);
  const [bulkSelecting, setBulkSelecting] = useState(false); // selecting replies to approve: that list replaces the query rows
  /** The mailbox chip's panel (address, import counts, the import buttons) and the count line's quick filter (owner, 27 Nov 2026). */
  const [mailboxOpen, setMailboxOpen] = useState(false);
  // the count line's filter lives in the address (?show=waiting), so a bookmark or a reload keeps it (F's walk, 27 Nov 2026)
  const [quick, setQuick] = useState<QuickView | null>(() => readQuick());
  const [assignees, setAssignees] = useState<TechnicalQueryAssignee[]>([]);
  const [chosenAssignee, setChosenAssignee] = useState("");
  const [labels, setLabels] = useState<GmailLabel[]>([]);
  const [labelId, setLabelId] = useState("");
  const returnedOnce = useRef(false); // StrictMode runs an effect twice in development: the one-time code is posted once
  const [gmailReturn, setGmailReturn] = useState<"working" | "connected" | "admin_must_allow" | null>(null);
  /** The contractor's complete request shows on arrival (owner, 23 Dec 2026); a long one can be made short. */
  const [questionOpen, setQuestionOpen] = useState(true);
  /** "Send back with a note": the note box is open, and what it says. */
  const [sendingBack, setSendingBack] = useState(false);
  const [backNote, setBackNote] = useState("");
  const [fileRole, setFileRole] = useState("SUPPORTING_DOCUMENT");
  // IN-PAGE confirmation (house rule: never the browser's own confirm box)
  const [confirming, setConfirming] = useState<null | { kind: "activate" } | { kind: "file"; attachmentId: string } | { kind: "again"; mailboxId: string }>(null);
  const [typeFilter, setTypeFilter] = useState("");
  const [disciplineFilter, setDisciplineFilter] = useState("");
  const [numberFilter, setNumberFilter] = useState("");
  const [needsPersonFilter, setNeedsPersonFilter] = useState(false);
  const [claudeDocs, setClaudeDocs] = useState<string[]>([]);
  const [editingQuestion, setEditingQuestion] = useState(false);
  const [handOpen, setHandOpen] = useState(false);
  const [handSubject, setHandSubject] = useState("");
  const [handContractor, setHandContractor] = useState("");
  const [handBody, setHandBody] = useState("");
  const [handFiles, setHandFiles] = useState<File[]>([]);
  const pendingMailbox = mailboxes.find((mailbox) => mailbox.connection_state === "needs_label");
  const [prepareAll, setPrepareAll] = useState<null | { plan: PrepareAll; asking: boolean }>(null);
  const [filtersOpen, setFiltersOpen] = useState(false); // the filters are folded by default: the mailbox and the list come first
  const activeFilters = [statusFilter, contractorFilter.trim(), departmentFilter.trim(), assigneeFilter, fromFilter, toFilter, evidenceFilter, typeFilter, disciplineFilter.trim(), numberFilter.trim()].filter(Boolean).length + (needsPersonFilter ? 1 : 0);
  const topRef = useRef<HTMLDivElement>(null);
  const detailRef = useRef<HTMLElement>(null);
  // A click on a query shows it from its top: beside the list on a wide window (the list keeps its own place), below it on a narrow one
  // (owner, 23 Dec 2026: a query picked low in the list left the right side empty).
  const showDetail = () => detailRef.current?.scrollIntoView?.({ block: "start" });
  /** The query just opened: shown from its top once its page is drawn (from the full list it began far down: the list was still there; 24 Dec 2026). */
  const topOf = useRef<string | null>(null);
  useEffect(() => {
    if (!selected || topOf.current !== selected.id) return;
    topOf.current = null;
    showDetail();
  });

  useEffect(() => {
    // The page always opens at its top (the shared scroll area can arrive halfway down from the page before).
    topRef.current?.scrollIntoView?.({ block: "start" }); // scrolls every scrollable parent, the shared page area included
  }, []);

  useEffect(() => {
    // With model proposals the text starts as the email's own question AND every question found in the attachment (owner, 26 Nov 2026:
    // the questions found on a form were listed but never placed in the box, which opened empty). Still a proposal: the engineer deletes
    // what is not a real question and confirms; nothing is confirmed by itself.
    // the readable ask (owner, 26 Nov 2026 21:29): a lead-in and the requests found on the form, numbered (technicalQueryQuestion)
    setQuestionDraft(selected ? startingText(selected) : "");
    setEditingQuestion(false);
    setQuestionOpen(true);
  }, [selected?.id, selected?.confirmed_question, selected?.proposed_question, selected?.proposed_questions, selected?.extracted_question, selected?.extracted_question_main]);

  useEffect(() => { if (!isTyped(edit)) setEditingReply(false); }, [selected?.id, selected?.drafts?.at(-1)?.id]); // another query, or a new reply saved; never over words typed

  useEffect(() => {
    try {
      const url = new URL(window.location.href);
      if (quick) url.searchParams.set("show", quick); else url.searchParams.delete("show");
      if (url.href !== window.location.href) window.history.replaceState(window.history.state, "", url);
    } catch { /* an address that cannot be rewritten keeps the filter on the page only */ }
  }, [quick, queryId]);
  // the open query follows the filter (F's walk, 27 Nov 2026): one that is not among the matches gives way to the first that is, or to none
  useEffect(() => {
    const own = items.find((item) => item.id === selected?.id) ?? selected; // as the list has it: the filters read the list
    if (!quick || !own || quickMatch(quick, own, today ?? "")) return;
    const first = items.find((item) => quickMatch(quick, item, today ?? ""));
    if (!first) { showInbox(); return; }
    openQuery(first.id);
  }, [quick]); // on a filter change only, not on every reload of the list

  const createByHand = () => {
    const form = new FormData();
    form.append("subject", handSubject.trim());
    form.append("body", handBody.trim());
    if (handContractor.trim()) form.append("contractor_name", handContractor.trim());
    handFiles.forEach((file) => form.append("files", file));
    setBusy(true);
    setError(null);
    void technicalQueriesApi.createByHand(form).then((result) => {
      setBusy(false);
      if (!result.ok) { setError(result.error.message); return; }
      setItems((current) => [result.data.item, ...current]);
      setSelected(result.data.item); setEdit(editOf(result.data.item.drafts?.at(-1))); // never the words typed for another query
      wanted.current = result.data.item.id;
      onShow?.(result.data.item.id);
      setHandOpen(false); setHandSubject(""); setHandContractor(""); setHandBody(""); setHandFiles([]);
    });
  };

  const confirmQuestion = () => act(async () => {
    const confirmed = await technicalQueriesApi.confirmQuestion(selected!.id, questionDraft.trim());
    if (!confirmed.ok) return confirmed;
    // a server that reports `ready` finds the sources again by itself when the wording changed (builder A); an older one is asked
    if (confirmed.data.ready) return confirmed;
    const prepared = await technicalQueriesApi.prepareEvidence(selected!.id);
    return prepared.ok ? prepared : confirmed;
  });
  /** KEEP THE CITED, REJECT THE OTHERS (lead-4, 26 Nov 2026): the same decision as each source's own Keep and Reject, all in one request, then
   *  the query read again; what was done is said on the page and every source stays changeable before Approve. */
  const [bulkNote, setBulkNote] = useState<{ queryId: string; kept: number; rejected: number } | null>(null);
  const keepCited = () => {
    const split = citedSplit(selected?.evidence, selected?.drafts?.at(-1)?.citations_json);
    const id = selected!.id;
    act(async () => {
      if (split.keep.length + split.reject.length) { const r = await technicalQueriesApi.keepAndReject(id, split.keep, split.reject); if (!r.ok) return r; }
      setBulkNote({ queryId: id, kept: split.keep.length, rejected: split.reject.length });
      return technicalQueriesApi.get(id);
    });
  };
  /** THE CHECK BY COMPANY'S ENGINEER, sent by hand (owner, 25 Dec 2026): the server knows the one address and refuses everything else. */
  const sendCheck = () => { const draftId = selected?.drafts?.at(-1)?.id; if (selected && draftId) act(() => technicalQueriesApi.sendCheckMail(selected.id, draftId, selected.status === "approved")); };
  const allowSending = (mailboxId: string) => { setError(null); void technicalQueriesApi.startGmailSend(mailboxId).then((result) => { if (result.ok) window.location.assign(result.data.authorization_url); else setError(result.error.message); }); };
  /** APPROVE ONCE (owner, 26 Nov 2026 22:41; lead-4's keep-cited decision): the cited sources kept and the others for this question
   *  rejected (the same calls as their own buttons, said on the page before the press), then the reply approved. */
  const [approveRefused, setApproveRefused] = useState<{ queryId: string; draftId?: string; message: string } | null>(null);
  const approveOnce = () => {
    // held for a fault the engineer must fix: nothing is saved and nothing is asked of the server (`approvalHold` reads the server's own marks)
    if (approvalHold(selected?.ready) || citedSplit(selected?.evidence, selected?.drafts?.at(-1)?.citations_json).ask.length) return;
    setApproveRefused(null);
    const split = citedSplit(selected?.evidence, selected?.drafts?.at(-1)?.citations_json);
    const id = selected!.id;
    const draftId = selected?.drafts?.at(-1)?.id;
    const shown = selected;
    act(async () => {
      // asked again before anything is saved: an administrator may have confirmed the document since this page was read
      if (noneConfirmed(shown?.evidence, shown?.drafts?.at(-1)?.citations_json)) {
        const now = await technicalQueriesApi.get(id);
        if (!now.ok) return now;
        if (now.data.drafts?.at(-1)?.id !== draftId) { setApproveRefused({ queryId: id, draftId: now.data.drafts?.at(-1)?.id, message: "This reply changed a moment ago. Read the new version, then approve." }); return now; }
        if (noneConfirmed(now.data.evidence, now.data.drafts?.at(-1)?.citations_json)) { setApproveRefused({ queryId: id, draftId, message: NONE_CONFIRMED }); return now; }
      }
      if (split.keep.length + split.reject.length) {
        const r = await technicalQueriesApi.keepAndReject(id, split.keep, split.reject);
        if (!r.ok) return r;
        setBulkNote({ queryId: id, kept: split.keep.length, rejected: split.reject.length });
      }
      return technicalQueriesApi.decide(id, "approve", draftId);
    }, (message) => setApproveRefused({ queryId: id, draftId, message }));
  };
  /** Save the wording without confirming it: the sources and a draft follow by themselves (builder A's POST /question). */
  const saveQuestion = () => act(() => technicalQueriesApi.saveQuestion(selected!.id, questionDraft.trim()));
  /** WHO HANDLES IT, one Save (owner, 27 Nov 2026 00:02: two buttons for one job): the routing fields, then the person when it changed. */
  const saveWho = () => {
    const id = selected!.id;
    const person = chosenAssignee;
    const changed = Boolean(person) && person !== (selected!.assignee_user_id || "");
    act(async () => {
      const saved = await technicalQueriesApi.triage(id, { contractor_name: triageContractor.trim() || null, department: triageDepartment.trim() || null, priority: triagePriority, due_at: triageDue || null });
      if (!saved.ok || !changed) return saved;
      return technicalQueriesApi.assign(id, person);
    });
  };

  useEffect(() => {
    setTriageContractor(selected?.contractor_name || "");
    setTriageDepartment(selected?.department || "");
    setTriagePriority(selected?.priority || "normal");
    setTriageDue(selected?.due_at?.slice(0, 10) || "");
    setChosenAssignee(selected?.assignee_user_id || "");
  }, [selected?.id, selected?.contractor_name, selected?.department, selected?.priority, selected?.due_at, selected?.assignee_user_id]);

  const commonFilters = () => ({
    contractor: contractorFilter.trim(), department: departmentFilter.trim(),
    assignee_user_id: assigneeFilter, received_from: fromFilter, received_to: toFilter, evidence_state: evidenceFilter,
  });
  const chosenFilters = () => ({
    ...commonFilters(), status: statusFilter, ref_type: typeFilter, discipline: disciplineFilter.trim(), number: numberFilter.trim(), needs_person: needsPersonFilter || undefined,
  });
  const applyFilters = () => {
    const list = technicalQueriesApi.list(chosenFilters()).then((result) => {
      if (!result.ok) { setError(result.error.message); return; }
      setItems(result.data.items);
      setToday(result.data.today ?? null);
      setCanReview(Boolean(result.data.can_review));
      if (selected && !result.data.items.some((item) => item.id === selected.id)) setSelected(null);
    });
    const total = technicalQueriesApi.metrics(commonFilters()).then((result) => {
      if (result.ok) setVisibleTotal(result.data.total);
    });
    return Promise.all([list, total]);
  };

  const refreshList = useRef(applyFilters);
  refreshList.current = applyFilters;
  const wasImporting = useRef(false);

  // A NEW E-MAIL AND A NEW DAY SHOW BY THEMSELVES: the same list with the same filters, read quietly; a failed look changes nothing
  const readingForms = items.some((item) => inboxOf(item).deadline_state === "reading");
  const formLooks = useRef(0);
  useEffect(() => {
    if (!readingForms) formLooks.current = 0;
    const look = () => { formLooks.current += 1; return technicalQueriesApi.list(chosenFilters()).then((result) => { if (result?.ok) { setItems(result.data.items); setToday(result.data.today ?? null); } }); };
    return askAgain(look, readingForms && formLooks.current < 30 ? FORMS_AGAIN_MS : LIST_AGAIN_MS);
  }, [readingForms, items]); // each answer sets the time of the next look

  /** CONFIRM A SOURCE DOCUMENT IN PLACE (F's click count, 26 Nov 2026: a 5-click round trip to Documents per source): the same request as
   *  Documents, Details, Save metadata (metadataBody.confirmBody), with the values already recorded; the server's admin rule decides.
   *  The query is then read again, so every passage of that document shows its new standing. */
  const confirmSource = (documentId: string) => act(async () => {
    const record = await classification.ofDocument(documentId);
    if (!record.ok) return record;
    const saved = await classification.confirm(documentId, confirmBody(record.data) as never);
    if (!saved.ok) return saved;
    return technicalQueriesApi.get(selected!.id);
  });

  // the references' own mark is shown as the references themselves (TechnicalQueryCrossRefs), one sentence each, never twice
  const refsShown = Boolean(selected?.cross_refs?.length);
  const questionMarks = selected ? [...new Set([...honestMarks(selected, questionDraft).question, ...(selected.ready?.marks ?? []).filter((m) => !(refsShown && REFS_MARK.test(m))).map(plainMark)])] : [];
  /** The query the person asked for last: an earlier one that answers late never takes its place. */
  const wanted = useRef<string | undefined>(undefined);
  const [opening, setOpening] = useState(false);
  const openQuery = (id: string) => {
    wanted.current = id; setOpening(true);
    if (id !== queryId) onShow?.(id);
    void technicalQueriesApi.get(id).then((detail) => {
      if (wanted.current !== id) return;
      setOpening(false);
      if (!detail.ok) { setError(detail.error.message); return; }
      const again = openId.current === id; // the open query itself: words typed there stay
      setSelected(detail.data); topOf.current = id; setEdit((now) => (again ? takenIn(now, detail.data.drafts?.at(-1)) : editOf(detail.data.drafts?.at(-1))));
    });
  };
  /** Corrected Word replies were loaded: the list again, and the open query when it is one of them. */
  const wordLoaded = (ids: string[]) => {
    void technicalQueriesApi.list(chosenFilters()).then((result) => { if (result.ok) { setItems(result.data.items); setToday(result.data.today ?? null); } });
    if (openId.current && ids.includes(openId.current)) openQuery(openId.current);
  };
  const showInbox = () => { wanted.current = undefined; setOpening(false); setSelected(null); if (queryId) onShow?.(undefined); };
  /** The server's new copy of a query (its deadline was set), in the list and on the page. */
  const keepChanged = (saved: TechnicalQuery) => {
    setItems((current) => current.map((item) => item.id === saved.id ? saved : item));
    setSelected((now) => now?.id === saved.id ? saved : now);
  };
  // the address changed (a link, the browser's Back, the menu): the page follows it
  useEffect(() => {
    if (queryId === wanted.current || queryId === "gmail-return") return;
    if (queryId) openQuery(queryId); else showInbox();
  }, [queryId]);
  const searching = selected?.evidence_job?.state === "queued" || selected?.evidence_job?.state === "running";
  // the ask as shown differs from what the sources were found for (the confirmed wording, else the proposal)
  const questionEdited = Boolean(selected) && questionDraft.trim() !== (selected ? startingText(selected) : "").trim();

  // The answer belongs to the query it was asked for: one that comes minutes later never pulls the person back from another query
  // they have opened meanwhile, nor puts its words in that one's box (live, 22 Dec 2026). `longRunning`: only this query waits for it.
  const act = (action: () => Promise<Result<TechnicalQuery>>, onRefused?: (message: string) => void, longRunning = false) => {
    if (!selected) return;
    const id = selected.id;
    if (longRunning) setWaitingFor((now) => [...now, id]); else setBusy(true);
    setError(null);
    setLateErrors((now) => { const { [id]: _gone, ...rest } = now; return rest; });
    void action().then((result) => {
      if (longRunning) setWaitingFor((now) => now.filter((one) => one !== id)); else setBusy(false);
      if (openId.current !== id) { if (result.ok && result.data) setItems((current) => current.map((item) => item.id === id ? result.data : item)); else if (!result.ok) setLateErrors((now) => ({ ...now, [id]: result.error?.message || "That did not work. Please try again." })); return; }
      if (!result.ok) { const message = result.error?.message || "That did not work. Please try again."; if (onRefused) onRefused(message); else setError(message); return; }
      if (result.data) { setSelected(result.data); setEdit((now) => takenIn(now, result.data.drafts?.at(-1))); setItems((current) => current.map((item) => item.id === result.data?.id ? result.data : item)); }
    });
  };

  // CLAUDE IS WRITING THE REPLY (owner's live CFC, 16 Dec 2026: after the look-through the screen showed nothing for two minutes and kept
  // the old reply until a reload): from the press until the new reply lands, the page says so and reads the query every 4 s; the new
  // reply replaces the old one in place, even when the long request itself ended without an answer.
  const [writing, setWriting] = useState<{ id: string; from: number; since: number }[]>([]);
  const claudeWriting = writing.find((one) => one.id === selected?.id) ?? null;
  const [remarks, setRemarks] = useState<Record<string, string>>({}); // an engineer's remark by reply, kept here: a refused press loses no words
  const writeWithClaude = (documentIds: string[] = [], remark?: string) => {
    if (!selected) return;
    if (selected.draft_engines?.claude?.via === "mcp" && !appAway(selected.draft_engines)) { const asked = { id: selected.id, from: selected.drafts?.at(-1)?.version ?? 0, since: Date.now() }; setWriting((now) => [...now.filter((one) => one.id !== asked.id), asked]); setSelected((now) => now && now.id === asked.id && now.ready ? { ...now, ready: { ...now.ready, draft_note: null } } : now); /* an earlier failure's note never ends this wait */ } // away: the reply waits (said by the ready line)
    act(async () => {
      const result = await (remark ? technicalQueriesApi.generateDraft(selected.id, "claude", documentIds, remark) : technicalQueriesApi.generateDraft(selected.id, "claude", documentIds));
      if (!result.ok && result.disconnected === false) setWriting((now) => now.filter((one) => one.id !== selected.id)); // the app refused: nobody is writing, so the page does not say so for 15 minutes
      return result;
    }, undefined, true);
  };
  useEffect(() => {
    if (!writing.length) return;
    const look = async (claudeWriting: (typeof writing)[number]) => {
      const done = () => setWriting((now) => now.filter((one) => one !== claudeWriting)); // a late answer never ends another query's wait
      const late = Date.now() - claudeWriting.since > 15 * 60 * 1000; // looked at once more before giving up (the tab may have been hidden)
      // the short answer first: the whole query is read only once a newer reply is there (or an older server does not say)
      const progress = await technicalQueriesApi.investigation(claudeWriting.id);
      if (progress?.ok && typeof progress.data?.reply_version === "number" && progress.data.reply_version <= claudeWriting.from) { if (late) done(); return; }
      await technicalQueriesApi.get(claudeWriting.id).then((result) => {
        if (!result.ok || !result.data) { if (late) done(); return; }
        const fresh = result.data;
        if ((fresh.drafts?.at(-1)?.version ?? 0) <= claudeWriting.from) { if (late) done(); return; }
        done();
        if (openId.current === fresh.id) setError(null);
        setLateErrors((now) => { const { [fresh.id]: _gone, ...rest } = now; return rest; }); // the reply came after all
        setSelected((now) => now && now.id === fresh.id ? fresh : now);
        setItems((current) => current.map((item) => item.id === fresh.id ? fresh : item));
        if (openId.current === fresh.id) setEdit((now) => takenIn(now, fresh.drafts?.at(-1)));
      });
    };
    return askAgain(() => Promise.all(writing.map(look)), 4000);
  }, [writing]);
  useEffect(() => {
    // the request answered with the new reply: nothing left to wait for
    if (!claudeWriting || selected?.id !== claudeWriting.id) return;
    const newer = (selected.drafts?.at(-1)?.version ?? 0) > claudeWriting.from;
    if (newer || notWritten(selected.ready)) setWriting((now) => now.filter((one) => one !== claudeWriting)); // written, or the app said why not
    if (newer) setEdit((now) => takenIn(now, selected.drafts?.at(-1))); // whichever look saw it first: never the old reply left to be saved over it
  }, [selected, claudeWriting]);

  const preparingAll = (prepareAll?.plan.waiting_or_running ?? 0) > 0 && !prepareAll?.asking;
  useEffect(() => {
    // a started round: how many are still waiting or running, every 5 s until none
    if (!preparingAll) return;
    return askAgain(() => technicalQueriesApi.prepareAllPlan().then((result) => { if (result.ok) setPrepareAll({ plan: result.data, asking: false }); }), 5000);
  }, [preparingAll]);

  const importing = mailboxes.some((mailbox) => mailbox.import_job && (mailbox.import_job.state === "running" || (mailbox.import_job.state === "queued" && !mailbox.import_job.error)));
  const sayWhatItIs = (mailboxId: string, mailId: string, readItIn: boolean) => { setError(null); void technicalQueriesApi.notTaken(mailboxId, mailId, readItIn).then((result) => { if (result.ok) setMailboxes(result.data.items); else setError(result.error.message); }); };
  useEffect(() => {
    // The mailbox import is a background job: ask again every few seconds while it is queued or running ("imported N of M", "last checked at").
    // The list below fills as messages arrive (and once more when the import ends), with the filters chosen.
    if (!importing) {
      if (wasImporting.current) void refreshList.current();
      wasImporting.current = false;
      return;
    }
    wasImporting.current = true;
    return askAgain(() => Promise.all([
      refreshList.current(),
      technicalQueriesApi.mailboxes().then((result) => { if (result.ok) setMailboxes(result.data.items); }),
    ]), 3000);
  }, [importing]);

  const jobState = selected?.evidence_job?.state;
  const refreshing = selected?.ready?.evidence === "refreshing" || selected?.ready?.draft === "refreshing" || selected?.ready?.draft === "waiting_app";
  useEffect(() => {
    // The evidence (and now the draft) is prepared by a background job: ask again every few seconds while it is under way, then show it.
    if (!selected || (jobState !== "queued" && jobState !== "running" && !refreshing)) return;
    const id = selected.id;
    const shown = selected.drafts?.at(-1)?.version ?? 0;
    return askAgain(() => technicalQueriesApi.get(id).then((detail) => {
        // a reply landing after the page gave up waiting fills the edit box too: the old one is never left there to be saved over it
        if (detail.ok && openId.current === id && (detail.data.drafts?.at(-1)?.version ?? 0) > shown) {
          setEdit((now) => takenIn(now, detail.data.drafts?.at(-1))); // words the engineer is typing stay
        }
        if (detail.ok) { setSelected((current) => (current?.id === id ? detail.data : current)); setItems((current) => current.map((item) => item.id === id ? { ...item, status: detail.data.status } : item)); }
      }), 3000);
  }, [selected?.id, selected?.drafts?.at(-1)?.version, jobState, refreshing]);

  useEffect(() => {
    // Google sends the person to /technicalQueries/gmail-return: read what it sent, clear it from the address bar at once, then post it on
    // from this same site (so the sign-in cookie goes with it).
    if (queryId !== "gmail-return" || returnedOnce.current) return;
    returnedOnce.current = true;
    const params = new URLSearchParams(window.location.search);
    const sent = { code: params.get("code"), state: params.get("state"), error: params.get("error") };
    window.history.replaceState(null, "", "/technicalQueries");
    setGmailReturn("working");
    void technicalQueriesApi.completeGmail(sent).then((result) => {
      if (!result.ok) { setGmailReturn(null); setError(result.error.message); return; }
      setGmailReturn(result.data.result);
      void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) { setCanManageGmail(true); setMailboxes(listed.data.items); } });
    });
  }, [queryId]);

  useEffect(() => {
    let alive = true;
    void technicalQueriesApi.list().then((result) => {
      if (!alive) return;
      if (!result.ok) { setError(result.error.message); return; }
      setItems(result.data.items);
      setToday(result.data.today ?? null);
      setCanReview(Boolean(result.data.can_review));
      setVisibleTotal(result.data.items.length);
    });
    void technicalQueriesApi.mailboxes().then((result) => {
      if (!alive || !result.ok) return;
      setCanManageGmail(true);
      setMailboxes(result.data.items);
    });
    void technicalQueriesApi.assignees().then((result) => {
      if (alive && result.ok) setAssignees(result.data.items);
    });
    void technicalQueriesApi.routingRules().then((result) => {
      if (alive && result.ok) setRules(result.data.items);
    });
    return () => { alive = false; };
  }, []);

  // the sources found for the wording the page works from first; ones found for an earlier wording folded (builder A's for_current_question)
  type EvidenceRow = NonNullable<TechnicalQuery["evidence"]>[number];
  const currentEvidence = (selected?.evidence ?? []).filter((e) => e.for_current_question !== false);
  const earlierEvidence = (selected?.evidence ?? []).filter((e) => e.for_current_question === false);
  // "Confirm source document" once per source document, where it first shows (H's audit #53, 27 Nov 2026: it stood under every passage)
  const confirmShown = new Set<string>();
  const confirmOnce = (documentId: string) => {
    if (confirmShown.has(documentId)) return false;
    confirmShown.add(documentId);
    return true;
  };
  // what "Confirm source document" does, said once per page, beside its first button (builder A's walk, 27 Nov 2026: up to 4 times on one query)
  let hintSaid = false;
  const hintOnce = () => (hintSaid ? false : (hintSaid = true));
  const renderEvidence = (evidence: EvidenceRow) => <blockquote key={evidence.id} className="mt-2 border-l-2 border-signal-500 pl-3 text-sm text-slateish-300">{evidence.exact_quote}<footer className="mt-1 text-xs text-slateish-500"><a className={`underline ${evidence.locator ? "" : "whitespace-nowrap"}`} href={`/api/documents/${encodeURIComponent(evidence.document_id)}/original${(evidence.quote_page_start ?? evidence.page_start) ? `#page=${evidence.quote_page_start ?? evidence.page_start}` : ""}`} title={`Open ${evidence.source_name || "the source document"}, ${evidenceWords(evidence)}`} data-quote={evidence.exact_quote || undefined} target="_blank" rel="noreferrer">{evidence.source_name || evidence.source_kind ? <span data-testid="evidence-source">{sourceLinkLabel(evidence.source_name, evidence.source_kind)}</span> : sourceLinkLabel()}, {cleanPageWords(`${usefulLocator(evidence.locator) ? `${usefulLocator(evidence.locator)}, ` : ""}${evidenceWords(evidence)}`).replace(/ (?=[^ ]*$)/, "\u00a0")}</a>{evidence.authority_words ? <> · <span data-testid="evidence-authority">{evidence.authority_words}</span></> : null}{evidence.not_given_to_draft ? <> · <span data-testid="evidence-not-given">not used for the reply: a word check found it is about a different subject</span></> : null}{matchWords(evidence) ? <> · <span data-testid="evidence-match" title={matchWords(evidence)!.counts}>{matchWords(evidence)!.words}</span></> : null} · {SOURCE_STATE_WORDS[evidence.evidence_state] ?? evidence.evidence_state.replaceAll("_", " ")} · {REVISION_WORDS[evidence.supersession_state] ?? evidence.supersession_state.replaceAll("_", " ")}{citedIds.has(evidence.id) && sourceWhy(evidence) ? <span data-testid="source-why" className="block">{sourceWhy(evidence)}</span> : null}{evidence.supersession_state === "unknown" && ["verified", "proposed", "needs_review", "conflicting", "ambiguous"].includes(evidence.evidence_state) ? (confirmOnce(evidence.document_id) ? <span data-testid="evidence-needs-confirm" className="block text-warn-500">{evidence.evidence_state === "verified" ? (isAdmin ? "It is used in a reply once its document is confirmed." : "It is used in a reply once its document is confirmed under Documents, Details.") : (isAdmin ? "To use it in a reply: keep it, and confirm its document." : "To use it in a reply: keep it, and confirm its document under Documents, Details.")}{isAdmin && <><Button variant="secondary" size="sm" data-testid="confirm-source" disabled={busy} onClick={() => confirmSource(evidence.document_id)}>Confirm source document</Button>{hintOnce() && <span data-testid="confirm-source-hint" className="ml-2 text-slateish-400">{CONFIRM_SOURCE_HINT}</span>}</>}</span> : <span data-testid="evidence-needs-confirm-again" className="block text-slateish-400">Its document is not confirmed yet (see above).</span>) : null}</footer>
              {(evidence.evidence_state === "needs_review" || evidence.evidence_state === "proposed") && <div className="mt-2 text-xs text-warn-500"><p>{evidence.evidence_state === "proposed" ? "Found by the search. The words are on that page. Nobody has checked yet that they answer the question. Keep or reject it before the reply uses it." : "This quote is from the contractor's own file. A reviewer decides before the reply is approved."}</p>
                {selected!.can_review ? <div className="mt-1 flex gap-2"><Button variant="secondary" size="sm" disabled={busy} onClick={() => act(() => technicalQueriesApi.classifyEvidence(selected!.id, evidence.id, "verified", evidence.supersession_state))}>Keep</Button><Button variant="secondary" size="sm" disabled={busy} onClick={() => act(() => technicalQueriesApi.classifyEvidence(selected!.id, evidence.id, "rejected", evidence.supersession_state))}>Do not use</Button></div> : <p className="mt-1">Only a reviewer can decide.</p>}</div>}
            </blockquote>;

  // THE SOURCES THE REPLY CITES, as cards (owner's Part 3, item 2, 27 Nov 2026): the quote, then the document and page, then ONE button
  // (Confirm source document while its revision is not confirmed, otherwise Open the page). Built before the folded list of every source
  // found, so the visible card is the one that carries the document's Confirm button (confirmOnce).
  const replyCites = selected ? draftCitations(selected.drafts?.at(-1)?.citations_json) : [];
  const replyEvidence = new Map((selected?.evidence ?? []).map((e) => [e.id, e]));
  const unconfirmedNames = [...new Set(replyCites.map((c) => replyEvidence.get((c as { evidence_id?: string }).evidence_id ?? ""))
    .filter((e): e is NonNullable<typeof e> => Boolean(e) && e!.supersession_state === "unknown").map((e) => e.source_name || "the source document"))];
  /** What a source mark or a cited document's name in the reply opens: the document at the page its label states. */
  const sourceRefs: SourceRef[] = replyCites.map((c) => { const e = replyEvidence.get((c as { evidence_id?: string }).evidence_id ?? ""); return { label: c.label, name: e?.source_name, documentId: c.document_id, page: citePage(c, e), quote: c.exact_quote }; });
  // the same words on the same page of the same document are listed once, with every mark that stands for them
  const samePlace = (c: (typeof replyCites)[number]) => `${c.document_id}|${c.page}|${c.exact_quote}`;
  const basisCites = replyCites.filter((c, i) => replyCites.findIndex((o) => samePlace(o) === samePlace(c)) === i);
  const marksOf = (c: (typeof replyCites)[number]) => replyCites.filter((o) => samePlace(o) === samePlace(c)).map((o) => `[${o.label}]`).join(" ");
  const citedIds = new Set(replyCites.map((c) => (c as { evidence_id?: string }).evidence_id));
  const noSource = selected ? currentSources(selected.evidence).length === 0 : false;
  const itemLine = selected ? itemSourcesLine(selected.item_sources) : null;
  const citeItem = (citation: (typeof replyCites)[number]) => { const e = (citation as { evidence_id?: string }).evidence_id ? replyEvidence.get((citation as { evidence_id?: string }).evidence_id!) : undefined; const confirm = Boolean(e && e.supersession_state === "unknown" && isAdmin && confirmOnce(e.document_id)); const href = pageHref(citation.document_id, citePage(citation, e)); const openTitle = "Open " + (e?.source_name || "the source document") + ", " + citeWords(citation, e); return <li key={citation.label} data-testid="reply-source" className="border-l-2 border-ink-500 pl-4">
              {/* the document first, by name and place, then its words (short), then what can be pressed; why the search found it is in the
                  closed list of all sources */}
              <div className="mb-1 flex flex-wrap items-start justify-between gap-x-3 gap-y-1"><p className="min-w-0 flex-1 basis-60 text-base text-slateish-200"><span className="mr-1 text-slateish-400">{marksOf(citation)}</span><a className={LINK} data-testid="basis-link" title={openTitle} href={href} data-quote={citation.exact_quote || undefined} target="_blank" rel="noreferrer">{cleanPageWords(`${e?.source_name || e?.source_kind ? sourceLinkLabel(e?.source_name, e?.source_kind) : "Source document"}, ${usefulLocator(e?.locator) ? `${usefulLocator(e?.locator)}, ` : ""}${citeWords(citation, e)}`)}</a>{e?.authority_words ? <span data-testid="citation-authority"> · {e.authority_words}</span> : null}</p><ButtonLink variant="secondary" size="sm" href={href} data-quote={citation.exact_quote || undefined} title={openTitle} target="_blank" rel="noreferrer">{citePage(citation, e) ? `Open page ${citePage(citation, e)}` : "Open the document"}</ButtonLink></div>
              <Quote text={citation.exact_quote} words={askWords(questionDraft)} />
              {e?.other_edition && <p data-testid="source-other-edition" className="mt-1 text-sm text-slateish-300">{e.other_edition}</p>}
              {confirm
                ? <div className="mt-2 flex flex-wrap items-center gap-2"><Button variant="secondary" size="sm" data-testid="confirm-source" disabled={busy} onClick={() => confirmSource(e!.document_id)}>Confirm source document</Button>{hintOnce() && <span data-testid="confirm-source-hint" className="basis-full text-xs text-slateish-400">{CONFIRM_SOURCE_HINT}</span>}</div>
                : null}
            </li>; };
  const replySources = selected && (
    <>
          <h3 className={PART_TITLE}>Contractual basis</h3>
          {/* THE CONTRACTOR'S OWN CITATIONS, with the sources (they are evidence, not a system note) */}
          {selected.ready?.cited?.length ? <div data-testid="contractor-cites" className="mt-2 text-sm">
            <p className="font-semibold text-slateish-200">What the contractor&rsquo;s form cites</p>
            <ul className="mt-1 space-y-0.5">{selected.ready.cited.map((c, i) => <li key={`${i}-${c.line}`} className={c.held ? "text-slateish-300" : "text-warn-500"}><span aria-hidden="true" className="mr-1 font-semibold">{c.held ? "\u2713" : ""}</span><SourceText text={c.line} /></li>)}</ul>
          </div> : null}
          {!replyCites.length ? <p className="mt-1 text-sm text-slateish-400" data-testid="no-source-line">{!noSource ? "No reply uses a source yet. All sources found are listed below." : "No source found yet. A reply has nothing to rest on."}</p>
            : <><ul data-testid="reply-sources" className="mt-5 space-y-6">{basisCites.slice(0, TOP_SOURCES).map(citeItem)}</ul>{basisCites.length > TOP_SOURCES && <details data-testid="reply-sources-more" className="mt-2"><summary className="cursor-pointer text-xs font-semibold text-signal-300">{basisCites.length - TOP_SOURCES} more source{basisCites.length - TOP_SOURCES === 1 ? "" : "s"} the reply cites</summary><ul className="mt-3 space-y-6">{basisCites.slice(TOP_SOURCES).map(citeItem)}</ul></details>}</>}
    </>
  );
  const { current, earlier } = splitDrafts(selected?.drafts);
  /** The held sentences the page lists one by one, each with its "I checked this". */
  const heldPoints = current && selected?.can_review && selected.status === "awaiting_review" && selected.reply_holds?.draft_id === current.id && !selected.ready?.draft_old && !replyBeingRewritten(selected.ready) && !current.for_earlier_wording ? selected.reply_holds.points : [];
  const evidenceBlock = selected && (
    <>
          <details className="mt-6 border-t border-ink-700 pt-3" data-testid="tq-folded-evidence">
            <summary className="cursor-pointer text-base font-semibold text-slateish-100">All sources found for this question ({currentEvidence.length}): keep or do not use each</summary>
            {/* the best quote's raw relevance score is not shown (H's review of the owner's file, Q1): a negative number reads as nothing */}
            {/* BY REQUEST (builder A's search per numbered item, 27 Nov 2026): each request's sources under it, the rest "For the whole request" */}
            {currentEvidence.length ? groupByItem(currentEvidence, selected.ready?.items).map((group) => group.title === null
              ? group.rows.map((evidence) => renderEvidence(evidence))
              : <section key={group.title} data-testid="evidence-group" className="mt-3">
                  <h4 className="text-sm font-semibold text-slateish-200">{group.title} <span className="font-normal text-slateish-400">({group.rows.length} source{group.rows.length === 1 ? "" : "s"})</span></h4>
                  {group.rows.length ? group.rows.map((evidence) => renderEvidence(evidence)) : <p className="mt-1 text-xs text-warn-500">No source found for this question yet.</p>}
                </section>) : null}
            {earlierEvidence.length > 0 && <details data-testid="evidence-earlier" className="mt-2"><summary className="cursor-pointer text-xs text-slateish-400">{earlierEvidence.length} source{earlierEvidence.length === 1 ? "" : "s"} found for an earlier wording of the question</summary>{earlierEvidence.map((evidence) => renderEvidence(evidence))}</details>}
          </details>
    </>
  );
  // EVERYTHING THE SYSTEM SAYS ABOUT ITSELF goes into ONE closed fold, counted; nothing is deleted (WP007). The page above it holds only:
  // the question, the reply, the sources it stands on.
  const teamNotes: Array<{ key: string; node: ReactNode }> = [];
  // the reply states a cost or schedule position itself: one of the points to check, not a block of its own
  const costSaid = Boolean(selected?.ready?.position?.reply_speaks && !selected.ready.position.proposed);
  const decisionMarks = selected ? [...splitMarks(questionMarks, unconfirmedNames.length > 0).shown, ...(costSaid ? ["The reply states a cost or schedule position. Check it is COMPANY\u2019s before you approve."] : [])] : [];
  /** Approved: nothing is "to check before approval" any more (seen on an approved CFC, 24 Dec 2026); the points are kept in the team notes. */
  const decided = Boolean(selected && DECIDED.includes(selected.status));
  const unknownToReply = beforeSending(selected?.status, decisionMarks);
  if (selected) {
    if (decided) decisionMarks.filter((mark) => !unknownToReply.includes(mark)).forEach((mark) => teamNotes.push({ key: `was-${mark}`, node: <p data-testid="point-was"><strong className="font-semibold">{RUN_POINT.test(mark) ? "Found by the app." : "Listed before approval."}</strong> {mark}</p> }));
    const marks = splitMarks(questionMarks, unconfirmedNames.length > 0);
    problemChips(selected).filter((p) => !(p.words === "No contractor" && items.length > 0 && items.every((i) => !i.contractor_name))).forEach((p) => teamNotes.push({ key: `problem-${p.words}`, node: <p data-testid="query-problem"><strong className="font-semibold">{p.words}.</strong> {p.why}</p> }));
    if (!selected.confirmed_question && !(selected.ready && questionDraft.trim())) teamNotes.push({ key: "unchecked", node: <p>{questionDraft.trim() ? "The question was suggested by the AI from the email and its files. Nobody has checked it yet." : "No question found. Type it in the box under the question."}</p> });
    const proposal = proposalNoteWords(selected.proposal_note, Boolean(selected.proposed_question));
    if (proposal) teamNotes.push({ key: "proposal", node: <p data-testid="proposal-note">{proposal}</p> });
    honestMarks(selected, questionDraft).evidence.filter((mark) => !(noSource && /^No source found for this question yet/.test(mark))).forEach((mark) => teamNotes.push({ key: `e-${mark}`, node: <p data-testid="evidence-mark">{mark}</p> }));
    if (itemLine) teamNotes.push({ key: "items", node: <p data-testid="item-sources">{itemLine}</p> });
    if (selected.evidence_coverage?.line) teamNotes.push({ key: "coverage", node: <p data-testid="evidence-coverage">{selected.evidence_coverage.line}</p> });
    selected.attachment_reading?.forEach((part) => teamNotes.push({ key: `read-${part.line}`, node: <p data-testid="attachment-reading">{part.line}</p> }));
    if (selected.attachment_text_hidden) teamNotes.push({ key: "hidden", node: <p className="text-warn-500">The attached file&rsquo;s text is hidden: you cannot open that file.</p> });
    // THE MODEL NAMED ONCE (owner, 22 Dec 2026): when the reply shows who wrote it (the line beside it, or the letter's own header),
    // the fold does not say it again; otherwise (an old or earlier-wording reply) it is said here, one click away
    const authorShown = Boolean(current && !selected.ready?.draft_old && !replyBeingRewritten(selected.ready) && !current.for_earlier_wording
      && (current.letter?.header || draftEngine(current)));
    const made = [...marks.made, ...(!authorShown && draftAuthor(selected.drafts?.at(-1)) ? [draftAuthor(selected.drafts?.at(-1))!] : [])];
    if (made.length) teamNotes.push({ key: "made", node: <MadeFold lines={made} /> });
  }
  /** The reply a reviewer can decide on now: the one shown as the current one, waiting. */
  const toDecide = Boolean(selected && current && selected.can_review && selected.status === "awaiting_review" && !selected.ready?.draft_old && !replyBeingRewritten(selected.ready) && !current.for_earlier_wording);
  /** The reply is approved or sent, and this person may record that the contractor has it. */
  /** The e-mails a person must look at, by what became of them. */
  const lookAt = ([["given_up", "could not be read in"], ["not_taken", "not taken in"]] as const)
    .map(([key, words]) => [mailboxes.reduce((n, mailbox) => n + (mailbox[key]?.length ?? 0), 0), words] as const).filter(([n]) => n > 0);
  const lookAtAll = lookAt.reduce((n, [count]) => n + count, 0);
  const canClose = Boolean(selected?.can_review && ["approved", "sent", "awaiting_confirmation"].includes(selected.status));
  // a reply known from outside the app: a person marks the question as answered without approving another reply
  const recorded = selected?.inbox?.on_record ?? null;
  /** Words for the remark, joined to what stands there, and the page goes to it. */
  const intoRemark = (draftId: string, words: readonly string[]) => { setRemarks((now) => ({ ...now, [draftId]: withAnswer(now[draftId] ?? "", words) })); setUsingAnswer((now) => ({ draftId, n: (now?.n ?? 0) + 1 })); setTimeout(() => document.getElementById(PLACES.remark)?.scrollIntoView?.({ block: "center" }), 0); };
  /** The AI may be asked to correct this reply with a remark (`TechnicalQueryRemark`). */
  const mayRemark = Boolean(selected && current?.letter && /claude/i.test(current.model ?? "") && ["awaiting_review", "drafting", "changes_requested"].includes(selected.status) && !selected.ready?.draft_old && !current.for_earlier_wording && !replyBeingRewritten(selected.ready) && claudeWriting?.id !== selected.id);
  /** The one next step stands on top (owner, 25 Dec 2026): for a reply to decide on, and for an approved one that is not marked as answered. */
  const nowBox = Boolean(current && claudeWriting?.id !== selected?.id && (toDecide || (canClose && selected?.status === "approved")));
  const nextWords = selected?.inbox && !nowBox ? ` Next: ${selected.inbox.next_action.toLowerCase()}.` : NOTHING;
  const recordNote = selected && (recorded ? <div data-testid="on-record" className="mt-3 text-sm">
            <Notice tone="quiet" title={recorded.state === "replied" ? "A reply to this question is already on record" : "The form already holds COMPANY\u2019s text, unsigned"}>
              {recorded.state === "replied" ? `${recordWords(recorded)}. If it answers the question, mark it as answered.` : "If that reply went out, mark the question as answered. If not, go on with the reply below."}{" "}
              {selected.can_review ? <Button variant="secondary" size="sm" disabled={busy} onClick={() => act(() => technicalQueriesApi.confirmResolution(selected.id))}>Mark as answered</Button> : null}
            </Notice>
          </div> : null);
  return (
    <div ref={topRef} className={`mx-auto grid w-full min-w-0 gap-5 ${selected || !NEW_LOOK ? "py-6 max-sm:-mx-2 max-sm:w-auto sm:px-4" : "pb-6"} ${selected ? "xl:grid-cols-[20rem_minmax(0,1fr)]" : ""}`} aria-labelledby="technical-queries-title" role="region">
      <OnItsWay>{opening ? "Opening the question\u2026" : null}</OnItsWay>
      {/* THE INBOX takes the whole page; an opened query stands beside it, the inbox then a narrow column of cards (below it on a small window) */}
      <section className={`min-w-0 ${selected ? "[overflow-wrap:anywhere] xl:sticky xl:top-0 xl:max-h-screen xl:self-start xl:overflow-y-auto xl:pb-6 xl:pr-1" : ""}`}>
        {/* THE LIST COLUMN, built only from the shared kit (TechnicalQueriesList.tsx, R1); the page's own panels come in as they were */}
        <TechnicalQueriesList isAdmin={isAdmin} chip={mailboxChip(mailboxes, canManageGmail)} mailboxOpen={mailboxOpen} onToggleMailbox={() => setMailboxOpen((open) => !open)}
          loading={visibleTotal === null} items={items} activeFilters={activeFilters} quick={quick} onQuick={setQuick}
          handOpen={handOpen} onHand={() => setHandOpen((open) => !open)} filtersOpen={filtersOpen} onFilters={() => setFiltersOpen((open) => !open)}
          importing={importing} shortList={selected !== null} selectedId={selected?.id ?? null} assignees={assignees} approvalMode={approvalMode} rowsHidden={bulkSelecting}
          onOpen={openQuery} today={today} onChanged={keepChanged}
          panels={{
            mailbox: <>
        {canManageGmail && mailboxes.length === 0 && <div className="mt-4 rounded border border-ink-700 p-3 text-xs text-slateish-200">
          <p>Connect a Gmail mailbox to import queries from one of its labels.</p>
          <Button variant="secondary" size="sm" disabled={busy} onClick={() => void technicalQueriesApi.startGmail().then((result) => { if (result.ok) window.location.assign(result.data.authorization_url); else setError(result.error.message); })}>Connect Gmail</Button>
        </div>}
        {pendingMailbox && <div className="mt-4 rounded border border-warn-500 p-3 text-xs text-slateish-200">
          <p>Gmail account {pendingMailbox.email} is connected but waiting for a dedicated technical-query label. Only messages under that label will be imported.</p>
          <Button variant="secondary" size="sm" onClick={() => void technicalQueriesApi.gmailLabels(pendingMailbox.id).then((result) => { if (result.ok) { setLabels(result.data.items); setLabelId(result.data.items[0]?.id || ""); } else setError(result.error.message); })}>Choose label</Button>
          {labels.length > 0 && <div className="mt-2"><label htmlFor="gmail-query-label">Gmail label</label><select id="gmail-query-label" value={labelId} onChange={(event) => setLabelId(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2">{labels.map((label) => <option key={label.id} value={label.id}>{label.name}</option>)}</select><Button variant="primary" size="sm" disabled={busy || !labelId} onClick={() => setConfirming({ kind: "activate" })}>Activate selected label</Button>
            {confirming?.kind === "activate" && <div role="alertdialog" aria-label="Confirm the label" className="mt-2 rounded border border-warn-500 p-2" data-testid="confirm-activate">
              <p>Import the emails under this label, and keep checking for new ones? You can leave this page while it runs.</p>
              <Button variant="primary" size="sm" disabled={busy} onClick={() => { setConfirming(null); setBusy(true); setError(null); void technicalQueriesApi.activateGmailLabel(pendingMailbox.id, labelId).then((result) => { setBusy(false); if (!result.ok) { setError(result.error.message); return; } setLabels([]); void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) setMailboxes(listed.data.items); }); }); }}>Yes, save and start the import</Button>
              <Button variant="secondary" size="sm" onClick={() => setConfirming(null)}>Cancel</Button>
            </div>}</div>}
        </div>}
        {mailboxes.filter((mailbox) => mailbox.connection_state === "error" || mailbox.connection_state === "revoked").map((mailbox) => <div key={mailbox.id} className="mt-4 rounded border border-warn-500 p-3 text-xs text-slateish-200" data-testid="mailbox-stopped">
          <p role="alert" className="text-warn-500">Mailbox {mailbox.email} is not being checked. {mailbox.status_note || "Connect it again."}</p>
          {mailbox.connection_state === "error" && <Button variant="secondary" size="sm" disabled={busy} onClick={() => { setError(null); void technicalQueriesApi.checkNow(mailbox.id).then((result) => { if (!result.ok) { setError(result.error.message); return; } void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) setMailboxes(listed.data.items); }); }); }}>Check now</Button>}
          {canManageGmail && <Button variant="secondary" size="sm" disabled={busy} onClick={() => void technicalQueriesApi.startGmail().then((result) => { if (result.ok) window.location.assign(result.data.authorization_url); else setError(result.error.message); })}>Connect Gmail again</Button>}
        </div>)}
        {mailboxes.filter((mailbox) => mailbox.connection_state === "active").map((mailbox) => <div key={mailbox.id} className="mt-4 rounded border border-ink-700 p-3 text-xs text-slateish-200" data-testid="mailbox-status">
          <p>Mailbox {mailbox.email} is active. {mailbox.last_checked_at ? <>Last checked at <span data-testid="last-checked">{formatWhen(mailbox.last_checked_at)}</span>.</> : "Not checked yet."}</p>
          {mailbox.import_job && (mailbox.import_job.state === "running" || (mailbox.import_job.state === "queued" && !mailbox.import_job.error)) && <p role="status" data-testid="import-progress">{mailbox.import_job.kind === "poll" ? "Checking" : "Importing"}: read {mailbox.import_job.done} of {mailbox.import_job.total} messages, {mailbox.import_job.imported ?? mailbox.import_job.done} imported{mailbox.import_job.failed ? `, ${mailbox.import_job.failed} failed` : ""}. The list below fills as they arrive. You can leave this page; it carries on.</p>}
          {mailbox.import_job?.state === "done" && mailbox.import_job.kind === "import" && <p data-testid="import-done">{importDoneWords(mailbox.import_job)}</p>}
          {(mailbox.import_job?.state === "failed" || (mailbox.import_job?.state === "queued" && mailbox.import_job.error)) && <p role="alert" className="text-warn-500">{mailbox.import_job?.error}</p>}
          {mailbox.import_job && mailbox.import_job.failures.length > 0 && <ul className="mt-1 list-disc pl-5 text-warn-500" data-testid="import-failures">{mailbox.import_job.failures.map((failure, index) => <li key={index}>{failure.subject}: {failure.reason}</li>)}</ul>}
          <Button variant="secondary" size="sm" disabled={busy || importing} onClick={() => { setError(null); void technicalQueriesApi.checkNow(mailbox.id).then((result) => { if (!result.ok) { setError(result.error.message); return; } void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) setMailboxes(listed.data.items); }); }); }}>Check now</Button>

          <Button variant="secondary" size="sm" disabled={busy || importing} onClick={() => setConfirming({ kind: "again", mailboxId: mailbox.id })}>Import the label again</Button>
          {confirming?.kind === "again" && confirming.mailboxId === mailbox.id && <div role="alertdialog" aria-label="Confirm importing the label again" className="mt-2 rounded border border-warn-500 p-2" data-testid="confirm-import-again">
            <p>This reads all {mailbox.import_job?.total ? `${mailbox.import_job.total} ` : ""}emails of the label again. Only new emails, our own replies and unread files are added. Nothing already here changes, and no query is made twice.</p>
            <Button variant="primary" size="sm" disabled={busy} onClick={() => { setConfirming(null); setError(null); void technicalQueriesApi.importAgain(mailbox.id).then((result) => { if (!result.ok) { setError(result.error.message); return; } void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) setMailboxes(listed.data.items); }); }); }}>Yes, read the label again</Button>
            <Button variant="secondary" size="sm" onClick={() => setConfirming(null)}>Cancel</Button>
          </div>}
        </div>)}
            </>,
            messages: <>
        {/* ONE BOX, folded: with ten e-mails named in full the list of questions began two screens down (walk of 28 Dec 2026) */}
        {lookAtAll > 0 && <Notice tone="warn" title={`${lookAtAll} e-mail${lookAtAll === 1 ? " is" : "s are"} not in this list: a new question may be among them`}>
          <Fold title={`${lookAt.map(([c, words]) => `${c} ${words}`).join(", ")}: look at them`} testId="mails-to-look-at"><div className="space-y-3">
        {mailboxes.filter((mailbox) => mailbox.given_up?.length).map((mailbox) => <Notice key={mailbox.id} tone="warn" title={`${mailbox.given_up!.length} e-mail${mailbox.given_up!.length === 1 ? "" : "s"} could not be read in`}>
          <p>The app tried three times and stopped: {mailbox.given_up!.slice(0, 5).map(formatWhen).join("; ")}{mailbox.given_up!.length > 5 ? "; and earlier ones" : ""}. It may be a new question that is not in this list. Try again, or look in the mailbox around that time.</p>
          <Row><Button size="sm" variant="primary" disabled={busy || importing} onClick={() => { setError(null); void technicalQueriesApi.importAgain(mailbox.id).then((result) => { if (!result.ok) { setError(result.error.message); return; } void technicalQueriesApi.mailboxes().then((listed) => { if (listed.ok) setMailboxes(listed.data.items); }); }); }}>Try to read it again</Button>
            <Button size="sm" disabled={busy} onClick={() => { setError(null); void technicalQueriesApi.givenUpSeen(mailbox.id, mailbox.given_up![0]).then((result) => { if (result.ok) setMailboxes(result.data.items); else setError(result.error.message); }); }}>I have looked at it in the mailbox</Button></Row>
        </Notice>)}
        {mailboxes.filter((mailbox) => mailbox.not_taken?.length).map((mailbox) => <Notice key={`new-${mailbox.id}`} tone="warn" title={`${mailbox.not_taken!.length} e-mail${mailbox.not_taken!.length === 1 ? "" : "s"} not taken in: is it a question?`}>
          <p>The app did not read {mailbox.not_taken!.length === 1 ? "it" : "them"} in by itself: an e-mail in this list is an older one, or shows no TQ, CFC or letter number. Say here what it is, or look in the mailbox first.</p>
          <ul className="mt-2 space-y-2">{mailbox.not_taken!.slice(0, 10).map((mail) => <li key={mail.id}>
            <Row><span>{mail.subject || "No subject"}{mail.received_at ? `, ${formatWhen(mail.received_at)}` : ""}</span>
              <Button size="sm" variant="primary" disabled={busy || importing} onClick={() => sayWhatItIs(mailbox.id, mail.id, true)}>Read it in</Button>
              <Button size="sm" disabled={busy} onClick={() => sayWhatItIs(mailbox.id, mail.id, false)}>No question</Button></Row></li>)}</ul>
          {mailbox.not_taken!.length > 10 && <p className="mt-2">{mailbox.not_taken!.length - 10} more come up when these are done.</p>}
        </Notice>)}
          </div></Fold>
        </Notice>}
        {gmailReturn === "admin_must_allow" && <p role="alert" className="mt-4 text-sm text-warn-500">Your company's Google admin must allow this app.</p>}
        {gmailReturn === "working" && <p role="status" className="mt-4 text-sm text-slateish-300">Finishing the Gmail connection.</p>}
        {gmailReturn === "connected" && mailboxes.some((mailbox) => mailbox.connection_state === "active") && <p role="status" className="mt-4 text-sm text-slateish-300">Google's permission is saved. Open your query again to go on. A new mailbox still needs its label, below.</p>}
        {gmailReturn === "connected" && !mailboxes.some((mailbox) => mailbox.connection_state === "active") && <p role="status" className="mt-4 text-sm text-slateish-300">Gmail is connected. Choose the label to import below.</p>}
        {(error ?? (selected && lateErrors[selected.id])) && <p role="alert" className="mt-4 text-sm text-danger-500">{error ?? lateErrors[selected!.id]}</p>}
        {/* APPROVE SEVERAL AT ONCE (owner, 22 Dec 2026; Bulk mode only, the server decides): read again when the waiting set changes */}
        <TechnicalQueryBulkApproval onMode={setApprovalMode} onSelecting={setBulkSelecting} onDone={() => { void refreshList.current(); if (selected) void technicalQueriesApi.get(selected.id).then((detail) => { if (detail.ok) setSelected(detail.data); }); }}
          refreshKey={items.filter((item) => item.status === "awaiting_review").map((item) => item.id).join(",")} />
            </>,
            more: (canManageGmail || rules !== null || isAdmin || canReview) ? <>
          {(isAdmin || canReview) && <TechnicalQueryWordReplies onOpen={openQuery} onLoaded={wordLoaded} />}
        {canManageGmail && <div className="text-xs text-slateish-200" data-testid="prepare-all">
          <Button variant="secondary" size="sm" disabled={busy || preparingAll} onClick={() => { setError(null); void technicalQueriesApi.prepareAllPlan().then((result) => { if (result.ok) setPrepareAll({ plan: result.data, asking: true }); else setError(result.error.message); }); }}>Find the sources for every query not prepared yet</Button>
          {prepareAll?.asking && <div role="alertdialog" aria-label="Confirm preparing all" className="mt-2 rounded border border-warn-500 p-2" data-testid="confirm-prepare-all">
            <p>{prepareAllWords(prepareAll.plan)}</p>
            {prepareAll.plan.unprepared > 0 && <Button variant="primary" size="sm" onClick={() => void technicalQueriesApi.prepareAllStart().then((result) => { if (result.ok) setPrepareAll({ plan: result.data, asking: false }); else { setPrepareAll(null); setError(result.error.message); } })}>Yes, prepare them</Button>}
            <Button variant="secondary" size="sm" onClick={() => setPrepareAll(null)}>{prepareAll.plan.unprepared > 0 ? "Cancel" : "Close"}</Button>
          </div>}
          {prepareAll && !prepareAll.asking && <p role="status" className="mt-1" data-testid="prepare-all-progress">{prepareAll.plan.waiting_or_running > 0 ? `Finding sources in the background: ${prepareAll.plan.waiting_or_running} still to do.` : "Every query has been searched."}</p>}
        </div>}
        {canManageGmail && <RedraftLocalReplies />}
          {rules !== null && <details className="rounded border border-ink-700 p-2 text-xs text-slateish-300"><summary className="cursor-pointer">Rules for who it goes to ({rules.length})</summary>
            <p className="mt-2 text-slateish-300">Set each rule once. It fills only empty fields, on new and existing queries.</p>
            <ul data-testid="rule-help" className="mt-1 list-disc space-y-0.5 pl-5 text-slateish-300">
              <li>A contractor code in the query number sets the contractor.</li>
              <li>A discipline code sets the department.</li>
              <li>With no code, the sender&rsquo;s address or company domain is used.</li>
              <li>A public email domain cannot be used; an exact address can.</li>
            </ul>
            <ul className="mt-2 space-y-1">{rules.map((rule) => <li key={rule.id} className="flex items-center justify-between gap-2"><span>{RULE_WORDS[rule.match_type] ?? rule.match_type} {rule.match_value} → {rule.contractor_name || "—"} / {rule.department || "—"}</span><Button variant="secondary" size="sm" onClick={() => void technicalQueriesApi.deleteRoutingRule(rule.id).then((result) => { if (result.ok) setRules(result.data.items); else setError(result.error.message); })}>Remove</Button></li>)}</ul>
            <div className="mt-2 space-y-1">
              <select aria-label="Rule type" value={ruleType} onChange={(event) => setRuleType(event.target.value as RoutingRuleType)} className="w-full rounded border border-ink-600 bg-ink-900 p-1.5">{(Object.keys(RULE_WORDS) as RoutingRuleType[]).map((type) => <option key={type} value={type}>{RULE_WORDS[type]}</option>)}</select>
              <input aria-label="Rule value" value={ruleValue} onChange={(event) => setRuleValue(event.target.value)} placeholder={{ contractor_code: "the contractor code in the number, e.g. ABC", discipline: "a discipline code, e.g. PRO", domain: "company.example", address: "person@company.example" }[ruleType]} className="w-full rounded border border-ink-600 bg-ink-900 p-1.5" />
              <input aria-label="Rule contractor" value={ruleContractor} onChange={(event) => setRuleContractor(event.target.value)} placeholder="Contractor" className="w-full rounded border border-ink-600 bg-ink-900 p-1.5" />
              <input aria-label="Rule department" value={ruleDepartment} onChange={(event) => setRuleDepartment(event.target.value)} placeholder="Department" className="w-full rounded border border-ink-600 bg-ink-900 p-1.5" />
              <Button variant="secondary" size="sm" disabled={!ruleValue.trim()} onClick={() => { setError(null); void technicalQueriesApi.saveRoutingRule({ match_type: ruleType, match_value: ruleValue.trim(), contractor_name: ruleContractor.trim() || null, department: ruleDepartment.trim() || null }).then((result) => { if (result.ok) { setRules(result.data.items); setRuleValue(""); setRuleContractor(""); setRuleDepartment(""); } else setError(result.error.message); }); }}>Save rule</Button>
            </div></details>}
            </> : null,
            handForm: <>
        <TechnicalQueryReopenNotice canReview={canReview} onReopened={() => void refreshList.current()} />
          {handOpen && <div className="mt-2 space-y-1 rounded border border-ink-700 p-3 text-xs text-slateish-300" aria-label="New query by hand">
            <p className="text-slateish-400">For a query that did not come by email. Files you add are checked for macros and scripts. This is not a virus scan.</p>
            <label className="block">Subject<input value={handSubject} onChange={(event) => setHandSubject(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-1.5" /></label>
            <label className="block">Contractor<input value={handContractor} onChange={(event) => setHandContractor(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-1.5" /></label>
            <label className="block">The question, as asked<textarea value={handBody} onChange={(event) => setHandBody(event.target.value)} rows={4} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-1.5" /></label>
            <label className="block">Papers (optional)<input type="file" multiple onChange={(event) => setHandFiles(Array.from(event.target.files ?? []))} className="mt-1 w-full" /></label>
            <Button variant="primary" size="sm" disabled={busy || !handSubject.trim() || !handBody.trim()} onClick={createByHand}>Create query</Button>
          </div>}
            </>,
            filters: <>
        <div className="mt-2">
          {filtersOpen && (
        <div id="query-filters" className="mt-2 space-y-2" role="group" aria-label="Query filters">
            <label className="block text-xs text-slateish-300" htmlFor="query-status-filter">Status</label>
            <select id="query-status-filter" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100">
              <option value="">All statuses</option><option value="received">Received</option><option value="triage">Triage</option><option value="drafting">Drafting</option><option value="awaiting_review">Awaiting review</option><option value="changes_requested">Changes requested</option><option value="approved">Approved</option><option value="resolved">Resolved</option>
            </select>
            <label className="block text-xs text-slateish-300" htmlFor="query-contractor-filter">Contractor</label>
            <input id="query-contractor-filter" value={contractorFilter} onChange={(event) => setContractorFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            <label className="block text-xs text-slateish-300" htmlFor="query-department-filter">Department</label>
            <input id="query-department-filter" value={departmentFilter} onChange={(event) => setDepartmentFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            {assignees.length > 0 && <><label className="block text-xs text-slateish-300" htmlFor="query-responsible-filter">Responsible person</label>
            <select id="query-responsible-filter" value={assigneeFilter} onChange={(event) => setAssigneeFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100"><option value="">Anyone</option>{assignees.map((person) => <option key={person.id} value={person.id}>{person.display_name}</option>)}</select></>}
            <label className="block text-xs text-slateish-300" htmlFor="query-from-filter">Received from</label>
            <input id="query-from-filter" type="date" value={fromFilter} onChange={(event) => setFromFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            <label className="block text-xs text-slateish-300" htmlFor="query-to-filter">Received to</label>
            <input id="query-to-filter" type="date" value={toFilter} onChange={(event) => setToFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            <label className="block text-xs text-slateish-300" htmlFor="query-evidence-filter">Sources</label>
            <select id="query-evidence-filter" value={evidenceFilter} onChange={(event) => setEvidenceFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100"><option value="">Any</option><option value="verified">Verified</option><option value="needs_review">Needs review</option><option value="conflicting">Conflicting</option><option value="ambiguous">Ambiguous</option><option value="missing">Missing</option><option value="rejected">Not used</option></select>
            <label className="block text-xs text-slateish-300" htmlFor="query-type-filter">Type</label>
            <select id="query-type-filter" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100"><option value="">Any</option><option value="TQ">TQ: technical query</option><option value="CFC">CFC: conflict finding clarification</option><option value="IQ">IQ</option></select>
            <label className="block text-xs text-slateish-300" htmlFor="query-discipline-filter">Discipline code</label>
            <input id="query-discipline-filter" value={disciplineFilter} onChange={(event) => setDisciplineFilter(event.target.value)} className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            <label className="block text-xs text-slateish-300" htmlFor="query-number-filter">Running number</label>
            <input id="query-number-filter" value={numberFilter} onChange={(event) => setNumberFilter(event.target.value)} inputMode="numeric" className="w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            <label className="flex items-center gap-2 text-xs text-slateish-300"><input type="checkbox" checked={needsPersonFilter} onChange={(event) => setNeedsPersonFilter(event.target.checked)} />Needs a person: the subject has no full number</label>
            <Button variant="secondary" size="sm" onClick={() => void applyFilters()}>Refresh and apply filters</Button>
          </div>
          )}
        </div>
            </>,
          }} />

      </section>
      {/* min-w-0 + wrapping anywhere: a long unbroken line in a mail (a link, a disclaimer) can never widen the page past the window */}
      {/* kit-quiet-notes: the notes in this panel read quiet; the blue is the decision's own area (owner, 27 Nov 2026 12:32) */}
      {selected && <section ref={detailRef} className="kit-quiet-notes min-w-0 overflow-x-hidden rounded border border-ink-700 bg-ink-850 px-3 py-5 sm:p-6 [overflow-wrap:anywhere]">
        <SourceRefs.Provider value={sourceRefs}>
          <p className="mb-3 text-sm"><LinkButton tone="action" data-testid="back-to-list" onClick={() => { showInbox(); topRef.current?.scrollIntoView?.({ block: "start" }); }}>← Back to the inbox</LinkButton></p>
          {/* READ IN TEN SECONDS (owner, 26 Nov 2026 22:41): one plain sentence first, then where it stands as four marks */}
          <p data-testid="query-kind" className="text-sm font-semibold text-slateish-300">{QUERY_KIND[(selected.ref_type ?? "").toUpperCase()] ?? "Technical Query / CFC"}</p>
          <h2 className="kit-title mt-1">{[evenTag(queryTag(selected), numberWidth(items)), listSubject(selected)].filter(Boolean).join(": ")}</h2>
          <p data-testid="query-headline" className="mt-1 text-sm text-slateish-300">{queryHeadline(selected, questionDraft)}</p>
          <p data-testid="query-status" className="mt-1 text-sm text-slateish-300">{selected.inbox ? `${statusWords(selected.inbox.status)}${selected.priority && selected.priority !== "normal" ? ` · ${selected.priority} priority` : ""}.${nextWords}` : plainStatus(selected.status, selected.priority, selected.waiting_on_person)}</p>
          {nowBox ? null : recordNote}
          <DeadlineLine key={`deadline-${selected.id}`} query={selected} onSaved={keepChanged} />
          {statusNote(selected) && <p data-testid="status-note" className="mt-1 text-sm text-warn-500">{statusNote(selected)}</p>}
          {unknownToReply.length > 0 && <div data-testid="before-sending" className="mt-3"><Notice tone="warn" title="Look at this before you send the approved reply">{unknownToReply.map((line) => <p key={line}>{line}</p>)}</Notice></div>}
          {nowBox && current ? <WhatNow approved={!toDecide} canClose={canClose} busy={busy} record={recordNote} onSend={sendCheck} onAllow={allowSending} onApprove={approveOnce}
            onAnswered={() => act(() => technicalQueriesApi.confirmResolution(selected.id))} send={selected.check_send ?? null} claimWays={selected.claim_ways ?? []} unread={unknownToReply.some((m) => m.startsWith("Not read, ")) ? [] : (attachmentsRead(selected.messages)?.notRead ?? []).filter((f) => !/^(picture|holds several)/.test(f.why)).map((f) => f.filename)} mail={mailOf(selected.check_mails, !toDecide)} gone={(selected.check_mails ?? []).filter((m) => m.passed_on && m.state !== "failed")} version={current.version} replied={recorded?.state === "replied"} emailHeld={emailHeld} refused={approveRefused?.queryId === selected.id && approveRefused.draftId === current.id ? approveRefused.message : null}
            onUseAnswer={mayRemark ? (words) => intoRemark(current.id, words) : null}
            onRewrite={writtenLocally(current) || replyChip(selected) ? () => writeWithClaude() : null}
            open={{ hold: approvalHold(selected.ready), ask: citedSplit(selected.evidence, selected.drafts?.at(-1)?.citations_json).ask.length, decide: decideNotes(current.letter?.notes ?? []).decide.length, held: heldPoints.length, revisions: unconfirmedNames.length, points: pointGroups(decisionMarks, heldPoints.map((p) => p.sentence)).total }} /> : null}
          <ol data-testid="query-summary" aria-label="Where this query stands" className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
            {querySteps(selected, questionDraft).map((step) => <li key={step.label} className={step.state === "done" ? "text-slateish-100" : step.state === "warn" ? "text-pill-review-fg" : "text-slateish-400"}><span aria-hidden="true" className="mr-1 font-semibold">{step.state === "done" ? "✓" : step.state === "working" ? "…" : step.state === "warn" ? "!" : "○"}</span>{step.label}{step.state === "working" ? " (working)" : step.state === "todo" ? " (not yet)" : step.state === "stale" ? " (for an earlier wording)" : ""}</li>)}
          </ol>
          {selected.source_access_revoked && <p role="alert" className="mt-3 text-sm text-warn-500">Access to a source changed. A reviewer must check the reply before it shows again.</p>}
          {/* THE OWNER'S ORDER (23 Dec 2026): the title, the contractor's question, the proposed COMPANY response, its contractual basis, then
              the actions. Everything else is in one named closed part below. The same parts, words and actions as before. */}
          {/* WHAT THE CONTRACTOR IS ASKING (owner, 26 Nov 2026 21:29 and 21:36): one readable ask, already filled, with where each
              request was found; edit only if a line is wrong; confirming is a check, it sends nothing. Honest marks, never a gate. */}
          <h3 className={PART_TITLE}>Contractor&rsquo;s question</h3>
          {selected.confirmed_question && <p className="mt-1 text-xs text-slateish-400">Checked by an engineer{selected.confirmed_question_at ? ` on ${formatWhen(selected.confirmed_question_at)}` : ""}.</p>}
          {!selected.confirmed_question && !questionDraft.trim() && <p data-testid="no-question-line" className="mt-1 text-sm text-slateish-300">No question was found. Type it below.</p>}
          {!editingQuestion && questionDraft.trim() ? (
            // no box (owner, 22 Dec 2026); the whole request on arrival (owner, 23 Dec 2026); made short by the reader, its last line fades out
            <div data-testid="question-readable" data-folded={questionOpen ? "false" : "true"} className={`mt-2 text-base text-slateish-100${questionOpen ? "" : " max-h-[7.5rem] overflow-hidden [mask-image:linear-gradient(to_bottom,black_70%,transparent)]"}`}>
              {(() => {
                const lines = readableLines(questionDraft, selected.proposed_questions);
                const lead = lines.filter((l) => l.kind === "lead");
                const items = lines.filter((l) => l.kind === "item");
                return <>
                  {lead.flatMap((l, i) => leadParagraphs(l.text).map((part, j) => <p key={`lead-${i}-${j}`} className={`whitespace-pre-wrap${i + j > 0 ? " mt-2" : ""}`}>{part}</p>))}
                  {(() => {
                    const shared = sharedSource(lines);
                    const row = (l: (typeof items)[number]) => { const [head, rest] = boldSplit(l.text); return <li key={`item-${l.n}-${l.text}`} className="flex gap-2"><span className="w-6 shrink-0 whitespace-nowrap text-right font-semibold">{l.n}.</span><span><strong className="font-semibold text-slateish-100">{head}</strong><span className="text-slateish-300">{rest}</span>{l.source && !shared && <span className="block text-xs text-slateish-400">found in {l.source}</span>}</span></li>; };
                    // a long list folds after LIST_FOUND with its count in view: every request stays on the page, none is dropped
                    return items.length > 0 && <>
                      <ol className="mt-2 space-y-1">{items.slice(0, LIST_FOUND).map(row)}</ol>
                      {items.length > LIST_FOUND && <details open data-testid="question-more" className="mt-1"><summary className="cursor-pointer text-xs font-semibold text-signal-300">{items.length - LIST_FOUND} more request{items.length - LIST_FOUND === 1 ? "" : "s"}</summary><ol className="mt-1 space-y-1">{items.slice(LIST_FOUND).map(row)}</ol></details>}
                      {shared && <p data-testid="question-source" className="mt-2 text-xs text-slateish-400">All found in {shared}.</p>}
                    </>;
                  })()}
                </>;
              })()}
            </div>
          ) : null}
          {!editingQuestion && questionDraft.length > LONG_QUESTION ? <p className="mt-1 text-xs"><LinkButton data-testid="question-toggle" onClick={() => setQuestionOpen((open) => !open)}>{questionOpen ? "Show less of the question" : "Show the full question"}</LinkButton></p> : null}
          <TechnicalQueryCrossRefs refs={selected.cross_refs} onOpen={openQuery} />
          {!selected.confirmed_question && notInText(questionDraft, selected.proposed_questions).length > 0 && <details className="mt-1" data-testid="found-more"><summary className="cursor-pointer text-xs text-slateish-300">Show the other lines found on the form</summary>
            {notInText(questionDraft, selected.proposed_questions).map((part, index) => <p key={`${part.filename}-${part.page}-${index}`} className="mt-1 text-sm text-slateish-300">{part.question}<span className="block text-xs text-slateish-500">found in {part.filename}, page {part.page} · <LinkButton onClick={() => setQuestionDraft((current) => withRequest(current, part.question))}>Add to the list</LinkButton></span></p>)}
          </details>}
          {(["received", "triage", "drafting", "changes_requested"].includes(selected.status)) && <div className="mt-2">
            {editingQuestion || !questionDraft.trim() ? <>
              <label htmlFor="technical-query-question" className="block text-xs text-slateish-300">Edit the question (one question per numbered line)</label>
              <textarea id="technical-query-question" value={questionDraft} onChange={(event) => setQuestionDraft(event.target.value)} rows={6} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
            </> : <Button variant="secondary" size="sm" onClick={() => setEditingQuestion(true)}>Edit</Button>}
            {selected.ready && questionDraft.trim() && questionDraft.trim() !== selected.ready.question.trim() && <Button variant="secondary" size="sm" disabled={busy} onClick={saveQuestion}>Save and find the sources again</Button>}
            <Button variant="secondary" size="sm" disabled={busy || !selected.can_review || !questionDraft.trim() || questionDraft.trim() === (selected.confirmed_question || "")} title={selected.can_review ? undefined : "Only a qualified reviewer can confirm the question"} onClick={confirmQuestion}>Confirm</Button>
            <p className="mt-1 text-xs text-slateish-400">Confirm means you checked it. Nothing is sent.</p>
            <InfoFold title="About checking the question" className="mt-1 text-xs">Confirm is optional: approving the reply also records the question. Editing the question finds new sources and writes the reply again.</InfoFold>
            {!selected.can_review && <p className="mt-1 text-xs text-slateish-500">Only a reviewer can confirm the question.</p>}
          </div>}
          <OriginalDocuments query={selected} />
          {selected.company_text ? <section data-testid="company-text">
            <h3 className={PART_TITLE}>COMPANY&rsquo;s text already in the form</h3>
            <p className="mt-2 whitespace-pre-line text-slateish-100">{selected.company_text}</p>
            <p className="mt-2 text-sm text-slateish-300">{selected.drafts?.length ? "Compare it with the response below before approval. " : ""}The app never writes over it.</p>
          </section> : null}
          <h3 id={PLACES.reply} className={`${PART_TITLE} flex scroll-mt-4 flex-wrap items-center gap-x-2 gap-y-1`}>Proposed COMPANY response{selected.status !== "approved" && selected.drafts?.length ? <span><StatusChip word="AI, to be checked" testId="ai-to-check" /></span> : null}
            {EDITABLE.includes(selected.status) && !editingReply && <span className="sm:ml-auto"><Button size="sm" data-testid="edit-response" disabled={busy} onClick={openEditor}>{selected.drafts?.length ? "Edit the response" : "Write it yourself"}</Button></span>}</h3>
          {/* THE ONE EDITOR, under the title it changes. Saving makes a new version that waits for approval, as before. */}
          {EDITABLE.includes(selected.status) && <div data-testid="response-editor" hidden={!editingReply} className="mb-6 mt-3 border-b border-ink-700 pb-6">
            <label htmlFor="technical-query-answer" className="block text-base font-semibold text-slateish-100">Write the reply yourself</label>
            <textarea id="technical-query-answer" value={edit.letter} onChange={(event) => { const letter = event.target.value; setEdit((now) => ({ ...now, letter })); }} rows={16} className="mt-2 w-full rounded border border-ink-500 bg-ink-900 p-3 text-base leading-7 text-slateish-100" />
            {edit.heading ? <details className="mt-3" data-testid="edit-notes"><summary className="cursor-pointer text-sm text-slateish-200">Notes for the engineer (not part of the letter)</summary>
              <TextArea id="technical-query-notes" label="One note on each line" value={edit.notes} onChange={(event) => { const notes = event.target.value; setEdit((now) => ({ ...now, notes })); }} rows={8} />
            </details> : null}
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Button variant="primary" disabled={busy || !edit.letter.trim()} onClick={() => act(() => saveReply(selected.id))}>Save my reply for approval</Button>
              <Button disabled={busy} onClick={() => { setEdit(editOf(selected.drafts?.at(-1))); setEditingReply(false); }}>Cancel</Button>
            </div>
            <p className="mt-1 text-xs text-slateish-400">Your words replace the reply and wait for a reviewer to approve them. Nothing is sent.</p>
          </div>}
          {/* the line of the running look-through says it already: "it starts when the app is free" beside "5 questions asked" were two answers (23 Dec 2026) */}
          {readyLine(selected.ready) && (selected.ready?.draft === "waiting_app" && !appAway(selected.draft_engines)
            // opened or reloaded while Claude is writing it: the moving line and Stop, not "it starts when the app is free" (24 Dec 2026)
            ? claudeWriting?.id !== selected.id && <LookThrough key={`look-${selected.id}`} queryId={selected.id} idle={readyLine(selected.ready)} />
            : <p role="status" data-testid="ready-line" className="mt-1 text-xs text-slateish-300">{readyLine(selected.ready)}</p>)}
          {/* who wrote the reply, Claude or the AI on this computer, in plain sight beside it (owner's second reviewer, 1 Dec 2026) */}
          {/* only beside a reply shown as the current one: an old, being-rewritten or earlier-wording reply is not the live reply */}
          {current && !selected.ready?.draft_old && !replyBeingRewritten(selected.ready) && !current.for_earlier_wording && !current.letter?.header && draftEngine(current) && <p data-testid="draft-engine" className="mt-1 text-xs text-slateish-300">{draftEngine(current)}</p>}
          {/* THE LOCAL MODEL WROTE THIS REPLY: the Claude app writes better replies (owner, 16 Dec 2026), so its reply is offered in plain
              sight while it is connected; when it is away the page says so */}
          {signInNote(selected.draft_engines?.claude?.sign_in_ends, today) && <div data-testid="sign-in-ends" className="mt-2"><Notice tone="warn" title={signInNote(selected.draft_engines?.claude?.sign_in_ends, today)!}><p>On that computer, open Terminal and run: claude auth login. Without it no new reply can be written; the replies you have stay.</p></Notice></div>}
          {current && writtenLocally(current) && EDITABLE.includes(selected.status) && !replyBeingRewritten(selected.ready) && selected.ready?.draft !== "waiting_app"
            && <div data-testid="claude-offer" className="mt-2 text-xs"><Notice tone="info" title="The AI can write this reply"><p>This reply was written by the AI on this computer (earlier version). {appAway(selected.draft_engines) ? APP_AWAY : "The AI is connected and writes better replies, at no API cost."}</p>
                <Button variant="secondary" size="sm" disabled={busy} onClick={() => writeWithClaude()}>{appAway(selected.draft_engines) ? "Try again: let the AI write this reply" : "Let the AI write this reply"}</Button>
                </Notice></div>}
          {/* A REPLY WRITTEN BEFORE ITS SEARCH HAD FINISHED says so ABOVE the reply, in plain sight (owner, 2 Dec 2026) */}
          {current && selected.ready?.unfinished?.length ? <div data-testid="reply-unfinished" className="mt-2"><Notice tone="warn" title="This reply may be missing points">{selected.ready.unfinished.map((line) => <p key={line}>{line}</p>)}</Notice></div> : null}
          {/* THE OLD REPLY WHILE IT IS REWRITTEN (owner's live walk, 27 Nov 2026 01:15): greyed and said, never shown as the current one */}
          {current ? (selected.ready?.draft_old
            ? <div data-testid="reply-old" className="mt-2 border-l-2 border-dashed border-ink-500 pl-3"><p className="text-sm font-semibold text-pill-review-fg">Old reply, written before today&rsquo;s checks: do not send it. Press Redo, then Write the reply again, or write it yourself.</p><p className="mt-1 whitespace-pre-wrap text-sm text-slateish-100">{plainMarkdown(current.answer)}</p></div>
            : replyBeingRewritten(selected.ready)
            ? <div data-testid="reply-being-rewritten" className="mt-2 border-l-2 border-dashed border-ink-500 pl-3"><p className="text-sm font-semibold text-slateish-200">Old reply. A new one is being written and will replace it.</p><p className="mt-1 whitespace-pre-wrap text-sm text-slateish-100">{plainMarkdown(current.answer)}</p></div>
            : current.for_earlier_wording
            ? <div className="mt-2"><p data-testid="reply-earlier-wording" className="text-sm text-slateish-300">No reply for the question as it reads now. The old reply is under &ldquo;Earlier replies&rdquo; below.</p>
              {EDITABLE.includes(selected.status) && selected.ready?.draft !== "waiting_app" && selected.inbox?.next_action !== "Wait for the new reply" && <div className="mt-3" data-testid="reply-for-new-wording">{/* the AI never writes over a person's own reply that waits for approval (`keeps_its_reply`) */}
                {selected.status === "awaiting_review" && !current.model ? <Button variant="secondary" disabled={busy} onClick={() => openEditor()}>Edit the response</Button>
                  : <Button variant="secondary" disabled={busy} onClick={() => writeWithClaude()}>Write the reply again</Button>}</div>}</div>
            : current.letter ? <LetterWithEvidence letter={current.letter} /> : <ReplyText answer={current.answer} />) : readyLine(selected.ready) ? null : <p className="mt-2 text-sm text-slateish-500" data-testid="no-reply-line">No reply has been written yet.</p>}
          {/* COMPANY's usual cost / schedule sentence, OFFERED (lead-4's final design): the engineer adds it to their own reply, never the code */}
          {selected.drafts?.length && !costSaid ? <TechnicalQueryPosition position={selected.ready?.position} canEdit={EDITABLE.includes(selected.status)}
            onAdd={(line) => { setEdit((now) => ({ ...now, letter: withPositionLine(now.letter, line) })); openEditor(); }} /> : null}
          {!selected.drafts?.length && !searching && selected.ready?.draft !== "waiting_app" && <div className="mt-3" data-testid="first-reply"><Button variant="secondary" disabled={busy} onClick={() => writeWithClaude()}>{appAway(selected.draft_engines) ? "Retry: write the reply" : "Write the reply"}</Button><p className="mt-1 text-sm text-slateish-300">{appAway(selected.draft_engines) ? APP_AWAY : "The AI writes the reply, from the best sources found, at no extra cost."}</p></div>}
          {/* the Claude app's look-through, beside the reply it is writing (never only inside the closed Redo fold) */}
          {claudeWriting?.id === selected.id && <LookThrough key={`writing-${selected.id}`} queryId={selected.id} />}
          {mayRemark && current && <div id={PLACES.remark}><TechnicalQueryRemark key={`${current.id}-${usingAnswer?.draftId === current.id ? usingAnswer.n : 0}`} startOpen={usingAnswer?.draftId === current.id} busy={busy} remark={remarks[current.id] ?? ""} onRemark={(words) => setRemarks((now) => ({ ...now, [current.id]: words }))} onWrite={(remark) => writeWithClaude([], remark)} /></div>}
          {/* WHAT IS STILL OPEN, THEN WHAT IT RESTS ON (walk of 24 Dec 2026: the open points stood under the long list of sources): every point
              a person must settle before approval, right under the reply, all in plain sight (reviewer B, 1 Dec 2026: the marks a decision
              depends on are never only inside a closed fold); then the references. Once approved, the points are kept in the team notes. */}
          {unconfirmedNames.length > 0 && <div id={PLACES.revisions} className="scroll-mt-4"><RevisionLines documents={unconfirmedNames} isAdmin={Boolean(isAdmin)} /></div>}
          {current && heldPoints.length > 0
            ? <div id={PLACES.held} className="scroll-mt-4"><HeldSentences points={heldPoints} evidence={current.letter?.evidence ?? []} busy={busy} onCheck={(point) => act(() => technicalQueriesApi.checkSentence(selected.id, current.id, point))} /></div> : null}
          {!decided && decisionMarks.length > 0 && <div id={PLACES.points} data-testid="decision-marks" className="mt-6 scroll-mt-4">
            <PointsToCheck marks={decisionMarks} listedAbove={heldPoints.map((p) => p.sentence)} />
          </div>}
          {/* under every warning, never in place of one */}
          {!decided && mayRemark && current && <DecidingClauses key={current.id} queryId={selected.id} draftId={current.id} busy={busy} onRemark={(words) => intoRemark(current.id, [words])} />}
          {replySources}
          {selected.evidence_job && (selected.evidence_job.state === "queued" || selected.evidence_job.state === "running") && <p role="status" className="mt-3 text-xs text-slateish-300" data-testid="evidence-progress">Finding the sources: {selected.evidence_job.label ?? "queued"}{selected.evidence_job.progress_total > 0 ? ` (${selected.evidence_job.progress_done} of ${selected.evidence_job.progress_total})` : ""}. You can leave this page; it carries on.</p>}
          {selected.evidence_job?.state === "failed" && <p role="alert" className="mt-3 text-xs text-warn-500">The sources could not be found: {selected.evidence_job.error}</p>}
          <TechnicalQueryCheckMail queryId={selected.id} mails={selected.check_mails ?? []} version={selected.drafts?.at(-1)?.version ?? null} send={selected.check_send ?? null} waiting={selected.status === "awaiting_review"} approved={selected.status === "approved"} busy={busy} onSend={sendCheck} onAllow={allowSending} />
          {/* THE ACTIONS, always on the page with their own names (owner, 23 Dec 2026): one that is not possible yet is shown off, with why */}
          <h3 className={PART_TITLE}>The form and the approval</h3>
          {selected.drafts?.length ? <TechnicalQueryReturnedDocument queryId={selected.id} status={selected.status} draftId={selected.drafts.at(-1)?.id ?? null} onKind={setReturnedKind} onEmailHeld={setEmailHeld}
            letter={(() => {
              // the reply letter: the Word download itself when no form is offered, a separate extra beside the form, nothing when the form IS the letter
              if (returnedKind === "letter") return null;
              const words = returnedKind ? "Reply letter (separate)" : "Download Word";
              const whyNot = wordReplyWhyNot(selected);
              return <div className="mt-3" data-testid="word-reply">
                {whyNot ? <Button disabled aria-describedby="word-reply-hint">{words}</Button>
                  : <ButtonLink data-testid="word-reply-letter" href={`/api/technical-queries/${selected.id}/response.docx`}>{words}</ButtonLink>}
                {whyNot && <p id="word-reply-hint" className="mt-1 text-sm">{whyNot}</p>}
              </div>;
            })()}
            approval={<div id={PLACES.decision} data-testid="engineering-approval" className="mt-6 scroll-mt-4">
          <h4 className="text-base font-semibold text-slateish-100">Engineering approval</h4>
          {/* THE DECISION FIRST (owner, 27 Nov 2026 00:02: "it is difficult to understand these buttons"): the one coloured button is the
              decision (Approve, or Send back with a note); writing the reply again is quiet, in the Redo fold, and says it replaces the reply.
              Approve keeps the sources the reply cites and rejects the others found for this question (lead-4's decision), then approves. */}
          {selected.status === "approved" && selected.can_review && selected.drafts?.length ? <div data-testid="take-back" className="mt-2">
            <Button variant="secondary" disabled={busy} onClick={() => act(() => technicalQueriesApi.decide(selected.id, "request_changes", selected.drafts?.at(-1)?.id))}>Take back the approval to correct the reply</Button>
            <p className="mt-1 text-xs text-slateish-400">The reply waits for approval again. Press &ldquo;Edit the response&rdquo;, then approve it again.</p>
          </div> : null}
          {(() => {
            const decision = decisionFor(selected);
            if (decision.kind === "no_role") return <p data-testid="decision-no-role" className="mt-2 text-base">{decision.hint}</p>;
            if (decision.kind !== "decide") return selected.status === "approved" && selected.can_review ? null
              : <p data-testid="approval-not-now" className="mt-2 text-base">{selected.status === "awaiting_review" ? "This reply cannot be approved: it is an older one. Write the reply again first." : `Nothing to approve now. ${plainStatus(selected.status, null, selected.waiting_on_person)}.`}</p>;
            const split = citedSplit(selected.evidence, selected.drafts?.at(-1)?.citations_json);
            const hold = approvalHold(selected.ready) ?? (split.ask.length ? `Approve opens when you have pressed Keep or Do not use for ${split.ask.length === 1 ? "the clause" : `each of the ${split.ask.length} clauses`} above.` : null);
            return <div className="kit-action-area mt-2" data-testid="approve-once">
              {/* what must be done first stands first, then the button it opens (owner, 25 Dec 2026) */}
              {split.ask.length > 0 && <div id={PLACES.clauses} data-testid="suggested-clauses" className="mb-4 scroll-mt-4">
                <p className="text-sm">The app found {split.ask.length === 1 ? "this source" : "these sources"} by a clause number or a quote in the reply. Is it the one the reply means?</p>
                {split.ask.map((e) => renderEvidence(e as EvidenceRow))}
              </div>}
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" disabled={busy || Boolean(hold)} onClick={approveOnce} title={hold ?? undefined}>Approve the reply</Button>
                <Button variant="secondary" disabled={busy} onClick={() => setSendingBack(true)}>Send back with a note</Button>
              </div>
              {hold && <p data-testid="approve-held" className="mt-1 text-sm text-warn-500">{hold}</p>}
              {!hold && approveRefused && approveRefused.queryId === selected.id && approveRefused.draftId === current?.id && <p role="alert" data-testid="approve-refused" className="mt-1 text-xs text-warn-500">{approveRefused.message}</p>}
              <p data-testid="decision-hint" className="mt-1 text-xs text-slateish-400">{decision.hint}</p>
              {split.citesNone && currentSources(selected.evidence).length > 0 && <p data-testid="cites-none" className="mt-1 text-xs text-slateish-400">The reply cites none of the sources found, so approving keeps or sets aside none of them.</p>}
              {split.keep.length + split.reject.length > 0 && <p className="mt-1 text-xs text-slateish-400">{split.keep.length > 0 ? `Approving keeps the ${split.keep.length} source${split.keep.length === 1 ? "" : "s"} the reply cites. The other ${split.reject.length} found stay listed as not used; nothing is deleted.` : `Approving marks ${split.reject.length} source${split.reject.length === 1 ? "" : "s"}, not cited and not decided yet, as not used. Nothing is deleted.`} Change any first under &ldquo;All sources found&rdquo;.</p>}
              {sendingBack && <div data-testid="send-back" className="mt-3">
                <label htmlFor="technical-query-send-back" className="block text-xs text-slateish-300">What should change in the reply?</label>
                <textarea id="technical-query-send-back" value={backNote} onChange={(event) => setBackNote(event.target.value)} rows={3} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm text-slateish-100" />
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <Button variant="secondary" size="sm" disabled={busy || !backNote.trim()} onClick={() => { const note = backNote.trim(); setSendingBack(false); setBackNote(""); act(() => technicalQueriesApi.decide(selected.id, "request_changes", selected.drafts?.at(-1)?.id, note)); }}>Send back</Button>
                  <Button variant="secondary" size="sm" onClick={() => { setSendingBack(false); setBackNote(""); }}>Cancel</Button>
                </div>
                <p className="mt-1 text-xs text-slateish-400">The reply is written again with your note. Nothing is sent to the contractor.</p>
              </div>}
            </div>;
          })()}
          {/* WHO APPROVED WHICH VERSION, beside the decision (owner, 22 Dec 2026): one sentence from the server's audit rows; Mark as checked
              and, in Optional mode, the draft download marked "DRAFT: not approved by COMPANY". Nothing when switched off. */}
          {selected.drafts?.length ? <div className="mt-3"><TechnicalQueryApprovalStatus queryId={selected.id}
            refreshKey={`${selected.status}:${selected.drafts.at(-1)?.id ?? ""}`} /></div> : null}
          {bulkNote && bulkNote.queryId === selected.id && <p role="status" data-testid="keep-cited-done" className="mt-2 w-full text-xs text-slateish-300">Kept {bulkNote.kept} source{bulkNote.kept === 1 ? "" : "s"} the draft cites and marked {bulkNote.rejected} other{bulkNote.rejected === 1 ? "" : "s"} as not used. Each can still be changed below before you approve.</p>}
          </div>}
            after={<div data-testid="after-sending" className="mt-3">
              <p className="text-base">Send it to the contractor yourself. The app never emails the contractor.{canClose ? " After you have sent it, press Mark as answered." : ""}</p>
              {canClose && <div className="mt-2"><Button variant="secondary" disabled={busy} onClick={() => act(() => technicalQueriesApi.confirmResolution(selected.id))}>Mark as answered</Button></div>}
            </div>} />
            : <div data-testid="actions-waiting" className="mt-3">
              <div className="flex flex-wrap items-center gap-2">{["Open form", "Download Word", "Engineering approval", "Prepare email"].map((name) => <Button key={name} disabled aria-describedby="actions-waiting-why">{name}</Button>)}</div>
              <p id="actions-waiting-why" className="mt-2 text-base">These open once a reply is written. The app never emails the contractor.</p>
              {canClose && <div className="mt-2"><Button variant="secondary" disabled={busy} onClick={() => act(() => technicalQueriesApi.confirmResolution(selected.id))}>Mark as answered</Button></div>}
            </div>}
          {/* ONE FOLD FOR THE REST (owner, 23 Dec 2026: "so much noise"): the page is the number, the reply, the decision, the question and
              the contractor's form; the sources, notes, earlier replies and other actions are one click away, all of them */}
          <details data-testid="query-more" className="mt-8 border-t border-ink-700 pt-4">
          <summary className="cursor-pointer text-base font-semibold text-slateish-100">More: all sources found, notes, earlier replies and history</summary>
          {/* EARLIER REPLIES: every older draft, and one written for an earlier wording, labelled and folded away; never the current reply */}
          <div className="mt-6 space-y-2">
          {(earlier.length > 0 || (current && current.for_earlier_wording)) && <Fold title={`Earlier replies (${earlier.length + (current && current.for_earlier_wording ? 1 : 0)})`} testId="earlier-replies">
            {current && current.for_earlier_wording && <div data-testid="earlier-reply" className="mt-3 border-l-2 border-ink-600 pl-4"><p className="text-xs font-semibold text-slateish-200">Written for an earlier wording of the question</p>{draftEngine(current) && <p data-testid="earlier-engine" className="text-xs text-slateish-400">{draftEngine(current)}</p>}<p className="mt-1 text-xs text-slateish-400">{EARLIER_DRAFT_QUOTES}</p><p className="mt-1 whitespace-pre-wrap text-sm text-slateish-100">{plainMarkdown(current.answer)}</p></div>}
            {earlier.map(({ draft, label }) => <div key={draft.id} data-testid="earlier-reply" className="mt-3 border-l-2 border-ink-600 pl-4"><p className="text-xs font-semibold text-slateish-200">{label}</p>{draftEngine(draft) && <p data-testid="earlier-engine" className="text-xs text-slateish-400">{draftEngine(draft)}</p>}<p className="mt-1 text-xs text-slateish-400">{EARLIER_DRAFT_QUOTES}</p><p className="mt-1 whitespace-pre-wrap text-sm text-slateish-100">{plainMarkdown(draft.answer)}</p></div>)}
          </Fold>}
          {/* ONE FOLD FOR EVERYTHING THE SYSTEM NOTES (WP007) */}
          {teamNotes.length > 0 && <Fold title={`Notes for the team (${teamNotes.length})`} testId="team-notes">
            {teamNotes.map((note) => <div key={note.key} className="mt-2 text-xs text-slateish-300">{note.node}</div>)}
          </Fold>}
          </div>
          {/* REDO, folded and quiet (owner, 27 Nov 2026 00:02): each line says what it does and that it replaces the reply above */}
          <details data-testid="more-actions" className="mt-6 border-t border-ink-700 pt-3">
            <summary className="cursor-pointer text-base font-semibold text-slateish-100">Redo: change the reply or write it again</summary>
            <p className="mt-1 text-xs text-slateish-400">Each of these replaces the reply above. Nothing is sent.</p>
          {EDITABLE.includes(selected.status) && <p className="mt-3 text-sm text-slateish-300"><LinkButton data-testid="edit-from-redo" onClick={() => openEditor()}>Edit the response yourself</LinkButton>: the box opens above, under the response's title.</p>}
            {(() => {
              // who writes the NEW reply (Claude only, #2318); the model that wrote the current reply is named once, beside the reply
              return <p data-testid="claude-only" className="mt-3 text-sm text-slateish-300">The AI writes the new reply, at no extra cost. It reads what you tick, or the best sources found.{appAway(selected.draft_engines) ? ` ${APP_AWAY}` : ""}</p>;
            })()}
            {<fieldset className="mt-2 w-full rounded border border-ink-700 p-2 text-xs text-slateish-300" aria-label="Documents the AI may read for this query"><legend className="px-1">Contract documents the AI may read for this one query</legend>
              {/* the server's own list (claude_documents, the draft route's rule): nothing is offered that the server would refuse */}
              {(selected.claude_documents?.contracts ?? []).map(({ document_id: documentId, name }) => <label key={documentId} className="mr-4 inline-flex items-center gap-1"><input type="checkbox" checked={claudeDocs.includes(documentId)} onChange={(event) => setClaudeDocs((current) => event.target.checked ? [...current, documentId] : current.filter((d) => d !== documentId))} />{name}</label>)}
              {!(selected.claude_documents?.contracts ?? []).length && <p data-testid="claude-no-contract" className="text-slateish-400">{selected.draft_engines?.claude?.via === "mcp" ? "No contract kept yet. With nothing ticked, the AI picks the best sources you can open." : "No kept contract document of a confirmed revision yet: keep a source first."}</p>}
              {(selected.claude_documents?.standards ?? []).length > 0 && <p data-testid="claude-standards" className="mt-1 text-slateish-400">Kept standards that go with it: {(selected.claude_documents?.standards ?? []).map((s) => s.name).join("; ")}.</p>}
              {(selected.claude_documents?.waiting_revision ?? 0) > 0 && <p data-testid="claude-docs-waiting" className="mt-1 text-slateish-400">{selected.claude_documents!.waiting_revision} kept document{selected.claude_documents!.waiting_revision === 1 ? " waits" : "s wait"} for an administrator to confirm the latest revision (Confirm source document, under the source).</p>}
              <p data-testid="claude-sends" className="mt-1 text-slateish-400">{selected.draft_engines?.claude?.via === "mcp"
                ? "When you press Write the reply again, the AI gets the documents you ticked and the kept standards. With nothing ticked, it picks the best sources you can open. It also gets the question, and may read the query's e-mail and its attached files you may open, only to understand it."
                : "When you press Write the reply again, the AI gets the ticked documents, the kept standards and this query's question. Nothing else is sent."}</p></fieldset>}
            <div className="mt-2">
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => writeWithClaude(claudeDocs)}>{appAway(selected.draft_engines) ? "Retry: write the reply again" : "Write the reply again"}</Button>
              <p className="mt-1 text-xs text-slateish-400">The AI writes a new reply. It replaces the one above.</p>
              {selected.draft_engines?.claude?.look_minutes && !claudeDocs.length ? <p data-testid="look-first" className="mt-1 text-xs text-slateish-400">With nothing ticked, the AI first looks through the documents (up to {selected.draft_engines.claude.look_minutes} minutes), then writes the reply.</p> : null}            </div>
            {/* not on the happy path (owner, 26 Nov 2026): the sources are found by themselves; this is for a query with none yet, or
                when the ask was edited since they were found */}
            {!searching && !refreshing && (!(selected.evidence?.length) || questionEdited || staleSources(selected) || selected.ready?.evidence_fresh === false || selected.ready?.evidence === "failed") && <div className="mt-2">
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => act(() => technicalQueriesApi.prepareEvidence(selected.id))}>{selected.evidence?.length ? "Find the sources again" : "Find the sources"}</Button>
              <p className="mt-1 text-xs text-slateish-400">Search the contract and standards again. A new reply then replaces the one above.</p>
            </div>}
            {(() => {
              const split = citedSplit(selected.evidence, selected.drafts?.at(-1)?.citations_json);
              const any = split.keep.length + split.reject.length > 0;
              return selected.can_review && selected.drafts?.length && any ? <div className="mt-2" data-testid="keep-cited">
                <Button variant="secondary" size="sm" disabled={busy} onClick={keepCited}>Keep the sources the reply cites, do not use the others</Button>
                <p className="mt-1 text-xs text-slateish-400">Keeps {split.keep.length} the reply cites and marks the other {split.reject.length} found as not used (they stay listed). Approving does this too. You can change any of them below.</p>
              </div> : null;
            })()}
          </details>
          {evidenceBlock}
          {/* WHO HANDLES IT (owner, 27 Nov 2026 00:02): one form and one Save; an empty field says what the subject holds */}
          <details data-testid="who-it-goes-to" className="mt-6 border-t border-ink-700 pt-3"><summary className="cursor-pointer text-base font-semibold text-slateish-100">Who handles it: contractor, department, person, due date</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2" aria-label="Who handles it">
            <label className="text-xs text-slateish-300">Contractor<input value={triageContractor} onChange={(event) => setTriageContractor(event.target.value)} placeholder={selected.contractor_code ? `code ${selected.contractor_code} in the subject` : "not named in the subject"} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm" /></label>
            <label className="text-xs text-slateish-300">Department<input value={triageDepartment} onChange={(event) => setTriageDepartment(event.target.value)} placeholder={selected.discipline_code ? `discipline ${selected.discipline_code} in the subject` : "not named in the subject"} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm" /></label>
            {(!triageContractor.trim() || !triageDepartment.trim()) && fromSubjectHint(selected) && <p data-testid="from-subject" className="text-xs text-slateish-400 sm:col-span-2">{fromSubjectHint(selected)}</p>}
            <label className="text-xs text-slateish-300">Priority<select value={triagePriority} onChange={(event) => setTriagePriority(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm"><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
            <label className="text-xs text-slateish-300">Due date<input type="date" value={triageDue} onChange={(event) => setTriageDue(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm" /></label>
            {assignees.length > 0 && <label className="text-xs text-slateish-300">Responsible person<select value={chosenAssignee} onChange={(event) => setChosenAssignee(event.target.value)} className="mt-1 w-full rounded border border-ink-600 bg-ink-900 p-2 text-sm"><option value="">Nobody yet</option>{assignees.map((person) => <option key={person.id} value={person.id}>{person.display_name}</option>)}</select></label>}
            {selected.routing_source?.startsWith("rule:") && <p className="text-xs text-slateish-400 sm:col-span-2">A rule set the contractor and department. Save to confirm them, or change them.</p>}
            <div className="sm:col-span-2">
              <Button variant="secondary" size="sm" disabled={busy} onClick={saveWho}>Save who handles it</Button>
              <p className="mt-1 text-xs text-slateish-400">Saves everything above at once. Nothing is sent to anyone.</p>
            </div>
          </div>
          </details>
          <details className="mt-6 border-t border-ink-700 pt-3" data-testid="tq-folded-email-question">
            <summary className="cursor-pointer text-base font-semibold text-slateish-100">Show the question as written in the email</summary>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slateish-300">{(selected.extracted_question_main ?? selected.extracted_question) || selected.email_question_note || "Not stated in the email text."}</p>
            <Folded text={selected.extracted_question_folded} />
            {selected.attachment_context?.length ? <>
              <h3 className="mt-6 text-sm font-semibold text-slateish-200">Text of the attached files</h3>
              {selected.attachment_context.map((part) => <div key={`${part.filename}-${part.page}`} className="mt-3 border-l-2 border-ink-600 pl-4 text-sm text-slateish-300"><p className="text-xs text-slateish-400">{part.filename}, page {part.page}</p><p className="mt-1 whitespace-pre-wrap">{part.text}</p></div>)}
            </> : null}
          </details>
          <details className="mt-6 border-t border-ink-700 pt-3" data-testid="tq-folded-mail">
            <summary className="cursor-pointer text-base font-semibold text-slateish-100">Show the original email and its files</summary>
            {(() => {
              const read = attachmentsRead(selected.messages);
              return read && <div className="mt-2 text-xs text-slateish-300" data-testid="attachments-read"><p>{read.line}.</p>
                {read.notRead.length > 0 && <ul className="mt-1 list-disc pl-5 text-warn-500">{read.notRead.map((item, index) => <li key={`${item.filename}-${index}`}>{item.filename}: {item.why}</li>)}</ul>}</div>;
            })()}
            {selected.messages?.map((message, index) => <article key={`${message.received_at}-${index}`} className="mt-4 border-l-2 border-ink-600 pl-4 text-sm text-slateish-300">
              {(message.is_inbound === 0 || message.is_inbound === false) && <p className="mb-1 inline-block rounded border border-signal-500 px-1 text-xs text-signal-300" data-testid="sent-by-us">{message.internal_review ? "Internal review. Not sent to the contractor" : "Sent by us"}</p>}
              <p>From: {message.from_address}</p>{(({ lines, folded }) => <>{lines.map((line) => <p key={line} data-testid="mail-people">{line}</p>)}{folded && <details className="text-xs text-slateish-500"><summary className="cursor-pointer">show everyone</summary><p className="whitespace-pre-wrap">{folded}</p></details>}</>)(peopleLine(message.to_addresses, message.cc_addresses))}
              <p>Received: {formatWhen(message.received_at)}</p>
              {message.raw_message_hash && <a className="mt-1 inline-block text-xs text-signal-300 underline" href={`/api/technical-queries/${encodeURIComponent(selected.id)}/messages/${encodeURIComponent(message.id)}/original.eml`}>Download original email</a>}
              <p className="mt-2 whitespace-pre-wrap">{message.body_main ?? message.body}</p>
              <Folded text={message.body_folded} />
              {message.attachments.some((a) => !isInlinePicture(a)) && <ul className="mt-2 list-disc pl-5">{message.attachments.filter((a) => !isInlinePicture(a)).map((attachment) => <li key={attachment.filename}>{attachment.document_id ? <a className="underline" href={`/api/technical-queries/${encodeURIComponent(selected.id)}/attachments/${encodeURIComponent(attachment.id)}/original`} target="_blank" rel="noreferrer">{attachment.filename}</a> : attachment.filename} ({attachment.size_bytes} bytes) · <span data-testid="attachment-state">{notReadWhy(attachment) ? `not read: ${notReadWhy(attachment)}` : `read · ${SCAN_LABELS[attachment.scan_status] ?? attachment.scan_status.replaceAll("_", " ")}`}</span>
                {attachment.document_id && !attachment.filed_at && <span data-testid="attachment-unfiled"> · kept out of the library: not found by search, Chat or the review list{selected.can_review ? <> <select aria-label="Role to add this file under" value={fileRole} onChange={(event) => setFileRole(event.target.value)} className="ml-1 rounded border border-ink-600 bg-ink-900 p-1 text-xs"><option value="SUPPORTING_DOCUMENT">Supporting document</option><option value="CONTRACTOR_SUBMITTAL">Contractor submittal</option><option value="SPECIFICATION">Specification</option><option value="CONTRACT_DOCUMENT">Contract document</option><option value="COMPANY_STANDARD">Company standard</option></select> <Button variant="secondary" size="sm" disabled={busy} onClick={() => setConfirming({ kind: "file", attachmentId: attachment.id })}>File into the library</Button>{confirming?.kind === "file" && confirming.attachmentId === attachment.id && <span role="alertdialog" aria-label="Confirm filing" className="ml-2 rounded border border-warn-500 p-1" data-testid="confirm-file">Add this file to the library? It then shows in search, Chat and the review list, for the role you choose. <Button variant="primary" size="sm" disabled={busy} onClick={() => { setConfirming(null); act(() => technicalQueriesApi.fileIntoLibrary(selected.id, attachment.id, fileRole)); }}>Yes, file it</Button> <Button variant="secondary" size="sm" onClick={() => setConfirming(null)}>Cancel</Button></span>}</> : null}</span>}
              </li>)}</ul>}
            </article>)}
          </details>
          <details data-testid="review-history" className="mt-6 border-t border-ink-700 pt-3"><summary className="cursor-pointer text-base font-semibold text-slateish-100">Approvals and notes</summary>
          {historyWords(selected.decisions).map((line, index) => <p key={`${index}-${line}`} className="mt-2 text-sm text-slateish-300">{line}</p>)}
          </details>
          </details>
        </SourceRefs.Provider>
      </section>}
    </div>
  );
}

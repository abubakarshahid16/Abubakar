/**
 * AI Submittal Review: the landing page.
 *
 * #967 PR1 (Stage D redesign, build order item 1 of 4 - a datasheet
 * proofreader starts from the document). Replaces the run-picker and
 * run-card list that used to be the first thing an engineer saw on this
 * page: one row per document from a contractor, one Review button. The
 * review itself - selecting standards, comparing requirements, the
 * findings table - is unchanged; this page only decides which run to open,
 * starting one if none exists yet.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, reviews as reviewsApi } from "../api/client";
import { roleSuggestionSwitch } from "../api/roleSuggestion";
import { StartReviewStep } from "../components/review/panels/StartReviewStep";
import { loadReadyCounts } from "../components/review/workspace/landing/readyCounts";
import type { WorkspaceTab } from "../components/review/workspace/contract";
import type { ReviewKind } from "../components/review/workspace/workspaceRoute";
import { WorkspaceLanding } from "../components/review/workspace/landing/WorkspaceLanding";
import type { DocumentRecord, ReviewRunSummary } from "../types/api";
import { DocumentsFromContractors } from "../components/review/DocumentsFromContractors";
import { NewReviewDropZone } from "../components/review/workspace/NewReviewDropZone";
import { InboxList } from "../components/review/inbox/InboxList";
import { INBOX_IS_DEFAULT } from "../routing";
import { LIST_MAX, groupRunsByDocument, totalFromResponse } from "../components/review/reviewFormat";
import { anyMoving, inboxStateOf } from "../components/review/inbox/inboxState";
import { type FailedResult, plainError } from "../components/review/workspace/plainError";
import { latestGeneralRun } from "../components/review/v2/OlderFiles";
import { NEW_LOOK } from "../look";
import { InfoFold } from "../components/look/LookParts";
import { REVIEW_EACH_LINE } from "../components/review/workspace/landing/WorkspaceLanding";
import { LinkButton, Notice, PageHeader } from "../components/kit/Kit";

/** Every paper a contractor sent, however many pages of the list that takes: the Dashboard's figure is the whole number, so the list it opens
 *  holds them all (review of 25 Dec 2026: 693 there, 200 here). */
async function everySubmittal() {
  const first = await api.documents({ document_role: ["CONTRACTOR_SUBMITTAL"], limit: LIST_MAX });
  if (!first.ok) return first;
  const total = totalFromResponse(first.response) ?? first.data.length;
  const starts = Array.from({ length: Math.max(0, Math.ceil(total / LIST_MAX) - 1) }, (_, i) => (i + 1) * LIST_MAX);
  const rest = await Promise.all(starts.map((offset) => api.documents({ document_role: ["CONTRACTOR_SUBMITTAL"], limit: LIST_MAX, offset })));
  const failed = rest.find((r) => !r.ok);
  return failed ?? { ...first, data: [...first.data, ...rest.flatMap((r) => (r.ok ? r.data : []))] };
}

/** Order 95 piece 3: while a review is queued or running, the list re-reads
 *  on this interval so its state moves without a refresh. */
export const INBOX_REFRESH_MS = 15_000;

type Phase =
  | { kind: "loading" }
  | { kind: "ready" }
  /** `failure`: the failed result, so the switch-on page can say it in
   *  plain words (`plainError`); switch off shows `message` as before. */
  | { kind: "error"; message: string; failure: FailedResult };

/** v2.1 (N2): the lead of the switch-on page's load error. */
const LANDING_LOAD_LEAD = "Could not load the list of reviews.";

/** Order 117 item 5 / #1114: the batch counts loader now lives with the
 *  landing pieces; re-exported here unchanged for the old screens and tests. */
export { RUN_COUNTS_MAX_IDS, loadReadyCounts } from "../components/review/workspace/landing/readyCounts";

/** The page's purpose, the same words in both looks (the new look folds it under the title). */
const PURPOSE =
  "Each review checks one contractor document against the standards that apply. Each comment shows the standard, clause, page " +
  "and quote. An engineer checks and signs the comments before the contractor sees them.";

export function SubmittalsLandingView({ onOpenRun, onOpenRunTab, inbox = INBOX_IS_DEFAULT, onOpenInbox, onOpenList, workspace = false, isAdmin, openDocumentId = null, unsignedOnly = false, only = null }: {
  onOpenRun: (runId: string) => void;
  /** `/review?document=<id>`: once the list has loaded, open that paper as its row's Review button does (its newest review, else the pre-start step). */
  openDocumentId?: string | null;
  /** `/review?show=unsigned`: open on the papers whose newest review is finished and not signed off. */
  unsignedOnly?: boolean;
  /** `/review?of=submittal|review`: only the papers one row of the Dashboard's board counts. */
  only?: ReviewKind | null;
  /** v2.2: open a review straight on one tab ("Preview CRS"). Left out, no such button. */
  onOpenRunTab?: (runId: string, tab: WorkspaceTab) => void;
  /** Whether the reader is an administrator; New review refuses a
   *  non-admin before any upload. Left out, the drop zone asks the server. */
  isAdmin?: boolean;
  /** Order 95 piece 3: show the inbox (/review/inbox) rather than the list. */
  inbox?: boolean;
  onOpenInbox?: () => void;
  onOpenList?: () => void;
  /** Review workspace switch (off by default). On (v2.1): the first page is
   *  `WorkspaceLanding` - a "New review" card (choose a submittal + Start
   *  review, and the drop zone), rows with status chips, Open / New review,
   *  past reviews, and "All reviews". On the inbox address the drop zone sits
   *  above the inbox as before. Off: the page is exactly as before. */
  workspace?: boolean;
}) {
  const [phase, setPhase] = useState<Phase>({ kind: "loading" });
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [submittalsTotal, setSubmittalsTotal] = useState<number | null>(null);
  const [documentsFailed, setDocumentsFailed] = useState(false);
  /** False until the document list (the papers never reviewed) has been read: the reviews list is drawn before it. */
  const [documentsLoaded, setDocumentsLoaded] = useState(false);
  /** The papers behind the Dashboard's "reviews not signed off": its own answer, never worked out again here. null: not known. */
  const [toSign, setToSign] = useState<string[] | null>(null);
  const [signFailed, setSignFailed] = useState(false);
  const [runs, setRuns] = useState<ReviewRunSummary[]>([]);
  const [startingDocumentId] = useState<string | null>(null);
  /** The paper whose pre-start step is open (the one start path). */
  const [stepDocumentId, setStepDocumentId] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  /** Order 14 (G3): the general review is on, so "Review all" (Local only, which the general review refuses) is not offered. */
  const [generalOn, setGeneralOn] = useState(false);

  // Order 109: ONE list request at a time. React's StrictMode runs the
  // first effect twice in development (the owner's app runs `npm run dev`),
  // and the 15 s refresh fired while a slow list was still loading; both
  // sent a second full list request. A load already on its way is reused.
  const inFlight = useRef<Promise<void> | null>(null);
  const load = useCallback(() => {
    inFlight.current ??= fetchBoth().finally(() => { inFlight.current = null; });
    return inFlight.current;
  }, []);
  /** After the engineer changed something: a fresh list, read after any
   *  load already on its way (which may predate the change). */
  const reload = useCallback(async () => {
    await inFlight.current;
    await load();
  }, [load]);

  const fetchBoth = async () => {
    // THE PAGE DOES NOT WAIT FOR THE LONG DOCUMENT LIST (owner, 7 Dec 2026: "Loading documents" for 5-8 s). The reviews list is what a
    // manager came for, so it is asked first and drawn as soon as it arrives; the papers never reviewed are read after it and join
    // the list when they come. Both requests start at once; nothing is dropped (a failed document list is still said).
    const listingPromise = roleSuggestionSwitch();
    const runsPromise = reviewsApi.reviewRuns();
    const runsResult = await runsPromise;
    if (!runsResult.ok) {
      setPhase({ kind: "error", message: runsResult.error.message, failure: runsResult });
      return;
    }
    setRuns(runsResult.data.runs);
    setPhase({ kind: "ready" });
    // Order 14 lane E: the roles this page lists come from the suggested-role switch: off, contractor submittals only (as before).
    const listing = await listingPromise;
    // Order 14 (G2): the general review takes every kind of paper, so the list is every paper that is not a rule book (a paper
    // with no role recorded included); the earlier engine keeps the roles it always listed.
    const exclude = listing.exclude_roles ?? [];
    setGeneralOn(exclude.length > 0);
    const wide = exclude.length > 0;
    // the newest papers of a large library push the contractor's own out of a list of 200 (walk of 24 Dec 2026: 5 submittals behind 200
    // library papers), so his submittals are asked for by themselves as well
    const [subs, sent] = await Promise.all([
      wide ? api.documents({ exclude_role: exclude, limit: LIST_MAX }) : api.documents({ document_role: listing.review_roles, limit: LIST_MAX }),
      wide ? everySubmittal() : null,
    ]);
    setSubmittalsTotal(subs.ok ? totalFromResponse(subs.response) : null);
    setDocumentsFailed(!subs.ok || (sent !== null && !sent.ok));
    const all = [...(sent?.ok ? sent.data : []), ...(subs.ok ? subs.data : [])];
    setDocuments([...new Map(all.map((d) => [d.id, d])).values()]);
    setDocumentsLoaded(true);
  };

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!unsignedOnly) return;
    void reviewsApi.dashboard().then((r) => { const ids = r.ok ? r.data.awaiting_document_ids : undefined; setToSign(ids ?? null); setSignFailed(!ids); });
  }, [unsignedOnly, runs]); // read again whenever the reviews are
  const askedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!openDocumentId || phase.kind !== "ready" || askedFor.current === openDocumentId) return;
    askedFor.current = openDocumentId; // once per address: a reload of the list never reopens it
    void reviewDocument(openDocumentId);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openDocumentId, phase.kind]);

  // The inbox and (switch on) the new first page show where a running
  // review is, so both re-read while one moves; the old list does not.
  const moving = (inbox || workspace) && phase.kind === "ready"
    && anyMoving(groupRunsByDocument(runs).map((group) => inboxStateOf(group.latest)));
  useEffect(() => {
    if (!moving) return undefined;
    const timer = window.setInterval(() => { void load(); }, INBOX_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [moving, load]);

  async function reviewDocument(documentId: string) {
    const existing = groupRunsByDocument(runs).find((group) => group.documentId === documentId);
    if (existing) {
      onOpenRun(existing.latest.review_run_id);
      return;
    }
    // Order 14: a paper whose only reviews are general ones is not in the old run list: open its newest general review
    const general = await latestGeneralRun(documentId);
    if (general) {
      onOpenRun(general);
      return;
    }
    // THE ONE START: the pre-start step (engine, what will leave this Mac, the list, the cost) opens first; its Start begins.
    setStartError(null);
    setStepDocumentId(documentId);
  }

  /** Order 95 piece 3: queue a background review for each document never
   *  reviewed, one request each, in list order. The job queue runs them one
   *  at a time; nothing is opened. A refusal is reported per document, never
   *  dropped, and never retried silently. */

  return (
    <section className={NEW_LOOK ? "w-full space-y-6" : "mx-auto w-full max-w-7xl space-y-6"} aria-labelledby="submittals-landing-title">
      {NEW_LOOK ? (
        // the new look (owner): the page title is the menu's name; the purpose is one fold away, the work comes first
        <div>
          <PageHeader title="AI Submittal Review" titleId="submittals-landing-title" lead="Check one contractor document against the standards that apply. It is a help, not for decisions yet: an engineer checks every point and signs before the contractor sees anything." />
          <InfoFold title="What a review does" className="mt-2">
            <p>{PURPOSE}</p>
            <p className="mt-1">{REVIEW_EACH_LINE}</p>
          </InfoFold>
        </div>
      ) : (
      <header>
        <p className="text-sm font-semibold uppercase tracking-[0.16em] text-signal-400">
          AI Submittal Review
        </p>
        <h1 id="submittals-landing-title" className="mt-2 text-3xl font-semibold text-slateish-100">
          Documents from contractors
        </h1>
        <p className="mt-2 max-w-3xl text-slateish-300">
          Each review checks one contractor document against the standards that apply.
          Each comment shows the standard, clause, page and quote. An engineer checks
          and signs the comments before the contractor sees them.
        </p>
      </header>
      )}

      {phase.kind === "loading" && !workspace && <p className="text-slateish-300">Loading reviews…</p>}
      {phase.kind === "error" && !workspace && (
        <p role="alert" className="rounded-[var(--radius-md)] border border-danger-500/40 bg-danger-500/10 px-4 py-3 text-danger-500">
          {phase.message}
        </p>
      )}
      {phase.kind === "error" && workspace && <PlainLoadError failure={phase.failure} />}
      {stepDocumentId && (
        <StartReviewStep
          documentId={stepDocumentId}
          onCancel={() => setStepDocumentId(null)}
          onStarted={(runId) => { setStepDocumentId(null); onOpenRun(runId); }}
        />
      )}
      {startError && (
        <p role="alert" className="rounded-[var(--radius-md)] border border-danger-500/40 bg-danger-500/10 px-4 py-3 text-danger-500">
          {startError}
        </p>
      )}


      {/* Switch on: the new first page replaces the list, so the "try the
          inbox, this list stays the default" teaser would be untrue. */}
      {!inbox && onOpenInbox && !workspace && (
        <p className="text-sm text-slateish-300">
          <LinkButton weight="medium" tone="action" onClick={onOpenInbox}>
            Try the new inbox
          </LinkButton>{" "}
          - where each review stands, filtered to what needs you. This list stays the default for now.
        </p>
      )}
      {inbox && onOpenList && (
        <p className="text-sm text-slateish-300">
          <LinkButton weight="medium" tone="action" onClick={onOpenList}>
            Back to the current list
          </LinkButton>
        </p>
      )}

      {workspace && inbox && <NewReviewDropZone onStarted={onOpenRun} isAdmin={isAdmin} />}

      {unsignedOnly && toSign === null && phase.kind === "ready" ? <Notice tone={signFailed ? "problem" : "quiet"}>{signFailed ? "Which reviews still wait for a signature could not be read. Every submittal is listed below." : "Finding the reviews that wait for a signature\u2026"}</Notice> : null}
      {(phase.kind === "ready" || phase.kind === "loading") && workspace && !inbox && (
        <WorkspaceLanding
          loading={phase.kind === "loading"} documentsLoading={!documentsLoaded}
          documents={documents} runs={runs} submittalsTotal={submittalsTotal}
          documentsFailed={documentsFailed} isAdmin={isAdmin} generalReviewOn={generalOn}
          onOpenRun={onOpenRun} onOpenRunTab={onOpenRunTab} onReload={reload}
          loadReadyCounts={loadReadyCounts} toSign={unsignedOnly ? toSign : undefined} only={only}
        />
      )}
      {phase.kind === "ready" && !workspace && !inbox && (
        <DocumentsFromContractors
          documents={documents} runs={runs} submittalsTotal={submittalsTotal}
          onReview={(documentId) => void reviewDocument(documentId)}
          startingDocumentId={startingDocumentId}
          // Switch off only (on, WorkspaceLanding above replaces this list):
          // no "Past reviews", exactly as before.
          onOpenPastRun={undefined}
        />
      )}
      {phase.kind === "ready" && inbox && (
        <InboxList
          documents={documents} runs={runs} submittalsTotal={submittalsTotal}
          onReview={(documentId) => void reviewDocument(documentId)}
          onOpenRun={onOpenRun}
                    startingDocumentId={startingDocumentId}
          loadReadyCounts={loadReadyCounts}
        />
      )}
    </section>
  );
}

/** v2.1 (N2): the load error in plain words; the server's own words are
 *  folded away under "Details" for whoever has to look into it. */
function PlainLoadError({ failure }: { failure: FailedResult }) {
  const { words, detail } = plainError(LANDING_LOAD_LEAD, failure);
  return (
    <div role="alert" data-testid="landing-load-error" className="rounded-[var(--radius-md)] border border-danger-500/40 bg-danger-500/10 px-4 py-3 text-danger-500">
      <p>{words}</p>
      {detail && (
        <details className="mt-1 text-xs text-slateish-300">
          <summary className="cursor-pointer">Details</summary>
          <p className="mt-1 break-words">{detail}</p>
        </details>
      )}
    </div>
  );
}

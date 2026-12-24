import { AtAGlance } from "../components/dashboard/AtAGlance";
import { DashboardBrief } from "../components/dashboard/DashboardBrief";
import type { Target } from "../components/dashboard/needsYou";
import { Button, ButtonLink, LinkButton } from "../components/kit/Kit";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { formatWhenDate } from "../format/when";
import { api, classification, management } from "../api/client";
import type { ClassificationCoverage } from "../api/client";
import type { Connection } from "../components/Shell";
import { DisconnectedState, ErrorState, Spinner } from "../components/states";
import { MetricWarningRow } from "../components/dashboard/MetricWarning";
import type { ApiError, Metrics, ManagementSummary } from "../types/api";
import { nf, Stat, Headline, ReadinessPanel, TypeCounts } from "./DashboardPrimitives";
import { DashboardTechnicalDetails } from "./DashboardTechnicalDetails";
import { ReviewDashboardPanel } from "../components/review/ReviewDashboardPanel";
import { usePoll } from "../hooks/usePoll";
import { NEW_LOOK } from "../look";
import { systemFindings } from "../components/dashboard/needsYou";
import { InfoFold } from "../components/look/LookParts";

/** The one sentence as plain text for a screen reader, from the same two numbers as the visible sentence (never an empty slot). */
export function readySentence(documents: number, warnings: number): string {
  if (documents === 0) return "No documents yet. Upload a PDF to start asking questions.";
  const docs = `${nf.format(documents)} document${documents === 1 ? "" : "s"}`;
  return warnings > 0 ? `Ready to answer questions about ${docs}, with ${warnings} thing${warnings === 1 ? "" : "s"} to look at.` : `Ready to answer questions about ${docs}. No system warnings.`;
}

/** WHICH AI ANSWERS, by name (owner's design audit, 26 Nov 2026 23:05, J: "he cannot tell which AI model is connected"). Read from the
 *  signed-in /api/metrics (the public health check carries no name on purpose). Only what is measured: the local model's name and
 *  whether it is running. */
export function answersLine(models: { answer_model: string; answer_model_reachable: boolean }): string {
  const name = (models.answer_model || "").trim();
  if (!name) return "Answers: no AI is set up on this computer.";
  return models.answer_model_reachable
    ? "Answers: Claude, through the Claude app. This computer only reads and searches."
    : "Answers: Claude, through the Claude app. The reading and search program on this computer is not running right now.";
}

/** What a manager does not need on the page, under one plain name; nothing is taken away. */
function SystemDetails({ toLook, children }: { /** How many of the app's own checks need a look: said here, where they are listed. */ toLook: number; children: ReactNode }) {
  return (
    <details className="kit-fold mt-12 border-t border-ink-700 pt-5" data-testid="system-details">
      <summary className="kit-fold__title text-base">System details <span className="ms-2 text-sm font-normal text-slateish-300">{toLook > 0 ? `${toLook} ${toLook === 1 ? "check needs" : "checks need"} the person who looks after the app` : "for the person who looks after the app"}</span></summary>
      <div className="mt-5">{children}</div>
    </details>
  );
}

export function DashboardView({
  connection,
  onRetryConnection,
  onOpenReview,
  onOpenDocuments,
  onOpenDeliverables,
  onOpenTarget,
  isAdmin = false,
}: {
  connection: Connection;
  onRetryConnection: () => void;
  /** Rule 10's primary workflow: the Dashboard's one button leads here. */
  onOpenReview?: (runId?: string) => void;
  onOpenDocuments?: () => void;
  /** The app's router, not a `#deliverables` hash the router never reads. */
  onOpenDeliverables?: () => void;
  /** Open a page at one item or one list ("/technicalQueries?show=overdue"): what the first screen's lists and buttons lead to. */
  onOpenTarget?: (to: Target) => void;
  /** An administrator sees the "Free model memory" button (#666). */
  isAdmin?: boolean;
}) {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [error, setError] = useState<{ error: ApiError; disconnected: boolean } | null>(null);
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);
  // null covers BOTH "has not answered yet" and "the request failed" -
  // deliberately one state, not two, because both cases render the same way:
  // the Documents tile with no per-type counts, exactly as it looked before
  // classification coverage existed. There is no error state for this one
  // add-on; the rest of the dashboard does not depend on it.
  const [coverage, setCoverage] = useState<ClassificationCoverage | null>(null);
  const [delivery, setDelivery] = useState<ManagementSummary | null | undefined>(undefined);
  // an item due today is not late: the same rule as the first list
  const deliveryLate = Array.isArray(delivery?.alerts) ? delivery.alerts.filter((x) => x.days_overdue > 0).length : null;
  const first = useRef(true);

  const load = useCallback(async () => {
    const r = await api.metrics();
    if (r.ok) {
      setMetrics(r.data);
      setError(null);
      setFetchedAt(Date.now());
    } else {
      // The numbers are dropped, not kept. A stale figure presented as
      // current is the same class of lie as an unmeasured one.
      setMetrics(null);
      setError({ error: r.error, disconnected: r.disconnected });
    }
    first.current = false;
  }, []);

  const loadCoverage = useCallback(async () => {
    const r = await classification.coverage();
    // Success or failure, this is the whole handler: on failure fall back to
    // null rather than keeping a previous answer, for the same reason
    // `load` above drops metrics rather than leaving them looking live.
    setCoverage(r.ok ? r.data : null);
  }, []);

  const loadDelivery = useCallback(async () => {
    const r = await management.summary();
    setDelivery(r.ok ? r.data : null);
  }, []);

  // #1070: the shared poller - once a minute, nothing while the tab is
  // hidden, a fresh look when it is shown again. This screen used to run its
  // own 15 s timer that never stopped. The Dashboard has no "busy" signal of
  // its own: nothing on it changes faster than the worker's own pace.
  usePoll(
    useCallback(() => {
      void load();
      void loadCoverage();
      void loadDelivery();
    }, [load, loadCoverage, loadDelivery]),
    false,
  );

  // The shell already knows the backend is gone, so say so at once rather
  // than waiting for this screen's own fetch to time out.
  if (connection.state === "offline" || error?.disconnected) {
    return <DisconnectedState onRetry={onRetryConnection} />;
  }
  // THE NEW FIRST SCREEN (owner, 24 Dec 2026) reads its own figures, so it stands even while the system's figures load or fail
  const opening = NEW_LOOK ? (
    <DashboardBrief delivery={delivery} warnings={metrics ? metrics.warnings : error ? null : undefined} isAdmin={isAdmin}
      onRetry={() => { void load(); void loadDelivery(); }} onOpen={onOpenTarget ?? (() => undefined)}
      actions={<>
        {onOpenReview ? <Button onClick={() => onOpenReview()}>Start a review</Button> : null}
        <ButtonLink href="/api/management/report" download="management-report.pdf" data-testid="download-management-report"
          title="Team copy: AI, to be checked. Counts only documents you can open.">Download report (PDF)</ButtonLink>
      </>} />
  ) : null;
  // the first screen keeps ONE place in the page whatever the system's figures do, so it is not drawn (and its figures not read) twice
  const beside = (rest: ReactNode) => opening
    ? <div className="aurora-field"><div aria-hidden className="aurora-a" /><div aria-hidden className="aurora-b" />{opening}{rest}</div> : rest;
  if (error) {
    return beside(<ErrorState error={error.error} onRetry={load} />);
  }

  if (!metrics) return beside(<Spinner label="Reading the figures" />);

  const { corpus, system, models, worker, jobs, retrieval, throughput } = metrics;
  const noSearchable = corpus.by_status["no_searchable_content"] ?? 0;

  // Coverage is scoped exactly like every other count on this screen: shown
  // to a caller only when the register's own boundary claim matches the
  // dashboard's stated one. THIS SCREEN ALREADY SHIPPED THE OPPOSITE BUG ONCE
  // (see the boundary comment above, on `metrics.corpus_wide`) - a count that
  // is arithmetically fine but describes a different set of documents than
  // the sentence above it claims. Showing nothing is safer than showing
  // per-type counts under the wrong boundary.
  const coverageInScope = coverage != null && coverage.corpus_wide === metrics.corpus_wide;
  const byKind = coverageInScope ? coverage!.by_kind ?? [] : [];

  // THE BOUNDARY, one element: under the title in the classic look; in the new look at the bottom behind an info fold (owner).
  const boundaryLine = (
        <p className="mt-1 text-xs text-slateish-400">
          {metrics.corpus_wide ? (
            <>
              <span className="font-semibold text-slateish-300">
                Figures for the whole library.
              </span>{" "}
              The system counts on this screen cover every document in the
              library, including documents you cannot open. You are seeing
              them because you hold the admin capability. The AI Submittal
              Review counts are not library-wide: they cover only the
              documents you can open, and say so on their own block.
            </>
          ) : (
            <>
              <span className="font-semibold text-slateish-300">
                Your documents only.
              </span>{" "}
              These counts cover the documents you have been granted, not the
              whole library.
            </>
          )}
        </p>
  );

  // the system's own figures and warnings: on the page in the classic look, one press away in the new one
  const toLook = NEW_LOOK ? systemFindings(metrics.warnings).size : metrics.warnings.length; // the same count as the list above it
  const figures = <>
      {/* THE ONE SENTENCE. Before the numbers, what they add up to - written
          only from values that were measured, so it never claims readiness
          the tiles below would contradict. */}
      <p className="mt-6 text-[1.35rem] leading-snug text-slateish-100">
        <span>
        {corpus.documents === 0 ? (
          <>No documents yet. Upload a PDF to start asking questions.</>
        ) : toLook > 0 ? (
          <>
            Ready to answer questions about{" "}
            <span className="font-semibold">{nf.format(corpus.documents)} document{corpus.documents === 1 ? "" : "s"}</span>
            , with <span className="font-semibold text-warn-500">{toLook} thing{toLook === 1 ? "" : "s"} to look at</span>.
          </>
        ) : (
          <>
            Ready to answer questions about{" "}
            <span className="font-semibold">{nf.format(corpus.documents)} document{corpus.documents === 1 ? "" : "s"}</span>
            . {metrics.warnings.length > 0 ? "No system check needs a person." : "No system warnings."}
          </>
        )}
        </span>
      </p>

      {/* ---------------------------------------------- the four answers */}
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Headline
          label={NEW_LOOK ? "Parts of pages searchable" : "Searchable"}
          value={
            corpus.chunks_total > 0
              ? `${Math.round((100 * corpus.chunks_retrievable) / corpus.chunks_total)}`
              : null
          }
          unit="%"
          tone={
            corpus.chunks_total === 0
              ? "normal"
              : corpus.chunks_retrievable / corpus.chunks_total >= 0.9
                ? "good"
                : "warn"
          }
          note={
            corpus.chunks_total === 0
              ? "No documents loaded yet."
              : `${nf.format(corpus.chunks_retrievable)} of ${nf.format(
                  corpus.chunks_total,
                )} parts of pages can be found by a question.${
                  (corpus.chunks_searchable_labelled ?? 0) > 0
                    ? ` ${nf.format(corpus.chunks_searchable_labelled ?? 0)} more are contents pages and headers. Search finds them and labels them.`
                    : ""
                } The rest are repeated copies and scans — each listed below with the reason it was left out.`
          }
        />
        <Headline
          label="Typical search time"
          value={retrieval?.p50 != null ? (retrieval.p50 / 1000).toFixed(1) : null}
          unit="s"
          tone={
            retrieval?.p50 == null ? "normal" : retrieval.p50 < 3000 ? "good" : "warn"
          }
          note={
            retrieval?.p50 == null
              ? "No question asked on this computer yet, so there is nothing to average."
              : `This is the time to find the parts of pages for a question, not to write an answer. Half of searches are faster than this. The slowest one in twenty takes ${(
                  (retrieval.p95 ?? retrieval.p50) / 1000
                ).toFixed(1)}s. Taken from ${nf.format(
                  retrieval.samples,
                )} questions actually asked here, not a benchmark.`
          }
        />
        <Headline
          label="Documents"
          value={String(corpus.documents)}
          tone={corpus.documents > 0 ? "normal" : "warn"}
          note={
            corpus.documents === 0 ? (
              "Add a PDF or Word file on the Documents page to begin."
            ) : (
              <>
                {`${nf.format(corpus.pages_extracted)} pages read. ${
                  Object.entries(corpus.by_status)
                    .map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`)
                    .join(", ") || "no status recorded"
                }.`}
                {/* SCOPED to a caller who can see the register at all - see
                    `coverageInScope` above - and shown only when it is
                    actually non-zero, never as "0 awaiting a type", which
                    would claim a measurement nobody made for a caller with
                    no coverage answer at all. */}
                {coverageInScope && (coverage!.awaiting_type ?? 0) > 0 && (
                  <span className="ms-1 text-warn-500">
                    · {nf.format(coverage!.awaiting_type ?? 0)} awaiting a type
                  </span>
                )}
              </>
            )
          }
        >
          {corpus.documents > 0 && <TypeCounts byKind={byKind} boundary={coverageInScope ? coverage!.kind_boundary : null} />}
        </Headline>
        {/* NOT THE REVIEW BLOCK'S "Needs attention". That tile counts review
            runs; this one counts the system's own warnings. Two tiles with
            one name and two numbers read as a contradiction (audit
            2026-09-30), so this one is named for what it counts. */}
        <Headline
          label="System warnings"
          value={String(toLook)}
          tone={toLook === 0 ? "good" : "warn"}
          note={
            toLook === 0
              ? (metrics.warnings.length > 0 ? "Only plain facts, listed below. They need nobody." : "Nothing is wrong that the system can detect.")
              : "Listed below, each with what it means and what to do."
          }
        />
      </div>

      {metrics.warnings.length > 0 && (
        <ul className="mt-4 space-y-1.5">
          {metrics.warnings.slice(0, 7).map((w) => (
            <MetricWarningRow key={`${w.code}-${w.document_id ?? "all"}-${w.message}`} warning={w} isAdmin={isAdmin} />
          ))}
          {metrics.warnings.length > 7 && <li className="text-sm text-slateish-400">{metrics.warnings.length - 7} more items are available in the relevant workspace screen.</li>}
        </ul>
      )}
  </>;

  // everything that is for the person who looks after the app
  const keepersPart = <>
      {/* RULE 10'S PRIMARY WORKFLOW, and the only thing this screen gained.
          Four cards, one button, one Recent Reviews table - the rule names
          exactly that, and the whole block lives in one component so a fifth
          tile cannot appear here without editing the rule first. */}
      {NEW_LOOK ? (
        <div className="space-y-3">
          <InfoFold lazy title="Waiting, late and done for each kind of work"><AtAGlance /></InfoFold>
          {onOpenReview && onOpenDocuments && (
            <InfoFold lazy title="Reviews: start one and see the latest"><ReviewDashboardPanel onOpenReview={onOpenReview} onOpenDocuments={onOpenDocuments} isAdmin={isAdmin} /></InfoFold>
          )}
        </div>
      ) : <>
      {/* AT A GLANCE (owner's E5, 26 Nov 2026): in, waiting, late, done for each kind of work, in plain numbers, before the rest */}
      <AtAGlance />
      {/* THE MANAGEMENT REPORT (goal 17): the same figures as above, with their boundary, a time stamp and page numbers, as a PDF for the team */}
      <p className="mt-2 text-xs">
        <a className="font-medium text-signal-400 hover:underline" href="/api/management/report" download="management-report.pdf" data-testid="download-management-report">Download report (PDF)</a>
        <span className="ml-2 text-slateish-500">Team copy: AI, to be checked. Counts only documents you can open.</span>
      </p>

      {onOpenReview && onOpenDocuments && (
        <ReviewDashboardPanel
          onOpenReview={onOpenReview} onOpenDocuments={onOpenDocuments}
          isAdmin={isAdmin}
        />
      )}
      </>}

      {NEW_LOOK ? (
        <InfoFold title="What works on this computer" className="mt-3"><ReadinessPanel metrics={metrics} /></InfoFold>
      ) : (
        <ReadinessPanel metrics={metrics} />
      )}

      {delivery && NEW_LOOK && (
        <InfoFold title={typeof delivery.deliverables_total === "number" && deliveryLate !== null ? `Deliverables register: ${nf.format(delivery.deliverables_total)} listed, ${nf.format(deliveryLate)} late` : "Deliverables register"} className="mt-3">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4" data-testid="delivery-fold">
            <Stat label="Listed" value={delivery.deliverables_total} />
            <Stat label="Register findings" value={delivery.review_findings_total} hint={delivery.findings_boundary || "from the register, not the AI review"} />
            <Stat label="Late" value={deliveryLate} tone={deliveryLate ? "late" : "good"} />
            <Stat label="Approved" value={delivery.deliverables_by_status?.approved ?? 0} tone="good" />
          </div>
          {onOpenDeliverables && (
            <button type="button" className="mt-2 text-xs font-medium text-signal-400 hover:underline" onClick={onOpenDeliverables}>Open deliverables</button>
          )}
        </InfoFold>
      )}
      {delivery && !NEW_LOOK && (
        <section className="card-3d surface-card rounded-[var(--radius-lg)] border border-ink-700 bg-ink-850 p-4" aria-label="EPC delivery overview">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slateish-200">EPC delivery overview</h2>
              <p className="mt-1 text-xs text-slateish-500">Counts of deliverables, reviews and late risks, for the projects you can open.</p>
            </div>
            {onOpenDeliverables && (
              <LinkButton weight="medium" tone="action" size="xs" onClick={onOpenDeliverables}>Open deliverables</LinkButton>
            )}
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
            <Stat label="Deliverables" value={delivery.deliverables_total} hint="in the project list" />
            {/* NOT THE AI SUBMITTAL FINDINGS. This counts the WBS
                register's own review findings, a different table and a
                different feature. Labelled "Review findings" beside the
                submittal reviewer, a five-figure total reads as five
                figures of problems that reviewer found - which it is not. */}
            <Stat label="Findings in the project list" value={delivery.review_findings_total} hint={delivery.findings_boundary || "from the project list, not the AI review"} />
            <Stat label="Overdue" value={delivery.overdue_alerts} hint="need chasing" tone={delivery.overdue_alerts ? (NEW_LOOK ? "late" : "warn") : "good"} />
            <Stat label="Approved" value={delivery.deliverables_by_status?.approved ?? 0} hint="current revisions" tone="good" />
          </div>
        </section>
      )}

      {NEW_LOOK ? <InfoFold title="How the app itself is doing" className="mt-3">{figures}</InfoFold> : figures}

      {/* EVERYTHING BELOW IS STILL HERE - folded, not removed. A client
          opening this screen was met by thirty near-identical tiles in which
          "keyword search ready 8,145" and "last heartbeat 0.7 s ago" carried
          the same weight as "is anything wrong". The four answers above and
          the warnings are what a reader came for; the rest is the operator's
          console, one click away, with every number intact. Nothing about
          the honesty rules changes: an unmeasured value still says so. */}
      {NEW_LOOK && (
        <InfoFold title="About these figures" className="mt-3">
          {boundaryLine}
        </InfoFold>
      )}

      <DashboardTechnicalDetails metrics={metrics} corpus={corpus} throughput={throughput} retrieval={retrieval} jobs={jobs} worker={worker} models={models} system={system} noSearchable={noSearchable} isAdmin={isAdmin} />
  </>;

  return (
    <div className="aurora-field">
      <div aria-hidden className="aurora-a" />
      <div aria-hidden className="aurora-b" />
      {NEW_LOOK ? opening : (
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-slateish-200">{NEW_LOOK ? "Dashboard" : "System"}</h1>
          <p className="text-xs text-slateish-500">
            Every value is measured. Anything unmeasured says so rather than
            showing a zero.
          </p>
          {/* THE BOUNDARY, STATED IN BOTH DIRECTIONS. This screen once
              reported 12 documents to a reader whose Documents screen
              correctly said "No documents yet", because /api/metrics resolved
              an access scope and discarded it. The count was arithmetically
              right and unreadable: a count with no stated boundary reads as
              total. An admin is now deliberately allowed corpus-wide figures,
              which is only defensible while the screen says so out loud. */}
          {!NEW_LOOK && boundaryLine}
        </div>
        <p className="font-mono text-xs text-slateish-500">
          refreshed {fetchedAt ? formatWhenDate(fetchedAt) : "—"} · every{" "}
          {metrics.refresh_seconds}s
        </p>
      </div>
      )}

      {/* one closed line for the person who keeps the app (owner, 24 Dec 2026: the grey lines under the page looked unfinished) */}
      {NEW_LOOK ? <SystemDetails toLook={metrics ? systemFindings(metrics.warnings).size : 0}>{keepersPart}</SystemDetails> : keepersPart}
    </div>
  );
}

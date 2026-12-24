/**
 * THE DASHBOARD OF THE CLASSIC LOOK, drawn only with the way-back switch (VITE_UI_NEW_LOOK=false): the four review cards, the delivery
 * figures and the system's own figures on one page. The new look's Dashboard is `DashboardBrief`; its system figures are on Administration.
 */
import { useCallback, useState } from "react";

import { api, classification, type ClassificationCoverage } from "../api/client";
import { AtAGlance } from "../components/dashboard/AtAGlance";
import { LinkButton } from "../components/kit/Kit";
import { ReviewDashboardPanel } from "../components/review/ReviewDashboardPanel";
import { DisconnectedState, ErrorState, Spinner } from "../components/states";
import { formatWhenDate } from "../format/when";
import { usePoll } from "../hooks/usePoll";
import type { ApiError, ManagementSummary, Metrics } from "../types/api";
import { AppHealth, FiguresBoundary } from "./AppHealth";
import { ReadinessPanel, Stat } from "./DashboardPrimitives";

export function ClassicDashboard({ delivery, onRetryConnection, onOpenReview, onOpenDocuments, onOpenDeliverables, isAdmin }: {
  delivery: ManagementSummary | null | undefined;
  onRetryConnection: () => void;
  onOpenReview?: (runId?: string) => void;
  onOpenDocuments?: () => void;
  /** The app's router, not a `#deliverables` hash the router never reads. */
  onOpenDeliverables?: () => void;
  isAdmin: boolean;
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
  }, []);

  const loadCoverage = useCallback(async () => {
    const r = await classification.coverage();
    // Success or failure, this is the whole handler: on failure fall back to
    // null rather than keeping a previous answer, for the same reason
    // `load` above drops metrics rather than leaving them looking live.
    setCoverage(r.ok ? r.data : null);
  }, []);

  usePoll(useCallback(() => { void load(); void loadCoverage(); }, [load, loadCoverage]), false);

  if (error?.disconnected) return <DisconnectedState onRetry={onRetryConnection} />;
  if (error) return <ErrorState error={error.error} onRetry={load} />;
  if (!metrics) return <Spinner label="Reading the figures" />;

  return (
    <div className="aurora-field">
      <div aria-hidden className="aurora-a" />
      <div aria-hidden className="aurora-b" />
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-slateish-200">System</h1>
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
          <FiguresBoundary metrics={metrics} />
        </div>
        <p className="font-mono text-xs text-slateish-500">
          refreshed {fetchedAt ? formatWhenDate(fetchedAt) : "—"} · every{" "}
          {metrics.refresh_seconds}s
        </p>
      </div>

      {/* RULE 10'S PRIMARY WORKFLOW, and the only thing this screen gained.
          Four cards, one button, one Recent Reviews table - the rule names
          exactly that, and the whole block lives in one component so a fifth
          tile cannot appear here without editing the rule first. */}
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

      <ReadinessPanel metrics={metrics} />

      {delivery && (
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
            <Stat label="Overdue" value={delivery.overdue_alerts} hint="need chasing" tone={delivery.overdue_alerts ? "warn" : "good"} />
            <Stat label="Approved" value={delivery.deliverables_by_status?.approved ?? 0} hint="current revisions" tone="good" />
          </div>
        </section>
      )}

      <AppHealth metrics={metrics} coverage={coverage} isAdmin={isAdmin} />
    </div>
  );
}

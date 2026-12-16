/**
 * W17: the live engineering review centre. One screen for a review that is working (or ended without a sheet): what it has read,
 * what it is doing, what it has found, what it rests on, and the controls. It REUSES the run page's own data (the run summary and its
 * progress block) and adds one read-only route of stored records (`GET /reviews/runs/{id}/live`).
 *
 * NOTHING IS SIMULATED. Every status, line, counter and finding comes from a stored record; a value that is not stored says "Not yet
 * available". "What the AI is doing now" lists only what the job and run records show, never the model's reasoning. State comes from
 * the server on every visit (a refresh, a navigation or a new login rebuilds it). Stop is the existing cancel route; the screen says
 * "cancellation requested, stopping" until the server reports the review as cancelled, never a made-up success.
 */
import { useMemo, useState, type ReactNode } from "react";

import type { LiveCentre } from "../../../api/documents";
import type { ReviewRunSummary } from "../../../types/api";
import { Button, StatusChip } from "../../kit/Kit";
import { NavLink } from "../../NavLink";
import { progressLine, runStatusLabel } from "../reviewFormat";
import { ReviewJobControl } from "../panels/ReviewJobControl";
import { ReviewProgressBlock } from "../progress/ReviewProgressBlock";
import { ClaudeConnection } from "../ClaudeConnection";
import { watchRun } from "../workspace/reviewWatch";
import { LiveFindings } from "./LiveFindings";
import { LiveSources } from "./LiveSources";
import { CAPABILITY_WORDS, NOT_YET, STEP_WORDS } from "./liveWords";
import { PageViewer } from "./PageViewer";
import { useLiveCentre } from "./useLiveCentre";

function Section({ id, title, children, open = true }: { id: string; title: string; children: ReactNode; open?: boolean }) {
  return (
    <details open={open} className="kit-fold" data-testid={`live-section-${id}`}>
      <summary className="kit-fold__title">{title}</summary>
      <div className="kit-fold__body">{children}</div>
    </details>
  );
}

function Counter({ label, value }: { label: string; value: string }) {
  return (
    <div data-testid="live-counter" className="rounded-[var(--radius-sm)] border border-ink-600 px-3 py-2">
      <dt className="text-xs text-slateish-300">{label}</dt>
      <dd className="text-lg font-semibold text-slateish-100">{value}</dd>
    </div>
  );
}

export function LiveReviewCentre({ run, active, onChanged, retry }: {
  run: ReviewRunSummary; active: boolean; onChanged: () => void; retry?: ReactNode;
}) {
  const runId = run.review_run_id;
  const { load, reconnect } = useLiveCentre(runId, active);
  const [selected, setSelected] = useState<number | null>(null);
  const [watched, setWatched] = useState(false);
  const live: LiveCentre | null = load.kind === "ready" ? load.data : null;
  const cancelling = !!(run.job?.cancel_requested || live?.job?.cancel_requested) && active;
  const findingsOn = useMemo(() => (live && selected !== null ? live.findings.filter((f) => f.pages.includes(selected)) : []), [live, selected]);
  const c = live?.counts;
  const ofPages = (n: number | undefined) => (c && n !== undefined ? `${n} of ${c.pages}` : NOT_YET);
  const stepsDone = live ? live.steps.filter((s) => s.state === "completed").length : null;

  return (
    <section className="mx-auto w-full max-w-7xl space-y-3" aria-labelledby="live-title" data-testid="live-centre">
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-3">
          <h1 id="live-title" className="break-words text-2xl font-semibold text-slateish-100">{run.submittal_filename ?? "Review"}</h1>
          <StatusChip word={run.status === "queued" ? "Waiting to start" : run.status === "running" ? "Running" : run.status === "cancelled" ? "Cancelled" : run.status === "failed" ? "Failed" : "Finished"} testId="live-status" />
        </div>
        <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-slateish-300" data-testid="live-paper">
          <div className="flex gap-1"><dt>Type of paper:</dt><dd>{live?.paper.kind ?? NOT_YET}</dd></div>
          <div className="flex gap-1"><dt>Equipment:</dt><dd>{live?.paper.equipment_type ?? NOT_YET}</dd></div>
          <div className="flex gap-1"><dt>Pages:</dt><dd>{live?.paper.page_count ?? NOT_YET}</dd></div>
          <div className="flex gap-1"><dt>Revision:</dt><dd>{live?.paper.revision ?? NOT_YET}</dd></div>
        </dl>
      </header>

      <div className="space-y-1" data-testid="live-progress">
        {active ? (
          <p aria-live="polite" className="text-slateish-300" data-testid="review-progress">
            {run.status === "queued" ? (run.waiting_reason ?? "Waiting to start")
              : run.job ? progressLine(run.job.progress_done, run.job.progress_total, run.job.progress_label) : runStatusLabel(run.status, run.waiting_reason)}
          </p>
        ) : null}
        {active ? <ReviewProgressBlock job={run.job} /> : null}
        {/* Claude-only reasoning (16 Dec 2026): this review's place in the Claude app's line, and work waiting for the app */}
        {active ? <ClaudeConnection runId={runId} isAdmin={false} /> : null}
        {active && <p className="text-xs text-slateish-300" data-testid="live-remaining">Time left: {NOT_YET} (no reliable estimate is stored).</p>}
      </div>

      <div className="flex flex-wrap items-center gap-3" data-testid="live-controls" role="group" aria-label="Review controls">
        {active && !cancelling && <ReviewJobControl run={run} onChanged={onChanged} />}
        {cancelling && (
          <p role="status" data-testid="live-cancelling" className="text-sm text-warn-500">
            Cancellation requested, stopping. This stays until the server reports the review as cancelled.
          </p>
        )}
        {active && (
          <Button size="sm" variant="secondary" disabled={watched} onClick={() => { watchRun(runId, run.submittal_filename ?? null); setWatched(true); }} data-testid="live-notify">
            {watched ? "You will be told when it ends" : "Tell me when it ends"}
          </Button>
        )}
        {load.kind === "ready" && load.connection === "lost" && (
          <span role="alert" className="flex items-center gap-2 text-sm text-danger-500" data-testid="live-lost">
            The connection to the server was lost. What you see is the last answer received.
            <Button size="sm" variant="secondary" onClick={reconnect}>Reconnect</Button>
          </span>
        )}
        {retry ?? (
          <span className="text-sm text-slateish-300" data-testid="live-retry-missing">Retry: {NOT_YET}</span>
        )}
        <span className="text-sm text-slateish-300" data-testid="live-elsewhere-missing">Continue elsewhere: {NOT_YET}</span>
        {live?.finished ? (
          <NavLink view="review" recordId={runId} className="text-sm text-signal-300 underline-offset-2 hover:underline">Open the comment sheet (this is where you download the CRS)</NavLink>
        ) : (
          <span className="text-sm text-slateish-300" data-testid="live-download-missing">Download CRS: {NOT_YET} until the review finishes; then open the comment sheet.</span>
        )}
      </div>

      {live?.ended_note && (
        <p role="status" data-testid="live-ended-note" className="text-sm text-slateish-100">{live.ended_note}</p>
      )}
      {load.kind === "loading" && <p className="text-sm text-slateish-300">Loading what the review has stored…</p>}
      {load.kind === "error" && (
        <p role="alert" className="text-sm text-danger-500" data-testid="live-error">
          {load.message} <Button size="sm" variant="secondary" onClick={reconnect}>Reconnect</Button>
        </p>
      )}
      {load.kind === "none" && (
        <p className="text-sm text-slateish-300" data-testid="live-none">
          This kind of review keeps no page-by-page record while it works ({NOT_YET}); the progress above is all the server has.
        </p>
      )}

      {live && (
        <>
          <Section id="counters" title="Counters">
            <p className="mb-1 text-xs text-slateish-300" data-testid="live-boundary">Counted over: {live.boundary}.</p>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Counters from stored records">
              <Counter label="Steps finished" value={stepsDone === null ? NOT_YET : `${stepsDone} of ${live.steps.length}`} />
              <Counter label="Pages with text" value={ofPages(c?.text_read)} />
              <Counter label="Pages with a picture reading" value={ofPages(c?.picture_read)} />
              <Counter label="Pages pending" value={ofPages(c?.pending)} />
              <Counter label="Pages failed to read" value={ofPages(c?.failed)} />
              <Counter label="Pages partly understood" value={ofPages(c?.partly)} />
              <Counter label="Pages needing confirmation" value={ofPages(c?.requires_confirmation)} />
              <Counter label="Findings stored" value={live.findings_total === null ? NOT_YET : String(live.findings_total)} />
            </dl>
          </Section>

          <Section id="doing" title="What the AI is doing now">
            {live.activity.length === 0
              ? <p className="text-sm text-slateish-300" data-testid="live-doing-none">Nothing is recorded as running right now.</p>
              : (
                <ul className="space-y-1 text-sm" data-testid="live-doing">
                  {live.activity.map((a) => (
                    <li key={a.words} className="text-slateish-100">{a.words} <span className="text-xs text-slateish-400">(from the {a.source})</span></li>
                  ))}
                </ul>
              )}
            <ol className="mt-2 space-y-0.5 text-sm" aria-label="Steps" data-testid="live-steps">
              {live.steps.map((s) => (
                <li key={s.id} data-state={s.state} className="flex gap-2 text-slateish-200"><span className="w-24 text-slateish-300">{STEP_WORDS[s.state]}</span>{s.words}</li>
              ))}
            </ol>
          </Section>

          <Section id="capabilities" title="What has been used">
            {live.capabilities.length === 0
              ? <p className="text-sm text-slateish-300">Nothing is recorded as used yet.</p>
              : (
                <ul className="space-y-1 text-sm" data-testid="live-capabilities">
                  {live.capabilities.map((k) => (
                    <li key={k.id} data-state={k.state} className="flex flex-wrap items-center gap-2">
                      <StatusChip word={CAPABILITY_WORDS[k.state]} />
                      <span className="text-slateish-100">{k.words}</span>
                      <span className="text-xs text-slateish-300">{k.basis}</span>
                    </li>
                  ))}
                </ul>
              )}
          </Section>

          <Section id="pages" title="Pages">
            {live.pages.length === 0
              ? <p className="text-sm text-slateish-300" data-testid="live-no-pages">No page of this paper is stored yet ({NOT_YET}).</p>
              : <PageViewer docId={live.paper.document_id} title={live.paper.title} pages={live.pages} selected={selected} onSelect={setSelected} findingsOn={findingsOn} />}
          </Section>

          <Section id="sources" title="Contract and standards">
            <LiveSources sources={live.sources} finished={live.finished} />
          </Section>

          <Section id="findings" title="Findings">
            <LiveFindings findings={live.findings} total={live.findings_total} byStage={live.findings_by_stage} note={live.findings_note} onOpenPage={setSelected} />
          </Section>
        </>
      )}
    </section>
  );
}

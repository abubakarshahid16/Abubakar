/**
 * HOW THE APP ITSELF IS DOING: what a question can find, how fast, the app's own warnings, the AI models and this computer. Until 24 Dec
 * 2026 this stood under the Dashboard, beside a manager's figures, and the two contradicted each other; it is for the person who looks
 * after the app, so the new look has it on the Administration page. The classic look still draws it on its Dashboard.
 */
import { useCallback, useState } from "react";

import { api, classification, type ClassificationCoverage } from "../api/client";
import { MetricWarningRow } from "../components/dashboard/MetricWarning";
import { systemFindings } from "../components/dashboard/needsYou";
import { InfoFold } from "../components/look/LookParts";
import { Spinner } from "../components/states";
import { usePoll } from "../hooks/usePoll";
import { NEW_LOOK } from "../look";
import type { Metrics } from "../types/api";
import { Headline, nf, ReadinessPanel, TypeCounts } from "./DashboardPrimitives";
import { DashboardTechnicalDetails } from "./DashboardTechnicalDetails";

/** What a paper's state means, for the one line that adds them up. A state not listed here keeps its own words. */
const STATE_WORDS: Record<string, string> = {
  ready: "ready to use", partially_searchable: "ready in part", failed: "could not be read", no_searchable_content: "without any words found",
  stored_not_indexed: "kept but not read for search", stopped: "stopped by a person", split_into_parts: "split into their own papers",
};
const statusWords = (state: string) => STATE_WORDS[state] ?? state.replace(/_/g, " ");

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

/** Whose documents the figures cover, said under the classic Dashboard's title and behind a fold here. */
export function FiguresBoundary({ metrics }: { metrics: Metrics }) {
  return (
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
}

export function AppHealth({ metrics, coverage, isAdmin }: { metrics: Metrics; coverage: ClassificationCoverage | null; isAdmin: boolean }) {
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
                    .map(([k, v]) => `${nf.format(v)} ${statusWords(k)}`)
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
          {metrics.warnings.length > 7 && <li className="text-sm text-slateish-400">{nf.format(metrics.warnings.length - 7)} more like these are not listed here. The Documents page shows each paper with its state.</li>}
        </ul>
      )}
  </>;

  return (
    <>
      {figures}
      {NEW_LOOK ? <InfoFold title="What works on this computer" className="mt-3"><ReadinessPanel metrics={metrics} /></InfoFold> : null}
      {NEW_LOOK ? <InfoFold title="About these figures" className="mt-3"><FiguresBoundary metrics={metrics} /></InfoFold> : null}
      {/* folded, not removed: the operator's console, one press away, with every number intact */}
      <DashboardTechnicalDetails metrics={metrics} corpus={corpus} throughput={throughput} retrieval={retrieval} jobs={jobs} worker={worker} models={models} system={system} noSearchable={noSearchable} isAdmin={isAdmin} />
    </>
  );
}

/** The parts every figure is read from; an answer without them is "could not be read", never a half-drawn page. */
const readable = (m: Metrics | null) => !!m && Array.isArray(m.warnings) && m.warnings.every(Boolean) && !!m.corpus?.by_status && [m.throughput, m.models, m.jobs, m.worker].every((x) => !!x && typeof x === "object");

/** The same on the Administration page, reading its own figures. */
export function AppHealthSection({ isAdmin }: { isAdmin: boolean }) {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // null: not answered or not readable; the types are then left out, never shown as 0
  const [coverage, setCoverage] = useState<ClassificationCoverage | null>(null);
  const load = useCallback(async () => {
    const r = await api.metrics();
    // a figure that could not be read again is dropped: an old one would look live
    const good = r.ok && readable(r.data);
    setMetrics(good ? r.data : null);
    setProblem(good ? null : r.ok ? "These figures could not be read." : r.disconnected ? "These figures could not be read: the app’s server does not answer." : r.error.message);
  }, []);
  usePoll(useCallback(() => {
    void load();
    void classification.coverage().then((r) => setCoverage(r.ok ? r.data : null));
  }, [load]), false);
  return (
    <section aria-labelledby="app-health-heading" data-testid="app-health">
      <h2 id="app-health-heading" className="text-lg font-semibold text-slateish-100">How the app is running</h2>
      {problem ? (
        <p role="alert" className="text-sm text-slateish-300">{problem}{" "}
          <button type="button" className="font-semibold underline underline-offset-2" onClick={() => void load()}>Try again</button></p>
      ) : metrics ? <>{NEW_LOOK ? null : <FiguresBoundary metrics={metrics} />}<AppHealth metrics={metrics} coverage={coverage} isAdmin={isAdmin} /></> : <Spinner label="Reading the figures" />}
    </section>
  );
}

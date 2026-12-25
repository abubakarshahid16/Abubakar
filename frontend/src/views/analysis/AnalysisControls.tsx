import { ModeSelector, modeName, type AnalysisMode, type AnalysisToggles } from "../../components/analysis/ModeSelector";
import { TypeFilter, pendingFilterNotice } from "../../components/classification/TypeFilter";
import { Fold } from "../../components/kit/Kit";
import { RunPlan } from "./AnalysisRunPlan";
import { enginesFor } from "./analysisModel";

interface ControlsContext {
  questionId: string;
  question: string;
  selectedTypes: string[];
  appliedScope: import("../../api/client").AppliedScope | null;
  typeVocabulary: ReturnType<typeof import("../../components/classification/TypeFilter").useTypeVocabulary>;
  mode: AnalysisMode;
  toggles: AnalysisToggles;
  running: boolean;
  canRun: boolean;
  elapsed: number;
  waitingOn: string[];
  baselineRefusal: string | null;
  store: typeof import("./analysisStore");
  engines: ReturnType<typeof enginesFor>;
}

export function AnalysisControls({ ctx }: { ctx: ControlsContext }) {
  const { questionId, question, selectedTypes, appliedScope, typeVocabulary,
    mode, toggles, running, canRun, elapsed, waitingOn, baselineRefusal, store, engines } = ctx;
  return <section aria-label="Analysis controls" className="pt-2">{/* straight on the page, no section-sized card (C's rule for H's audit #66) */}
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
      {/* the question and its button first, side by side; what may be changed about the answer under both, over the whole width (a tall
          left column left half the page empty beside it: owner, 25 Dec 2026) */}
      <div className="min-w-0">
        <div><label htmlFor={questionId} className="block text-xs font-semibold uppercase tracking-wide text-slateish-400">Question</label>
          <textarea id={questionId} rows={6} value={question} onChange={(e) => store.setQuestion(e.target.value)} placeholder="Example: What is the design pressure of the main pump, and which paper says so?" className="mt-2 w-full resize-y rounded-[var(--kit-radius)] border border-ink-600 bg-ink-900 px-3 py-2 text-base text-slateish-100 placeholder:text-slateish-500" />
        </div>
      </div>
      <div className="space-y-3"><RunPlan mode={mode} engines={engines} />
        {mode === "comprehensive" && <p className="rounded-[var(--kit-radius)] border border-warn-500/40 bg-warn-500/[0.08] px-3 py-2 text-xs text-warn-500">This wide search can take several minutes and cannot be stopped once it has started.</p>}
        <button type="button" disabled={!canRun} aria-busy={running} onClick={() => void store.runAnalysis()} className="w-full rounded-[var(--radius-sm)] border border-signal-500/70 bg-signal-500 px-4 py-2.5 text-sm font-semibold text-ink-950 shadow-[var(--shadow-raised)] motion-safe:transition-all hover:shadow-[var(--shadow-glow)] active:scale-[0.98] disabled:cursor-not-allowed disabled:border-ink-500 disabled:bg-ink-700 disabled:text-slateish-500 disabled:shadow-none">{running ? "Working…" : "Get the answer"}</button>
        {running && <div role="status" aria-live="polite" data-testid="analysis-run-status" className="rounded-[var(--kit-radius)] border border-ink-700 bg-ink-850 p-3"><div className="flex items-baseline justify-between gap-3"><p className="text-sm font-medium text-slateish-200">Working on it</p><span data-testid="analysis-elapsed" className="shrink-0 font-mono text-sm tabular-nums text-slateish-300">{elapsed}s</span></div>{waitingOn.length > 0 && <p className="mt-1.5 text-xs text-slateish-400">Still to come: {waitingOn.join(", ")}.</p>}<p className="mt-1.5 text-xs text-slateish-500">The answer appears all at once. You may leave this page; the answer will be here when you come back.</p></div>}
        {baselineRefusal !== null && <p role="alert" className="rounded-[var(--kit-radius)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-xs text-warn-500">{baselineRefusal}</p>}
      </div>
      <div className="min-w-0 xl:col-span-2">
        {/* most questions need no choice: what is set is said, and the choices stand one press away (owner, 25 Dec 2026: easy in every feature) */}
        <Fold testId="analysis-choices" title={`Change how it answers. Next answer: ${[modeName(mode), ...(mode === "quote" ? [] : [toggles.gaps ? "with a comparison" : "", toggles.market ? "with example suppliers" : "", toggles.recommendation ? "with advice" : ""])].filter(Boolean).join(", ")}, ${selectedTypes.length === 0 ? "all papers" : selectedTypes.length === 1 ? "1 type of paper" : `${selectedTypes.length} types of paper`}${appliedScope?.applied ? ` (${appliedScope.documents_in_scope.toLocaleString("en-US")} ${appliedScope.documents_in_scope === 1 ? "paper" : "papers"} of ${selectedTypes.length === 1 ? "this type" : "these types"})` : ""}`}>
        <div className="space-y-4">
        <ModeSelector mode={mode} onChange={store.changeMode} toggles={toggles} onToggle={store.changeToggle} />
        <div role="group" aria-label="Search in"><p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slateish-400">Search in</p><p className="mb-2 text-xs text-slateish-400">With nothing chosen, every paper the app has read is searched. Choose one or more types to search only those.</p>
          <TypeFilter vocabulary={typeVocabulary} selected={selectedTypes} onToggle={store.toggleType} onClear={store.clearTypes} applied={appliedScope} label="" layout="row" />
          {appliedScope === null && pendingFilterNotice(selectedTypes, typeVocabulary) !== null && <p className="mt-1 text-xs text-slateish-400">{pendingFilterNotice(selectedTypes, typeVocabulary)}</p>}
        </div>
        </div>
        </Fold>
      </div>
    </div>
  </section>;
}

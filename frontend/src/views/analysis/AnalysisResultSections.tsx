import type { ReactNode } from "react";
import { ClaimTable } from "../../components/analysis/ClaimTable";
import { RemovedSentences } from "../../components/analysis/RemovedSentences";
import { GapAnalysisCard } from "../../components/analysis/GapAnalysisCard";
import { MarketPanel } from "../../components/analysis/MarketPanel";
import { NamedNotRead } from "../../components/analysis/NamedNotRead";
import { RecommendationCard } from "../../components/analysis/RecommendationCard";
import { ReviewWorkflowPanel } from "../../components/analysis/ReviewWorkflowPanel";
import { SummaryCard } from "../../components/analysis/SummaryCard";
import { DisconnectedState, EmptyState, ErrorState, Spinner } from "../../components/states";
import { enginesFor, type Slot } from "./analysisModel";
import type { GapsSlotData, MarketSlotData, RecommendationSlotData, ScreenState, SummarySlotData } from "./analysisStore";
import type { ReviewFinding, ReviewFindingCreate, ReviewFindingUpdate, ReviewTemplate } from "../../types/api";
import type { PublicMarketQuery } from "../../types/analysis";

interface RenderContext {
  engines: ReturnType<typeof enginesFor>;
  summarySlot: Slot<SummarySlotData>;
  gapsSlot: Slot<GapsSlotData>;
  recSlot: Slot<RecommendationSlotData>;
  marketSlot: Slot<MarketSlotData>;
  mode: ScreenState["mode"];
  documents: Array<{ id: string; filename: string }>;
  selected: string | null;
  onCite: (evidenceId: string) => void;
  retry: () => void;
  filteredEmptyHint: (base: string) => string;
  hasBody: <T>(slot: Slot<T>) => boolean;
  store: typeof import("./analysisStore");
  createReviewFinding: (draft: ReviewFindingCreate) => Promise<void>;
  reviewTemplates: ReviewTemplate[];
  reviewFindings: ReviewFinding[];
  reviewFindingsTotal: number | null;
  reviewFindingsNotShown?: string | null;
  updateReviewFinding: (id: string, update: ReviewFindingUpdate) => Promise<void>;
  queryOutcome: string | null;
  previewQuery: (query: PublicMarketQuery) => void;
  pendingQuery: PublicMarketQuery | null;
  confirmQuery: () => Promise<void>;
  cancelQuery: () => void;
  notImplemented: string[];
}

export function Section({ title, eyebrow, children }: { title: string; eyebrow?: string; children: ReactNode }) {
  return <section aria-label={title} className="space-y-2">
    <div className="flex flex-wrap items-end justify-between gap-2">
      <h2 className="text-sm font-semibold text-slateish-100">{title}</h2>
      {eyebrow && <span className="text-xs uppercase tracking-wide text-slateish-500">{eyebrow}</span>}
    </div>
    {children}
  </section>;
}

export function SlotBody<T>({ slot, loadingLabel, emptyTitle, emptyHint, onRetry, children }: { slot: Slot<T>; loadingLabel: string; emptyTitle: string; emptyHint: string; onRetry: () => void; children: (data: T) => ReactNode }) {
  if (slot.s === "off" || slot.s === "idle") return null;
  if (slot.s === "loading") return <Spinner label={loadingLabel} />;
  if (slot.s === "offline") return <DisconnectedState onRetry={onRetry} />;
  if (slot.s === "failed") return <ErrorState error={slot.error} onRetry={onRetry} />;
  if (slot.s === "empty") return <EmptyState title={emptyTitle} hint={emptyHint} />;
  return <>{children(slot.data)}</>;
}

export function AnalysisResultSections({ ctx }: { ctx: RenderContext }) {
  const { engines, summarySlot, gapsSlot, recSlot, marketSlot, documents, selected,
    onCite, retry, filteredEmptyHint, hasBody, store, createReviewFinding, reviewTemplates,
    reviewFindings, reviewFindingsTotal, reviewFindingsNotShown = null, updateReviewFinding, queryOutcome, previewQuery, pendingQuery,
    confirmQuery, cancelQuery, notImplemented } = ctx;
  return <>
    {summarySlot.s === "idle" && gapsSlot.s === "idle" && <EmptyState title="Nothing has been run yet." hint="Choose the sections you need, then press Run analysis. The mode you chose is the one that runs." />}
    {engines.summary && hasBody(summarySlot) && <Section title="Summary" eyebrow="from your documents"><SlotBody<SummarySlotData> slot={summarySlot} loadingLabel="Generating the summary" emptyTitle="No summary was produced for this question." emptyHint={filteredEmptyHint("Nothing the retrieval found could be summarised with a citation behind every sentence.")} onRetry={retry}>{(d: SummarySlotData) => <div className="space-y-3">
      {d.refusal !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">{d.refusal}</p>}
      <NamedNotRead names={d.namedNotRead} what="summary" />
      <SummaryCard result={d.result} onCite={onCite} /><RemovedSentences removed={d.removed} what="summary" />
    </div>}</SlotBody></Section>}
    {engines.recommendation && hasBody(recSlot) && <Section title="AI recommendation" eyebrow="advisory only"><SlotBody<RecommendationSlotData> slot={recSlot} loadingLabel="Computing the recommendation" emptyTitle="No recommendation was generated." emptyHint={filteredEmptyHint("Nothing was produced that carried a citation, so there is nothing to advise on.")} onRetry={retry}>{(d: RecommendationSlotData) => <div className="space-y-3">
      {d.refusal && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">{d.refusal}</p>}
      {d.recommendation && <RecommendationCard recommendation={d.recommendation} onCite={onCite} />}
      <RemovedSentences removed={d.removed} what="recommendation" />
    </div>}</SlotBody></Section>}
    {engines.quote && hasBody(gapsSlot) && <Section title="Quoted evidence" eyebrow="the documents' own words — no AI"><SlotBody<GapsSlotData> slot={gapsSlot} loadingLabel="Finding the quoted evidence" emptyTitle="No comparable claims were found." emptyHint={filteredEmptyHint("Retrieval found nothing carrying a measurable claim with a page behind it. That is not proof the documents say nothing.")} onRetry={retry}>{(d: GapsSlotData) => <div className="space-y-3">
      <p className="rounded-[var(--kit-radius)] border border-ink-600 bg-ink-850 px-3 py-2 text-xs text-slateish-300">Quote mode shows the cited document evidence and the claim table, and nothing else. No AI wrote any of it. Gap analysis, summary and recommendation were not requested.</p>
      {d.truncatedReason !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/40 bg-warn-500/[0.08] px-3 py-2 text-xs text-warn-500">Partial result: {d.truncatedReason}. Search fewer documents with the type filter, or ask a more specific question.</p>}
      <ClaimTable clusters={d.clusters} onCite={onCite} selectedEvidenceId={selected} />
    </div>}</SlotBody></Section>}
    {engines.gaps && hasBody(gapsSlot) && <Section title="Gap analysis" eyebrow="against the baseline you chose"><SlotBody<GapsSlotData> slot={gapsSlot} loadingLabel="Comparing claims across documents" emptyTitle="No comparable claims were found." emptyHint={filteredEmptyHint("Retrieval found nothing carrying a measurable claim with a page behind it. That is not proof the documents say nothing.")} onRetry={retry}>{(d: GapsSlotData) => <div className="space-y-3">
      {d.truncatedReason !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/40 bg-warn-500/[0.08] px-3 py-2 text-xs text-warn-500">Partial result: {d.truncatedReason}. Search fewer documents with the type filter, or ask a more specific question.</p>}
      <NamedNotRead names={d.namedNotRead} what="gap analysis" />
      <GapAnalysisCard gaps={d.gaps} documents={documents} onCite={onCite} onNominateBaseline={store.nominateBaseline} ledger={d.ledger} onCreateFinding={createReviewFinding} templates={reviewTemplates} />
      <ReviewWorkflowPanel findings={reviewFindings} total={reviewFindingsTotal} notShown={reviewFindingsNotShown} documents={documents} onUpdate={updateReviewFinding} />
      {(d.gaps.applicability === "applicable" && d.gaps.baseline !== null) && <ClaimTable clusters={d.clusters} onCite={onCite} selectedEvidenceId={selected} />}
    </div>}</SlotBody></Section>}
    {engines.market && hasBody(marketSlot) && <Section title="Public market intelligence" eyebrow="sent outside, kept apart"><SlotBody<MarketSlotData> slot={marketSlot} loadingLabel="Loading the market sample" emptyTitle="No market sample is loaded." emptyHint="No market sample is loaded and no search has returned rows, so there is nothing to show, sample or otherwise." onRetry={retry}>{(d: MarketSlotData) => <div className="space-y-3">
      {queryOutcome && <p role="status" className="rounded-[var(--kit-radius)] border border-ink-600 bg-ink-850 px-3 py-2 text-xs text-slateish-300">{queryOutcome}</p>}
      <MarketPanel findings={d.findings} egress={d.egress} onPreviewQuery={previewQuery} pendingQuery={pendingQuery} onConfirmQuery={confirmQuery} onCancelQuery={cancelQuery} />
    </div>}</SlotBody></Section>}
    {(notImplemented.length > 0 || summarySlot.s === "ready" || gapsSlot.s === "ready") && <section aria-label="Not produced by this build" className="rounded-[var(--radius-md)] border border-dashed border-ink-600 p-4"><h2 className="text-xs uppercase tracking-wide text-slateish-500">Not produced by this build</h2><ul className="mt-2 space-y-1 text-xs text-slateish-400">{notImplemented.map((s: string) => <li key={s}>{s}</li>)}<li>coverage ledger (none of these checks reports its coverage, and the list cannot be drawn without inventing the document count it opens with)</li></ul></section>}
  </>;
}

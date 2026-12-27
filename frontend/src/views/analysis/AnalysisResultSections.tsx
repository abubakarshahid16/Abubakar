import type { ReactNode } from "react";
import { AnalystAnswer } from "../../components/chat/AnalystAnswer";
import { ClaimTable } from "../../components/analysis/ClaimTable";
import { RemovedSentences } from "../../components/analysis/RemovedSentences";
import { GapAnalysisCard } from "../../components/analysis/GapAnalysisCard";
import { MarketPanel } from "../../components/analysis/MarketPanel";
import { NamedNotRead, NotGiven } from "../../components/analysis/NamedNotRead";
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
    confirmQuery, cancelQuery } = ctx;
  return <>
    {summarySlot.s === "idle" && gapsSlot.s === "idle" && <EmptyState title="Nothing has been run yet." hint="Write a question, then press Get the answer." />}
    {engines.summary && hasBody(summarySlot) && <Section title="Answer" eyebrow="from your papers"><SlotBody<SummarySlotData> slot={summarySlot} loadingLabel="Writing the answer" emptyTitle="No answer could be written for this question." emptyHint={filteredEmptyHint("Nothing was found that could be written with a page behind every sentence.")} onRetry={retry}>{(d: SummarySlotData) => <div className="space-y-3">
      {d.refusal !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">{d.refusal}</p>}
      <NamedNotRead names={d.namedNotRead} what="summary" /><NotGiven names={d.notGiven ?? []} />
      {d.read && <><AnalystAnswer analysis={d.read} /><p className="text-xs text-slateish-400">The AI read the papers and wrote this. An engineer checks it before anyone acts on it.</p></>}
      <SummaryCard result={d.result} onCite={onCite} /><RemovedSentences removed={d.removed} what="summary" />
    </div>}</SlotBody></Section>}
    {engines.recommendation && hasBody(recSlot) && <Section title="Advice" eyebrow="an engineer must check it"><SlotBody<RecommendationSlotData> slot={recSlot} loadingLabel="Writing the advice" emptyTitle="No advice was written." emptyHint={filteredEmptyHint("Nothing was found with a page behind it, so there is nothing to advise on.")} onRetry={retry}>{(d: RecommendationSlotData) => <div className="space-y-3">
      {d.refusal && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">{d.refusal}</p>}
      <NotGiven names={d.notGiven ?? []} />
      {d.recommendation && <RecommendationCard recommendation={d.recommendation} onCite={onCite} />}
      <RemovedSentences removed={d.removed} what="recommendation" />
    </div>}</SlotBody></Section>}
    {engines.quote && hasBody(gapsSlot) && <Section title="The papers' own words" eyebrow="no AI"><SlotBody<GapsSlotData> slot={gapsSlot} loadingLabel="Finding the exact words" emptyTitle="No figures to compare were found." emptyHint={filteredEmptyHint("No measurable figure with a page behind it was found. That does not prove the papers say nothing.")} onRetry={retry}>{(d: GapsSlotData) => <div className="space-y-3">
      <p className="rounded-[var(--kit-radius)] border border-ink-600 bg-ink-850 px-3 py-2 text-xs text-slateish-300">These are the papers' own words. No AI wrote any of it.</p>
      {d.truncatedReason !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/40 bg-warn-500/[0.08] px-3 py-2 text-xs text-warn-500">Not complete: {d.truncatedReason}. Choose fewer types of paper, or ask a more specific question.</p>}
      <ClaimTable clusters={d.clusters} onCite={onCite} selectedEvidenceId={selected} />
    </div>}</SlotBody></Section>}
    {engines.gaps && hasBody(gapsSlot) && <Section title="Comparison of the papers" eyebrow="against the reference you choose"><SlotBody<GapsSlotData> slot={gapsSlot} loadingLabel="Comparing the papers" emptyTitle="No figures to compare were found." emptyHint={filteredEmptyHint("No measurable figure with a page behind it was found. That does not prove the papers say nothing.")} onRetry={retry}>{(d: GapsSlotData) => <div className="space-y-3">
      {d.truncatedReason !== null && <p role="status" className="rounded-[var(--kit-radius)] border border-warn-500/40 bg-warn-500/[0.08] px-3 py-2 text-xs text-warn-500">Not complete: {d.truncatedReason}. Choose fewer types of paper, or ask a more specific question.</p>}
      <NamedNotRead names={d.namedNotRead} what="gap analysis" />
      <GapAnalysisCard gaps={d.gaps} documents={documents} onCite={onCite} onNominateBaseline={store.nominateBaseline} ledger={d.ledger} onCreateFinding={createReviewFinding} templates={reviewTemplates} />
      <ReviewWorkflowPanel findings={reviewFindings} total={reviewFindingsTotal} notShown={reviewFindingsNotShown} documents={documents} onUpdate={updateReviewFinding} />
      {(d.gaps.applicability === "applicable" && d.gaps.baseline !== null) && <ClaimTable clusters={d.clusters} onCite={onCite} selectedEvidenceId={selected} />}
    </div>}</SlotBody></Section>}
    {engines.market && hasBody(marketSlot) && <Section title="Suppliers and prices" eyebrow="kept apart from your papers"><SlotBody<MarketSlotData> slot={marketSlot} loadingLabel="Loading the examples" emptyTitle="No examples are loaded." emptyHint="There are no example rows and no search has been run." onRetry={retry}>{(d: MarketSlotData) => <div className="space-y-3">
      {queryOutcome && <p role="status" className="rounded-[var(--kit-radius)] border border-ink-600 bg-ink-850 px-3 py-2 text-xs text-slateish-300">{queryOutcome}</p>}
      <MarketPanel findings={d.findings} egress={d.egress} onPreviewQuery={previewQuery} pendingQuery={pendingQuery} onConfirmQuery={confirmQuery} onCancelQuery={cancelQuery} />
    </div>}</SlotBody></Section>}
  </>;
}

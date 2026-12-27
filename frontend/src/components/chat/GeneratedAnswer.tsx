/**
 * A written answer from the documents, laid out as a chat answer: plain text
 * with superscript source numbers, the sources as chips, one preview open at
 * a time, and "View page" for the rendered page.
 *
 * EVERY WARNING THE CARD CARRIED IS STILL HERE, word for word (that the words
 * are the AI's stands in "How I got this", AssistantAnswer): it stopped at its length limit;
 * a source did not fit the context window; a source number the model invented
 * was removed; a comparison was answered from one document. The layout moved,
 * the honesty did not.
 */
import { useState } from "react";

import type { ChatSource } from "../../types/api";
import { type AnswerView, asksForComparison, documentsAnsweredFrom, sourcesOf } from "./AnswerCardContent";
import { ComparisonScopeNotice as ComparisonScopeNoticeView } from "./ComparisonScopeNotice";
import { Markdown } from "./Markdown";
import { SourceChips, SourcePreview, previewSources } from "./SourcePreview";
import { useSideBySide } from "../review/sides";

// no model file name on the screen (owner, 27 Nov 2026): the parameter stays for callers; the name stays in the answer's technical record
export const MODEL_WORDS_LABEL = (_model?: string | null) => "Written by the AI, not the document's own words";

/** The numbers of the sources an answer names in its text or was checked against. */
export function usedSources(text: string, cited: readonly number[] = []): ReadonlySet<number> {
  // every number at the start of a mark: "[S1, S2]" names two; "S5" inside quoted words names none
  const marks = [...text.matchAll(/\[(S\d{1,3}(?:\s*(?:,|;|&|and)\s*S\d{1,3})*)/g)].map((m) => m[1]);
  return new Set([...cited, ...marks.flatMap((m) => [...m.matchAll(/S(\d{1,3})/g)].map((n) => Number(n[1])))]);
}

export function GeneratedAnswer({
  view,
  sources: meta,
  onOpenPage,
  explainsEarlier,
  question,
}: {
  view: AnswerView;
  sources?: ChatSource[];
  /** Open the rendered page for passage `index` (the evidence panel). */
  onOpenPage: (index: number) => void;
  explainsEarlier?: boolean;
  question?: string | null;
}) {
  const passages = sourcesOf(view);
  const sources = previewSources(passages, meta);
  const [open, setOpen] = useState<number | null>(null);
  const answeredFrom = documentsAnsweredFrom(view);
  const comparisonFromOneDocument = asksForComparison(question) && answeredFrom.length === 1;
  // only what the answer stands on: 38 buttons for papers it did not use hid the few that count (live, 25 Dec 2026)
  const used = usedSources(view.answer ?? "", view.cited);
  const current = open != null ? sources[open] : undefined;
  const sides = useSideBySide(); // R21: a source's page, its words boxed, in the side-by-side view

  return (
    <div>
      {explainsEarlier && (
        <p className="mb-1.5 text-xs text-slateish-500">
          An explanation of the quoted answer above. The quotation remains the
          authoritative text.
        </p>
      )}

      <Markdown
        text={view.answer ?? ""}
        onCite={(i) => setOpen((o) => (o === i ? null : i))}
        activeSource={open}
        passages={passages.map((p) => p.text)}
        visualChecks={view.visual_checks}
        evidenceSections={view.evidence_sections}
      />

      {view.truncated && (
        <p className="mt-2 rounded-[var(--radius-sm)] border border-warn-500/40 bg-warn-500/[0.08] px-2.5 py-1.5 text-xs text-warn-500">
          This answer reached its length limit and stops early. The sources below are complete: open them for the rest.
        </p>
      )}

      {comparisonFromOneDocument && <ComparisonScopeNoticeView documents={answeredFrom.length} />}

      {view.evidence_removed.length > 0 && (
        <div className="mt-2 rounded-[var(--radius-sm)] border border-warn-500/40 bg-warn-500/[0.08] px-2.5 py-1.5 text-xs text-warn-500">
          <p>
            {view.evidence_removed.length === 1
              ? "One source was too long for the AI to read in full."
              : `${view.evidence_removed.length} sources were too long for the AI to read in full.`}{" "}
            This answer was written without {view.evidence_removed.length === 1 ? "it" : "them"}.
          </p>
          <ul className="mt-1 space-y-0.5">
            {view.evidence_removed.map((e) => (
              <li key={`${e.index}-${e.filename ?? ""}`}>
                <span className="font-mono">{e.filename ?? "a source"}</span>
                {e.page_start !== null && <> p{e.page_start}</>}
                {" — "}
                {e.action === "dropped"
                  ? "not used at all"
                  : `shortened, ${e.characters_dropped.toLocaleString()} characters left out`}
              </li>
            ))}
          </ul>
        </div>
      )}

      {view.rejected_citations.length > 0 && (
        <p className="mt-2 rounded-[var(--radius-sm)] border border-danger-500/40 bg-danger-500/10 px-2 py-1.5 text-xs text-slateish-300">
          The AI used {view.rejected_citations.map((n) => `[S${n}]`).join(", ")}, which
          {view.rejected_citations.length === 1 ? " was" : " were"} not among the sources
          supplied. Removed from the answer above rather than shown to you.
        </p>
      )}

      <SourceChips sources={sources} used={used} open={open} onOpen={setOpen} />
      {current && (
        <SourcePreview
          source={current}
          onOpenPage={() => onOpenPage(open!)}
          onSideBySide={current.passage ? () => sides.open({ passage: current.passage!, quote: current.meta?.quotes?.[0] }) : undefined}
          onClose={() => setOpen(null)}
        />
      )}
      {sides.viewer}

    </div>
  );
}

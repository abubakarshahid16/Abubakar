/**
 * W17: the findings the run has stored, kept apart by stage: preliminary points kept off the sheet, and comments on the draft
 * comment sheet. Each says whether a second reader's record is stored for it. NOTHING here is approved: every line is "AI, to be
 * checked" until an engineer signs on the comment sheet. A finding opens the page it cites. While the review works none are stored,
 * and the panel says so instead of showing a made-up list.
 */
import { useState } from "react";

import type { LiveFinding } from "../../../api/documents";
import { LinkButton, ShowMore, StatusChip } from "../../kit/Kit";
import { stageWords } from "./liveWords";

const STEP = 25;

export function LiveFindings({ findings, total, byStage, note, onOpenPage }: {
  findings: LiveFinding[]; total: number | null; byStage: { draft_sheet: number; preliminary: number } | null; note: string | null;
  onOpenPage: (page: number) => void;
}) {
  const [shown, setShown] = useState(STEP);
  if (total === null) return <p className="text-sm text-slateish-300" data-testid="live-findings-none">{note ?? "Not yet available"}</p>;
  if (findings.length === 0) return <p className="text-sm text-slateish-300" data-testid="live-findings-none">This review stored no findings.</p>;
  // the counts are the server's, over every stored finding (the list below is capped)
  const on = byStage?.draft_sheet ?? null;
  const off = byStage?.preliminary ?? null;
  return (
    <div className="space-y-2 text-sm" data-testid="live-findings">
      <p className="text-slateish-200" data-testid="live-findings-counts">
        {total} stored{on !== null && off !== null ? `: ${on} on the draft comment sheet, ${off} preliminary (kept off the sheet)` : ""}. All are AI findings, to be checked; none is approved.
      </p>
      <ul className="space-y-2">
        {findings.slice(0, shown).map((f, i) => {
          const words = stageWords(f);
          return (
            <li key={`${f.stage}-${f.n}-${i}`} data-testid="live-finding" data-stage={f.stage} className="rounded-[var(--radius-sm)] border border-ink-600 p-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-slateish-100">{f.title || "Finding"}</span>
                {f.classification && <StatusChip word={f.classification} />}
              </div>
              <p className="text-xs text-slateish-300">
                {words.stage} · {words.check}
                {f.compared_by_code ? ` · compared by code: ${f.compared_by_code}` : ""}
                {f.quote_found === false ? " · quote not found on the page" : f.quote_found ? " · quote found on the page" : ""}
              </p>
              {(f.standard || f.clause) && <p className="text-xs text-slateish-300">{[f.standard, f.clause].filter(Boolean).join(" ")}</p>}
              {f.pages.length > 0 && (
                <p className="text-xs">
                  {f.pages.map((p) => (
                    <span key={p} className="me-2"><LinkButton tone="action" size="xs" onClick={() => onOpenPage(p)}>Page {p}</LinkButton></span>
                  ))}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <ShowMore shown={Math.min(shown, findings.length)} total={findings.length} step={STEP} onMore={() => setShown((n) => n + STEP)} testId="live-findings-more" />
      {total > findings.length && <p className="text-xs text-slateish-300">The list shows the first {findings.length} of {total}; the comment sheet holds all of them.</p>}
    </div>
  );
}

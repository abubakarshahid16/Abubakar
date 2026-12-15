import { useState } from "react";

import type { ComparedDocument, ComparedValue, DocumentComparison as Comparison } from "../../types/api";
import { Fold, ShowMore, Small, StatusChip, Table } from "../kit/Kit";

/**
 * Two to twenty picked papers compared (`chat_documents_compare`, package 009). Everything here was decided by code on the server:
 * the sentence that counts what was compared, the values printed after the same label in two or more papers with code's word for
 * each (the same, different, not comparable and why), and what was read of each paper (pages given, pages that could not be read,
 * pictures read by the AI). The written points above it are the answer card's own, each with its quotes.
 */
// "values match" is not a status word of the kit (plain grey): a match found by code is information, never a green "done"
const WORD: Record<ComparedValue["status"], string> = { same: "values match", different: "values differ", cannot_compare: "not comparable" };
const STEP = 10;

function pages(list: number[]): string {
  const runs: [number, number][] = [];
  for (const p of [...list].sort((a, b) => a - b)) {
    const last = runs[runs.length - 1];
    if (last && last[1] === p - 1) last[1] = p;
    else runs.push([p, p]);
  }
  return runs.map(([a, b]) => (a === b ? String(a) : `${a}-${b}`)).join(", ");
}

function readLine(d: ComparedDocument): string {
  if (d.status !== "compared") return d.status === "still being read" ? "Still being read: not compared." : "Nothing could be read: not compared.";
  const parts = [`${d.pages_given} of ${d.pages_total ?? "?"} pages given to the AI to write the points`];
  if (d.pages_cut.length) parts.push(`page ${pages(d.pages_cut)} cut with a mark`);
  if (d.pages_unread.length) parts.push(`could not read page ${pages(d.pages_unread)}`);
  if (d.pages_approximate?.length) parts.push(`page numbers approximate on page ${pages(d.pages_approximate)}`);
  if (d.picture_readings) parts.push(`${d.picture_readings} picture reading(s), AI, to be checked`);
  return parts.join("; ") + ".";
}

export function DocumentComparison({ comparison }: { comparison: Comparison }) {
  const [shown, setShown] = useState(STEP);
  const names = new Map(comparison.documents.map((d) => [d.label, d.name]));
  const rows = comparison.values.slice(0, shown).map((v, i) => ({
    key: `${v.label}-${i}`,
    cells: [
      v.label,
      <div key="word">
        <StatusChip word={WORD[v.status]} />
        {v.why ? <div className="mt-1 text-xs">{v.why}</div> : null}
      </div>,
      <ul key="cells" className="space-y-0.5">
        {v.cells.map((c, j) => (
          <li key={`${c.document_id}-${j}`}>
            {names.get(c.label) ?? c.label}: {c.value} {c.unit} (page {c.page})
            <span className="block text-xs">“{c.quote}”</span>
          </li>
        ))}
      </ul>,
    ],
  }));
  return (
    <section aria-label="How the documents compare" data-testid="documents-compare" className="mt-3 space-y-2">
      <p className="text-sm">{comparison.sentence}</p>
      {comparison.values.length > 0 && (
        <>
          <Table caption="Values compared by code" columns={["Value", "Result", "In each document"]} rows={rows} />
          <ShowMore shown={Math.min(shown, comparison.values.length)} total={comparison.values.length} step={STEP}
            onMore={() => setShown((n) => n + STEP)} testId="documents-compare-more" />
          <Small>
            Each row is one quantity in two or more documents. Its values are printed after the same words, or paired by the AI as one
            quantity (marked on the row, to be checked). Code compares the values (units converted; the same unit compared exactly). The same words or
            the AI's pairing do not prove both documents speak of the same item: an engineer checks. What agrees and what
            differs above is the AI's view; code only found its quotes on the pages.
            {comparison.values_hidden > 0 ? ` ${comparison.values_hidden} more shared values are not shown.` : ""}
          </Small>
        </>
      )}
      <Fold title="What was read of each document" testId="documents-compare-read">
        <ul className="space-y-1">
          {comparison.documents.map((d) => (
            <li key={d.document_id}>
              <span className="font-medium">{d.name}</span>
              {d.revision ? ` (revision ${d.revision})` : ""}: {readLine(d)}
            </li>
          ))}
        </ul>
      </Fold>
    </section>
  );
}

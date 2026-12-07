/**
 * One structured block of a chat answer (table, chart or diagram) in its frame: what it is, where its numbers come from, and
 * whether code found every number in those sources.
 *
 * LABEL, NEVER BLOCK: a number that is not in the cited sources does not hide the block; it says "numbers not found in the
 * sources: AI-made, to be checked". A spec that cannot be drawn shows the AI's own words (never an error page, never nothing).
 */
import type { ReactNode } from "react";

import { Notice } from "../../kit/Kit";
import { ChartBlock } from "./ChartBlock";
import { DiagramBlock } from "./DiagramBlock";
import { SortableTable } from "./SortableTable";
import {
  cellNumber, chartNumbers, checkNumbers, citedIn, parseChart, parseDiagram, parseTable,
  type NumberCheck,
} from "./visualSpec";

export type VisualKind = "chart" | "diagram" | "table";

function Frame({ label, title, sources, check, onCite, children }: {
  label: string; title?: string; sources: number[]; check: NumberCheck | null; onCite?: (index: number) => void; children: ReactNode;
}) {
  return (
    <figure className="kit-card" data-testid="visual-block" data-kind={label}>
      <figcaption className="mb-2 flex flex-wrap items-baseline gap-x-2 text-xs text-slateish-400">
        <span className="font-semibold text-slateish-200">{title || label}</span>
        <span>{title ? `${label}, made by the AI` : "made by the AI"}</span>
      </figcaption>
      {children}
      <div className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-slateish-400">
        {sources.length > 0 ? (
          <>
            <span>Made from</span>
            {sources.map((n) => (
              onCite ? (
                <button key={n} type="button" aria-label={`Source ${n}`} onClick={() => onCite(n - 1)}
                  className="rounded-[var(--radius-full)] border border-ink-600 px-1.5 font-mono text-signal-400">{n}</button>
              ) : <span key={n} className="font-mono">{n}</span>
            ))}
          </>
        ) : <span>No source named.</span>}
        {check && <NumberNote check={check} />}
      </div>
    </figure>
  );
}

function NumberNote({ check }: { check: NumberCheck }) {
  if (check.state === "found") return <span data-testid="numbers-found">Every number was found in the sources.</span>;
  if (check.state === "missing") {
    return (
      <span data-testid="numbers-missing" className="block basis-full">
        <Notice tone="warn">
          Numbers not found in the sources: {check.missing.slice(0, 6).join(", ")}{check.missing.length > 6 ? ", …" : ""}. AI-made, to be checked.
        </Notice>
      </span>
    );
  }
  return (
    <span data-testid="numbers-no-source" className="block basis-full">
      <Notice tone="warn">No source to check these numbers against. AI-made, to be checked.</Notice>
    </span>
  );
}

function Fallback({ raw, what }: { raw: string; what: string }) {
  return (
    <figure className="kit-card" data-testid="visual-fallback">
      <figcaption className="mb-1 text-xs text-slateish-400">This {what} could not be drawn. The AI's own words are shown instead.</figcaption>
      <pre className="whitespace-pre-wrap break-words text-xs text-slateish-300">{raw}</pre>
    </figure>
  );
}

export function VisualBlock({ kind, raw, passages, onCite }: {
  kind: VisualKind;
  raw: string;
  /** passages[i] is the text of source number i + 1; empty for an answer that cites nothing */
  passages: readonly string[];
  onCite?: (index: number) => void;
}) {
  if (kind === "chart") {
    const spec = parseChart(raw);
    if (!spec) return <Fallback raw={raw} what="chart" />;
    return (
      <Frame label="Chart" title={spec.title} sources={spec.sources} onCite={onCite} check={chartNumbers(spec).length ? checkNumbers(chartNumbers(spec), spec.sources, passages) : null}>
        <ChartBlock spec={spec} />
      </Frame>
    );
  }
  if (kind === "diagram") {
    const spec = parseDiagram(raw);
    if (!spec) return <Fallback raw={raw} what="diagram" />;
    return (
      <Frame label="Diagram" title={spec.title} sources={spec.sources} onCite={onCite} check={null}>
        <DiagramBlock spec={spec} />
        <p className="mt-1 text-xs text-slateish-500">A sketch of the flow the AI read from the sources, not a drawing. To be checked.</p>
      </Frame>
    );
  }
  const table = parseTable(raw.split("\n"));
  if (!table) return <Fallback raw={raw} what="table" />;
  // A table's sources are the [S#] markers in its own rows; with none, every source of the answer is searched
  const cited = citedIn(raw);
  const looked = cited.length ? cited : passages.map((_, i) => i + 1);
  const wanted = table.rows.flatMap((r) => r.map(cellNumber).filter((n): n is number => n !== null));
  return (
    <Frame label="Table" sources={cited} check={wanted.length ? checkNumbers(wanted, looked, passages) : null}>
      <SortableTable table={table} onCite={onCite} />
    </Frame>
  );
}

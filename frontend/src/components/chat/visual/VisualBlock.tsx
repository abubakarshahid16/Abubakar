/**
 * One structured block of a chat answer (table, chart or diagram) in its frame: what it is, where its numbers come from, and
 * whether code found every number in those sources.
 *
 * A CHART OR DIAGRAM SHOWS ONLY THE SERVER'S CHECK, from the message's `visual_checks` matched by the hash of the block's body
 * (backend/app/chat_visual_blocks.py); the block's own text is never read for a check. One with no server record says
 * "AI-made, not checked" and no check line. A table's numbers are checked here by the same rule (small numbers are not counted as evidence).
 *
 * LABEL, NEVER BLOCK: a number that is not in the cited sources does not hide the block; it says "numbers not found in the
 * sources: AI-made, to be checked". A spec that cannot be drawn shows the AI's own words (never an error page, never nothing).
 */
import type { ReactNode } from "react";

import { Notice } from "../../kit/Kit";
import { CalcBlock } from "./CalcBlock";
import { ChartBlock } from "./ChartBlock";
import { DiagramBlock } from "./DiagramBlock";
import { GanttBlock } from "./GanttBlock";
import { parseGantt, parseTimeline, serverSchedule } from "./ganttSpec";
import { TimelineBlock } from "./TimelineBlock";
import { SortableTable } from "./SortableTable";
import {
  cellNumber, checkNumbers, citedIn, parseCalc, parseChart, parseDiagram, parseTable, serverAgreement, serverCalc, serverCheck,
  type NumberCheck,
} from "./visualSpec";
import type { ScheduleCheck, VisualCheck } from "../../../types/api";
import { KIND_LABEL, V1Body, v1Sources, v1Title } from "./v1/RenderV1";
import { parseVisual, recordFor } from "./v1/spec";

export type VisualKind = "chart" | "diagram" | "table" | "gantt" | "timeline" | "visual" | "calc";

type Agreement = NonNullable<VisualCheck["agreement"]>;

/** The server's comparison of a chart and a table of the same answer (or of a table's total): a difference is LABELLED in words,
 *  never hidden; an agreement says how many records were compared. */
function AgreementNote({ agreement }: { agreement: Agreement }) {
  const against = agreement.against ? ` (table with columns ${agreement.against})` : "";
  if (agreement.state === "agree") {
    return (
      <span data-testid="figures-agree" className="basis-full">
        Chart and table agree{against}: {agreement.chart_rows} record{agreement.chart_rows === 1 ? "" : "s"} in the chart, {agreement.table_rows} in the table, {agreement.compared} number{agreement.compared === 1 ? "" : "s"} compared by code.
      </span>
    );
  }
  if (agreement.state === "not_compared") {
    return (
      <span data-testid="figures-not-compared" className="block basis-full">
        <Notice tone="warn">Chart and table list the same records{against}, but their numbers could not be matched column to column, so they were not compared by code. AI-made, to be checked.</Notice>
      </span>
    );
  }
  return (
    <span data-testid="figures-differ" className="block basis-full">
      <Notice tone="warn">
        Figures do not agree{against}: {agreement.differences.join("; ")}{agreement.more ? `; and ${agreement.more} more` : ""}. AI-made, to be checked.
      </Notice>
    </span>
  );
}

function Frame({ label, title, sources, check, agreement, onCite, children }: {
  label: string; title?: string; sources: number[]; check: NumberCheck | "unchecked" | null; agreement?: Agreement | null; onCite?: (index: number) => void; children: ReactNode;
}) {
  return (
    <figure className="kit-card" data-testid="visual-block" data-kind={label}>
      <figcaption className="mb-2 flex flex-wrap items-baseline gap-x-2 text-xs text-slateish-400">
        <span className="font-semibold text-slateish-200">{title || label}</span>
        <span>{(() => {
          // the server's record alone says a chart is the library's own count (never the block's text)
          const how = check && check !== "unchecked" && check.state === "counted" ? "counted by code" : "made by the AI";
          return title ? `${label}, ${how}` : how;
        })()}</span>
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
        ) : check && check !== "unchecked" && check.state === "counted" ? null : <span>No source named.</span>}
        {check && <NumberNote check={check} />}
        {agreement && <AgreementNote agreement={agreement} />}
      </div>
    </figure>
  );
}

const list = (ns: number[]) => `${ns.slice(0, 6).join(", ")}${ns.length > 6 ? ", …" : ""}`;
const small = (n: number) => (n ? ` ${n} small number${n === 1 ? "" : "s"} (0 to 10, or 100) not counted: they prove nothing.` : "");

/** The number check shown under a block: for a chart or diagram the server's stored result, for a table the same rule run here. */
function NumberNote({ check }: { check: NumberCheck | "unchecked" }) {
  if (check === "unchecked") {
    return (
      <span data-testid="numbers-unchecked" className="block basis-full">
        <Notice tone="warn">AI-made, not checked.</Notice>
      </span>
    );
  }
  if (check.state === "no_numbers") return null;
  if (check.state === "counted") {
    return (
      <span data-testid="numbers-counted">
        Counted by code: every value ({list(check.checked)}) equals the app's own count of the library{check.boundary ? ` (${check.boundary})` : ""}.
      </span>
    );
  }
  if (check.state === "found") {
    return (
      <span data-testid="numbers-found">
        Checked by code: {check.checked.length} number{check.checked.length === 1 ? "" : "s"} ({list(check.checked)}) found in the named sources.{small(check.ignored)}
      </span>
    );
  }
  if (check.state === "missing") {
    return (
      <span data-testid="numbers-missing" className="block basis-full">
        <Notice tone="warn">
          Numbers not found in the sources: {list(check.missing)}. AI-made, to be checked.{small(check.ignored)}
        </Notice>
      </span>
    );
  }
  if (check.state === "small_only") {
    return (
      <span data-testid="numbers-small-only" className="block basis-full">
        <Notice tone="warn">Only small numbers (0 to 10, or 100), which prove nothing. AI-made, to be checked.</Notice>
      </span>
    );
  }
  return (
    <span data-testid="numbers-no-source" className="block basis-full">
      <Notice tone="warn">No source to check these numbers against. AI-made, to be checked.</Notice>
    </span>
  );
}

/** The server's date check of a Gantt chart or timeline, in counts: found in the source, not found, worked out by code, owner
 *  assumption, no date. Only from the server's record; none: "AI-made, not checked" (the frame says it). */
function ScheduleNote({ schedule }: { schedule: ScheduleCheck }) {
  const items = Object.values({ ...(schedule.tasks ?? schedule.events ?? {}) });
  const n = (s: string) => items.filter((i) => i.status === s).length;
  const notFound = items.flatMap((i) => i.not_found);
  // "worked out by code" only where code computed a date from checked inputs (an undated "calculated" task is not counted)
  const byCode = items.filter((i) => (i.calculated?.length ?? 0) > 0 && !i.from_unchecked && !i.from_assumption).length;
  const fromAssumption = n("calculated_from_assumption");
  const unchecked = n("calculated_unchecked") + n("calculated_by_ai") + n("no_source");
  const parts = [
    `${n("stated_found")} found in the source`,
    byCode ? `${byCode} worked out by code` : "",
    fromAssumption ? `${fromAssumption} worked out by code from an owner-provided assumption` : "",
    n("owner_assumption") ? `${n("owner_assumption")} owner assumption` : "",
    schedule.undated.length ? `${schedule.undated.length} with no date stated` : "",
  ].filter(Boolean);
  return (
    <div className="mt-1 text-xs text-slateish-400" data-testid="schedule-check">
      <span>Dates checked by code: {parts.join(", ")}.</span>
      {notFound.length > 0 && <Notice tone="warn">Not found in the source: {notFound.slice(0, 6).join(", ")}{notFound.length > 6 ? ", …" : ""}. AI-made, to be checked.</Notice>}
      {unchecked > 0 && <Notice tone="warn">{unchecked} task(s) with dates not checked by code (no source, worked out by the AI, or worked out by code from an input not found in the source). AI, not checked.</Notice>}
      <span className="block">A date counts as found when it is printed in a cited source; a duration when its number of calendar days is (working days never count).</span>
    </div>
  );
}

function Fallback({ raw, what }: { raw: string; what: string }) {
  return (
    <figure className="kit-card" data-testid="visual-fallback">
      <figcaption className="mb-1 text-xs text-slateish-400">This {what} could not be drawn. The AI's own words are shown instead: AI-written, to be checked.</figcaption>
      <pre className="whitespace-pre-wrap break-words text-xs text-slateish-300">{raw}</pre>
    </figure>
  );
}

/** A ```visual block the screen cannot draw: it is data, not words, so it is not shown as the AI's words; its text stays in a
 * closed box (plain text, cut with a visible mark). */
function DataFallback({ raw, what = "visual" }: { raw: string; what?: string }) {
  const MAX = 4000;
  return (
    <figure className="kit-card" data-testid="visual-fallback">
      <figcaption className="mb-1 text-xs text-slateish-400">This {what} could not be drawn on this screen: AI-made, to be checked.</figcaption>
      <details className="text-xs text-slateish-400">
        <summary className="cursor-pointer">Show the data as the AI wrote it</summary>
        <pre className="whitespace-pre-wrap break-words text-xs text-slateish-300">{raw.length > MAX ? `${raw.slice(0, MAX)}… (cut: ${raw.length - MAX} more characters)` : raw}</pre>
      </details>
    </figure>
  );
}

/** A calc block's items are checked by arithmetic (CalcBlock); the frame adds only the search of its inputs in the named sources
 *  when there was one (found / missing), never the charts' "no source to check" note; no record: "AI-made, not checked". */
function calcInputsNote(check: NumberCheck | null): NumberCheck | "unchecked" | null {
  if (!check) return "unchecked";
  return check.state === "found" || check.state === "missing" ? check : null;
}

export function VisualBlock({ kind, raw, passages, checks, onCite }: {
  kind: VisualKind;
  raw: string;
  /** the server's checks of the answer's blocks (`visual_checks`); this block's is found by the hash of `raw` */
  checks?: readonly VisualCheck[];
  /** passages[i] is the text of source number i + 1; empty for an answer that cites nothing */
  passages: readonly string[];
  onCite?: (index: number) => void;
}) {
  if (kind === "visual") {
    // W19 P9-1: the visual grammar; the server's record (by hash) decides what is drawn and whether it was checked
    const spec = parseVisual(raw);
    if (!spec) return <DataFallback raw={raw} />;
    const record = recordFor(raw, checks);
    const schedule = spec.kind === "gantt" || spec.kind === "timeline";
    return (
      <Frame label={KIND_LABEL[spec.kind]} title={v1Title(spec)} sources={v1Sources(spec)} onCite={onCite} agreement={serverAgreement(raw, checks)}
        check={schedule ? (serverSchedule(raw, checks) ? null : "unchecked") : (serverCheck(raw, checks) ?? "unchecked")}>
        <V1Body spec={spec} raw={raw} record={record} checks={checks} onCite={onCite} />
        {schedule && serverSchedule(raw, checks) && <ScheduleNote schedule={serverSchedule(raw, checks)!} />}
      </Frame>
    );
  }
  if (kind === "calc") {
    // goal 6: every mark from the server's record of this block (by hash); none: "AI calculation, not checked"
    const spec = parseCalc(raw);
    if (!spec) return <DataFallback raw={raw} what="calculation" />;
    return (
      <Frame label="Calculation" sources={spec.sources} onCite={onCite} check={calcInputsNote(serverCheck(raw, checks))}>
        <CalcBlock spec={spec} record={serverCalc(raw, checks)} />
      </Frame>
    );
  }
  if (kind === "chart") {
    const spec = parseChart(raw);
    if (!spec) return <Fallback raw={raw} what="chart" />;
    return (
      <Frame label="Chart" title={spec.title} sources={spec.sources} onCite={onCite} agreement={serverAgreement(raw, checks)} check={serverCheck(raw, checks) ?? "unchecked"}>
        <ChartBlock spec={spec} />
      </Frame>
    );
  }
  if (kind === "diagram") {
    const spec = parseDiagram(raw);
    if (!spec) return <Fallback raw={raw} what="diagram" />;
    return (
      <Frame label="Diagram" title={spec.title} sources={spec.sources} onCite={onCite} check={serverCheck(raw, checks) ?? "unchecked"}>
        <DiagramBlock spec={spec} />
        <p className="mt-1 text-xs text-slateish-500">A sketch of the flow the AI read from the sources, not a drawing. To be checked.</p>
      </Frame>
    );
  }
  if (kind === "gantt" || kind === "timeline") {
    const spec = kind === "gantt" ? parseGantt(raw) : parseTimeline(raw);
    if (!spec) return <Fallback raw={raw} what={kind === "gantt" ? "Gantt chart" : "timeline"} />;
    const schedule = serverSchedule(raw, checks);
    return (
      <Frame label={kind === "gantt" ? "Gantt chart" : "Timeline"} title={spec.title} sources={spec.sources} onCite={onCite} check={schedule ? null : "unchecked"}>
        {"tasks" in spec ? <GanttBlock spec={spec} schedule={schedule} onCite={onCite} /> : <TimelineBlock spec={spec} schedule={schedule} />}
        {schedule && <ScheduleNote schedule={schedule} />}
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
    <Frame label="Table" sources={cited} agreement={serverAgreement(raw, checks)} check={wanted.length ? checkNumbers(wanted, looked, passages) : null}>
      <SortableTable table={table} onCite={onCite} />
    </Frame>
  );
}

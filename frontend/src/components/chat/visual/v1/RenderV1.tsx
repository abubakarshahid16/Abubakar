/**
 * W19 P9-1: one ```visual block (the visual grammar, version 1) drawn from the SERVER'S RECORD of it (`visual_checks`, by hash).
 *
 * A chart is drawn only from the values code worked out (`record.v1.drawn`); with no record, or a record whose shape is wrong, its
 * data is shown as a table and nothing says "checked". Every chart has "Show data". What code cleaned, worked out or could not check
 * is said in the record's own plain words (labels), never read from the block text. A schedule uses the Gantt and timeline
 * drawings of #2224 unchanged.
 */
import type { ReactNode } from "react";

import { Notice } from "../../../kit/Kit";
import { GanttBlock } from "../GanttBlock";
import { parseGantt, parseTimeline, serverSchedule } from "../ganttSpec";
import { SortableTable } from "../SortableTable";
import { TimelineBlock } from "../TimelineBlock";
import type { VisualCheck } from "../../../../types/api";
import { ArcChart, Heatmap } from "./ArcHeat";
import { Cartesian } from "./Cartesian";
import { Graph } from "./Graph";
import { cellText, guardDrawn, recordLabels, type ChartV1, type Label, type SpecV1 } from "./spec";

export const KIND_LABEL: Record<SpecV1["kind"], string> = { chart: "Chart", graph: "Diagram", table: "Table", gantt: "Gantt chart", timeline: "Timeline" };

/** Labels that ask the reader to check something; the others say what code did. */
const WARN = new Set(["verdict", "fallback", "calc_mismatch", "calc_no_formula", "calc_zero", "assumed", "stack_negative", "same_unit", "mixed_units",
  "dates_unchecked", "share_gaps", "unknown_keys", "text_cut", "controls_stripped", "rows_capped", "notes_capped", "cells_emptied", "sources_capped", "stack_ignored", "label_unreadable"]);

function Labels({ labels }: { labels: Label[] }) {
  if (!labels.length) return null;
  const warn = labels.filter((l) => WARN.has(l.code));
  const info = labels.filter((l) => !WARN.has(l.code));
  return (
    <div className="mt-2 space-y-1 text-xs" data-testid="v1-labels">
      {warn.map((l, i) => <span key={`w${i}`} className="block" data-testid={`v1-label-${l.code}`}><Notice tone="warn">{l.text}</Notice></span>)}
      {info.length > 0 && (
        <ul className="list-disc ps-5 text-slateish-400" aria-label="Worked out by code">
          {info.map((l, i) => <li key={`i${i}`} data-testid={`v1-label-${l.code}`}>{l.text}</li>)}
        </ul>
      )}
    </div>
  );
}

function chartTable(spec: ChartV1) {
  const header = spec.data.fields.map((f) => `${f.name}${f.unit ? ` (${f.unit})` : ""}${f.basis === "calculated" ? ", calculated" : f.basis === "assumed" ? ", assumed" : ""}`);
  return { header, rows: spec.data.rows.map((r) => r.map(cellText)) };
}

function ShowData({ table, caption, open = false }: { table: { header: string[]; rows: string[][] }; caption: string; open?: boolean }) {
  return (
    <details className="mt-2 text-xs text-slateish-400" open={open} data-testid="v1-show-data">
      <summary className="cursor-pointer">Show data</summary>
      <div className="mt-1"><SortableTable table={table} caption={caption} /></div>
    </details>
  );
}

function ChartBody({ spec, record }: { spec: ChartV1; record: VisualCheck | null }) {
  const drawn = record?.v1?.kind === "chart" ? guardDrawn(record.v1.drawn) : null;
  const table = chartTable(spec);
  const caption = `data of ${spec.title || "the chart"}`;
  if (!drawn) {
    return (
      <>
        <p className="mb-1 text-xs text-slateish-400" data-testid="v1-not-drawn">This chart is drawn only from the values code works out and checks on the server; none are here, so its data is shown instead.</p>
        <ShowData table={table} caption={caption} open />
      </>
    );
  }
  const chart = drawn.frame === "arc" ? <ArcChart d={drawn} /> : drawn.frame === "heat" ? <Heatmap d={drawn} /> : <Cartesian d={drawn} />;
  return <>{chart}<ShowData table={table} caption={caption} /></>;
}

export function V1Body({ spec, raw, record, checks, onCite }: {
  spec: SpecV1; raw: string; record: VisualCheck | null; checks?: readonly VisualCheck[]; onCite?: (index: number) => void;
}): ReactNode {
  let body: ReactNode;
  if (spec.kind === "chart") body = <ChartBody spec={spec} record={record} />;
  else if (spec.kind === "graph") {
    const rows = spec.edges.map((e) => [e.from, e.to, e.label ?? ""]);
    body = (
      <>
        <Graph spec={spec} />
        <p className="mt-1 text-xs text-slateish-500">A sketch the AI made of what the sources say is connected, placed by code; not a drawing. To be checked.</p>
        <ShowData table={{ header: ["From", "To", "Label"], rows }} caption="arrows of the diagram" />
      </>
    );
  } else if (spec.kind === "table") {
    const withSources = Boolean(spec.row_sources?.some((s) => s.length));
    const header = [...spec.columns.map((c) => `${c.name}${c.unit ? ` (${c.unit})` : ""}`), ...(withSources ? ["Sources"] : [])];
    const rows = spec.rows.map((r, i) => [...r.map(cellText), ...(withSources ? [(spec.row_sources?.[i] ?? []).map((n) => `[S${n}]`).join(" ")] : [])]);
    body = <SortableTable table={{ header, rows }} onCite={onCite} caption={spec.title || "table"} />;
  } else {
    const text = JSON.stringify(spec.data);
    const sched = spec.kind === "gantt" ? parseGantt(text) : parseTimeline(text);
    const schedule = serverSchedule(raw, checks);
    body = !sched ? <p className="text-xs text-slateish-400">This schedule could not be drawn.</p>
      : "tasks" in sched ? <GanttBlock spec={sched} schedule={schedule} onCite={onCite} /> : <TimelineBlock spec={sched} schedule={schedule} />;
  }
  return (
    <>
      {body}
      {spec.notes && spec.notes.length > 0 && (
        <div className="mt-2 text-xs text-slateish-400" data-testid="v1-notes">
          <span className="font-semibold">Notes by the AI (not checked against a page):</span>
          <ul className="list-disc ps-5">{spec.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
        </div>
      )}
      <Labels labels={recordLabels(record)} />
    </>
  );
}

/** The sources of a block: its own, and for a table those of its rows. */
export function v1Sources(spec: SpecV1): number[] {
  const own = spec.sources ?? [];
  const more = spec.kind === "table" ? (spec.row_sources ?? []).flat()
    : spec.kind === "gantt" || spec.kind === "timeline" ? (Array.isArray(spec.data.sources) ? spec.data.sources.filter((n): n is number => Number.isInteger(n)) : []) : [];
  return [...new Set([...own, ...more])];
}
/** The title a block shows: its own, or for a schedule the title inside its data. */
export const v1Title = (spec: SpecV1) => spec.title ?? (spec.kind === "gantt" || spec.kind === "timeline" ? (typeof spec.data.title === "string" ? spec.data.title : undefined) : undefined);

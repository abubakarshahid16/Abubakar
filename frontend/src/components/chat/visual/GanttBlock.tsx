/**
 * A Gantt chart of a chat answer, drawn as plain SVG from the block's JSON (no chart library): grouped rows that open and close,
 * bars, milestones (diamonds), dependency arrows, baseline and actual bars, a zoom from days to years, a date filter, and a table
 * of every date with its basis and sources.
 *
 * WHAT CODE WORKED OUT COMES ONLY FROM THE SERVER (`schedule`, matched by the block's hash): a calculated date, the float and the
 * critical path are drawn only when the server's record has them; a date the server did not find in the source carries a
 * "not found in the source" mark, never hidden. A task with no date is listed under "Date not stated", never placed on the axis.
 * Colours are the app's CSS variables, so the light and dark themes both apply.
 */
import { useId, useMemo, useState } from "react";

import type { ScheduleCheck, ScheduleItemCheck } from "../../../types/api";
import { Table as KitTable } from "../../kit/Kit";
import { useVisualFit } from "./fit";
import { autoZoom, basisWords, checkWords, howWords, dayOf, isoOf, PX_PER_DAY, showDate, ticks, ZOOMS, type GanttSpec, type GanttTask, type Zoom } from "./ganttSpec";

const ROW = 30;
const HEAD = 30;
const PAD = 16;
const C = {
  bar: "var(--color-signal-500)", critical: "var(--color-danger-500)", warn: "var(--color-warn-500)",
  baseline: "var(--color-slateish-500)", actual: "var(--color-info-500)", grid: "currentColor",
};

interface Drawn { task: GanttTask; start: number | null; finish: number | null; check?: ScheduleItemCheck }
type Row = { kind: "group"; id: string; label: string; depth: number; open: boolean; count: number } | { kind: "task"; d: Drawn; depth: number };

/** The dates drawn for a task: the server's (stated or worked out by code) when it has a record, else only what the AI wrote. */
function drawn(task: GanttTask, schedule: ScheduleCheck | null): Drawn {
  const rec = schedule?.tasks?.[task.id];
  let start = dayOf(rec ? rec.start : task.start);
  let finish = dayOf(rec ? rec.finish : task.finish);
  if (task.milestone) start = finish = start ?? finish;
  return { task, start, finish, check: rec };
}

function rowsOf(spec: GanttSpec, items: Drawn[], closed: Set<string>): Row[] {
  const rows: Row[] = [];
  const under = (gid: string): Drawn[] => items.filter((d) => d.task.group === gid);
  const count = (gid: string): number => under(gid).length + spec.groups.filter((g) => g.parent === gid).reduce((n, g) => n + count(g.id), 0);
  const walk = (parent: string | undefined, depth: number) => {
    for (const g of spec.groups.filter((x) => x.parent === parent)) {
      const open = !closed.has(g.id);
      rows.push({ kind: "group", id: g.id, label: g.label, depth, open, count: count(g.id) });
      if (!open) continue;
      under(g.id).forEach((d) => rows.push({ kind: "task", d, depth: depth + 1 }));
      walk(g.id, depth + 1);
    }
  };
  walk(undefined, 0);
  items.filter((d) => !d.task.group).forEach((d) => rows.push({ kind: "task", d, depth: 0 }));
  return rows;
}

function tip(d: Drawn, critical: boolean): string {
  const t = d.task;
  const when = d.start !== null && d.finish !== null && d.start !== d.finish ? `${isoOf(d.start)} to ${isoOf(d.finish)} (${d.finish - d.start} days)`
    : d.start !== null ? `${isoOf(d.start)}${t.milestone ? " (milestone)" : d.finish === null ? ", finish not stated" : ""}` : `finish ${isoOf(d.finish as number)}, start not stated`;
  const how = d.check?.how?.length ? ` ${howWords(d.check).replace(/^calculated/, "worked out").replace(/^./, (c) => c.toUpperCase())}: ${d.check.how.join("; ")}.` : "";
  const float = d.check?.total_float !== undefined ? ` Total float ${d.check.total_float} days, free float ${d.check.free_float} days${critical ? ", on the critical path" : ""}.` : "";
  const src = t.sources.length ? ` Sources ${t.sources.map((n) => `S${n}`).join(", ")}.` : "";
  return `${t.label}: ${when}. Basis: ${basisWords(t.date_basis)}; ${checkWords(d.check).text}.${how}${float}${src}`;
}

function Bar({ d, y, x, critical, onFocus }: { d: Drawn; y: number; x: (day: number) => number; critical: boolean; onFocus: (words: string | null) => void }) {
  const t = d.task;
  const warn = !d.check || ["stated_not_found", "calculated_by_ai", "calculated_unchecked", "calculated_from_assumption", "no_source"].includes(d.check.status);
  const fill = critical ? C.critical : C.bar;
  const mid = y + ROW / 2;
  const line = (a?: string, z?: string, top = 0, h = 3, colour = C.baseline, what = "") => {
    const [s, f] = [dayOf(a), dayOf(z)];
    return s !== null && f !== null ? <rect x={x(s)} y={y + top} width={Math.max(2, x(f) - x(s))} height={h} fill={colour} data-testid={what}><title>{`${what === "baseline-bar" ? "Baseline" : "Actual"}: ${a} to ${z}`}</title></rect> : null;
  };
  return (
    // focusable: a keyboard reaches each bar's details too (Tab), shown in words under the chart while it has focus
    <g role="img" tabIndex={0} aria-label={tip(d, critical)} data-testid={`gantt-bar-${t.id}`} data-critical={critical || undefined}
      onFocus={() => onFocus(tip(d, critical))} onBlur={() => onFocus(null)} className="focus:outline-2 focus:outline-[var(--focus,currentColor)]">
      <title>{tip(d, critical)}</title>
      {line(t.baseline_start, t.baseline_finish, 3, 3, C.baseline, "baseline-bar")}
      {t.milestone || d.start === null || d.finish === null ? (
        <polygon points={(() => { const cx = x((d.start ?? d.finish) as number); return `${cx},${mid - 7} ${cx + 7},${mid} ${cx},${mid + 7} ${cx - 7},${mid}`; })()}
          fill={t.milestone ? fill : "none"} stroke={warn ? C.warn : fill} strokeWidth="2" strokeDasharray={warn ? "3 2" : undefined} />
      ) : (
        <rect x={x(d.start)} y={y + 9} width={Math.max(3, x(d.finish) - x(d.start))} height={12} rx="2" fill={fill} fillOpacity="0.85"
          stroke={warn ? C.warn : "none"} strokeWidth="2" strokeDasharray={warn ? "4 2" : undefined} />
      )}
      {line(t.actual_start, t.actual_finish, 23, 4, C.actual, "actual-bar")}
    </g>
  );
}

function Table({ items, onCite }: { items: Drawn[]; onCite?: (index: number) => void }) {
  const day = (d: Drawn, v: number | null, key: string) => `${v !== null ? isoOf(v) : "not stated"}${d.check?.calculated?.includes(key) ? " (code)" : ""}`;
  const rows = items.map((d) => {
    const w = checkWords(d.check);
    const check = (
      <span className={w.warn ? "text-[var(--color-warn-500)]" : undefined}>
        {w.text}{d.check?.how?.length ? `; ${howWords(d.check)}: ${d.check.how.join("; ")}` : ""}
        {[...(d.check?.conflicts ?? []), ...(d.check?.ai_differs ?? [])].map((c) => <span key={c} className="block text-[var(--color-warn-500)]">{c}</span>)}
      </span>
    );
    const chips = d.task.sources.map((n) => onCite
      ? <button key={n} type="button" aria-label={`Source ${n}`} onClick={() => onCite(n - 1)} className="mr-1 rounded-[var(--radius-full)] border border-ink-600 px-1.5 font-mono text-signal-400">{n}</button>
      : <span key={n} className="mr-1 font-mono">{n}</span>);
    return { key: d.task.id, cells: [d.task.label, day(d, d.start, "start"), day(d, d.finish, "finish"), String(d.check?.duration_days ?? d.task.duration_days ?? ""),
      basisWords(d.task.date_basis), check, d.check?.total_float !== undefined ? `${d.check.total_float} total, ${d.check.free_float} free` : "", <>{chips}</>] };
  });
  return (
    <div className="mt-1 text-xs" data-testid="gantt-table">
      <KitTable caption="Every task with its dates, basis, check and sources" columns={["Task", "Start", "Finish", "Days", "Basis", "Check", "Float (days)", "Sources"]} rows={rows} scroll />
    </div>
  );
}

/** Plain words for the planning terms the chart uses. */
function Gloss() {
  return <span data-testid="gantt-gloss">Critical path: the tasks that cannot slip without moving the end date. Total float: the days a task can slip without delaying the end; free float: without delaying the next task.</span>;
}

function CriticalNote({ schedule }: { schedule: ScheduleCheck | null }) {
  const cp = schedule?.critical_path;
  if (!cp) return <p className="text-xs text-slateish-400">No critical path drawn: code has not checked this chart.</p>;
  if (cp.state === "computed") {
    return <p className="text-xs text-slateish-300" data-testid="critical-path">Critical path, worked out by code{cp.from_unchecked ? " from inputs not all found in the source (AI, not checked)" : cp.from_assumption ? " from owner-provided assumptions (to be checked)" : ""}: {(cp.path ?? []).join(" → ")} ({cp.project_days} days{cp.counted_from?.date ? `, counted from ${cp.counted_from.date}, ${cp.counted_from.what}` : ""}). Convention: {schedule.convention}. <Gloss /></p>;
  }
  return (
    <p className="text-xs text-slateish-400" data-testid="no-critical-path">
      No critical path drawn: {cp.reason}{cp.missing_duration.length ? ` (${cp.missing_duration.join(", ")})` : ""}.
    </p>
  );
}

/** A chart with no date at all: no axis, no controls, only the list (nothing is placed on an invented axis). */
export function Undated({ labels, notes = [] }: { labels: string[]; notes?: string[] }) {
  return (
    <div className="text-xs text-slateish-300" data-testid="gantt-undated">
      <span className="font-semibold">Date not stated</span> (not placed on a chart, never invented): {labels.join(", ")}
      {notes.length > 0 && <p className="mt-1 text-slateish-400">Notes: {notes.join("; ")}</p>}
    </div>
  );
}

export function GanttBlock({ spec, schedule, onCite }: { spec: GanttSpec; schedule: ScheduleCheck | null; onCite?: (index: number) => void }) {
  const arrowId = useId().replace(/:/g, "");
  const items = useMemo(() => spec.tasks.map((t) => drawn(t, schedule)), [spec, schedule]);
  const dated = items.filter((d) => d.start !== null || d.finish !== null);
  const undated = items.filter((d) => d.start === null && d.finish === null);
  const days = [...dated.flatMap((d) => [d.start, d.finish, ...[d.task.baseline_start, d.task.baseline_finish, d.task.actual_start, d.task.actual_finish].map(dayOf)]),
    ...spec.anchors.map((a) => dayOf(a.date))].filter((v): v is number => v !== null);
  const [lo, hi] = days.length ? [Math.min(...days), Math.max(...days)] : [0, 0];
  const [zoom, setZoom] = useState<Zoom>(autoZoom(hi - lo));
  const fit = useVisualFit();   // only a full-screen host offers room: inline keeps the ordinary size
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const d0 = (dayOf(from) ?? lo) - 1;
  const d1 = (dayOf(to) ?? hi) + 1;
  const visible = dated.filter((d) => (d.finish ?? d.start ?? 0) >= d0 && (d.start ?? d.finish ?? 0) <= d1);
  const rows = rowsOf(spec, visible, closed);
  // given room: a day scale that fills the width (beside the 12 rem task list) and rows tall enough to fill the height (less the toolbar and notes)
  const px = fit ? Math.min(60, Math.max(PX_PER_DAY[zoom], (fit.width - 192 - PAD * 2) / Math.max(1, d1 - d0))) : PX_PER_DAY[zoom];
  const row = fit ? Math.min(64, Math.max(ROW, Math.floor((fit.height - 330 - HEAD) / Math.max(1, rows.length)))) : ROW;
  const x = (day: number) => PAD + (day - d0) * px;
  const width = Math.max(320, (d1 - d0) * px + PAD * 2);
  const height = HEAD + rows.length * row + 4;
  const rowOf = new Map(rows.flatMap((r, i) => (r.kind === "task" ? [[r.d.task.id, i] as const] : [])));
  const yOf = (i: number) => HEAD + i * row;
  const computed = schedule?.critical_path?.state === "computed";
  const isCritical = (d: Drawn) => computed && Boolean(d.check?.critical);
  const toggle = (id: string) => setClosed((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const [focused, setFocused] = useState<string | null>(null);
  if (!dated.length) return <Undated labels={undated.map((d) => d.task.label)} notes={spec.notes} />;
  const summary = `Gantt chart${spec.title ? `: ${spec.title}` : ""}, ${spec.tasks.length} tasks${dated.length ? `, ${showDate(lo)} to ${showDate(hi)}` : ""}`;
  return (
    <div data-testid="gantt" className="text-slateish-300">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <div role="group" aria-label="Zoom" className="inline-flex gap-1">
          {ZOOMS.map((z) => (
            <button key={z} type="button" aria-pressed={zoom === z} onClick={() => setZoom(z)}
              className={`rounded-[var(--radius-xs)] border border-ink-600 px-1.5 ${zoom === z ? "font-semibold text-slateish-100 underline" : ""}`}>{z}</button>
          ))}
        </div>
        <label className="inline-flex items-center gap-1">From <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="rounded border border-ink-600 bg-transparent px-1" /></label>
        <label className="inline-flex items-center gap-1">To <input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="rounded border border-ink-600 bg-transparent px-1" /></label>
        {(from || to) && <button type="button" onClick={() => { setFrom(""); setTo(""); }} className="underline">All dates</button>}
        {dated.length - visible.length > 0 && <span>{dated.length - visible.length} task(s) outside the dates chosen</span>}
      </div>
      <div className="flex">
        <ul className="w-48 shrink-0 text-xs" aria-label="Tasks and groups" style={{ paddingTop: HEAD }}>
          {rows.map((r) => r.kind === "group" ? (
            <li key={`g-${r.id}`} style={{ height: row, paddingLeft: r.depth * 12 }} className="flex items-center">
              <button type="button" title={`${r.label} (${r.count})`} aria-expanded={r.open} onClick={() => toggle(r.id)} className="truncate text-left font-semibold text-slateish-200">
                <span aria-hidden="true">{r.open ? "▾" : "▸"} </span>{r.label} <span className="font-normal text-slateish-400">({r.count})</span>
              </button>
            </li>
          ) : (
            <li key={`t-${r.d.task.id}`} style={{ height: row, paddingLeft: r.depth * 12 }} className="flex flex-col justify-center leading-tight" title={r.d.task.label}>
              <span className="truncate">{r.d.task.label}</span>
              {(r.d.check?.not_found.length ?? 0) > 0 && <span className="truncate text-[10px] text-[var(--color-warn-500)]" data-testid="not-found-mark">not found in the source</span>}
            </li>
          ))}
        </ul>
        <div className="min-w-0 flex-1 overflow-x-auto" data-testid="gantt-scroll">
          <svg role="img" aria-label={summary} width={width} height={height} viewBox={`0 0 ${width} ${height}`} data-testid="gantt-svg">
            <defs>
              <marker id={`a${arrowId}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill={C.grid} /></marker>
              <marker id={`c${arrowId}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill={C.critical} /></marker>
            </defs>
            <g fontSize="10" fill={C.grid}>
              {ticks(d0, d1, zoom).map((t) => (
                <g key={t.day}><line x1={x(t.day)} x2={x(t.day)} y1={HEAD - 6} y2={height} stroke="var(--color-ink-600)" /><text x={x(t.day) + 2} y={HEAD - 10}>{t.label}</text></g>
              ))}
            </g>
            {spec.anchors.map((a) => { const day = dayOf(a.date) as number; return (
              <g key={a.id} data-testid={`anchor-${a.id}`}><line x1={x(day)} x2={x(day)} y1={HEAD} y2={height} stroke={C.actual} strokeDasharray="4 3" /><title>{`${a.label}: ${a.date} (${a.basis}; ${checkWords(schedule?.anchors[a.id]).text})`}</title></g>
            ); })}
            {visible.flatMap((d) => (d.task.depends ?? []).map((p) => {
              const [i, j] = [rowOf.get(p), rowOf.get(d.task.id)];
              const pred = items.find((it) => it.task.id === p);
              const sx = pred?.finish ?? pred?.start;
              if (i === undefined || j === undefined || sx === null || sx === undefined || d.start === null) return null;
              const crit = isCritical(d) && pred !== undefined && isCritical(pred);
              const [x1, y1, x2, y2] = [x(sx), yOf(i) + row / 2, x(d.start), yOf(j) + row / 2];
              return <path key={`${p}-${d.task.id}`} d={`M${x1},${y1} H${x1 + 6} V${y2} H${Math.max(x1 + 6, x2 - 2)}`} fill="none" stroke={crit ? C.critical : C.grid} strokeOpacity={crit ? 1 : 0.8}
                markerEnd={`url(#${crit ? "c" : "a"}${arrowId})`} data-testid="gantt-arrow" />;
            }))}
            {rows.map((r, i) => r.kind === "task" ? <Bar key={r.d.task.id} d={r.d} y={yOf(i) + (row - ROW) / 2} x={x} critical={isCritical(r.d)} onFocus={setFocused} /> : null)}
          </svg>
        </div>
      </div>
      <p className="min-h-4 text-xs text-slateish-200" aria-live="polite" data-testid="gantt-focus-detail">{focused ?? ""}</p>
      <CriticalNote schedule={schedule} />
      {undated.length > 0 && (
        <div className="mt-1 text-xs" data-testid="gantt-undated">
          <span className="font-semibold">Date not stated</span> (not placed on the chart, never invented): {undated.map((d) => d.task.label).join(", ")}
        </div>
      )}
      {spec.notes.length > 0 && <p className="mt-1 text-xs text-slateish-400">Notes: {spec.notes.join("; ")}</p>}
      <details className="mt-2 text-xs text-slateish-400">
        <summary className="cursor-pointer">Show the dates</summary>
        <Table items={items} onCite={onCite} />
      </details>
    </div>
  );
}

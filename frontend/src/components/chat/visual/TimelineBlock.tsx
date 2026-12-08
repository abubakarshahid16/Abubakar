/**
 * A timeline of a chat answer: dated events (diamonds) on one date axis, one lane per group, as plain SVG. An event with no date is
 * listed under "Date not stated", never placed. Whether a date was found in its source comes only from the server's record.
 */
import { useState } from "react";

import type { ScheduleCheck } from "../../../types/api";
import { Undated } from "./GanttBlock";
import { useVisualFit } from "./fit";
import { autoZoom, basisWords, checkWords, dayOf, PX_PER_DAY, showDate, ticks, ZOOMS, type TimelineSpec, type Zoom } from "./ganttSpec";

const LANE = 44;
const HEAD = 30;
const PAD = 24;

const CHAR_PX = 5.6;   // about one 10px character

/** A label cut to fit `room` pixels, with an ellipsis; the whole text stays in the event's tooltip. */
export function fitLabel(label: string, room: number): string {
  const max = Math.max(4, Math.floor(room / CHAR_PX));
  return label.length <= max ? label : `${label.slice(0, Math.max(1, max - 1)).trimEnd()}\u2026`;
}

export function TimelineBlock({ spec, schedule }: { spec: TimelineSpec; schedule: ScheduleCheck | null }) {
  const dated = spec.events.filter((e) => e.date);
  const undated = spec.events.filter((e) => !e.date);
  const days = [...dated.map((e) => dayOf(e.date) as number), ...spec.anchors.map((a) => dayOf(a.date) as number)];
  const [lo, hi] = days.length ? [Math.min(...days), Math.max(...days)] : [0, 0];
  const [zoom, setZoom] = useState<Zoom>(autoZoom(hi - lo));
  const fit = useVisualFit();   // only a full-screen host offers room: inline keeps the ordinary size
  const lanes = [...spec.lanes, ...(dated.some((e) => !e.lane) ? [{ id: "", label: spec.lanes.length ? "Other" : "Events" }] : [])];
  const d0 = lo - 2;
  const d1 = hi + 2;
  const px = fit ? Math.min(60, Math.max(PX_PER_DAY[zoom], (fit.width - 144 - PAD * 2) / Math.max(1, d1 - d0))) : PX_PER_DAY[zoom];
  const lane_h = fit ? Math.min(88, Math.max(LANE, Math.floor((fit.height - 250 - HEAD) / Math.max(1, lanes.length)))) : LANE;
  const x = (day: number) => PAD + (day - d0) * px;
  const width = Math.max(320, (d1 - d0) * px + PAD * 2);
  const height = HEAD + lanes.length * lane_h;
  if (!dated.length) return <Undated labels={undated.map((e) => e.label)} notes={spec.notes} />;
  const summary = `Timeline${spec.title ? `: ${spec.title}` : ""}, ${spec.events.length} events${dated.length ? `, ${showDate(lo)} to ${showDate(hi)}` : ""}`;
  return (
    <div data-testid="timeline" className="text-slateish-300">
      <div role="group" aria-label="Zoom" className="mb-2 inline-flex gap-1 text-xs">
        {ZOOMS.map((z) => (
          <button key={z} type="button" title={`Zoom: ${z}`} aria-pressed={zoom === z} onClick={() => setZoom(z)}
            className={`rounded-[var(--radius-xs)] border border-ink-600 px-1.5 ${zoom === z ? "font-semibold text-slateish-100 underline" : ""}`}>{z}</button>
        ))}
      </div>
      <div className="flex">
        <ul className="w-36 shrink-0 text-xs" aria-label="Rows of events" style={{ paddingTop: HEAD }}>
          {lanes.map((l) => <li key={l.id || "other"} style={{ height: lane_h }} title={l.label} className="flex items-center truncate font-semibold">{l.label}</li>)}
        </ul>
        <div className="min-w-0 flex-1 overflow-x-auto">
          <svg role="img" aria-label={summary} width={width} height={height} viewBox={`0 0 ${width} ${height}`} data-testid="timeline-svg">
            <g fontSize="10" fill="currentColor">
              {ticks(d0, d1, zoom).map((t) => (
                <g key={t.day}><line x1={x(t.day)} x2={x(t.day)} y1={HEAD - 6} y2={height} stroke="var(--color-ink-600)" /><text x={x(t.day) + 2} y={HEAD - 10}>{t.label}</text></g>
              ))}
            </g>
            {spec.anchors.map((a) => (
              <line key={a.id} x1={x(dayOf(a.date) as number)} x2={x(dayOf(a.date) as number)} y1={HEAD} y2={height} stroke="var(--color-info-500)" strokeDasharray="4 3"><title>{`${a.label}: ${a.date}`}</title></line>
            ))}
            {dated.map((e) => {
              const lane = Math.max(0, lanes.findIndex((l) => l.id === (e.lane ?? "")));
              const cx = x(dayOf(e.date) as number);
              const cy = HEAD + lane * lane_h + lane_h / 2;
              const w = checkWords(schedule?.events?.[e.id]);
              const words = `${e.label}: ${e.date}. Basis: ${basisWords(e.date_basis)}; ${w.text}.${e.sources.length ? ` Sources ${e.sources.map((n) => `S${n}`).join(", ")}.` : ""}`;
              return (
                <g key={e.id} role="img" aria-label={words} data-testid={`timeline-event-${e.id}`}>
                  <title>{words}</title>
                  <polygon points={`${cx},${cy - 7} ${cx + 7},${cy} ${cx},${cy + 7} ${cx - 7},${cy}`} fill="var(--color-signal-500)"
                    stroke={w.warn ? "var(--color-warn-500)" : "none"} strokeWidth="2" strokeDasharray={w.warn ? "3 2" : undefined} />
                  <text x={cx + 10} y={cy + 4} fontSize="10" fill="currentColor">{fitLabel(e.label, width - cx - 14)}</text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>
      {undated.length > 0 && (
        <p className="mt-1 text-xs" data-testid="timeline-undated"><span className="font-semibold">Date not stated</span> (never invented): {undated.map((e) => e.label).join(", ")}</p>
      )}
    </div>
  );
}

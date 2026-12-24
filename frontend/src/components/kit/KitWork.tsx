/**
 * THE SHARED KIT, third file: every kind of contractor work on one board (owner, 24 Dec 2026, 22:04 PKT: the Dashboard must show
 * "all kinds of things which a contractor asks", not only TQs and CFCs). A page gives the kinds; the board knows none by name, so a new
 * kind of work in the data stands here by itself. Styling: kitWork.css, in the kit's own colours.
 */
import type { CSSProperties, ReactNode } from "react";

import "./kitWork.css";

/** Where one piece of work stands. The order is the order of the bar. */
export type WorkStage = "app" | "engineer" | "send" | "done";
export interface WorkRow {
  id: string; name: string; sign: ReactNode;
  /** One short line under the name. */
  line: string;
  parts: Array<{ stage: WorkStage; count: number }>;
  late: number; /** What stands where the late figure would, when nothing can be late. */ lateWords: string;
  /** Nothing of this kind is held: said in words, no bar. */
  empty?: boolean;
}

const n = (value: number) => value.toLocaleString("en-US");

/** One row per kind: its name, where its work stands, and what is late. The chosen one's reason stands beside the board. */
export function WorkBoard({ label, rows, stages, chosen, onChoose, children }: {
  label: string; rows: WorkRow[]; stages: Record<WorkStage, string>; chosen: string; onChoose: (id: string) => void; children: ReactNode;
}) {
  const at = rows.findIndex((r) => r.id === chosen);
  const used = (["app", "engineer", "send", "done"] as const).filter((s) => rows.some((r) => r.parts.some((p) => p.stage === s && p.count > 0)));
  return (
    <div className="kit-work">
      <div className="kit-work__side">
        <p className="kit-legend kit-work__legend" aria-hidden="true">{used.map((s) => <span key={s}><i className={`kit-stage kit-stage--${s}`} />{stages[s]}</span>)}</p>
        <div className="kit-work__list" role="group" aria-label={label}>
          {rows.map((r, i) => {
            const parts = r.parts.filter((p) => p.count > 0);
            const said = parts.map((p) => `${n(p.count)} ${stages[p.stage].toLowerCase()}`).join(", ");
            return (
              <button key={r.id} type="button" className={`kit-part kit-work__row${r.late > 0 ? " kit-work__row--late" : ""}${r.empty ? " kit-work__row--empty" : ""}`} aria-pressed={r.id === chosen} style={{ order: i * 2 }} onClick={() => onChoose(r.id)}>
                {r.sign}
                <span className="kit-work__name"><strong>{r.name}</strong>{" "}<span>{r.line}</span></span>
                <span className={r.late > 0 ? "kit-work__late" : "kit-work__late kit-work__late--none"}>{r.late > 0 ? <><b>{n(r.late)}</b> late</> : r.lateWords}</span>
                {parts.length > 0 ? (
                  <span className="kit-work__bar">
                    <span className="sr-only">{said}</span>
                    {parts.map((p) => <span key={p.stage} aria-hidden="true" className={`kit-stage kit-stage--${p.stage}`} style={{ "--kit-share": p.count } as CSSProperties}>{n(p.count)}</span>)}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>
      <div className="kit-needs__why kit-work__why" aria-live="polite" style={{ order: at * 2 + 1 }}>{children}</div>
    </div>
  );
}

/** What came in each week, one bar a week, one colour a kind; the week's total stands over it. */
export function StackBars({ label, kinds, weeks }: {
  label: string; kinds: Array<{ id: string; name: string; tone: number }>; weeks: Array<{ key: string; name: string; about: string; counts: Record<string, number> }>;
}) {
  const sum = (c: Record<string, number>) => kinds.reduce((s, k) => s + (c[k.id] ?? 0), 0);
  const most = Math.max(1, ...weeks.map((w) => sum(w.counts)));
  return (
    <>
      <p className="kit-legend" aria-hidden="true">{kinds.map((k) => <span key={k.id}><i className={`kit-kind kit-kind--${k.tone}`} />{k.name}</span>)}</p>
      <ol className="kit-bars kit-stack" aria-label={label}>
        {weeks.map((w) => (
          <li key={w.key} className="kit-bar" title={w.about}>
            <span className="kit-bar__value" aria-hidden="true">{n(sum(w.counts))}</span>
            <span className="sr-only">{w.about}</span>
            <span className="kit-stack__track" aria-hidden="true">
              {[...kinds].reverse().map((k) => ((w.counts[k.id] ?? 0) > 0 ? <span key={k.id} className={`kit-kind kit-kind--${k.tone}`} style={{ height: `${(100 * w.counts[k.id]) / most}%` }} /> : null))}
            </span>
            <span className="kit-bar__name" aria-hidden="true">{w.name}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

/** Papers and the steps each has passed, one line a paper: a step done is filled and carries its day, the next one says who it waits for. */
export function Steps({ label, names, rows }: {
  label: string; names: string[]; rows: Array<{ key: string; name: string; note?: string; days: Array<string | null>; next: string; onOpen?: () => void }>;
}) {
  return (
    <ul className="kit-steps" aria-label={label}>
      {rows.map((r) => {
        const passed = r.days.findIndex((d) => d === null);
        const at = passed < 0 ? r.days.length : passed;
        return (
          <li key={r.key}>
            <span className="kit-steps__head">{r.onOpen ? <button type="button" className="kit-open kit-steps__name" onClick={r.onOpen}>{r.name}</button> : <span className="kit-steps__name">{r.name}</span>}{r.note ? <span className="kit-steps__note">{r.note}</span> : null}</span>
            <ol className="kit-steps__line">
              {names.map((name, i) => (
                <li key={name} className={i < at ? "kit-step kit-step--past" : i === at ? "kit-step kit-step--next" : "kit-step"}>
                  <span className="kit-step__name">{name}</span>{" "}<span className="kit-step__day">{i < at ? r.days[i] : i === at ? r.next : ""}</span>
                </li>
              ))}
            </ol>
          </li>
        );
      })}
    </ul>
  );
}

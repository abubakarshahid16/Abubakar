/**
 * THE SHARED KIT, third file: every kind of contractor work on one board (owner, 24 Dec 2026, 22:04 PKT: the Dashboard must show
 * "all kinds of things which a contractor asks", not only TQs and CFCs). A page gives the kinds; the board knows none by name, so a new
 * kind of work in the data stands here by itself. Styling: kitWork.css, in the kit's own colours.
 */
import type { CSSProperties, ReactNode } from "react";

import "./kitWork.css";

/** Where one piece of work stands. The order is the order of the bar. */
export type WorkStage = "app" | "engineer" | "send" | "record" | "done";
const STAGES = ["app", "engineer", "send", "record", "done"] as const;
export interface WorkRow {
  id: string; name: string; sign: ReactNode;
  parts: Partial<Record<WorkStage, number>>;
  /** Said in place of a bar: nothing of this kind, or no steps recorded. */
  words?: string;
  late: number; /** How long the oldest has waited, when its day is known. */ wait?: string;
  onOpen?: () => void;
}

const n = (value: number) => value.toLocaleString("en-US");

/** One line per kind, every bar on ONE scale, so a long bar is much work and a short one little; a press opens the kind's own list. */
export function WorkBoard({ id, title, rows, stages, foot }: { id: string; title: string; rows: WorkRow[]; stages: Record<WorkStage, string>; foot?: ReactNode }) {
  const sum = (r: WorkRow) => STAGES.reduce((s, k) => s + (r.parts[k] ?? 0), 0);
  const most = Math.max(1, ...rows.map(sum));
  const used = STAGES.filter((k) => rows.some((r) => (r.parts[k] ?? 0) > 0));
  return (
    <section className="kit-work" aria-labelledby={id}>
      <div className="kit-work__head"><h2 id={id}>{title}</h2>
        <p className="kit-legend" aria-hidden="true">{used.map((k) => <span key={k}><i className={`kit-portion kit-portion--${k}`} />{stages[k]}</span>)}</p></div>
      <ul className="kit-work__list">
        {rows.map((r) => {
          const said = r.words ?? STAGES.filter((k) => (r.parts[k] ?? 0) > 0).map((k) => `${n(r.parts[k]!)} ${stages[k].toLowerCase()}`).join(", ");
          const inside = <>
            {r.sign}
            <span className="kit-work__name">{r.name}</span>{" "}
            <span className="kit-work__bar">{r.words ? <span className="kit-work__words">{r.words}</span> : <>
              <span className="sr-only">{said}</span>
              {STAGES.map((k) => { const c = r.parts[k] ?? 0; return c > 0 ? <span key={k} aria-hidden="true" className={`kit-portion kit-portion--${k}`} style={{ "--kit-share": `${(100 * c) / most}%` } as CSSProperties}>{n(c)}</span> : null; })}</>}
            </span>{" "}
            <span className="kit-work__side">{r.late > 0 ? <strong className="kit-work__late">{n(r.late)} late</strong> : null}{r.late > 0 && r.wait ? " " : null}{r.wait ? <span>{r.wait}</span> : null}</span>
          </>;
          return <li key={r.id}>{r.onOpen ? <button type="button" className="kit-part kit-work__row" onClick={r.onOpen}>{inside}</button> : <div className="kit-work__row">{inside}</div>}</li>;
        })}
      </ul>
      {foot ? <p className="kit-work__foot">{foot}</p> : null}
    </section>
  );
}

export interface FirstThing { key: string; title: string; why: string; late?: boolean; rows?: Array<{ key: string; name: string; text: string; note?: string; late?: boolean; onOpen: () => void }>; /** A press on the title opens its list. */ onOpen?: () => void; /** Said when more are in the list than stand here. */ more?: string }

/** What to do first, in order: the first with its items, the others in one line each. */
export function FirstThings({ id, title, things }: { id: string; title: string; things: FirstThing[] }) {
  return (
    <section className="kit-first" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <ol>
        {things.map((t) => (
          <li key={t.key} className={t.late ? "kit-first__one kit-first__one--late" : "kit-first__one"}>
            <h3>{t.onOpen ? <button type="button" className="kit-open kit-first__title" onClick={t.onOpen}>{t.title}</button> : t.title}</h3>
            <p>{t.why}</p>
            {t.rows?.length ? <ul>{t.rows.map((r) => <li key={r.key}><span className="kit-first__name">{r.name}</span> <button type="button" className="kit-open kit-first__text" onClick={r.onOpen}>{r.text}</button>{r.note ? <span className={r.late ? "kit-first__note kit-first__note--late" : "kit-first__note"}>{r.note}</span> : null}</li>)}</ul> : null}
            {t.more && t.onOpen ? <button type="button" className="kit-open kit-first__go" onClick={t.onOpen}>{t.more}</button> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Two parts of the band beside each other on a wide window. */
export function BandPair({ children }: { children: ReactNode }) {
  return <div className="kit-band-pair">{children}</div>;
}

/** What came in each week, one bar a week, one colour a kind; the week's total stands over it. */
export function StackBars({ label, kinds, weeks }: {
  label: string; kinds: Array<{ id: string; name: string; tone: number }>; weeks: Array<{ key: string; name: string; about: string; counts: Record<string, number> }>;
}) {
  const sum = (c: Record<string, number>) => kinds.reduce((s, k) => s + (c[k.id] ?? 0), 0);
  const most = Math.max(1, ...weeks.map((w) => sum(w.counts)));
  return (
    <>
      <p className="kit-legend" aria-hidden="true">{kinds.map((k) => <span key={k.id}><i className={`kit-hue kit-hue--${k.tone}`} />{k.name}</span>)}</p>
      <ol className="kit-bars kit-stack" aria-label={label}>
        {weeks.map((w) => (
          <li key={w.key} className="kit-bar" title={w.about}>
            <span className="kit-bar__value" aria-hidden="true">{n(sum(w.counts))}</span>
            <span className="sr-only">{w.about}</span>
            <span className="kit-stack__track" aria-hidden="true">
              {[...kinds].reverse().map((k) => ((w.counts[k.id] ?? 0) > 0 ? <span key={k.id} className={`kit-hue kit-hue--${k.tone}`} style={{ height: `${(100 * w.counts[k.id]) / most}%` }} /> : null))}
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
  label: string; names: string[]; rows: Array<{ key: string; name: string; /** What tells it apart from another of the same name. */ about?: string; note?: string; days: Array<string | null>; next: string; onOpen?: () => void }>;
}) {
  return (
    <ul className="kit-steps" aria-label={label}>
      {rows.map((r) => {
        const passed = r.days.findIndex((d) => d === null);
        const at = passed < 0 ? r.days.length : passed;
        return (
          <li key={r.key}>
            <span className="kit-steps__head">{r.onOpen ? <button type="button" className="kit-open kit-steps__name" onClick={r.onOpen}>{r.name}</button> : <span className="kit-steps__name">{r.name}</span>}{r.note ? <span className="kit-steps__note">{r.note}</span> : null}{r.about ? <span className="kit-steps__about">{r.about}</span> : null}</span>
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

/**
 * THE SHARED KIT, fifth file: the parts that say where the work and the money stand (owner, 25 Dec 2026: the Dashboard in the order a manager reads):
 * a few big figures, their parts opening their own lists; what a delay costs, week by week; and days on a line of time. One question a picture.
 */
import type { ReactNode } from "react";

import "./kitStanding.css";
import "./kitWork.css"; // the colours of the shares

const n = (value: number) => value.toLocaleString("en-US");

export interface Figure { key: string; value: number; name: string; /** What it is made of, each part opening its own list. */ parts: Array<{ key: string; words: string; onOpen: () => void }>; /** Said when it is made of nothing. */ none?: string; /** What moved lately. */ change?: string; tone: "late" | "soon" | "engineer" | "send" }

/** The big figures of a page, side by side on its band; under each how large a part of `of` it is. */
export function Figures({ label, figures, of, note }: { label: string; figures: Figure[]; of: number; note?: string }) {
  return (
    <section className="kit-figures" aria-label={label}>
      <ul>
        {figures.map((f) => (
          <li key={f.key} className={`kit-figure kit-figure--${f.tone}`}>
            <span className="kit-figure__name">{f.name}</span>{" "}
            <strong className="kit-figure__value">{n(f.value)}</strong>
            <span className="kit-figure__share" aria-hidden="true"><i style={{ width: `${of > 0 ? Math.min(100, (100 * f.value) / of) : 0}%` }} /></span>{" "}
            <span className="kit-figure__words">{f.parts.length === 0 ? f.none : f.parts.map((p, i) => <span key={p.key}>{i === 0 ? "" : i === f.parts.length - 1 ? " and " : ", "}<button type="button" className="kit-open" aria-label={`${p.words}, ${f.name.toLowerCase()}`} onClick={p.onOpen}>{p.words}</button></span>)}</span>
            {f.change ? <>{" "}<span className="kit-figure__change">{f.change}</span></> : null}
          </li>
        ))}
      </ul>
      {note ? <p>{note}</p> : null}
    </section>
  );
}

const W = 640, H = 210, LEFT = 8, RIGHT = 92, TOP = 30, FLOOR = 178;
/** A sum that grows week by week up to its limit: a line with its named points. */
export function Curve({ label, points, unit }: { label: string; points: Array<{ at: number; value: number; words: string; /** Named on the chart; the others only bend the line. */ named?: boolean }>; unit: string }) {
  const end = Math.max(1, ...points.map((p) => p.at)), most = Math.max(1, ...points.map((p) => p.value));
  const x = (at: number) => LEFT + ((W - LEFT - RIGHT) * at) / end, y = (v: number) => FLOOR - ((FLOOR - TOP) * v) / most;
  const line = [{ at: 0, value: 0 }, ...points].map((p) => `${x(p.at).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  const named = points.filter((p) => p.named !== false);
  return (
    <figure className="kit-curve">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: ${named.map((p) => `${p.at} ${unit}, ${p.words}`).join("; ")}`}>
        <line className="kit-curve__floor" x1={LEFT} x2={W - 8} y1={FLOOR} y2={FLOOR} />
        <polygon className="kit-curve__area" points={`${line} ${x(end)},${FLOOR} ${LEFT},${FLOOR}`} />
        <polyline className="kit-curve__line" points={line} />
        {named.map((p) => (
          <g key={p.at}>
            <title>{`${p.at} ${unit}: ${p.words}`}</title>
            <circle className="kit-curve__dot" cx={x(p.at)} cy={y(p.value)} r={p.at === end ? 7 : 5} />
            <text className={p.at === end ? "kit-curve__value kit-curve__value--end" : "kit-curve__value"} x={p.at !== end && x(p.at) < 130 ? LEFT : x(p.at)} y={y(p.value) - 13} textAnchor={p.at === end ? "middle" : x(p.at) < 130 ? "start" : "end"}>{p.words}</text>
            <text className="kit-curve__week" x={x(p.at)} y={FLOOR + 22} textAnchor="middle">{p.at === end ? `${p.at} ${unit}` : p.at}</text>
          </g>
        ))}
      </svg>
    </figure>
  );
}

export interface Moment { key: string; when: string; name: string; words?: ReactNode; /** How far from today, in words. */ gap?: string; state?: "past" | "today" | "next" }

/** Days on a line of time, the next one marked; how far each is from today is said in words, for the line is not to scale. */
export function TimeLine({ label, moments }: { label: string; moments: Moment[] }) {
  return (
    <ol className="kit-time" aria-label={label}>
      {moments.map((m) => (
        <li key={m.key} className={m.state ? `kit-time__stop kit-time__stop--${m.state}` : "kit-time__stop"}>
          <span className="kit-time__gap">{m.gap ?? ""}</span>
          <strong className="kit-time__when">{m.when}</strong>{" "}
          <span className="kit-time__name">{m.name}</span>
          {m.words ? <>{" "}<span className="kit-time__words">{m.words}</span></> : null}
        </li>
      ))}
    </ol>
  );
}

/** A day's words: one short sentence a line, the page it stands on small under them. */
export function TimeWords({ lines, source }: { lines: string[]; source?: ReactNode }) {
  return <>{lines.map((l) => <span key={l} className="kit-time__line">{l}{" "}</span>)}{source ? <span className="kit-time__source">{source}</span> : null}</>;
}

/** One matter for somebody who has never seen it: each question with its short answer, one line each. */
export function Meaning({ rows, label }: { rows: Array<{ name: string; words: ReactNode }>; label: string }) {
  return rows.length > 0 ? <dl className="kit-meaning" aria-label={label}>{rows.map((r) => <div key={r.name}><dt>{r.name}</dt><dd>{r.words}</dd></div>)}</dl> : null;
}

/** How many days somebody has, one line each, and what to do about them. */
export function TimeLimits({ rows, note }: { rows: Array<{ key: string; name: string; words: string; source: ReactNode }>; note?: string }) {
  return <div className="kit-limits"><ul>{rows.map((r) => <li key={r.key}><strong>{r.name}:</strong> {r.words} <span className="kit-time__source">{r.source}</span></li>)}</ul>{note ? <p>{note}</p> : null}</div>;
}

/** One sum with what it is, for sums that are not to be compared or added up. */
export function Sums({ rows }: { rows: Array<{ key: string; sum: string; name: string; words: ReactNode }> }) {
  return <ul className="kit-sums">{rows.map((r) => <li key={r.key}><strong>{r.sum}</strong>{" "}<span className="kit-sums__name">{r.name}</span>{" "}<span className="kit-sums__words">{r.words}</span></li>)}</ul>;
}

/** One of a page's parts, under its own heading. */
export function PagePart({ id, title, aside, children }: { id: string; title: string; aside?: ReactNode; children: ReactNode }) {
  return <section className="kit-page-part" aria-labelledby={id}><div className="kit-decide__head"><h2 id={id} className="kit-part-title">{title}</h2>{aside}</div>{children}</section>;
}
/** What a delay costs, wide, beside what protects us. */
export function WideAndNarrow({ children }: { children: ReactNode }) {
  return <div className="kit-wide-narrow">{children}</div>;
}

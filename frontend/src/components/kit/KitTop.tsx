/**
 * THE SHARED KIT, sixth file: the first view of a manager's page (owner, 25 Dec 2026: the top must show in five seconds how we stand). What to
 * decide first, then three drawings of real figures: how many points cost or save, how much is answered, and how many days are left. A drawing
 * stands only on a counted figure; what is not known is said in words, never drawn.
 */
import type { ReactNode } from "react";

import type { Figure } from "./KitStanding";
import "./kitTop.css";
import "./kitWaiting.css";

const n = (value: number) => value.toLocaleString("en-US");

/** The one matter that comes first, as the page's own headline. */
export function TopLead({ id, tag, title, words, known, advice, who, go, onGo, eyebrow, actions, by, note, waiting = false }: { /** It is still being read: the room of a whole matter is kept. */ waiting?: boolean; /** Whose words it is, when they were made, and who checks them. */ by?: string; id: string; tag?: string; title: string; words?: string; /** A fact to know before acting. */ known?: string; /** The next step. */ advice?: string; who?: string; go?: string; onGo?: () => void; eyebrow?: string; actions?: ReactNode; note?: string }) {
  return (
    <div className={`kit-top${waiting ? " kit-top--waiting" : ""}`}>
      <div className="kit-top__text">
        {eyebrow ? <p className="kit-band__eyebrow">{eyebrow}</p> : null}
        <h1 id={id} className="kit-band__title">{tag ? <><span className="kit-top__tag">{tag}</span>{" "}</> : null}{title}</h1>
        {waiting ? <TopWait /> : null}
        {words ? <p className="kit-top__words">{words}</p> : null}
        {known ? <p className="kit-top__words"><strong>Known already:</strong> {known}</p> : null}
        {advice ? <p className="kit-top__words"><strong>What to do:</strong> {advice}</p> : null}
        {by ? <p className="kit-band__updated">{by}</p> : null}
        {go || who ? <p className="kit-top__act">{go ? <button type="button" className="kit-btn kit-btn--primary" onClick={onGo}>{go}</button> : null}{who ? <span>Who: {who}</span> : null}</p> : null}
        {note ? <p className="kit-band__updated">{note}</p> : null}
      </div>
      {actions ? <div className="kit-band__actions">{actions}</div> : null}
    </div>
  );
}

export function TopTiles({ children }: { children: ReactNode }) {
  return <div className="kit-tiles">{children}</div>;
}
export function TopTile({ title, tone, children }: { title: string; /** The middle tile is the widest. */ tone?: "wide"; children: ReactNode }) {
  return <section className={`kit-tile${tone ? ` kit-tile--${tone}` : ""}`} aria-label={title}><h2>{title}</h2>{children}</section>;
}

/** The room of a tile whose figures are still read. */
export const TopWait = () => <div className="kit-top__wait" aria-hidden="true"><i /><i /><i /></div>;

export interface TallyRow { key: "lose" | "save" | "delay"; value: number; words: string; /** What they are called. */ names: string[]; /** What stands beside them without a proof. */ more?: string; /** Said when there is none. */ none: string; onOpen: () => void }
/** How many points are of each kind, one block a point; each row goes to its points. */
export function Tally({ rows }: { rows: TallyRow[] }) {
  return (
    <ul className="kit-tally">
      {rows.map((r) => (
        <li key={r.key} className={`kit-tally__row kit-tally__row--${r.key}`}>
          <button type="button" className="kit-open" onClick={r.onOpen}>
            {r.value > 0 ? <><strong>{n(r.value)}</strong> <span className="kit-tally__words">{r.words}</span><span className="kit-tally__blocks" aria-hidden="true">{Array.from({ length: Math.min(r.value, 12) }, (_, i) => <i key={i} />)}</span> <span className="kit-tally__names">{r.names.slice(0, 2).join("; ")}{r.names.length > 2 ? `; and ${r.names.length - 2} more` : ""}</span></> : r.none ? <span className="kit-tally__words">{r.none}</span> : null}
            {r.more ? <span className="kit-tally__names">{r.more}</span> : null}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** What a figure is made of, each part opening its own list, and what moved lately. */
const Made = ({ r }: { r: Figure }) => <>: {r.parts.map((p, i) => <span key={p.key}>{i === 0 ? "" : i === r.parts.length - 1 ? " and " : ", "}<button type="button" className="kit-open" aria-label={`${p.words}, ${r.name.toLowerCase()}`} onClick={p.onOpen}>{p.words}</button></span>)}{r.change ? `, ${r.change}` : ""}</>;

/** One whole and its parts, each part counted once; under it what each part is made of, every number opening its own list. */
export function Whole({ label, parts, rows }: { label: string; parts: Array<{ key: "done" | "late" | "soon" | "rest"; value: number; words: string }>; rows: Figure[] }) {
  const used = parts.filter((p) => p.value > 0);
  return (
    <>
      <div className="kit-whole" role="img" aria-label={`${label}: ${used.map((p) => `${n(p.value)} ${p.words}`).join(", ")}`}>
        {used.map((p) => <span key={p.key} className={`kit-whole__part kit-whole__part--${p.key}`} style={{ flexGrow: p.value }}><b>{n(p.value)}</b></span>)}
      </div>
      <ul className="kit-whole__rows">
        {used.map((p) => { const r = rows.find((x) => x.key === p.key); return <li key={p.key} className={`kit-whole__key kit-whole__key--${p.key}`}><span><strong>{n(p.value)}</strong> {p.words}{r ? <Made r={r} /> : null}</span></li>; })}
        {rows.filter((r) => r.value > 0 && !used.some((p) => p.key === r.key)).map((r) => <li key={r.key} className="kit-whole__of"><strong>{n(r.value)}</strong> {r.name.charAt(0).toLowerCase() + r.name.slice(1)}<Made r={r} /></li>)}
      </ul>
    </>
  );
}

/** How many days are left until something runs out, and how much of the time is used up when its first day is known. */
export function DaysLeft({ left, of, name, when, words, go, onGo }: { left: number; of?: number; name: string; when: string; /** What it means for the reader. */ words?: string; go: string; onGo: () => void }) {
  return (
    <div className="kit-days-left">
      <p><strong>{left === 0 ? "Today" : n(left)}</strong>{left === 0 ? "" : left === 1 ? " day left" : " days left"}</p>
      {of && of >= left ? <span className="kit-days-left__bar" role="img" aria-label={`${n(of - left)} of ${n(of)} days are used`}><i style={{ width: `${(100 * (of - left)) / of}%` }} /></span> : null}
      <p className="kit-days-left__name">{name}</p>
      <p>{when}{words ? `. ${words}` : ""}</p>
      <button type="button" className="kit-open" onClick={onGo}>{go}</button>
    </div>
  );
}

/**
 * THE SHARED KIT, fourth file: the parts of a manager's page (owner, 25 Dec 2026: the status board was "difficult for a manager"): how much
 * waits for us, what to decide, and one door to every list. A page gives the words and figures; nothing here knows a kind of work by name.
 */
import type { CSSProperties, ReactNode } from "react";

import { Fold } from "./Kit";
import "./kitManager.css";
import "./kitWork.css"; // the colours of the shares

const n = (value: number) => value.toLocaleString("en-US");

export interface OpenShare { key: string; value: number; words: string; note?: string }

/** Every open question as one bar, each share under its own word. */
export function OpenBar({ id, title, shares }: { id: string; title: string; shares: OpenShare[] }) {
  const used = shares.filter((s) => s.value > 0);
  return (
    <section className="kit-open-bar" aria-labelledby={id} style={{ "--kit-parts": used.map((s) => `minmax(min(122px, ${used.length > 3 ? 22 : 30}%), ${s.value}fr)`).join(" ") } as CSSProperties}>
      <h2 id={id}>{title}</h2>
      {used.map((s) => (
        <p key={s.key} className="kit-open-bar__share">
          <strong className={`kit-portion kit-portion--${s.key}`}>{n(s.value)}</strong>{" "}
          <span>{s.words}</span>{s.note ? <> <small>{s.note}</small></> : null}
        </p>
      ))}
    </section>
  );
}

export interface Decision {
  key: string; title: string; stake?: string; /** Who says so and when, under the card. */ note?: string; /** The reason and the papers, folded under the card. */ why?: ReactNode; /** The longer reason, said when pointed at. */ detail?: string; sign?: ReactNode;
  /** By when, in two or three words. */ when?: string; tone?: "late" | "soon";
  /** What we recommend, in a line. */ advice?: string; /** A fact to know before acting, found by code; it is no advice. */ known?: string;
  /** Who has it; undefined while it is not known whether anybody is named. `onName`: nobody is, and this reader may name somebody. */ who?: string; onName?: () => void;
  /** What nobody has yet, on a line of its own; pressed, this reader names somebody. */ missing?: string; onMissing?: () => void;
  go?: string; onGo?: () => void;
  /** Smaller points of the same matter, folded under a line that names them. */ also?: Array<{ key: string; title: string; words?: string }>;
  /** The first few it is about, each opening its own page. */ about?: Array<{ key: string; name: string; title?: string; onOpen: () => void }>;
}

/** At most three decisions beside each other; what comes after them in one line. */
export function Decisions({ id, title, lead, ranked, decisions, then, aside, children }: {
  id: string; /** Numbered: the first one comes first. */ ranked?: boolean; title: string; /** What they come to, in one sentence. */ lead?: string; decisions: Decision[]; then?: Array<{ key: string; title: string; detail?: string; onOpen: () => void }>; aside?: ReactNode; /** Said of all of them together. */ children?: ReactNode;
}) {
  return (
    <section className="kit-decide" aria-labelledby={id}>
      <div className="kit-decide__head"><h2 id={id} className="kit-part-title">{title}</h2>{aside ? <div className="kit-decide__aside">{aside}</div> : null}</div>
      {lead ? <p className="kit-decide__lead">{lead}</p> : null}
      {decisions.length > 0 ? <ol className={`kit-decide__cards${ranked ? " kit-decide__cards--ranked" : ""}`}>
        {decisions.map((d) => (
          <li key={d.key} className={`kit-decision${!d.sign && d.tone === "late" ? " kit-decision--late" : ""}`}>
            {d.sign || d.when ? <div className="kit-decision__top"><span aria-hidden="true">{d.sign}</span>{d.when ? <span className={`kit-decision__when${d.tone ? ` kit-decision__when--${d.tone}` : ""}`}>{d.when}</span> : null}</div> : null}
            <h3>{d.title}</h3>
            {d.stake ? <p className="kit-decision__stake" title={d.detail}>{d.stake}</p> : null}
            {d.about?.length ? <ul className="kit-decision__about">{d.about.map((a) => <li key={a.key}><button type="button" className="kit-open" title={a.title} onClick={a.onOpen}>{a.name}</button></li>)}</ul> : null}
            {d.known ? <p className="kit-decision__advice"><strong>Known already:</strong> {d.known}</p> : null}
            {d.advice ? <p className="kit-decision__advice"><strong>Our advice:</strong> {d.advice}</p> : null}
            {d.who ? <p className="kit-decision__who"><strong>Who:</strong> {d.onName ? <button type="button" className="kit-link kit-link--action" aria-label={`${d.who}: ${d.title}`} onClick={d.onName}>{d.who}</button> : d.who}</p> : null}
            {d.missing ? <p className="kit-decision__who">{d.onMissing ? <button type="button" className="kit-link kit-link--action" aria-label={`${d.missing}: ${d.title}`} onClick={d.onMissing}>{d.missing}</button> : d.missing}</p> : null}
            {d.note ? <p className="kit-decision__who">{d.note}</p> : null}
            {d.go ? <button type="button" className="kit-btn kit-btn--primary kit-decision__go" onClick={d.onGo}>{d.go}</button> : null}
            {d.also?.length ? <div className="kit-decision__why"><Fold title={`Also part of this: ${d.also.map((a) => a.title).join("; ")}`}><ul className="kit-decision__also">{d.also.map((a) => <li key={a.key}><strong>{a.title}</strong>{a.words ? <> {a.words}</> : null}</li>)}</ul></Fold></div> : null}
            {d.why ? <div className="kit-decision__why"><Fold title="Why">{d.why}</Fold></div> : null}
          </li>
        ))}
      </ol> : null}
      {children}
      {then?.length ? <div className="kit-decide__then"><h3>After that</h3><ul>{then.map((t) => <li key={t.key}><button type="button" className="kit-part" title={t.detail} onClick={t.onOpen}>{t.title}</button></li>)}</ul></div> : null}
    </section>
  );
}

export interface Door { key: string; name: string; value: number; sign: ReactNode; words?: string; late?: boolean; onOpen?: () => void }

/** One door a list, with the number of what stands in it and the one thing worth knowing about it. */
export function Doors({ id, title, doors, children }: { id: string; title: string; doors: Door[]; children?: ReactNode }) {
  return (
    <section className="kit-doors" aria-labelledby={id}>
      <h2 id={id} className="kit-part-title">{title}</h2>
      <ul>
        {doors.map((d) => {
          const inside = <>{d.sign}<span className="kit-door__text"><span className="kit-door__name">{d.name}</span>{" "}<strong>{n(d.value)}</strong>{d.words ? <>{" "}<span className={d.late ? "kit-door__words kit-door__words--late" : "kit-door__words"}>{d.words}</span></> : null}</span></>;
          return <li key={d.key}>{d.onOpen ? <button type="button" className="kit-part kit-door" onClick={d.onOpen}>{inside}</button> : <div className="kit-door kit-door--shut">{inside}</div>}</li>;
        })}
      </ul>
      {children}
    </section>
  );
}

/** What is new since this reader was last here, in one line. */
export function News({ title, items, more }: { title: string; /** Said when more is listed further down. */ more?: string; items: Array<{ key: string; text: string; onOpen?: () => void }> }) {
  return (
    <section className="kit-new" aria-label={title}>
      <h2>{title}</h2>
      <ul>{items.map((i) => <li key={i.key}>{i.onOpen ? <button type="button" className="kit-open" onClick={i.onOpen}>{i.text}</button> : i.text}</li>)}{more ? <li>{more}</li> : null}</ul>
    </section>
  );
}

/** Two findings beside each other where there is room. */
export function Pair({ children }: { children: ReactNode }) {
  return <div className="kit-two">{children}</div>;
}
/** A part made for the dark band, standing on a card. */
export function OnCard({ children }: { children: ReactNode }) {
  return <div className="kit-insight kit-on-card">{children}</div>;
}
/** Which of a page's lists stands under it: over the page's own title, one press each. */
export function PageSwitch({ label, choices }: { label: string; choices: Array<{ name: string; chosen: boolean; onChoose: () => void }> }) {
  return (
    <div className="kit-page-switch" role="group" aria-label={label}>
      {choices.map((c) => <button key={c.name} type="button" className="kit-part kit-count-chip" aria-pressed={c.chosen} onClick={c.onChoose}>{c.name}</button>)}
    </div>
  );
}

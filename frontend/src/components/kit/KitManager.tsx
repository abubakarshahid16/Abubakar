/**
 * THE SHARED KIT, fourth file: the parts of a manager's page (owner, 25 Dec 2026: the status board was "difficult for a manager"): how much
 * waits for us, what to decide, and one door to every list. A page gives the words and figures; nothing here knows a kind of work by name.
 */
import { Film } from "./Film";
import { ProjectName } from "./ProjectName";
import { useId, type CSSProperties, type ReactNode } from "react";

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
  key: string; title: string; /** The first of all: it alone has the full button. */ first?: boolean; /** False: nothing on record proves it; a fold that holds it says so. */ proven?: boolean; stake?: string; /** Who says so and when, under the card. */ note?: string; /** The reason and the papers, folded under the card. */ why?: ReactNode; /** The longer reason, said when pointed at. */ detail?: string; sign?: ReactNode;
  /** By when, in two or three words. */ when?: string; tone?: "late" | "soon";
  /** What we recommend, in a line. */ advice?: string; /** A fact to know before acting, found by code; it is no advice. */ known?: string;
  /** Who has it; undefined while it is not known whether anybody is named. `onName`: nobody is, and this reader may name somebody. */ who?: string; onName?: () => void;
  /** What nobody has yet, on a line of its own; pressed, this reader names somebody. */ missing?: string; onMissing?: () => void;
  go?: string; onGo?: () => void;
  /** The amount it is about, or that none is proven. */ sum?: string;
  /** Other points of the same matter, whole, folded under a line that names them. */ also?: Decision[];
  /** The first few it is about, each opening its own page. */ about?: Array<{ key: string; name: string; title?: string; onOpen: () => void }>;
}

const foldName = (d: Decision) => (d.proven === false ? `${d.title} (not proven)` : d.title);
function DecisionBody({ d }: { d: Decision }) {
  return (
    <>
      {d.sign || d.when ? <div className="kit-decision__top"><span aria-hidden="true">{d.sign}</span>{d.when ? <span className={`kit-decision__when${d.tone ? ` kit-decision__when--${d.tone}` : ""}`}>{d.when}</span> : null}</div> : null}
      <h3>{d.title}</h3>
      {d.stake ? <p className="kit-decision__stake" title={d.detail}>{d.stake}</p> : null}
      {d.sum ? <p className="kit-decision__sum"><strong>Sum:</strong> {d.sum}</p> : null}
      {d.about?.length ? <ul className="kit-decision__about">{d.about.map((a) => <li key={a.key}><button type="button" className="kit-open" title={a.title} onClick={a.onOpen}>{a.name}</button></li>)}</ul> : null}
      {d.known ? <p className="kit-decision__advice"><strong>Known already:</strong> {d.known}</p> : null}
      {d.advice ? <p className="kit-decision__advice"><strong>Our advice:</strong> {d.advice}</p> : null}
      {d.who ? <p className="kit-decision__who"><strong>Who:</strong> {d.onName ? <button type="button" className="kit-link kit-link--action" aria-label={`${d.who}: ${d.title}`} onClick={d.onName}>{d.who}</button> : d.who}</p> : null}
      {d.missing ? <p className="kit-decision__who">{d.onMissing ? <button type="button" className="kit-link kit-link--action" aria-label={`${d.missing}: ${d.title}`} onClick={d.onMissing}>{d.missing}</button> : d.missing}</p> : null}
      {d.note ? <p className="kit-decision__who">{d.note}</p> : null}
      {d.go ? <button type="button" className="kit-btn kit-btn--primary kit-decision__go" onClick={d.onGo}>{d.go}</button> : null}
      {d.also?.length ? <div className="kit-decision__why"><Fold title={`Also part of this: ${d.also.map(foldName).join("; ")}`}><MoreDecisions decisions={d.also} /></Fold></div> : null}
      {d.why ? <div className="kit-decision__why"><Fold title="Why">{d.why}</Fold></div> : null}
    </>
  );
}
/** The same card on one glance: its title beside its mark, and who acts beside the button. Only the first matter of all has the full button. */
function DecisionLine({ d, title: Title }: { d: Decision; title: "h4" | "h5" }) {
  return (
    <>
      <div className="kit-line__head"><Title>{d.title}</Title>{d.when ? <span className={`kit-decision__when${d.tone ? ` kit-decision__when--${d.tone}` : ""}`}>{d.when}</span> : null}</div>
      {d.stake || d.sum ? <p className="kit-decision__stake" title={d.detail}>{d.stake}{d.sum ? <> <strong>Sum:</strong> {d.sum}.</> : null}</p> : null}
      {d.about?.length ? <ul className="kit-decision__about">{d.about.map((a) => <li key={a.key}><button type="button" className="kit-open" title={a.title} onClick={a.onOpen}>{a.name}</button></li>)}</ul> : null}
      {d.known ? <p className="kit-decision__advice"><strong>Known already:</strong> {d.known}</p> : null}
      {d.advice ? <p className="kit-decision__advice"><strong>What to do:</strong> {d.advice}</p> : null}
      {d.note ? <p className="kit-line__note">{d.note}</p> : null}
      <div className="kit-line__foot">
        <span>{d.who ? <><strong>Who:</strong> {d.onName ? <button type="button" className="kit-link kit-link--action" aria-label={`${d.who}: ${d.title}`} onClick={d.onName}>{d.who}</button> : d.who}</> : null}</span>
        {d.go ? <button type="button" className={`kit-btn${d.first ? " kit-btn--primary" : ""}`} onClick={d.onGo}>{d.go}</button> : null}
      </div>
      {d.also?.length ? <Fold title={`Also part of this: ${d.also.map(foldName).join("; ")}`}><MoreDecisions decisions={d.also} /></Fold> : null}
      {d.why ? <Fold title="Why">{d.why}</Fold> : null}
    </>
  );
}
/** Points behind a fold, each as whole as the first one. */
function MoreDecisions({ decisions }: { decisions: Decision[] }) {
  return <ul className="kit-decision__also">{decisions.map((d) => <li key={d.key}><DecisionLine d={d} title="h5" /></li>)}</ul>;
}

export interface Question { key: string; tone: "lose" | "save" | "delay" | "right"; ask: string; /** The most important first. */ points: Decision[]; /** Said when there is no point. */ none: string }
/** A folded point: its name, for the first matter what else belongs to it, and when. */
const foldTitle = (d: Decision) => `${foldName(d)}${d.first && d.also?.length ? `, with: ${d.also.map(foldName).join("; ")}` : ""}${d.when ? ` (${d.when.charAt(0).toLowerCase() + d.when.slice(1)})` : ""}`;
/** The matter that leads the page is told whole at its top: where its question has another point, that one is told here and the first is folded. */
const atTheTop = (points: Decision[]) => (points[0]?.first && points[1] && points[1].proven !== false ? [points[1], points[0], ...points.slice(2)] : points);
/** One matter seen from the reader's own interest: a few questions, each with its most important point and the others folded under it. */
export function Questions({ id, title, lead, aside, questions, children }: { id: string; title: string; lead?: string; aside?: ReactNode; questions: Question[]; children?: ReactNode }) {
  return (
    <section className="kit-decide" aria-labelledby={id}>
      <div className="kit-decide__head"><h2 id={id} className="kit-part-title">{title}</h2>{aside ? <div className="kit-decide__aside">{aside}</div> : null}</div>
      {lead ? <p className="kit-decide__lead">{lead}</p> : null}
      <div className="kit-asks">
        {questions.map(({ points, ...q }) => ({ ...q, points: atTheTop(points) })).map((q) => (
          <section key={q.key} className={`kit-asks__one kit-asks__one--${q.tone}`} aria-labelledby={`${id}-${q.key}`}>
            <h3 id={`${id}-${q.key}`} tabIndex={-1}>{q.ask}</h3>
            {q.points[0]?.first ? <><p className="kit-asks__none">The first matter of the day. It is told at the top of this page.</p>{q.points[0].known ? <p className="kit-asks__none"><strong>Known already:</strong> {q.points[0].known}</p> : null}</>
              : q.points[0] ? <div className="kit-line"><DecisionLine d={q.points[0]} title="h4" /></div> : <p className="kit-asks__none">{q.none}</p>}
            {q.points.length > (q.points[0]?.first ? 0 : 1) ? <div className="kit-asks__more">{q.points.slice(q.points[0]?.first ? 0 : 1).map((p) => <Fold key={p.key} title={foldTitle(p)}><MoreDecisions decisions={[p]} /></Fold>)}</div> : null}
          </section>
        ))}
      </div>
      {children}
    </section>
  );
}

/** At most three decisions beside each other; what comes after them in one line. */
export function Decisions({ id, title, lead, decisions, then, aside, children }: {
  id: string; title: string; /** What they come to, in one sentence. */ lead?: string; decisions: Decision[]; then?: Array<{ key: string; title: string; detail?: string; onOpen: () => void }>; aside?: ReactNode; /** Said of all of them together. */ children?: ReactNode;
}) {
  return (
    <section className="kit-decide" aria-labelledby={id}>
      <div className="kit-decide__head"><h2 id={id} className="kit-part-title">{title}</h2>{aside ? <div className="kit-decide__aside">{aside}</div> : null}</div>
      {lead ? <p className="kit-decide__lead">{lead}</p> : null}
      {decisions.length > 0 ? <ol className="kit-decide__cards">
        {decisions.map((d) => (
          <li key={d.key} className={`kit-decision${!d.sign && d.tone === "late" ? " kit-decision--late" : ""}`}>
            <DecisionBody d={d} />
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

/** The way to each part of a long page, one press each. */
export function JumpTo({ label, places }: { label: string; places: Array<{ /** Of the part's heading; the first one that is on the page. */ ids: string[]; name: string }> }) {
  const calm = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const go = (ids: string[]) => { const at = ids.map((id) => document.getElementById(id)).find(Boolean); if (!at) return; at.tabIndex = -1; at.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" }); at.focus({ preventScroll: true }); };
  return <nav className="kit-jump" aria-label={label}><span aria-hidden="true">{label}:</span>{places.map((p) => <button key={p.name} type="button" onClick={() => go(p.ids)}>{p.name}</button>)}</nav>;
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
/** What stands under a page's points: whose words they are, what speaks against them, and how to ask again. Close lines, clear steps between them. */
export function About({ title, quiet, said, pair, children }: { title: string; /** Nothing in it must be seen at once: it stands behind its title. */ quiet: boolean; /** Said in view all the same. */ said?: ReactNode; /** The lines of each reading, one under the other. */ pair: ReactNode; children: ReactNode }) {
  const both = <div className="kit-about__pair">{pair}</div>;
  return <div className="kit-about">{said}{quiet ? <Fold title={title} testId="today-reading">{both}</Fold> : both}{children}</div>;
}
/** One reading's own lines there. */
export function AboutOne({ children }: { children: ReactNode }) {
  return <div className="kit-about__one">{children}</div>;
}
/** A page made outside the app, shown inside it. CLOSED: it runs its own parts only; it has no part in the sign-in, reads nothing of the app,
 *  opens no window and sends no form. Never add `allow-same-origin` here: with it the page could act as the person. */
export function ClosedFrame({ title, page }: { title: string; page: string }) {
  return <iframe className="kit-closed-frame" title={title} sandbox="allow-scripts" referrerPolicy="no-referrer" srcDoc={page} />;
}
/** The scene's place while nobody knows yet what stands in it. */
export const SceneRoom = () => <div className="kit-scene" aria-hidden="true" />;
/** A picture that is the card: the words stand on its calm left side (in a narrow page at its foot), and a press anywhere on it is a press on
 *  its one button. The box keeps its size while the picture loads, and without one it is a plain dark card. */
export function Scene({ title, lettering, picture, film, action, testId }: { title: string; /** The title is the project's name: in its own letters. */ lettering?: boolean; picture: string | null; /** Runs over the picture. */ film?: string; action: ReactNode; testId?: string }) {
  const id = useId();
  return (
    <section className="kit-scene" aria-labelledby={id} data-testid={testId}>
      {picture ? <img className="kit-scene__picture" src={picture} alt="" /> : null}
      <div className="kit-scene__words">
        <h2 id={id} data-lettering={lettering || undefined}>{lettering ? <ProjectName name={title} /> : title}</h2>
        {action}
      </div>
      {film ? <Film src={film} className="kit-scene__picture" /> : null}
    </section>
  );
}

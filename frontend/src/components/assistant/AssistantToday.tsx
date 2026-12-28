/**
 * The assistant's own first screen (owner, 24 Dec 2026: the old empty Chat gave no sign that an assistant is here or what it can answer):
 * a greeting, what to do first, four figures from the app's records and questions that need no typing. Every figure is a question: pressing
 * it asks Chat, whose answer holds the same number (`chat_queries.brief`). Counted by code, so it works with Claude switched off.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { AssistantBrief } from "../../types/api";
import { IDLE_MS, tabHidden } from "../../hooks/usePoll";
import { QuickAnswer } from "../chat/QuickAnswer";
import { inTurn, said, visit } from "./visit";
import "./assistant.css";

/** The opening as the server counted it, with this person's last visit and which of the questions have their turn. */
export type Opening = AssistantBrief & { since?: string | null; opened?: number };

/** What the assistant shows before anyone asks; null while it loads, when the app keeps no technical queries and when it cannot be read. Counted at
 *  each opening, and again each minute while it is looked at, so new mail shows without a press. */
export function useAssistantBrief(on: boolean, page = "", person = "", paper: string | null = null): Opening | null {
  const [brief, setBrief] = useState<Opening | null>(null);
  useEffect(() => {
    setBrief(null); // another page: never its neighbour's state under this page's name
    if (!on) return;
    let gone = false;
    const read = (again: boolean) => {
      const { since, opened } = visit(person, again);
      void api.assistantBrief({ ...(page && { page }), ...(paper && { paper }), ...(since && { since }) }).then((r) => {
        if (gone || (again && !r.ok)) return; // one minute without an answer takes nothing away
        setBrief(r.ok && r.data.on ? { ...r.data, since, opened } : null);
      });
    };
    read(false);
    const timer = window.setInterval(() => { if (!tabHidden()) read(true); }, IDLE_MS);
    return () => { gone = true; window.clearInterval(timer); };
  }, [on, page, person, paper]);
  return brief;
}

/** Questions the records answer, for a reader who does not want to type. */
export const READY_QUESTIONS: readonly string[] = [
  "How many TQs and CFCs did we receive this month?", "What is due next week?", "Latest CFC", "How old is the oldest open CFC?", "Queries per contractor",
];

export function greeting(hour: number): string {
  return hour < 5 ? "Good evening" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

export function AssistantMark() {
  return (
    <span className="assistant-mark" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M11 3l1.9 5.6L18.5 10.5l-5.6 1.9L11 18l-1.9-5.6L3.5 10.5l5.6-1.9z" /><path d="M18.5 15l.9 2.6 2.6.9-2.6.9-.9 2.6-.9-2.6-2.6-.9 2.6-.9z" /></svg>
    </span>
  );
}

/** What waits, in one line, with the list one press away. */
function Line({ text, late, onPress, disabled }: { text: string; late: boolean; onPress: () => void; disabled?: boolean }) {
  return (
    <button type="button" className="assistant-first assistant-first--line" data-late={late || undefined} disabled={disabled} onClick={onPress}>
      <span>{text}</span>{" "}<span className="assistant-first__go">Show <span aria-hidden="true">→</span></span>
    </button>
  );
}

/** What is new since this person last looked; nothing where that is not known. */
function News({ brief, now }: { brief: Opening; now: Date }) {
  if (!brief.since || !brief.changes) return null;
  return <p className="assistant-news" data-new={brief.changes.length > 0 || undefined}>{brief.changes.length > 0 ? <><strong>Since {said(brief.since, now)}:</strong> {brief.changes.join(", ")}.</> : `No new questions, letters or papers since ${said(brief.since, now)}.`}</p>;
}

function Also({ brief, onAsk, disabled }: { brief: Opening; onAsk: (question: string) => void; disabled?: boolean }) {
  return <>{(brief.also ?? []).map((a) => <Line key={a.ask} text={a.text} late={a.late} disabled={disabled} onPress={() => onAsk(a.ask)} />)}</>;
}

/** What the figures cannot know, behind one line. */
function Counted({ brief }: { brief: Opening }) {
  if (!brief.note && !brief.boundary) return null;
  return <details className="assistant-counted"><summary>How I counted</summary>{[brief.note, brief.boundary].map((line) => line && <p key={line} className="assistant-note">{line}</p>)}</details>;
}

interface OpeningProps { brief: Opening; onAsk: (question: string) => void; disabled?: boolean; now?: Date }

export function AssistantToday({ brief, onAsk, disabled, limits = false, now = new Date() }: OpeningProps & { /** say here what the figures cannot know (Chat says it under its own box) */ limits?: boolean }) {
  const { first, first_ask: firstAsk } = brief;
  const figures = new Set(brief.figures.map((f) => f.ask)); // a number says it already
  return (
    <section className="assistant-today" aria-label="Your assistant">
      <header className="assistant-head">
        <AssistantMark />
        <div>
          <p className="assistant-hello" data-testid="chat-greeting">{greeting(now.getHours())}.{!brief.since && " I am your assistant."}</p>
          {brief.since && brief.changes ? <News brief={brief} now={now} /> : <p className="assistant-lead">This is where the contractors&rsquo; questions and letters stand now. Press a number, or ask me below.</p>}
        </div>
      </header>
      {first && firstAsk && (
        <button type="button" className="assistant-first" data-calm={brief.first_late === false || undefined} disabled={disabled} onClick={() => onAsk(firstAsk)}>
          <span className="assistant-first__tag">Do this first</span>
          <span className="assistant-first__words">{first}</span>
          {brief.first_why && <span className="assistant-first__why">{brief.first_why}</span>}
          <span className="assistant-first__go">{brief.first_one ? "Show me why" : "Show them"} <span aria-hidden="true">→</span></span>
        </button>
      )}
      <Also brief={{ ...brief, also: brief.also?.filter((a) => !figures.has(a.ask)) }} onAsk={onAsk} disabled={disabled} />
      <div className="assistant-figures" role="group" aria-label="Contractor questions now">
        {brief.figures.map((f) => (
          <button key={f.key} type="button" className="assistant-figure" data-kind={f.count > 0 ? f.key : "none"} disabled={disabled} onClick={() => onAsk(f.ask)}>
            <span className="assistant-figure__number">{f.count}</span>{" "}
            <span className="assistant-figure__name">{f.name}</span>{" "}
            <span className="assistant-figure__detail">{f.detail || "none"}</span>
          </button>
        ))}
      </div>
      {limits && <Counted brief={brief} />}
    </section>
  );
}

/** On a page about something else than the contractor's questions, or beside an open paper: that page's own state first, and what waits elsewhere in
 *  one line each (owner's screen of the Reviews page, 25 Dec 2026). */
export function AssistantHere({ brief, here, onAsk, now = new Date() }: OpeningProps & { here: NonNullable<AssistantBrief["here"]> }) {
  const { first, first_ask: firstAsk } = brief;
  return (
    <section className="assistant-today" aria-label="Your assistant">
      <p className="assistant-hello" data-testid="chat-greeting">{greeting(now.getHours())}.</p>
      <News brief={brief} now={now} />
      <div className="assistant-here">
        <h2 className="assistant-here__title">{here.title}</h2>
        <QuickAnswer quick={{ parts: [{ head: here.head, points: here.points }], next: null, how: [] }} />
      </div>
      {first && firstAsk && <Line text={first.split(". ")[0].replace(/\.$/, "")} late={brief.first_late !== false} onPress={() => onAsk(firstAsk)} />}
      <Also brief={brief} onAsk={onAsk} />
    </section>
  );
}

/** The questions offered now: those that fit the page and the records; the usual ones when the server names none. */
export const offered = (brief: Opening | null, usual: readonly string[]): readonly string[] => (brief?.asks?.length ? inTurn(brief.asks, brief.opened ?? 0) : usual);

/** Under the question box: the ready questions, and what the figures cannot know. */
export function AssistantQuestions({ brief, onAsk, disabled }: { brief: Opening; onAsk: (question: string) => void; disabled?: boolean }) {
  return (
    <div className="assistant-ready">
      <p className="assistant-ready__title">Or press a question</p>
      <div className="assistant-ready__list">
        {offered(brief, READY_QUESTIONS).map((q) => <button key={q} type="button" disabled={disabled} onClick={() => onAsk(q)}>{q}</button>)}
      </div>
      <Counted brief={brief} />
    </div>
  );
}

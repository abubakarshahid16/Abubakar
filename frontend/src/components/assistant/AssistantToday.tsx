/**
 * The assistant's own first screen (owner, 24 Dec 2026: the old empty Chat gave no sign that an assistant is here or what it can answer):
 * a greeting, what to do first, four figures from the app's records and questions that need no typing. Every figure is a question: pressing
 * it asks Chat, whose answer holds the same number (`chat_queries.brief`). Counted by code, so it works with Claude switched off.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { AssistantBrief } from "../../types/api";
import { QuickAnswer } from "../chat/QuickAnswer";
import "./assistant.css";

/** What the assistant shows before anyone asks; null while it loads, when the app keeps no technical queries and when it cannot be read. */
export function useAssistantBrief(on: boolean, page = ""): AssistantBrief | null {
  const [brief, setBrief] = useState<AssistantBrief | null>(null);
  useEffect(() => {
    if (!on) { setBrief(null); return; }
    setBrief(null); // another page: never its neighbour's state under this page's name
    let gone = false;
    void api.assistantBrief(page).then((r) => { if (!gone) setBrief(r.ok && r.data.on ? r.data : null); });
    return () => { gone = true; };
  }, [on, page]);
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

export function AssistantToday({ brief, onAsk, disabled, limits = false, now = new Date() }: { brief: AssistantBrief; onAsk: (question: string) => void; disabled?: boolean; /** say here what the figures cannot know (Chat says it under its own box) */ limits?: boolean; now?: Date }) {
  const { first, first_ask: firstAsk } = brief;
  return (
    <section className="assistant-today" aria-label="Your assistant">
      <header className="assistant-head">
        <AssistantMark />
        <div>
          <p className="assistant-hello" data-testid="chat-greeting">{greeting(now.getHours())}. I am your assistant.</p>
          <p className="assistant-lead">This is where the contractors&rsquo; questions{brief.letters && " and letters"} stand now. Press a number, or ask me below.</p>
        </div>
      </header>
      {first && firstAsk && (
        <button type="button" className="assistant-first" disabled={disabled} onClick={() => onAsk(firstAsk)}>
          <span className="assistant-first__tag">Do this first</span>
          <span className="assistant-first__words">{first}</span>
          <span className="assistant-first__go">Show them <span aria-hidden="true">→</span></span>
        </button>
      )}
      {brief.letters && <Line text={brief.letters.text} late={brief.letters.late > 0} disabled={disabled} onPress={() => onAsk(brief.letters!.ask)} />}
      <div className="assistant-figures" role="group" aria-label="Contractor questions now">
        {brief.figures.map((f) => (
          <button key={f.key} type="button" className="assistant-figure" data-kind={f.count > 0 ? f.key : "none"} disabled={disabled} onClick={() => onAsk(f.ask)}>
            <span className="assistant-figure__number">{f.count}</span>{" "}
            <span className="assistant-figure__name">{f.name}</span>{" "}
            <span className="assistant-figure__detail">{f.detail || "none"}</span>
          </button>
        ))}
      </div>
      {limits && brief.note && <p className="assistant-note">{brief.note}</p>}
      {limits && brief.boundary && <p className="assistant-note">{brief.boundary}</p>}
    </section>
  );
}

/** On a page about something else than the contractor's questions: that page's own state first, and what is overdue in one line (owner's screen of
 *  the Reviews page, 25 Dec 2026). */
export function AssistantHere({ brief, here, onAsk, now = new Date() }: { brief: AssistantBrief; here: NonNullable<AssistantBrief["here"]>; onAsk: (question: string) => void; now?: Date }) {
  const { first, first_ask: firstAsk } = brief;
  return (
    <section className="assistant-today" aria-label="Your assistant">
      <p className="assistant-hello" data-testid="chat-greeting">{greeting(now.getHours())}. I am your assistant.</p>
      <div className="assistant-here">
        <h2 className="assistant-here__title">{here.title}</h2>
        <QuickAnswer quick={{ parts: [{ head: here.head, points: here.points }], next: null, how: [] }} />
      </div>
      {first && firstAsk && (
        <Line text={first.split(". ")[0].replace(/\.$/, "")} late onPress={() => onAsk(firstAsk)} />
      )}
      {brief.letters && <Line text={brief.letters.text} late={brief.letters.late > 0} onPress={() => onAsk(brief.letters!.ask)} />}
    </section>
  );
}

/** Under the question box: the ready questions, and what the figures cannot know. */
export function AssistantQuestions({ brief, onAsk, disabled }: { brief: AssistantBrief; onAsk: (question: string) => void; disabled?: boolean }) {
  return (
    <div className="assistant-ready">
      <p className="assistant-ready__title">Or press a question</p>
      <div className="assistant-ready__list">
        {READY_QUESTIONS.map((q) => <button key={q} type="button" disabled={disabled} onClick={() => onAsk(q)}>{q}</button>)}
      </div>
      {brief.note && <p className="assistant-note">{brief.note}</p>}
      {brief.boundary && <p className="assistant-note">{brief.boundary}</p>}
    </div>
  );
}

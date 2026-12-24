/**
 * CLAUDE'S READING OF THE DAY, in the place of the counted things to do (coordinator, 25 Dec 2026): a time limit, a pipe metal or a safety
 * point is no count, somebody has to read for it. One press starts it. Each card says when it was made and that an engineer checks it; what
 * speaks against it is always in view. The counted things stay one press below, and stand in its place when there is no reading of today.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { readToday, startToday, type Today } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Button, Fold, Notice, Small } from "../kit/Kit";
import { Decisions } from "../kit/KitManager";
import type { Target } from "./needsYou";

const ASK_AGAIN = 5_000;
const time = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";

/** What the server holds; null when it offers nothing to this reader. */
function useToday() {
  const [today, setToday] = useState<Today | null>(null);
  const [lost, setLost] = useState(false);
  const [asked, setAsked] = useState(0);
  useEffect(() => { let here = true; void readToday().then((r) => { if (here && r.ok) setToday(r.data); }); return () => { here = false; }; }, []);
  const running = today?.state === "running";
  useEffect(() => {
    if (!running) return undefined;
    let here = true;
    // an answer that did not come is asked for again; the last known state stays
    const t = setTimeout(() => void readToday().then((r) => { if (!here) return; if (r.ok) setToday(r.data); setAsked((n) => n + 1); }), ASK_AGAIN);
    return () => { here = false; clearTimeout(t); };
  }, [running, asked]);
  const start = useCallback(async () => { setLost(false); const r = await startToday(); if (r.ok) setToday(r.data); else setLost(true); }, []);
  return { today: today?.allowed ? today : null, lost, start };
}

/** `counted` draws the things to do from the counts; the page's own buttons stand in the heading that is shown. */
export function TodayPart({ day, actions, counted, onOpen }: { day: string; actions?: ReactNode; counted: (actions?: ReactNode) => ReactNode; onOpen: (to: Target) => void }) {
  const { today: t, lost, start } = useToday();
  const [pressed, setPressed] = useState(false);
  if (!t) return <>{counted(actions)}</>;
  const fresh = t.state === "ready" && t.made_at !== null && saudiDay(t.made_at) === day && t.cards.length > 0;
  const go = async () => { setPressed(true); await start(); setPressed(false); };
  const ask = (words: string) => <p className="kit-ask"><Button onClick={() => void go()} disabled={pressed}>{words}</Button><Small>Claude reads the open questions and answers in about 2 minutes. An engineer checks what it says.</Small></p>;
  const state = t.state === "running" ? <p className="kit-ask" role="status">Claude is reading the open questions. This takes about 2 minutes; you can go on working.</p>
    : lost || t.state === "failed" ? <><Notice tone="problem" title="Claude&#8217;s reading did not work">{t.note ?? "Nothing has changed. You can ask again."}</Notice>{ask("Ask again")}</>
    : ask(fresh ? "Ask again" : "What should I decide today, and why?");
  if (!fresh) return <div>{counted(actions)}{t.state === "ready" && t.dropped > 0 ? <Small>{left(t.dropped)}</Small> : null}{state}</div>;
  const made = `Claude\u2019s reading at ${time(t.made_at!)}, an engineer checks`;
  return (
    <div>
      <Decisions id="today-title" title="What to decide today" aside={actions}
        decisions={t.cards.slice(0, 3).map((c, i) => ({ key: `${i}-${c.title}`, title: c.title, stake: c.text ?? undefined, tone: c.tone === "risk" ? "late" as const : undefined, note: made,
          about: c.questions.map((q) => ({ key: q.id, name: q.ref, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) })) }))}>
        <div className="kit-reading">
          {t.headline ? <p><strong>{t.headline}</strong></p> : null}
          {t.decide?.what ? <p><strong>To decide:</strong> {t.decide.what}{t.decide.who ? ` (${t.decide.who})` : ""}</p> : null}
          <p><strong>What speaks against this:</strong> {t.against ?? "Claude named nothing. Read the questions before you decide."}</p>
          {t.limits ? <p><strong>What Claude could not check:</strong> {t.limits}</p> : null}
          {t.dropped > 0 ? <p>{left(t.dropped)}</p> : null}
          {t.note ? <p>{t.note}</p> : null}
        </div>
      </Decisions>
      {state}
      <Fold title="Things to do, from the counts" testId="counted-fold">{counted()}</Fold>
    </div>
  );
}
const left = (n: number) => (n === 1 ? "1 point of Claude\u2019s reading is left out: its question has changed since." : `${n} points of Claude\u2019s reading are left out: their questions have changed since.`);

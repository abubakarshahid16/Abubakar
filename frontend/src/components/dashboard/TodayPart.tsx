/**
 * CLAUDE'S READING OF THE DAY, in the place of the counted things to do (coordinator, 25 Dec 2026): a time limit, a pipe metal or a safety
 * point is no count, somebody has to read for it. One press starts it. Each card says when it was made and that an engineer checks it; what
 * speaks against it is always in view. The counted things stay one press below, and stand in its place when there is no reading of today.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { readToday, startToday, type Today, type TodayCard } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Button, Fold, Notice, Small } from "../kit/Kit";
import { Decisions, Questions, type Decision, type Question } from "../kit/KitManager";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import { actOn, Why } from "./cardActs";
import type { Target } from "./needsYou";
import { longDay } from "./workTargets";

const ASK_AGAIN = 5_000;
/** The first answer is waited for before anything is drawn in its place, but not for ever. */
const FIRST_LOOK = 10_000;
const TRIES = 120; // ten minutes: a reading takes about two
const time = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";

type Read = () => ReturnType<typeof readToday>;
/** A reading the server holds; null when it offers nothing to this reader. */
export function useReading(readToday: Read, startToday: Read, /** Wait with the first look. */ on = true) {
  const [today, setToday] = useState<Today | null>(null);
  const [lost, setLost] = useState(false);
  const [asked, setAsked] = useState(0);
  const [looked, setLooked] = useState(false);
  useEffect(() => {
    if (!on) return undefined;
    let here = true;
    const enough = setTimeout(() => setLooked(true), FIRST_LOOK);
    void readToday().then((r) => { if (!here) return; if (r.ok) setToday(r.data); setLooked(true); });
    return () => { here = false; clearTimeout(enough); };
  }, [readToday, on]);
  const running = today?.state === "running" && asked < TRIES;
  useEffect(() => {
    if (!running) return undefined;
    let here = true;
    // an answer that did not come is asked for again; the last known state stays
    const t = setTimeout(() => void readToday().then((r) => { if (!here) return; if (r.ok) { setToday(r.data); setLost(false); } setAsked((n) => n + 1); }), ASK_AGAIN);
    return () => { here = false; clearTimeout(t); };
  }, [running, asked, readToday]);
  const start = useCallback(async () => { setLost(false); setAsked(0); const r = await startToday();
    if (r.ok) { setToday(r.data); return; }
    // the answer was lost, the start perhaps not: look before saying so, or a second press would start a second one
    const now = await readToday();
    if (now.ok) setToday(now.data);
    setLost(!(now.ok && now.data.state === "running"));
  }, [readToday, startToday]);
  return { today: today?.allowed ? today : null, /** Nothing is known yet: what is drawn now would change under the reader\u2019s hand. */ waiting: !looked, lost: lost || (today?.state === "running" && !running), start };
}

/** What Claude says of it as a whole. */
/** `by`: who read it and when, where no card says so. */
export function Said({ t, by, whole = t.headline !== null }: { t: Today; by?: string; /** Nothing over all points was taken back. */ whole?: boolean }) {
  const withheld = !whole || t.dropped > 0; // the server takes back every sentence over all points once one question changed
  return (
    <div className="kit-reading">
      {by ? <p>{by}</p> : null}
      {t.cards.length === 0 && (withheld || !by) ? <p>{withheld ? `No point of the AI\u2019s reading at ${time(t.made_at!)} can be shown now. Ask again for a new one.` : `The AI\u2019s reading at ${time(t.made_at!)}; an engineer checks it.`}</p> : null}
      {t.headline ? <p><strong>{t.headline}</strong></p> : null}
      {t.decide?.what ? <p><strong>To decide:</strong> {t.decide.what}{t.decide.who || t.decide.by ? ` (${[t.decide.who, t.decide.by && `by ${t.decide.by}`].filter(Boolean).join(", ")})` : ""}{t.decide.why ? ` ${t.decide.why}` : ""}{t.decide.then ? ` Then: ${t.decide.then}` : ""}</p> : null}
      <p><strong>What speaks against this:</strong> {t.against || (withheld ? "Not shown, because a question has changed since. Read the questions before you decide, or ask again." : "The AI named nothing. Read the questions before you decide.")}</p>
      {t.limits ? <p><strong>What the AI could not check:</strong> {t.limits}</p> : null}
      {t.dropped > 0 ? <p>{left(t.dropped)}</p> : null}
      {t.note ? <p>{t.note}</p> : null}
    </div>
  );
}

/** Said on a card, whatever it advises: a question KJO has answered waits for nobody. */
export const answeredWords = (c: TodayCard) => (c.answered?.length ? `KJO has already answered ${c.answered.join(", ").replace(/, ([^,]+)$/, " and $1")}. Read ${c.answered.length === 1 ? "that reply" : "those replies"} before anything new is written.` : undefined);

/** The one press that starts a reading, and how it goes. */
export function ReadingAsk({ reading: { today: t, lost, start }, again, question, busy, what }: { reading: ReturnType<typeof useReading>; again: boolean; question: string; /** Said while it reads. */ busy: string; /** What the press does and who checks. */ what: string }) {
  const [pressed, setPressed] = useState(false);
  const go = async () => { setPressed(true); await start(); setPressed(false); };
  const ask = (words: string) => <div className="kit-ask"><Button onClick={() => void go()} disabled={pressed}>{words}</Button><Small>{what}</Small></div>;
  return t?.state === "running" && !lost ? <p className="kit-ask" role="status">{busy} You can go on working.</p>
    : lost || t?.state === "failed" ? <><Notice tone="problem" title="The AI&#8217;s reading did not work">{lost ? "No answer came. If the AI is already reading, asking again starts nothing twice." : t?.note ?? "Nothing has changed. You can ask again."}</Notice>{ask("Ask again")}</>
    : <>{t?.trouble ? <Notice tone="problem" title="The newest reading did not work">{t.trouble}</Notice> : null}{ask(again ? "Ask again" : question)}</>;
}

/** A point of a reading: the questions it rests on, the reading's own card, and what the page draws of it. */
export interface Point { ids: string[]; card: TodayCard; shown: Decision }
/** One order out of two readings: a later point that rests on a question of an earlier one is a part of that matter, whole, never a second decision beside it. What KJO has answered already stays in view. */
export function oneOrder(points: Point[]): Decision[] {
  const kept: Point[] = [];
  for (const p of points) {
    const same = kept.find((k) => k.ids.some((id) => p.ids.includes(id)));
    if (same) same.shown = { ...same.shown, known: [...new Set([same.shown.known, p.shown.known].filter(Boolean))].join(" ") || undefined, also: [...(same.shown.also ?? []), p.shown] };
    else kept.push({ ...p });
  }
  return kept.map((k) => k.shown);
}

/** What the page knows beside the reading of the day: the points about money, what the contract gives us and until when, and what is late with us. */
export interface Beside { points: Point[]; /** When the money was read, in words. */ time?: string; rights?: Decision[]; late?: Decision[]; good?: string }
/** THE FOUR QUESTIONS OF A MANAGER (owner, 25 Dec 2026: "we have to talk about our interest, what benefit"). Each point stands under the question it
 *  answers; one that names a saving too stands under that question as well, with its own sentence. An older reading of the day does not say what its
 *  points are about: they stand last, sorted by nobody. */
export function kjoQuestions(day: Point[], { points: money, rights = [], late = [] }: Beside, /** The papers were read today. */ read: boolean): { questions: Question[]; rest: Decision[] } {
  const all = [...money.map((p) => ({ ...p, side: p.card.side ?? "lose" })), ...day.map((p) => ({ ...p, side: p.card.side ?? null }))];
  const first = all.find((p) => p.card.tone === "risk" && p.card.proven !== false) ?? all.find((p) => p.card.tone === "risk") ?? all[0];
  const marked = all.map((p) => (p === first ? { ...p, shown: { ...p.shown, when: ["Decide first", p.shown.when?.startsWith("By ") ? p.shown.when.replace(/^By/, "by") : ""].filter(Boolean).join(", ") } } : p));
  const of = (side: string) => oneOrder([...marked].filter((p) => p.side === side).sort((a, b) => rank(a, first) - rank(b, first)));
  const saved = marked.filter((p) => p.card.save && p.side !== "save").map((p) => ({ ...p, shown: { ...p.shown, key: `${p.shown.key}-save`, stake: p.card.save!, advice: undefined, known: p.shown.known, sum: undefined, when: undefined, tone: undefined } }));
  const none = (words: string) => (read ? `The AI found no point about this in today\u2019s papers. ${words}` : "The AI has not read the papers today. Ask below.");
  return { rest: oneOrder(marked.filter((p) => p.side === null)), questions: [
    { key: "lose", tone: "lose", ask: "Where can KJO lose money?", points: of("lose"), none: none("That does not prove that there is none.") },
    { key: "save", tone: "save", ask: "Where can KJO save money or claim a credit?", points: [...of("save"), ...oneOrder(saved)], none: none("Ask the contract person when the contractor\u2019s work gets less.") },
    { key: "delay", tone: "delay", ask: "What can delay the project, or waits for KJO?", points: [...of("delay"), ...late], none: none("Nothing with a known date is late with KJO.") },
    { key: "right", tone: "right", ask: "Which rights and time limits run out?", points: [...rights, ...of("right")], none: "The app has no contract day that it can prove on its page." },
  ] };
}
const rank = (p: { card: TodayCard }, first?: { card: TodayCard }) => (p.card === first?.card ? 0 : p.card.proven === false ? 2 : 1);

interface PartProps { day: string; /** The points about money are still being read. */ waiting?: boolean; beside?: Beside; /** What is quickest to clear, for the line over the counted things. */ quick?: string; /** The point about money, for who sees the counted things only. */ lead?: Decision; actions?: ReactNode; /** Draws the things to do from the counts; the page's own buttons stand in the heading that is shown. */ counted: (actions?: ReactNode, lead?: Decision) => ReactNode; onOpen: (to: Target) => void }
export const useDay = (on = true) => useReading(readToday, startToday, on);
export function TodayPart(props: PartProps) {
  return <TodayView {...props} reading={useDay()} />;
}
export function TodayView({ day, actions, lead, beside = { points: [] }, waiting, quick, counted, onOpen, reading }: PartProps & { reading: ReturnType<typeof useReading> }) {
  const t = reading.today;
  // the counted cards first and the AI's in their place a moment later: a press could meet another card than the one it was meant for
  if (reading.waiting || waiting) return <Decisions id="today-title" title={TITLE} aside={actions} decisions={[]}><p className="kit-decide__wait">Reading what is to be decided.</p></Decisions>;
  if (!t) return <>{counted(actions, lead)}</>;
  // read today, or looked at again today with nothing new; after a reading that failed, the last good one stands with its date
  const of = t.made_at ? saudiDay(t.made_at) ?? "" : "", again = !!t.looked_at && saudiDay(t.looked_at) === day;
  const made = t.state === "ready" && !!t.made_at && (of === day || again || (!!t.trouble && of >= daysBefore(day, 3))), fresh = made && t.cards.length > 0;
  const state = <ReadingAsk reading={reading} again={fresh} question="What should I decide today, and why?" busy="The AI is reading the open questions. This takes about 2 minutes." what="The AI reads the open questions and answers in about 2 minutes. An engineer checks what it says." />;
  if (!fresh && beside.points.length === 0) return <div>{counted(actions, lead)}{made ? <Said t={t} /> : null}{state}</div>;
  const at = made ? `${of === day ? "today" : `on ${longDay(of)}`} at ${time(t.made_at!)}${again && of !== day ? `, looked at again today at ${time(t.looked_at!)}: nothing new` : ""}` : "";
  const points = (fresh ? t.cards : []).map((c, i): Point => { const { rest: all, ...act } = actOn(c, onOpen), rest = all.filter((r) => !c.questions.some((q) => q.id === r.key)), said = c.short ?? c.text ?? undefined; return { ids: c.questions.map((q) => q.id), card: c, shown: {
    key: `${i}-${c.title}`, title: c.title, proven: c.proven, stake: said, sum: sumOf(c), advice: c.do ?? undefined, known: answeredWords(c), who: actor(c.tag), sign: <PaperSign type="correspondence" family={familyOf("correspondence")} />, when: i === 0 && c.do && t.decide?.by ? `By ${t.decide.by}` : c.tone === "risk" ? "Risk" : undefined, tone: c.tone === "risk" ? "late" : undefined,
    note: c.proven === false ? "No contract, standard or contractor text is quoted for this point." : undefined,
    about: c.questions.map((q) => ({ key: q.id, name: q.about ? `${q.ref}: ${q.about}` : q.ref, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) })),
    why: (c.text && c.text !== said) || rest.length > 0 ? <Why c={c.text === said ? { ...c, text: null } : c} rest={rest} /> : undefined, ...act } }; });
  const { questions, rest } = kjoQuestions(points, beside, made);
  // a point that was taken back is never behind a fold; else the fold's own title names what is in it, and what code could not prove stands in view
  const plain = t.dropped > 0 || t.headline === null;
  const read = [at && `the open questions ${at}`, beside.time && `the letters and the contract ${beside.time}`].filter(Boolean).join(", and ");
  return (
    <div>
      <Questions id="today-title" title={TITLE} lead={`The AI read ${read}. An engineer or the contract person checks each point before anyone acts.`} aside={actions} questions={questions} good={beside.good}>
        {rest.length > 0 ? <Decisions id="today-rest-title" title="Also to decide" decisions={rest} /> : null}
        {!made ? null : plain ? <Said t={t} /> : <><Small>{t.note}</Small><Fold title={"The AI\u2019s reasons, what speaks against them, and what it could not check"} testId="today-reading"><Said t={{ ...t, note: null }} /></Fold></>}
      </Questions>
      {state}
      <Fold title={`Things to do, from the counts${quick ? `. Quickest to clear: ${quick}` : ""}`} testId="counted-fold">{counted()}</Fold>
    </div>
  );
}
const TITLE = "What matters for KJO today";
/** The amount a point is about: only a reading that was asked for it can say that none is proven. */
export const sumOf = (c: TodayCard) => (c.sum ? `${c.sum}, as the paper says` : c.side && c.side !== "right" ? "no sum known" : undefined);
const daysBefore = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) - n * 86_400_000).toISOString().slice(0, 10);
/** Who acts, as the reading names it; a tag with a figure is a date or a count of an older reading. */
const actor = (tag?: string | null) => (tag && !/\d/.test(tag) ? tag : undefined);
const left = (n: number) => (n === 1 ? "1 point of the AI\u2019s reading is left out: its question has changed since." : `${n} points of the AI\u2019s reading are left out: their questions have changed since.`);

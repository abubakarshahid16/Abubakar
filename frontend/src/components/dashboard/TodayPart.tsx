/**
 * CLAUDE'S READING OF THE DAY, in the place of the counted things to do (coordinator, 25 Dec 2026): a time limit, a pipe metal or a safety
 * point is no count, somebody has to read for it. One press starts it. Each card says when it was made and that an engineer checks it; what
 * speaks against it is always in view. The counted things stay one press below, and stand in its place when there is no reading of today.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { useLast } from "./lastFigures";
import { readFirst, readToday, startToday, type First, type Today, type TodayCard } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Button, Fold, Notice, Small } from "../kit/Kit";
import { About, AboutOne, Decisions, Questions, type Decision, type Question } from "../kit/KitManager";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import { actOn, matterOf, Why } from "./cardActs";
import type { Target } from "./needsYou";
import { longDay } from "./workTargets";

const ASK_AGAIN = 5_000;
/** The first answer is waited for before anything is drawn in its place, but not for ever. */
const FIRST_LOOK = 10_000;
const TRIES = 120; // ten minutes: a reading takes about two
const time = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";

type Read = () => ReturnType<typeof readToday>;
/** A reading the server holds; null when it offers nothing to this reader. */
export function useReading(/** Whose last answer is shown again. */ name: string, readToday: Read, startToday: Read, /** Wait with the first look. */ on = true) {
  const [today, setToday, known] = useLast<Today | null>(name, null);
  const [lost, setLost] = useState(false);
  const [asked, setAsked] = useState(0);
  const [looked, setLooked] = useState(known);
  useEffect(() => {
    if (!on) return undefined;
    let here = true;
    const enough = setTimeout(() => setLooked(true), FIRST_LOOK);
    void readToday().then((r) => { if (!here) return; setToday(r.ok ? r.data : null); setLooked(true); });
    return () => { here = false; clearTimeout(enough); };
  }, [readToday, on, setToday]);
  const running = today?.state === "running" && asked < TRIES;
  useEffect(() => {
    if (!running) return undefined;
    let here = true;
    // an answer that did not come is asked for again; the last known state stays
    const t = setTimeout(() => void readToday().then((r) => { if (!here) return; if (r.ok) { setToday(r.data); setLost(false); } setAsked((n) => n + 1); }), ASK_AGAIN);
    return () => { here = false; clearTimeout(t); };
  }, [running, asked, readToday, setToday]);
  const start = useCallback(async () => { setLost(false); setAsked(0); const r = await startToday();
    if (r.ok) { setToday(r.data); return; }
    // the answer was lost, the start perhaps not: look before saying so, or a second press would start a second one
    const now = await readToday();
    if (now.ok) setToday(now.data);
    setLost(!(now.ok && now.data.state === "running"));
  }, [readToday, startToday, setToday]);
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
export function ReadingAsk({ reading: { today: t, lost, start }, again, againWords = "Ask again", question, busy, what }: { /** What the button says when there is a reading. */ againWords?: string; reading: ReturnType<typeof useReading>; again: boolean; question: string; /** Said while it reads. */ busy: string; /** What the press does and who checks. */ what: string }) {
  const [pressed, setPressed] = useState(false);
  const go = async () => { setPressed(true); await start(); setPressed(false); };
  const ask = (words: string) => <div className="kit-ask"><Button onClick={() => void go()} disabled={pressed}>{words}</Button><Small>{what}</Small></div>;
  return t?.state === "running" && !lost ? <p className="kit-ask" role="status">{busy} You can go on working.</p>
    : lost || t?.state === "failed" ? <><Notice tone="problem" title="The AI&#8217;s reading did not work">{lost ? "No answer came. If the AI is already reading, asking again starts nothing twice." : t?.note ?? "Nothing has changed. You can ask again."}</Notice>{ask("Ask again")}</>
    : <>{t?.trouble ? <Notice tone="problem" title="The newest reading did not work">{t.trouble}</Notice> : null}{ask(again ? againWords : question)}</>;
}

/** A point of a reading: the questions and the letters it is about, the reading's own card, and what the page draws of it. */
export interface Point { ids: string[]; card: TodayCard; shown: Decision; /** Whose words it is and when it was read. */ by?: string }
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

/** The matter that comes first, asked of the server once both readings are here, and again when one of them changes. */
export function useFirst(ready: boolean, /** The day, when each was read and the points it shows. */ stand: string) {
  const [first, setFirst] = useLast<First | null>("first", null);
  const [heard, setHeard] = useState<string | null>(null);
  const [lost, setLost] = useState(false);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    if (!ready) return undefined;
    let here = true;
    const enough = setTimeout(() => { if (here) setHeard(stand); }, FIRST_LOOK);
    void readFirst().then((r) => { if (!here) return; setFirst(r.ok ? r.data : null); setLost(!r.ok); setHeard(stand); });
    return () => { here = false; clearTimeout(enough); };
  }, [ready, stand, again, setFirst]);
  return { first, /** It could not be read: said, or the counts would look like the whole day. */ lost, again: () => setAgain((n) => n + 1), /** Not known yet; the last visit's stands in for it. */ waiting: heard === null && first === null };
}
export const standOf = (t: Today | null) => (t ? `${t.state} ${t.made_at} ${t.looked_at} ${t.trouble ? "x" : ""} ${t.cards.map((c) => `${c.title} ${c.proven}`).join("|")}` : "");
/** The card the server named; a reading that changed in the meantime is searched by the card's title. */
const named = <P extends Point>(first: First | null | undefined, of: "day" | "money", points: P[]) => (first?.of === of ? points.find((p, i) => i === first.index && p.card.title === first.title) ?? points.find((p) => p.card.title === first.title) : undefined);

/** What the page knows beside the reading of the day: the points about money, what the contract gives us and until when, and what is late with us. */
export interface Beside { points: Point[]; /** The matter that comes first, as the server decides it. */ first?: First | null; /** When the money was read, in words. */ time?: string; /** The letters and the contract were read, whole, and every point of it stands here. */ sure?: boolean; /** Which of its figures code could not prove. */ unproven?: string; rights?: Decision[]; late?: Decision[] }
/** THE FOUR QUESTIONS OF A MANAGER (owner, 25 Dec 2026: "we have to talk about our interest, what benefit"). Each point stands under the question it
 *  answers; one that names a saving too stands under that question as well, with its own sentence. An older reading does not say what its
 *  points are about: they stand last, sorted by nobody; only a risk of the money reading, which was asked where KJO can lose, is one of losing. */
export function kjoQuestions(day: Point[], { points: money, rights = [], late = [], first: chosen }: Beside, /** Everything was read, and no point is missing or unsorted: only then "found none" is true. */ sure: boolean): { /** The matter to decide first, and whose words it is; none when nothing proves it. */ first?: Decision; by?: string; questions: Question[]; rest: Decision[] } {
  const paid = money.map((p) => ({ ...p, side: p.card.side ?? (p.card.tone === "risk" ? "lose" : null) })), asked = day.map((p) => ({ ...p, side: p.card.side ?? null })), all = [...paid, ...asked];
  const first = named(chosen, "money", paid) ?? named(chosen, "day", asked); // the server's order, never one of the page's own
  const marked = all.map((p) => (p === first ? { ...p, shown: { ...p.shown, when: ["Decide first", p.shown.when?.startsWith("By ") ? p.shown.when.replace(/^By/, "by") : ""].filter(Boolean).join(", "), first: true } } : p));
  // a matter of both readings that stands under two questions says so, or its two steps read as two matters
  for (const p of marked.slice(paid.length)) {
    const same = marked.slice(0, paid.length).find((m) => m.side && m.side !== p.side && meet(m, p));
    if (same) p.shown = { ...p.shown, known: [p.shown.known, `The same matter as \u201c${same.shown.title}\u201d above.`].filter(Boolean).join(" ") };
  }
  const of = (side: string) => oneOrder([...marked].filter((p) => p.side === side).sort((a, b) => rank(a, first) - rank(b, first)));
  // the same sentence is no second saving; another sentence on the same matter is folded into that matter's own card
  const saves = marked.filter((p) => p.card.save && p.side !== "save").filter((p, i, them) => !them.slice(0, i).some((m) => m.card.save === p.card.save));
  const saved = saves.map((p) => ({ ...p, shown: { ...p.shown, key: `${p.shown.key}-save`, title: p.card.save!.replace(/\.$/, ""), stake: `Goes with: ${p.shown.title}.`, first: undefined, advice: undefined, sum: undefined, when: undefined, tone: undefined } }));
  const none = (words: string) => (sure ? `The AI found no point about this in the papers it read. ${words}` : "Not known now: the AI\u2019s reading for this is missing, old or not complete. Ask again below.");
  return { first: first ? marked[all.indexOf(first)]!.shown : undefined, by: first?.by, rest: oneOrder(marked.filter((p) => p.side === null)), questions: [
    { key: "lose", tone: "lose", ask: "Where can KJO lose money?", points: of("lose"), none: none("That does not prove that there is none.") },
    { key: "save", tone: "save", ask: "Where can KJO save money or claim a credit?", points: oneOrder([...marked.filter((p) => p.side === "save").sort((a, b) => rank(a, first) - rank(b, first)), ...saved]), none: none("Ask the contract person when the contractor\u2019s work gets less.") },
    { key: "delay", tone: "delay", ask: "What can delay the project, or waits for KJO?", points: [...of("delay"), ...late], none: none("Nothing with a known date is late with KJO.") },
    { key: "right", tone: "right", ask: "Which rights and time limits run out?", points: [...rights, ...of("right")], none: "No contract day that the app can prove is shown now." },
  ] };
}
const meet = (a: { ids: string[] }, b: { ids: string[] }) => a.ids.some((id) => b.ids.includes(id));
const rank = (p: { card: TodayCard }, first?: { card: TodayCard }) => (p.card === first?.card ? 0 : p.card.proven === false ? 2 : 1);

interface PartProps { day: string; /** The points about money are still being read. */ waiting?: boolean; beside?: Beside; /** The reading for money: whose words it is and how to ask again, beside the day's own; `calm`: nothing of it must be seen at once. */ also?: ReactNode; calm?: boolean; /** What is quickest to clear, for the line over the counted things. */ quick?: string; /** The point about money, for who sees the counted things only. */ lead?: Decision; actions?: ReactNode; /** Draws the things to do from the counts; the page's own buttons stand in the heading that is shown. */ counted: (actions?: ReactNode, lead?: Decision) => ReactNode; onOpen: (to: Target) => void }
export const useDay = (on = true) => useReading("day", readToday, startToday, on);
export function TodayPart(props: PartProps) {
  return <TodayView {...props} reading={useDay()} />;
}
/** The reading of the day as points under the four questions; null while there is nothing of the AI's to show. */
export function dayOf(t: Today, day: string, beside: Beside, onOpen: (to: Target) => void) {
  // read today, or looked at again today with nothing new; after a reading that failed, the last good one stands with its date
  const of = t.made_at ? saudiDay(t.made_at) ?? "" : "", again = !!t.looked_at && saudiDay(t.looked_at) === day;
  const made = t.state === "ready" && !!t.made_at && (of === day || again || (!!t.trouble && of >= daysBefore(day, 3))), fresh = made && t.cards.length > 0;
  const at = made ? `${of === day ? "today" : `on ${longDay(of)}`} at ${time(t.made_at!)}${again && of !== day ? `, looked at again today at ${time(t.looked_at!)}: nothing new` : ""}` : "";
  const points = (fresh ? t.cards : []).map((c, i): Point => { const { rest: all, ...act } = actOn(c, onOpen), rest = all.filter((r) => !c.questions.some((q) => q.id === r.key)), said = c.short ?? c.text ?? undefined; return { ids: matterOf(c), card: c, by: `The AI\u2019s reading, ${at}. An engineer checks it before anyone acts.`, shown: {
    key: `${i}-${c.title}`, title: c.title, proven: c.proven, stake: said, sum: sumOf(c), advice: c.do ?? undefined, known: answeredWords(c), who: actor(c.tag), sign: <PaperSign type="correspondence" family={familyOf("correspondence")} />, when: i === 0 && c.do && t.decide?.by ? `By ${t.decide.by}` : c.tone === "risk" ? "Risk" : undefined, tone: c.tone === "risk" ? "late" : undefined,
    note: c.proven === false ? "No contract, standard or contractor text is quoted for this point." : undefined,
    about: c.questions.filter((q) => !q.beside).map((q) => ({ key: q.id, name: q.about ? `${q.ref}: ${q.about}` : q.ref, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) })),
    why: (c.text && c.text !== said) || rest.length > 0 || c.questions.some((q) => q.beside) ? <Why c={c.text === said ? { ...c, text: null } : c} rest={rest} /> : undefined, ...act } }; });
  const sure = made && t.dropped === 0 && !t.trouble && t.cards.every((c) => !!c.side) && beside.sure === true;
  return { made, fresh, at, sure, ...(fresh || beside.points.length > 0 ? kjoQuestions(points, beside, sure) : { first: undefined, by: undefined, questions: null, rest: [] }) };
}
export function TodayView({ day, actions, lead, beside = { points: [] }, also, calm = true, waiting, quick, counted, onOpen, reading }: PartProps & { reading: ReturnType<typeof useReading> }) {
  const t = reading.today;
  // the counted cards first and the AI's in their place a moment later: a press could meet another card than the one it was meant for
  if (reading.waiting || waiting) return <Decisions id="today-title" title={TITLE} aside={actions} decisions={[]}><p className="kit-decide__wait">Reading what is to be decided.</p></Decisions>;
  if (!t) return <>{counted(actions, lead)}</>;
  const { made, fresh, at, questions, rest } = dayOf(t, day, beside, onOpen);
  const state = <ReadingAsk reading={reading} again={fresh} againWords="Read the questions again" question="What should I decide today, and why?" busy="The AI is reading the open questions. This takes about 2 minutes." what="The AI reads the open questions and answers in about 2 minutes. An engineer checks what it says." />;
  if (!questions) return <div>{counted(actions, lead)}{made ? <Said t={t} /> : null}{state}{also}</div>;
  // a point that was taken back, a reading that runs or went wrong are never behind a fold; else the fold's own title names what is in it, and what code could not prove stands in view
  const quiet = made && calm && t.dropped === 0 && t.headline !== null && !t.trouble && !reading.lost;
  const notes = [t.note?.replace(/ ?(?:The AI|Claude)[\u2019']s reading of the records and papers\. An engineer checks it before anyone acts on it\./, ""), beside.unproven].filter(Boolean).join(" ").trim();
  const read = [at && `the open questions ${at}`, beside.time && `the letters and the contract ${beside.time}`].filter(Boolean).join(", and ");
  return (
    <Questions id="today-title" title={TITLE} lead={`The AI read ${read}. An engineer or the contract person checks each point before anyone acts.`} aside={actions} questions={questions}>
      {rest.length > 0 ? <Decisions id="today-rest-title" title="Also to decide" decisions={rest} /> : null}
      <About quiet={quiet} said={quiet && notes ? <Small>{notes}</Small> : null} title="How the AI came to this: its reasons, what speaks against them, what it could not check, and how to ask again"
        pair={<><AboutOne>{made ? <Said t={quiet ? { ...t, note: null } : t} /> : null}{state}</AboutOne>{also ? <AboutOne>{also}</AboutOne> : null}</>}>
        <Fold title={`Things to do, from the counts${quick ? `. Quickest to clear: ${quick}` : ""}`} testId="counted-fold">{counted()}</Fold>
      </About>
    </Questions>
  );
}
const TITLE = "What matters for KJO today";
/** The amount a point is about: only a reading that was asked for it can say that none is proven. */
export const sumOf = (c: TodayCard) => (c.sum ? `${c.sum}, as the AI read it in the paper` : c.side && c.side !== "right" ? "no sum known" : undefined);
const daysBefore = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) - n * 86_400_000).toISOString().slice(0, 10);
/** Who acts, as the reading names it; a tag with a figure is a date or a count of an older reading. */
const actor = (tag?: string | null) => (tag && !/\d/.test(tag) ? tag : undefined);
const left = (n: number) => (n === 1 ? "1 point of the AI\u2019s reading is left out: its question has changed since." : `${n} points of the AI\u2019s reading are left out: their questions have changed since.`);

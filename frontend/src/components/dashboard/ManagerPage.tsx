/**
 * THE MANAGER'S PAGE (owner, 25 Dec 2026: the status board was too difficult and added no value). First what is wrong, in one sentence of what
 * is sure; then at most three decisions, each with what is at stake, our advice, who has it and one button; then one door to every list. The
 * board of every step stays, folded, for the document controller. Every figure is the server's; the sentences are `workWords.ts`.
 */
import type { ReactNode } from "react";

import type { DashboardBrief as Brief } from "../../api/dashboardBrief";
import type { Insight as Named } from "../../api/dashboardInsight";
import type { Work, WorkKind } from "../../api/dashboardWork";
import { formatSaudi, saudiDay } from "../../format/when";
import { Fold, LinkButton, Small } from "../kit/Kit";
import { Decisions, Doors, News, type Decision, type Door } from "../kit/KitManager";
import { DaysLeft, Tally, TopLead, TopTile, TopTiles, TopWait, Whole, type TallyRow } from "../kit/KitTop";
import { WorkBoard, type WorkStage } from "../kit/KitWork";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import { newsLines, sinceVisit } from "./lastVisit";
import { plural, READING_FIGURES, shortTag, subjectOf, tagOf, type Target } from "./needsYou";
import { loads } from "./insightWords";
import { longDay, openItem, openKind } from "./workTargets";
import { inWork, openAll, openLetters, otherWork, standing, standingTitle, wholeOf } from "./standingWords";
import { doorWords, firstThings, inOrder, lettersPast, outsideNote, trackOrder, waitNote, waitOf, wordsOf, workHeadline } from "./workWords";

type Open = (to: Target) => void;
const STAGES: Record<WorkStage, string> = { app: "In work", engineer: "Waits for an engineer", send: "Approved, not recorded as sent", record: "Reply on record, to close", done: "Done" };
const DECISIONS = 3;
const NEW_SHOWN = 3;
const n = (v: number) => v.toLocaleString("en-US");
const NOBODY = "nobody named yet";

/** What the band says beside the counts: the first matter to decide, how many points cost or save, and the contract's next day. */
export interface Stand { first?: Decision; /** Whose words the first matter is, and who checks it. */ by?: string; tally?: TallyRow[]; next?: { left: number; of?: number; name: string; when: string; words?: string; onGo: () => void }; /** What is still being read: its room is kept. */ reading?: { first: boolean; days: boolean } }
/** THE FIRST VIEW: what to decide first, or without a reading how the questions stand; then the drawn figures, each opening its own list. */
export function ManagerBand({ work, today, eyebrow, note, actions, stand = {}, onOpen, children }: { /** Not here yet: undefined. */ work: Work | undefined; today: string; eyebrow: string; note?: string; actions?: ReactNode; stand?: Stand; onOpen: Open; children?: ReactNode }) {
  const { first, by, tally, next, reading } = stand, title = work && !reading?.first ? standingTitle(work) ?? workHeadline(work) : READING_FIGURES;
  const all = work ? openAll(work) : 0, busy = work ? inWork(work) : 0, letters = work ? openLetters(work) : 0;
  const lead = work && !reading?.first ? otherWork(work, standingTitle(work) === null && !first) : null; // without open questions and without a matter of the AI's the headline is about the other work itself
  const late = !work || reading?.first === true, days = !next && reading?.days === true;
  const whole = work ? wholeOf(work, today) : [];
  return (
    <section className="kit-band" aria-labelledby="dashboard-title">
      {first ? <TopLead id="dashboard-title" eyebrow={eyebrow} tag="Decide first" title={first.title} words={[first.stake, first.sum && `Sum: ${first.sum}.`].filter(Boolean).join(" ")} known={first.known} advice={first.advice} who={first.who} go={first.go} onGo={first.onGo} actions={actions} by={by} note={note} />
        : <TopLead id="dashboard-title" eyebrow={eyebrow} title={title} waiting={late} actions={actions} note={note} />}
      {all > 0 || tally || next || late || days ? <TopTiles>
        {tally ? <TopTile title="What KJO can lose or save"><Tally rows={tally} /></TopTile> : late ? <TopTile title="What KJO can lose or save"><TopWait /></TopTile> : null}
        {!work ? <TopTile tone="wide" title="Contractor questions and letters"><TopWait /></TopTile> : all > 0 ? <TopTile tone="wide" title={`${n(all)} contractor ${all === 1 ? "question or letter is" : "questions and letters are"} still open${whole[0]!.value > 0 ? `, ${n(whole[0]!.value)} ${whole[0]!.value === 1 ? "question" : "questions"} answered or closed` : ""}`}>
          <Whole label="Contractor questions and letters" parts={whole} rows={standing(work, today).map((f) => ({ key: f.key, tone: f.key, value: f.value, name: f.name, change: f.change, parts: f.parts.map((p) => ({ key: p.kind.id, words: p.words, onOpen: () => onOpen(openKind(p.kind, `${p.kind.search ?? "?"}${p.kind.search ? "&" : ""}show=${p.show}`)) })) }))} />
          <p>{busy > 0 ? `Still in work: ${n(busy)} ${plural(busy, "question", "questions")}. ` : ""}{letters > 0 ? `Open letters: ${n(letters)}. ` : ""}{busy + letters > 0 ? "The bar counts each open one once, by its date. " : ""}TQ: a technical question. CFC: a conflict the contractor found in the papers.</p>
        </TopTile> : null}
        {next ? <TopTile title={"The contractor\u2019s next deadline"}><DaysLeft {...next} go="Open the contract page" /></TopTile> : days ? <TopTile title={"The contractor\u2019s next deadline"}><TopWait /></TopTile> : null}
      </TopTiles> : null}
      {lead ? <p className="kit-band__lead">{lead}</p> : null}
      {children}
    </section>
  );
}

const time = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";
/** What is new since this reader was last here. */
export function SinceLast({ brief, before, onOpen }: { brief: Brief; before: string | null; onOpen: Open }) {
  const yesterday = new Date(Date.parse(`${brief.today}T00:00:00+03:00`) - 86_400_000).toISOString(); // the days of this page are Saudi days
  const { rows, since } = sinceVisit(brief.changes, before, yesterday);
  const when = since === null ? "yesterday" : saudiDay(since) === brief.today ? `the last visit at ${time(since)}` : `the last visit yesterday at ${time(since)}`;
  const lines = newsLines(rows, since, brief.today), more = lines.length - NEW_SHOWN;
  return <News title={lines.length > 0 ? `New since ${when}:` : since !== null && brief.changes.length > 0 ? `Nothing since ${when}. Earlier changes stand further down.` : `Nothing new since ${when}.`} more={more > 1 ? `And ${more} more.` : undefined}
    items={lines.slice(0, more > 1 ? NEW_SHOWN : NEW_SHOWN + 1).map((c) => ({ key: c.key, text: c.words, onOpen: c.query_id ? () => onOpen({ view: "technicalQueries", id: c.query_id! }) : undefined }))} />;
}

const sign = (k: WorkKind) => <PaperSign type={k.sign} family={familyOf(k.sign)} />;

type Thing = ReturnType<typeof firstThings>[number];
/** One counted thing as a card. */
const thingCard = (t: Thing, whoOf: (k: WorkKind) => string | undefined, people: Named | null, onName: (kind: string) => void, onOpen: Open): Decision => { const who = t.key === "record" ? undefined : whoOf(t.kind), ask = who === NOBODY && people?.may_name === true; return {
        key: t.key, title: t.ask, stake: t.stake, detail: t.why, advice: t.advice, when: t.when, tone: t.late ? "late" as const : t.key.startsWith("soon") ? "soon" as const : undefined, sign: sign(t.kind),
        who: ask ? "nobody yet, name a person" : who, onName: ask ? () => onName(t.kind.id) : undefined,
        about: t.items?.map((i) => ({ key: i.id, name: i.query ? shortTag(i.query) : i.name, title: i.query && subjectOf(i.query) !== tagOf(i.query) ? subjectOf(i.query) : i.text ?? undefined, onOpen: () => onOpen(openItem(t.kind, i)) })),
        go: t.go, onGo: () => onOpen(openKind(t.kind, t.search)),
      }; };
const whoFor = (work: Work, people: Named | null) => { const named = new Set(loads(work.kinds).map((r) => r.id)); return (k: WorkKind) => (people && named.has(k.id) ? people.people[k.id] ?? NOBODY : undefined); };
/** What is late and waits for KJO's own answer: it can hold up the contractor, whatever the papers say. */
export const lateOnUs = (work: Work, today: string, people: Named | null, onName: (kind: string) => void, onOpen: Open): Decision[] => firstThings(work, today, longDay).filter((t) => t.late).map((t) => thingCard(t, whoFor(work, people), people, onName, onOpen));

/** The three things to decide, most urgent first, and what comes after them. */
export function DecisionPart({ work, today, people, actions, lead, onName, onOpen }: { actions?: ReactNode; /** The point about money that comes before what is only counted. */ lead?: Decision; work: Work; today: string; people: Named | null; onName: (kind: string) => void; onOpen: Open }) {
  const things = firstThings(work, today, longDay);
  if (things.length === 0 && !lead) return <Decisions id="first-title" title="Nothing waits for you today, as far as the app can see" decisions={[]} aside={actions} />;
  const room = DECISIONS - (lead ? 1 : 0), first = things.slice(0, room), then = things.slice(room), shown = first.length + (lead ? 1 : 0);
  const whoOf = whoFor(work, people); // only work that still waits has somebody named for it
  return (
    <Decisions id="first-title" title={shown === 1 ? "1 thing to decide today" : `${shown} things to decide today`} aside={actions}
      decisions={[...(lead ? [lead] : []), ...first.map((t) => thingCard(t, whoOf, people, onName, onOpen))]}
      then={then.map((t) => ({ key: t.key, title: t.title, detail: t.why, onOpen: () => onOpen(openKind(t.kind, t.search)) }))} />
  );
}

/** One door to every list, and folded under it the board with every step of every kind. */
export function DoorsPart({ brief, work, onOpen, figures, children }: { brief: Brief; work: Work; onOpen: Open; /** The drawn figures of the same work, right under its counts. */ figures?: ReactNode; children?: ReactNode }) {
  const kinds = inOrder(work.kinds), rules = brief.documents.kinds.find((k) => k.id === "standard");
  const doors: Door[] = [
    ...trackOrder(work.kinds).map((k) => ({ key: k.id, name: k.label, value: k.total, sign: sign(k), words: doorWords(k), late: k.late > 0 || lettersPast(k) > 0, onOpen: k.total > 0 ? () => onOpen(openKind(k)) : undefined })),
    ...(rules ? [{ key: "standard", name: "Standards", value: rules.total, sign: <PaperSign type="standard" family={familyOf("standard")} />, words: rules.ready === rules.total ? "all can be searched" : `${rules.ready.toLocaleString("en-US")} can be searched`, onOpen: () => onOpen({ view: "documents" as const, search: "?kind=standard" }) }] : []),
    { key: "papers", name: "All documents", value: brief.documents.total, sign: <PaperSign type="list" family={familyOf("list")} />, words: "find any paper", onOpen: () => onOpen({ view: "documents" as const }) },
  ];
  return (
    <Doors id="work-title" title={["TQ", "CFC", "letter"].every((id) => kinds.some((k) => k.id === id)) ? "Track TQs, CFCs, letters and every other paper" : "All contractor work and papers"} doors={doors}>
      {figures}
      <Fold title="Show every step of every kind of work" testId="work-steps-fold">
        <div className="kit-board-card">
          <WorkBoard id="board-title" title="Every step of every kind of work" stages={STAGES} foot={[outsideNote(work), waitNote(work), brief.queries?.tests ? `${brief.queries.tests} test ${plural(brief.queries.tests, "record is", "records are")} left out.` : ""].filter(Boolean).join(" ") || undefined}
            rows={kinds.map((k) => ({ id: k.id, name: k.label, sign: sign(k), parts: k.stages ?? {}, words: wordsOf(k), late: k.late, wait: waitOf(k, brief.today), onOpen: k.total > 0 ? () => onOpen(openKind(k)) : undefined }))} />
        </div>
      </Fold>
      {children}
      {outsideNote(work) ? <Small>{outsideNote(work)} <LinkButton onClick={() => onOpen({ view: "technicalQueries" })}>See all questions</LinkButton></Small> : null}
    </Doors>
  );
}

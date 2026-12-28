/**
 * THE DASHBOARD'S FIRST SCREEN (owner, 24 Dec 2026; the design he approved): one sentence saying what is late or waiting, the list of
 * what needs a person with the reason beside it, then the coming due dates, how far the reading is, what arrived, which missing standards
 * are cited most and what changed. Every figure is the server's (`/api/dashboard/brief` and the pages' own answers); the sentences are
 * `needsYou.ts`. Each part is drawn as soon as its figures are here. Kit parts only (kitPages).
 */
import { MISSING_SEARCH } from "../standards/missingAddress";
import { READING_CITED } from "../standards/MissingStandards";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { dashboardBrief, type BriefQuery, type DashboardBrief as Brief } from "../../api/dashboardBrief";
import { documentsApi, reviews as reviewsApi } from "../../api/client";
import { formatSaudi, saudiDay } from "../../format/when";
import { usePoll } from "../../hooks/usePoll";
import type { ManagementSummary, MissingStandard, ReviewDashboard } from "../../types/api";
import { Button, Fold, LinkButton, Notice, OpenButton, Small, Stack } from "../kit/Kit";
import { Band, BandPart, Columns, DayBars, DueList, Feed, Files, Horizon, Insight, NeedsBoard, PairBars, ProgressRows, RankBars, Reason, type DueRow, type HorizonDay, type HorizonMark } from "../kit/KitInsight";
import { JumpTo, OnCard, Pair } from "../kit/KitManager";
import { StackBars, Steps } from "../kit/KitWork";
import { PaperSign } from "../kit/PaperSign";
import { dashboardInsight, type Insight as Figures } from "../../api/dashboardInsight";
import type { Work, WorkKind } from "../../api/dashboardWork";
import { useLast } from "./lastFigures";
import { visit } from "./lastVisit";
import { DecisionPart, DoorsPart, lateOnUs, ManagerBand, SinceLast } from "./ManagerPage";
import { MoneyPart, MoneyReading, rightsOf, runsOut, useMoneyPart } from "./MoneyPart";
import { NewsPart } from "./NewsPart";
import { ProjectViewCard, useProjectCard } from "./ProjectViewCard";
import { lateness } from "./standingWords";
import { dayOf, standOf, TodayView, useDay, useFirst } from "./TodayPart";
import { openItem, shortDay } from "./workTargets";
import { busyWeeks, quickest, weeksWords } from "./workWords";
import { NamedMost, Trend, WhoHasIt } from "./WhoAndWhy";
import { familyOf } from "../register/typeFamily";
import {
  addedTitle, changeWords, dayParts, dueNote, dueTitle, weekTitle, headline, MISSING_SHOWN, missingFigures, missingFirst, missingNote, missingTitle, needOf, needs, plural, readingNote, readingTitle,
  shortTag, subjectOf, tagOf, weeksNote, weeksTitle, groupChanges, type Need, type NeedId, type Target,
} from "./needsYou";

/** Said at the top to everybody but an administrator: a manager must not take a part for the whole project. */
export const OWN_FIGURES = "These figures cover only the questions and papers you may open. The project can have more.";

/** Work on the app's own papers: real, but no contractor waits for it, so it stands under what has a clock (owner, 24 Dec 2026). */
const QUIET: ReadonlySet<NeedId> = new Set(["same_number", "missing", "role"]);
const CHANGES = 7;
/** Up to so many lines of changes stand in a low card of their own, not beside a tall one. */
const FEW_CHANGES = 3;

/** "14:20" in Saudi time, as everywhere in the TQ and CFC inbox: the days on this page are Saudi days, so its times are too. */
const clock = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";
function dayName(day: string): string {
  const p = dayParts(day);
  return `${p.name} ${p.date} ${p.month}`;
}
function readAt(brief: Brief): string {
  return `${dayName(brief.today)}, updated ${clock(brief.as_of)} Saudi time`;
}
const changedAt = (iso: string, today: string) => (saudiDay(iso) === today ? clock(iso) : "Yesterday");

export interface DashboardBriefProps {
  /** The Dashboard's own figures, read by the page: undefined while loading, null when they could not be read. */
  delivery: ManagementSummary | null | undefined;
  isAdmin: boolean;
  /** Read the page's own figures (deliverables) again. */
  onRetry: () => void;
  onOpen: (to: Target) => void;
  /** The page's own actions, in the band. */
  actions?: ReactNode;
}

/** The project's film stands over everything (owner, 28 Dec 2026), also while the figures are read; what is urgent comes right under it. */
export function DashboardBrief(props: DashboardBriefProps) {
  const scene = useProjectCard();
  return <>{scene.open || scene.room ? <div className="kit-manager kit-manager--top"><ProjectViewCard card={scene} onOpen={props.onOpen} /></div> : null}<Day {...props} /></>;
}

function Day({ delivery, isAdmin, onRetry, onOpen, actions }: DashboardBriefProps) {
  const [brief, setBrief] = useLast<Brief | null | undefined>("brief", undefined);
  const [reviews, setReviews] = useLast<ReviewDashboard | null | undefined>("reviews", undefined);
  const [missing, setMissing] = useState<MissingStandard[] | null | undefined>(undefined);
  const [chosen, setChosen] = useState<string | null>(null);

  const [people, setPeople] = useLast<Figures | null>("people", null);
  const [naming, setNaming] = useState<string | null>(null);
  const [before, setBefore] = useLast<string | null>("before", null);
  const seen = useRef(false);

  // the day first and alone: what only the lower parts need is asked for after it, or the slowest answers hold up the first screen
  const load = useCallback(() => dashboardBrief().then((r) => { if (r.ok && !seen.current) { seen.current = true; setBefore(visit(r.data.as_of)); } setBrief(r.ok ? r.data : null); })
    .then(() => reviewsApi.dashboard()).then((r) => setReviews(r.ok ? r.data : null)), [setBrief, setReviews, setBefore]);
  usePoll(load, false);
  const begun = brief !== undefined;
  // the list of missing standards reads every citation: once per visit is enough
  const loadMissing = useCallback(() => documentsApi.missingStandards().then((r) => setMissing(r.ok ? r.data : null)), []);
  useEffect(() => { if (begun) void loadMissing(); }, [begun, loadMissing]);
  // who has the work, once a visit; when it cannot be read its parts stay away, and the rest of the page stands
  useEffect(() => { if (!begun) return undefined; let here = true; void dashboardInsight().then((r) => { if (here) setPeople(r.ok ? r.data : null); }); return () => { here = false; }; }, [begun, setPeople]);

  const today = brief?.today ?? saudiDay(new Date().toISOString())!; // the AI's readings do not wait for the counts
  const money = useMoneyPart(today, onOpen), day = useDay();
  const first = useFirst(!day.waiting && !money.waiting, `${today} ${standOf(day.today)} ${standOf(money.reading.today)}`);
  const figures = { brief, reviews, missing, delivery, isAdmin };
  const work = brief?.work;
  // the headline is drawn once, with everything that decides it: another one a moment later reads as a mistake
  const decided = !day.waiting && !money.waiting && !(first.waiting && day.today !== null);
  // each part as soon as its own answers are here; what is still read keeps its room, so nothing jumps
  if (brief === undefined || work) {
    const list = needs(figures), changed = groupChanges(brief?.changes ?? [], saudiDay).length;
    const beside = { points: money.points, time: money.time, sure: money.sure, first: first.first, unproven: money.unproven, rights: rightsOf(money.money), late: work ? lateOnUs(work, today, people, setNaming, onOpen) : [] };
    const kjo = day.today && decided ? dayOf(day.today, today, beside, onOpen) : null;
    const row = (key: "lose" | "save" | "delay", one: string, many: string) => { const points = (kjo?.questions?.find((q) => q.key === key)?.points ?? []).flatMap((p) => [p, ...(p.also ?? []).filter((a) => !a.key.endsWith("-save"))]), /* a saving told again inside its own matter is no second one */ proven = points.filter((p) => p.proven !== false), open = points.length - proven.length;
      return { key, value: proven.length, words: proven.length === 1 ? one : many, names: proven.map((p) => p.title), more: open > 0 ? `${open} ${proven.length > 0 ? "more" : open === 1 ? one : many}, not proven by a paper` : undefined, none: open > 0 ? "" : kjo?.sure ? `No ${one} found by the AI` : `${many.charAt(0).toUpperCase()}${many.slice(1)}: not known now`, onOpen: () => { const at = document.getElementById(`today-title-${key}`); at?.scrollIntoView({ behavior: "smooth", block: "center" }); at?.focus({ preventScroll: true }); } }; };
    const stand = { first: kjo?.first, by: kjo?.by, next: runsOut(money.money), tally: work && kjo?.questions ? [row("lose", "money risk", "money risks"), row("save", "possible saving", "possible savings"), row("delay", "possible delay", "possible delays")] : undefined, reading: { first: !decided, days: money.money === null && money.waiting } };
    return (
      <>
        <ManagerBand work={work} today={today} onOpen={onOpen} eyebrow={brief ? readAt(brief) : dayName(today)} note={isAdmin ? undefined : OWN_FIGURES} actions={actions} stand={stand}>{first.lost ? <Small>Which matter comes first could not be read just now. <LinkButton tone="inherit" onClick={first.again}>Try again</LinkButton></Small> : null}{brief ? <><SinceLast brief={brief} before={before} onOpen={onOpen} />
          <JumpTo label="On this page" places={[{ ids: ["today-title", "first-title"], name: "What matters today" }, { ids: ["work-title"], name: "Contractor work" }, ...(money.money && (money.money.terms || money.reading.today) ? [{ ids: ["money-title"], name: "Money and risk" }] : [])]} /></> : null}</ManagerBand>
        <div className="kit-manager">
          <TodayView reading={day} day={today} lead={money.lead} beside={beside} also={money.money ? <MoneyReading part={money} told /> : null} calm={money.calm || !money.money} waiting={!decided || !work} quick={work ? quickest(work) : undefined} onOpen={onOpen} counted={(buttons, lead) => (work ? <DecisionPart actions={buttons} lead={lead} work={work} today={today} people={people} onName={setNaming} onOpen={onOpen} /> : null)} />
          {brief && work ? <><DoorsPart brief={brief} work={work} onOpen={onOpen} figures={<>
            <Pair>
              <Late work={work} />
              <Trend brief={brief} />
            </Pair>
            {brief.queries && (brief.queries.open > 0 || brief.queries.late.count > 0) ? <OnCard><Deadlines queries={brief.queries} onOpen={onOpen} ahead /></OnCard> : null}
            <Pair>
              <WhoHasIt brief={brief} figures={people} onFigures={setPeople} naming={naming} onNamed={() => setNaming(null)} />
              {changed > FEW_CHANGES ? <Changed brief={brief} onOpen={onOpen} /> : null}
            </Pair>
            {changed > 0 && changed <= FEW_CHANGES ? <Changed brief={brief} onOpen={onOpen} /> : null /* a few lines would leave a tall card empty; none: the band says it */}
          </>}>
            <Fold title="Show how the library, the reviews and the standards stand" testId="library-fold">
              <Findings brief={brief} missing={missing} onOpen={onOpen} library={list.filter((x) => QUIET.has(x.id))} who={<NamedMost figures={people} onOpen={onOpen} />} />
            </Fold>
          </DoorsPart>
          <MoneyPart part={money} told={day.today !== null} rightsTold={!!kjo?.questions} />
          <NewsPart /></> : null}
        </div>
      </>
    );
  }
  const list = needs(figures);
  const current = list.find((x) => x.id === chosen) ?? list[0];
  const gone = missingFigures(figures);

  return (
    <>
      <Band titleId="dashboard-title" title={headline(figures, list)} eyebrow={brief ? readAt(brief) : "Dashboard"} actions={actions}
        lead={isAdmin ? undefined : OWN_FIGURES}>
        {gone.length > 0 ? <Notice tone="problem" title="Some figures are missing">Not known right now: {gone.join(", ")}. This is not a count of zero. <LinkButton tone="inherit" onClick={() => { void load(); if (missing === null) void loadMissing(); onRetry(); }}>Try again</LinkButton></Notice> : null}
        {brief?.queries ? <Deadlines queries={brief.queries} onOpen={onOpen} /> : null}
        {current ? (
          <NeedsBoard label="What needs a person, most urgent first" chosen={current.id} onChoose={setChosen}
            items={list.map((x) => ({ id: x.id, count: x.count, late: x.late, quiet: QUIET.has(x.id), what: x.what, where: x.where }))}>
            <Reason title={current.title} why={current.why} decide={current.decide} foot={current.foot}
              rows={current.rows.map((r) => ({ ...r, onOpen: r.open ? () => onOpen(r.open!) : undefined }))}
              action={current.action ? <Button variant="primary" onClick={() => onOpen(current.action!.to)}>{current.action.words}</Button> : undefined} />
          </NeedsBoard>
        ) : null}
      </Band>
      {brief ? <Findings brief={brief} missing={missing} onOpen={onOpen} /> : null}
    </>
  );
}

const ROWS_SHOWN = 5;

/** What happened today and yesterday over every kind of work, the same happenings of a day as one line. */
function Changed({ brief, onOpen }: { brief: Brief; onOpen: (to: Target) => void }) {
  const rows = groupChanges(brief.changes, saudiDay).slice(0, ROWS_SHOWN);
  return (
    <Insight testId="changes" title="What changed yesterday and today">
      {rows.length === 0 ? <Small>Nothing yesterday or today.</Small> : <Feed rows={rows.map((c) => ({ key: c.key, when: changedAt(c.at, brief.today), text: c.query_id ? <OpenButton onClick={() => onOpen({ view: "technicalQueries", id: c.query_id! })}>{c.words}</OpenButton> : c.words }))} />}
    </Insight>
  );
}

/** Where the reply stands, in few words: a light mark has one written and ready, a deep one has none ready yet. */
const READY_WORDS: Record<string, string> = { "Awaiting approval": "reply written, an engineer must check it", Approved: "reply approved, no sending recorded" };
const isReady = (x: BriefQuery) => x.status in READY_WORDS;
const stageOf = (x: BriefQuery): "app" | "engineer" | "send" => (x.status === "Awaiting approval" ? "engineer" : x.status === "Approved" ? "send" : "app");
const MARK_WORDS = { engineer: "Written, an engineer must check it", send: "Approved, not recorded as sent", app: "No reply ready yet" };

/** Every dated question on its day, what is late first; the same questions as a list, for who would rather read. */
function Deadlines({ queries: q, onOpen, ahead = false }: { queries: NonNullable<Brief["queries"]>; onOpen: (to: Target) => void; /** Only the days ahead: what is late already stands beside it. */ ahead?: boolean }) {
  const [asList, setAsList] = useState(false);
  const open = (x: BriefQuery) => () => onOpen({ view: "technicalQueries", id: x.id });
  const about = (x: BriefQuery) => (subjectOf(x) === tagOf(x) ? "" : subjectOf(x));
  const mark = (when: (x: BriefQuery) => string, late = false) => (x: BriefQuery): HorizonMark => ({
    key: x.id, label: shortTag(x), late, ready: isReady(x), stage: ahead ? stageOf(x) : undefined, onOpen: open(x), about: `${[tagOf(x) || "Question", about(x)].filter(Boolean).join(", ")}. ${when(x)}, ${READY_WORDS[x.status] ?? "no reply ready yet"}.`,
  });
  const lateBy = (x: BriefQuery) => `${-(x.days_left ?? 0)} ${plural(-(x.days_left ?? 0), "day", "days")} late`;
  const late = ahead ? [] : q.late.rows, first = q.due[0]?.day;
  const drawn = ahead ? q.due.slice(0, 8) : q.due; // beside the board: today and the seven days after it
  const days: HorizonDay[] = [
    ...(late.length > 0 ? [{ key: "late", name: "Late", date: `${q.late.count} in all`, tone: "late" as const, marks: late.map(mark(lateBy, true)) }] : []),
    ...drawn.map((x) => {
      const p = dayParts(x.day), today = x.day === first, slim = p.weekend && !today && x.queries.length === 0;
      return { key: x.day, name: today ? "Today" : slim ? p.short.slice(0, 2) : p.short, date: slim ? String(p.date) : `${p.date} ${p.month.slice(0, 3)}`, short: String(p.date), tone: today ? "today" as const : undefined, slim,
        marks: x.queries.map(mark(() => `Due ${today ? "today" : `${p.name} ${p.date} ${p.month}`}`)) };
    }),
  ];
  const item = (x: BriefQuery) => ({ key: x.id, label: tagOf(x) || "Question", about: about(x), onOpen: open(x) });
  const list: DueRow[] = [
    ...(late.length > 0 ? [{ key: "late", day: "Late", when: "The longest first", items: late.map(item) }] : []),
    ...q.due.flatMap((x, i) => { const p = dayParts(x.day);
      return x.queries.length === 0 ? [] : [{ key: x.day, day: `${p.name} ${p.date} ${p.month}`, when: i === 0 ? "Today" : i === 1 ? "Tomorrow" : `In ${i} days`, items: x.queries.map(item) }]; }),
  ];
  // nothing is late or due: said in words, an empty chart would not say it; what has no deadline is still named
  if (list.length === 0) return q.open > 0 ? <BandPart id="deadlines-title" testId="due-days" title={dueTitle(q.due)} note={dueNote(q)} /> : null;
  // "ready" says what is left to do: a signature, the sending, or both among these
  const left = (isLate: boolean) => { const s = new Set((isLate ? late : q.due.flatMap((d) => d.queries)).filter(isReady).map((x) => x.status)); return s.size > 1 ? "reply written" : s.has("Approved") ? "reply approved, no sending recorded" : "written, an engineer must check it"; };
  const has = (isLate: boolean, ready: boolean) => (isLate ? late : q.due.flatMap((d) => d.queries)).some((x) => isReady(x) === ready);
  const legend = [
    { key: "a", look: "kit-mark--late kit-mark--ready", words: `Late, ${left(true)}`, used: has(true, true) }, { key: "b", look: "kit-mark--late", words: "Late, no reply ready", used: has(true, false) },
    { key: "c", look: "kit-mark--ready", words: `Coming, ${left(false)}`, used: has(false, true) }, { key: "d", look: "", words: "Coming, no reply ready", used: has(false, false) },
  ].filter((x) => x.used);
  // beside the board a mark has the colour its question has there
  const stages = (["engineer", "send", "app"] as const).filter((s) => drawn.some((d) => d.queries.some((x) => stageOf(x) === s))).map((s) => ({ key: s, look: `kit-portion--${s}`, words: MARK_WORDS[s] }));
  return (
    <BandPart id="deadlines-title" testId="due-days" title={ahead ? weekTitle(q.due) : dueTitle(q.due)} note={dueNote(q)} panel={asList}
      action={<LinkButton tone="inherit" weight="semibold" onClick={() => setAsList((x) => !x)}>{asList ? "Show the days" : "Read as a list"}</LinkButton>}>
      {asList ? <DueList label="Open questions by deadline" days={list} />
        : <Horizon week={ahead} label="Open questions by deadline" days={days} legend={ahead ? stages : legend} hint="Point at a question to see its subject. Press it to open it." onMore={() => setAsList(true)} />}
    </BandPart>
  );
}

/** How late what is late is, and how much comes next, one colour a kind. */
function Late({ work }: { work: Work }) {
  const l = lateness(work);
  if (!l) return null;
  return (
    <Insight testId="lateness" title={l.title} note={l.note}>
      <StackBars label="Open questions and letters by how late they are or when they are due" kinds={l.kinds.map((k) => ({ id: k.id, name: k.label, tone: Math.min(6, work.kinds.indexOf(k) + 1) }))}
        weeks={l.steps.map((s) => ({ key: s.key, name: s.name, about: s.about, counts: s.counts, group: s.late ? "Late" : "To come" }))} />
    </Insight>
  );
}

/** What came in, week by week, one colour a kind. */
function WorkWeeks({ work }: { work: Work }) {
  const w = weeksWords(work);
  const seen = work.kinds.filter((k) => work.weeks.some((x) => (x.counts[k.id] ?? 0) > 0));
  if (seen.length === 0) return null;
  const tone = (k: WorkKind) => Math.min(6, work.kinds.indexOf(k) + 1);
  const busy = busyWeeks(work); // a chart of empty weeks is an empty chart (owner, 25 Dec 2026)
  if (busy) return (
    <Insight testId="work-weeks" title={w.title} note={w.note}>
      <Stack gap={4}>
        <RankBars rows={busy.rows.map((r) => ({ key: r.from, name: r.now ? "This week" : `Week of ${shortDay(r.from)}`, value: r.total, words: r.words }))} />
        <Small>Nothing came in during the other {busy.empty} weeks.</Small>
      </Stack>
    </Insight>
  );
  return (
    <Insight testId="work-weeks" title={w.title} note={w.note}>
      <StackBars label="What came in each week, of every sort" kinds={seen.map((k) => ({ id: k.id, name: k.label, tone: tone(k) }))}
        weeks={work.weeks.map((x, i) => ({ key: x.from, name: i === work.weeks.length - 1 ? "Now" : shortDay(x.from), counts: x.counts,
          about: `Week from ${shortDay(x.from)}: ${seen.map((k) => `${x.counts[k.id] ?? 0} ${k.many}`).join(", ")}` }))} />
    </Insight>
  );
}

/** Each contractor submittal and the steps it has passed. */
function Reviewed({ work, onOpen }: { work: Work; onOpen: (to: Target) => void }) {
  const k = work.kinds.find((x) => x.items.some((i) => i.added));
  if (!k || !k.stages) return null;
  const rows = k.items.filter((i) => i.added).slice(0, ROWS_SHOWN);
  const signed = k.stages.done, waiting = k.stages.engineer;
  return (
    <Insight testId="work-steps" title={`${waiting + signed === k.total && k.total > 1 ? `All ${k.total}` : `${waiting + signed} of ${k.total}`} ${plural(k.total, k.one, k.many)} ${plural(waiting + signed, "is", "are")} reviewed, ${signed === 0 ? "none is signed" : `${signed} signed`}`} note={rows.length < k.total ? `${rows.length} of ${k.total} are shown, the longest waiting first.` : "The longest waiting first."}>
      <Steps label="Submittals and their steps" names={["Came in", "Reviewed", "Signed"]} rows={rows.map((i) => ({ key: i.id, name: i.name, about: i.apart ?? undefined, note: i.comments != null ? `${i.comments} comments to check` : undefined,
        days: [i.added ? shortDay(i.added) : null, i.reviewed ? shortDay(i.reviewed) : null, i.signed ? shortDay(i.signed) : null], next: i.reviewed ? "waits for an engineer" : "waits for its review", onOpen: () => onOpen(openItem(k, i)) }))} />
    </Insight>
  );
}

function Findings({ brief, missing, onOpen, library = [], who }: { brief: Brief; missing: MissingStandard[] | null | undefined; onOpen: (to: Target) => void; library?: Need[]; who?: ReactNode }) {
  const { queries: q, documents: d } = brief;
  const spread = d.added.filter((x) => x.count > 0).length > 2; // papers of one or two days are a line of "What changed", not a chart
  const kinds = [...d.kinds].sort((a, b) => b.total - a.total);
  const gaps = missing ? missingFirst(missing) : [];
  const marked = brief.work ? needOf(brief, "for_review") : undefined;
  const changes = brief.changes.map((c) => ({ ...c, words: changeWords(c) })).filter((c) => c.words);
  const flow = q?.weeks ? q.weeks.slice(q.weeks.findIndex((w) => w.received + w.approved > 0)) : []; // from the first week in which something happened
  return (
    <Stack gap={12}>
      <Columns>
        {who}
        {brief.work && brief.work.kinds.some((k) => k.page !== "technicalQueries" && brief.work!.weeks.some((w) => (w.counts[k.id] ?? 0) > 0)) ? <WorkWeeks work={brief.work} /> : null}
        {brief.work ? <Reviewed work={brief.work} onOpen={onOpen} /> : null}
        {!brief.work && flow.some((w) => w.received + w.approved > 0) ? <Insight testId="weeks" title={weeksTitle(flow)} note={weeksNote(flow)}>
          <PairBars label="Questions received and replies approved, by week" names={["Questions received", "Replies approved"]}
            weeks={flow.map((w, i) => { const p = dayParts(w.from); const name = i === flow.length - 1 ? "Now" : `${p.date} ${p.month.slice(0, 3)}`;
              return { key: w.from, name, about: `Week from ${p.date} ${p.month}: ${w.received} received, ${w.approved} approved`, values: [w.received, w.approved] }; })} />
        </Insight> : null}
        <Insight testId="reading" title={readingTitle(d)} note={readingNote(d)}>
          <ProgressRows most={Math.max(1, ...kinds.map((k) => k.total))} legend={{ done: "Can be searched", doing: "Still being read", left: "Cannot be searched" }}
            rows={kinds.map((k) => ({ key: k.id, name: k.label, sign: <PaperSign type={k.id} family={familyOf(k.id)} size="small" />, tone: familyOf(k.id), words: k.ready === k.total ? `${k.total.toLocaleString("en-US")}, all ready` : `${k.ready.toLocaleString("en-US")} of ${k.total.toLocaleString("en-US")} ready`, done: k.ready, doing: k.reading, left: k.not_searchable }))} />
          {d.unsearchable?.length ? <Files rows={d.unsearchable.map((u) => ({ key: u.document_id, name: u.name, note: `${u.number ? `${u.number}. ` : ""}${u.why}.`, onOpen: () => onOpen({ view: "documents", search: `?open=${encodeURIComponent(u.document_id)}` }) }))} /> : null}
          <Small>{d.boundary}</Small>
        </Insight>
        {spread ? <Insight testId="added" title={addedTitle(d.added)} note={`Papers added each day, the last ${d.added.length} days: ${d.added.reduce((s, x) => s + x.count, 0).toLocaleString("en-US")} in all.`}>
          <DayBars label="Papers added each day" days={d.added.map((x, i) => ({ key: x.day, name: String(dayParts(x.day).date), value: x.count, strong: i >= d.added.length - 2 }))} />
        </Insight> : null}
        {brief.work ? null : <Insight testId="changes" title="What changed yesterday and today">
          {changes.length === 0 ? <Small>No new paper, correction, question or reply since yesterday.</Small> : (
            <Feed rows={changes.slice(0, CHANGES).map((c, i) => ({
              key: `${c.what}-${c.query_id ?? ""}-${c.at}-${i}`, when: changedAt(c.at, brief.today),
              text: c.query_id ? <OpenButton title={`${formatSaudi(c.at)} Saudi time`} onClick={() => onOpen({ view: "technicalQueries", id: c.query_id! })}>{c.words}</OpenButton> : c.words,
            }))} />
          )}
          {changes.length > CHANGES ? <Small>The newest {CHANGES} of {changes.length} are shown.</Small> : null}
        </Insight>}
        <Insight testId="missing-standards" title={missing === undefined ? "Missing standards" : missing === null ? "The missing standards could not be read" : missingTitle(gaps, missing.length)} note={missingNote(gaps, missing?.length ?? 0)}>
          {missing === undefined ? <Small>{READING_CITED}.</Small> : (
            <Stack gap={4}>
              <RankBars rows={gaps.slice(0, MISSING_SHOWN).map((g) => ({ key: g.identifier, name: g.identifier, value: g.cited_by.length, words: `${g.cited_by.length} ${plural(g.cited_by.length, "citation", "citations")}` }))} />
              <div><LinkButton tone="action" weight="semibold" onClick={() => onOpen({ view: "standards", search: MISSING_SEARCH })}>See the whole list</LinkButton></div>
            </Stack>
          )}
        </Insight>
        {marked?.count || library.length > 0 ? <Insight testId="library-notes" title="Also in the library">
          <Stack gap={3}>
                  {marked?.count ? <Small><LinkButton onClick={() => onOpen({ view: "documents", search: "?needs=for_review" })}>{marked.count.toLocaleString("en-US")} {plural(marked.count, "library paper carries", "library papers carry")} the mark “issued for review”</LinkButton>. {plural(marked.count, "It was not sent as a submittal, so it is", "They were not sent as submittals, so they are")} not counted as waiting.</Small> : null}
                  {library.length > 0 ? <Small>{library.map((x, i) => <span key={x.id}>{i ? ", " : ""}<LinkButton onClick={() => x.action && onOpen(x.action.to)}>{x.count.toLocaleString("en-US")} {x.what}</LinkButton></span>)}.</Small> : null}
          </Stack>
        </Insight> : null}
      </Columns>
      <Small>Only the papers and questions you may open are counted here.</Small>
    </Stack>
  );
}

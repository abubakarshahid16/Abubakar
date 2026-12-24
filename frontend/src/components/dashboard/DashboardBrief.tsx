/**
 * THE DASHBOARD'S FIRST SCREEN (owner, 24 Dec 2026; the design he approved): one sentence saying what is late or waiting, the list of
 * what needs a person with the reason beside it, then the coming due dates, how far the reading is, what arrived, which missing standards
 * are cited most and what changed. Every figure is the server's (`/api/dashboard/brief` and the pages' own answers); the sentences are
 * `needsYou.ts`. Each part is drawn as soon as its figures are here. Kit parts only (kitPages).
 */
import { READING_CITED } from "../standards/MissingStandards";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { dashboardBrief, type BriefQuery, type DashboardBrief as Brief } from "../../api/dashboardBrief";
import { documentsApi, reviews as reviewsApi } from "../../api/client";
import { formatSaudi, saudiDay } from "../../format/when";
import { usePoll } from "../../hooks/usePoll";
import type { ManagementSummary, MetricWarning, MissingStandard, ReviewDashboard } from "../../types/api";
import { Button, LinkButton, Notice, OpenButton, Small, Stack } from "../kit/Kit";
import { Band, BandPart, Columns, DayBars, DueList, Feed, Horizon, Insight, NeedsBoard, PairBars, ProgressRows, RankBars, Reason, type DueRow, type HorizonDay, type HorizonMark } from "../kit/KitInsight";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import {
  addedTitle, changeWords, dayParts, dueNote, dueTitle, headline, missingFigures, missingFirst, missingNote, missingTitle, needs, plural, readingNote, readingTitle,
  shortTag, subjectOf, tagOf, weeksNote, weeksTitle, type NeedId, type Target,
} from "./needsYou";

/** Said at the top to everybody but an administrator: a manager must not take a part for the whole project. */
export const OWN_FIGURES = "These figures cover only the questions and papers you may open. The project can have more.";

/** Work on the app's own papers: real, but no contractor waits for it, so it stands under what has a clock (owner, 24 Dec 2026). */
const QUIET: ReadonlySet<NeedId> = new Set(["same_number", "missing", "role"]);
const CHANGES = 7;

/** "14:20" in Saudi time, as everywhere in the TQ and CFC inbox: the days on this page are Saudi days, so its times are too. */
const clock = (iso: string) => formatSaudi(iso).split(", ")[1] ?? "";
function readAt(brief: Brief): string {
  const p = dayParts(brief.today);
  return `${p.name} ${p.date} ${p.month}, updated ${clock(brief.as_of)} Saudi time`;
}
const changedAt = (iso: string, today: string) => (saudiDay(iso) === today ? clock(iso) : "Yesterday");

export interface DashboardBriefProps {
  /** The Dashboard's own figures, read by the page: undefined while loading, null when they could not be read. */
  delivery: ManagementSummary | null | undefined;
  warnings: MetricWarning[] | null | undefined;
  isAdmin: boolean;
  /** Read the page's own figures (deliverables, system checks) again. */
  onRetry: () => void;
  onOpen: (to: Target) => void;
  /** The page's own actions, in the band. */
  actions?: ReactNode;
}

export function DashboardBrief({ delivery, warnings, isAdmin, onRetry, onOpen, actions }: DashboardBriefProps) {
  const [brief, setBrief] = useState<Brief | null | undefined>(undefined);
  const [reviews, setReviews] = useState<ReviewDashboard | null | undefined>(undefined);
  const [missing, setMissing] = useState<MissingStandard[] | null | undefined>(undefined);
  const [chosen, setChosen] = useState<string | null>(null);

  const load = useCallback(() => Promise.all([
    dashboardBrief().then((r) => setBrief(r.ok ? r.data : null)),
    reviewsApi.dashboard().then((r) => setReviews(r.ok ? r.data : null)),
  ]), []);
  usePoll(load, false);
  // the list of missing standards reads every citation: once per visit is enough
  const loadMissing = useCallback(() => documentsApi.missingStandards().then((r) => setMissing(r.ok ? r.data : null)), []);
  useEffect(() => { void loadMissing(); }, [loadMissing]);

  const figures = { brief, reviews, missing, delivery, warnings, isAdmin };
  const list = needs(figures).filter((x) => x.id !== "system"); // the app's own checks stand under "System details", for the person who looks after it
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

/** Where the reply stands, in few words: a light mark has one written and ready, a deep one has none ready yet. */
const READY_WORDS: Record<string, string> = { "Awaiting approval": "reply ready to approve", Approved: "reply approved, not sent yet" };
const isReady = (x: BriefQuery) => x.status in READY_WORDS;

/** Every dated question on its day, what is late first; the same questions as a list, for who would rather read. */
function Deadlines({ queries: q, onOpen }: { queries: NonNullable<Brief["queries"]>; onOpen: (to: Target) => void }) {
  const [asList, setAsList] = useState(false);
  const open = (x: BriefQuery) => () => onOpen({ view: "technicalQueries", id: x.id });
  const about = (x: BriefQuery) => (subjectOf(x) === tagOf(x) ? "" : subjectOf(x));
  const mark = (when: (x: BriefQuery) => string, late = false) => (x: BriefQuery): HorizonMark => ({
    key: x.id, label: shortTag(x), late, ready: isReady(x), onOpen: open(x), about: `${[tagOf(x) || "Question", about(x)].filter(Boolean).join(", ")}. ${when(x)}, ${READY_WORDS[x.status] ?? "no reply ready yet"}.`,
  });
  const lateBy = (x: BriefQuery) => `${-(x.days_left ?? 0)} ${plural(-(x.days_left ?? 0), "day", "days")} late`;
  const late = q.late.rows, first = q.due[0]?.day;
  const days: HorizonDay[] = [
    ...(late.length > 0 ? [{ key: "late", name: "Late", date: `${q.late.count} in all`, tone: "late" as const, marks: late.map(mark(lateBy, true)) }] : []),
    ...q.due.map((x) => {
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
  const left = (isLate: boolean) => { const s = new Set((isLate ? late : q.due.flatMap((d) => d.queries)).filter(isReady).map((x) => x.status)); return s.size > 1 ? "reply written" : s.has("Approved") ? "reply approved, not sent" : "reply to approve"; };
  const has = (isLate: boolean, ready: boolean) => (isLate ? late : q.due.flatMap((d) => d.queries)).some((x) => isReady(x) === ready);
  const legend = [
    { key: "a", look: "kit-mark--late kit-mark--ready", words: `Late, ${left(true)}`, used: has(true, true) }, { key: "b", look: "kit-mark--late", words: "Late, no reply ready", used: has(true, false) },
    { key: "c", look: "kit-mark--ready", words: `Coming, ${left(false)}`, used: has(false, true) }, { key: "d", look: "", words: "Coming, no reply ready", used: has(false, false) },
  ].filter((x) => x.used);
  return (
    <BandPart id="deadlines-title" testId="due-days" title={dueTitle(q.due)} note={dueNote(q)} panel={asList}
      action={<LinkButton tone="inherit" weight="semibold" onClick={() => setAsList((x) => !x)}>{asList ? "Show the days" : "Read as a list"}</LinkButton>}>
      {asList ? <DueList label="Open questions by deadline" days={list} />
        : <Horizon label="Open questions by deadline" days={days} legend={legend} hint="Point at a question to see its subject. Press it to open it." onMore={() => setAsList(true)} />}
    </BandPart>
  );
}

function Findings({ brief, missing, onOpen }: { brief: Brief; missing: MissingStandard[] | null | undefined; onOpen: (to: Target) => void }) {
  const { queries: q, documents: d } = brief;
  const spread = d.added.filter((x) => x.count > 0).length > 2; // papers of one or two days are a line of "What changed", not a chart
  const kinds = [...d.kinds].sort((a, b) => b.total - a.total);
  const gaps = missing ? missingFirst(missing) : [];
  const changes = brief.changes.map((c) => ({ ...c, words: changeWords(c) })).filter((c) => c.words);
  const flow = q?.weeks ? q.weeks.slice(q.weeks.findIndex((w) => w.received + w.approved > 0)) : []; // from the first week in which something happened
  return (
    <Stack gap={12}>
      <Columns>
        {flow.some((w) => w.received + w.approved > 0) ? <Insight testId="weeks" title={weeksTitle(flow)} note={weeksNote(flow)}>
          <PairBars label="Questions received and replies approved, by week" names={["Questions received", "Replies approved"]}
            weeks={flow.map((w, i) => { const p = dayParts(w.from); const name = i === flow.length - 1 ? "Now" : `${p.date} ${p.month.slice(0, 3)}`;
              return { key: w.from, name, about: `Week from ${p.date} ${p.month}: ${w.received} received, ${w.approved} approved`, values: [w.received, w.approved] }; })} />
        </Insight> : null}
        <Insight tall testId="reading" title={readingTitle(d)} note={readingNote(d)}>
          <ProgressRows most={Math.max(1, ...kinds.map((k) => k.total))} legend={{ done: "Can be searched", doing: "Still being read", left: "Cannot be searched" }}
            rows={kinds.map((k) => ({ key: k.id, name: k.label, sign: <PaperSign type={k.id} family={familyOf(k.id)} size="small" />, tone: familyOf(k.id), words: k.ready === k.total ? `${k.total.toLocaleString("en-US")}, all ready` : `${k.ready.toLocaleString("en-US")} of ${k.total.toLocaleString("en-US")} ready`, done: k.ready, doing: k.reading, left: k.not_searchable }))} />
        </Insight>
        {spread ? <Insight testId="added" title={addedTitle(d.added)} note={`Papers added each day, the last ${d.added.length} days: ${d.added.reduce((s, x) => s + x.count, 0).toLocaleString("en-US")} in all.`}>
          <DayBars label="Papers added each day" days={d.added.map((x, i) => ({ key: x.day, name: String(dayParts(x.day).date), value: x.count, strong: i >= d.added.length - 2 }))} />
        </Insight> : null}
        <Insight testId="changes" title="What changed since yesterday">
          {changes.length === 0 ? <Small>No new paper, correction, question or reply since yesterday.</Small> : (
            <Feed rows={changes.slice(0, CHANGES).map((c, i) => ({
              key: `${c.what}-${c.query_id ?? ""}-${c.at}-${i}`, when: changedAt(c.at, brief.today),
              text: c.query_id ? <OpenButton title={`${formatSaudi(c.at)} Saudi time`} onClick={() => onOpen({ view: "technicalQueries", id: c.query_id! })}>{c.words}</OpenButton> : c.words,
            }))} />
          )}
          {changes.length > CHANGES ? <Small>The newest {CHANGES} of {changes.length} are shown.</Small> : null}
        </Insight>
        <Insight testId="missing-standards" title={missing === undefined ? "Missing standards" : missing === null ? "The missing standards could not be read" : missingTitle(gaps, missing.length)} note={missingNote(gaps, missing?.length ?? 0)}>
          {missing === undefined ? <Small>{READING_CITED}.</Small> : (
            <Stack gap={4}>
              <RankBars rows={gaps.slice(0, 5).map((g) => ({ key: g.identifier, name: g.identifier, value: g.cited_by.length, words: `${g.cited_by.length} ${plural(g.cited_by.length, "citation", "citations")}` }))} />
              <div><LinkButton tone="action" weight="semibold" onClick={() => onOpen({ view: "standards" })}>Open the Standards Library</LinkButton></div>
            </Stack>
          )}
        </Insight>
      </Columns>
      <Small>Only the papers and questions you may open are counted here.</Small>
    </Stack>
  );
}

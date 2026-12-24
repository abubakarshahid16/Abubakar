/**
 * THE DASHBOARD'S FIRST SCREEN (owner, 24 Dec 2026; the design he approved): one sentence saying what is late or waiting, the list of
 * what needs a person with the reason beside it, then the coming due dates, how far the reading is, what arrived, which missing standards
 * are cited most and what changed. Every figure is the server's (`/api/dashboard/brief` and the pages' own answers); the sentences are
 * `needsYou.ts`. Each part is drawn as soon as its figures are here. Kit parts only (kitPages).
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { dashboardBrief, type BriefQuery, type DashboardBrief as Brief } from "../../api/dashboardBrief";
import { documentsApi, reviews as reviewsApi } from "../../api/client";
import { pendingRoleSuggestions, type PendingRoleSuggestions } from "../../api/roleSuggestion";
import { formatSaudi, formatWhen, saudiDay } from "../../format/when";
import { usePoll } from "../../hooks/usePoll";
import type { ManagementSummary, MetricWarning, MissingStandard, ReviewDashboard } from "../../types/api";
import { Button, LinkButton, Notice, OpenButton, Small, Stack } from "../kit/Kit";
import { Band, Columns, DayBars, DayStrip, Feed, Insight, NeedsBoard, ProgressRows, RankBars, Reason, type DayCell } from "../kit/KitInsight";
import {
  addedTitle, changeWords, dayParts, dueTitle, headline, missingFigures, missingFirst, missingTitle, needs, plural, readingNote, readingTitle,
  subjectOf, tagOf, type Target,
} from "./needsYou";

const CHANGES = 7;
const ON_A_DAY = 4;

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
  const [roles, setRoles] = useState<PendingRoleSuggestions | null | undefined>(undefined);
  const [missing, setMissing] = useState<MissingStandard[] | null | undefined>(undefined);
  const [chosen, setChosen] = useState<string | null>(null);

  const load = useCallback(() => Promise.all([
    dashboardBrief().then((r) => setBrief(r.ok ? r.data : null)),
    reviewsApi.dashboard().then((r) => setReviews(r.ok ? r.data : null)),
    pendingRoleSuggestions().then(setRoles),
  ]), []);
  usePoll(load, false);
  // the list of missing standards reads every citation: once per visit is enough
  const loadMissing = useCallback(() => documentsApi.missingStandards().then((r) => setMissing(r.ok ? r.data : null)), []);
  useEffect(() => { void loadMissing(); }, [loadMissing]);

  const figures = { brief, reviews, roles, missing, delivery, warnings, isAdmin };
  const list = needs(figures);
  const current = list.find((x) => x.id === chosen) ?? list[0];
  const gone = missingFigures(figures);

  return (
    <>
      <Band titleId="dashboard-title" title={headline(figures, list)} eyebrow={brief ? readAt(brief) : "Dashboard"} actions={actions}>
        {gone.length > 0 ? <Notice tone="problem" title="Some figures are missing">Not known right now: {gone.join(", ")}. This is not a count of zero. <LinkButton tone="inherit" onClick={() => { void load(); if (missing === null) void loadMissing(); onRetry(); }}>Try again</LinkButton></Notice> : null}
        {current ? (
          <NeedsBoard label="What needs a person, most urgent first" chosen={current.id} onChoose={setChosen}
            items={list.map((x) => ({ id: x.id, count: x.count, late: x.late, what: x.what, where: x.where }))}>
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

function Findings({ brief, missing, onOpen }: { brief: Brief; missing: MissingStandard[] | null | undefined; onOpen: (to: Target) => void }) {
  const { queries: q, documents: d } = brief;
  const query = (x: BriefQuery) => ({ key: x.id, label: tagOf(x) || "Query", title: `${tagOf(x)} ${subjectOf(x)}`.trim(), onOpen: () => onOpen({ view: "technicalQueries", id: x.id }) });
  const cell = (rows: BriefQuery[]) => ({ items: rows.slice(0, ON_A_DAY).map(query), more: Math.max(0, rows.length - ON_A_DAY) });
  const days: DayCell[] = q ? [
    ...(q.late.count > 0 ? [{ key: "late", first: "Late", second: "already", tone: "late" as const, ...cell(q.late.rows) }] : []),
    ...q.due.map((x, i) => {
      const p = dayParts(x.day);
      return { key: x.day, first: i === 0 ? "Today" : p.short, second: `${p.date} ${p.month.slice(0, 3)}`, tone: i === 0 ? "today" as const : p.weekend ? "off" as const : undefined, ...cell(x.queries) };
    }),
  ] : [];
  const kinds = [...d.kinds].sort((a, b) => b.total - a.total);
  const gaps = missing ? missingFirst(missing) : [];
  const changes = brief.changes.map((c) => ({ ...c, words: changeWords(c) })).filter((c) => c.words);
  return (
    <Stack gap={12}>
      {q ? (
        <Insight testId="due-days" title={dueTitle(q.due)}
          note={`Contractor questions by deadline: ${q.dated} ${plural(q.dated, "has", "have")} a clear one${q.due_later ? `, ${q.due_later} of them later than this` : ""}.${q.undated ? ` ${q.undated} more ${plural(q.undated, "has", "have")} none, so the app cannot tell when ${plural(q.undated, "it is", "they are")} late.` : ""}`}>
          <DayStrip label="Open queries by deadline" days={days} />
        </Insight>
      ) : null}
      <Columns>
        <Insight testId="reading" title={readingTitle(d)} note={readingNote(d)}>
          <ProgressRows most={Math.max(1, ...kinds.map((k) => k.total))} legend={{ done: "Can be searched", doing: "Still being read", left: "Cannot be searched" }}
            rows={kinds.map((k) => ({ key: k.id, name: k.label, words: k.ready === k.total ? `${k.total.toLocaleString("en-US")}, all ready` : `${k.ready.toLocaleString("en-US")} of ${k.total.toLocaleString("en-US")} ready`, done: k.ready, doing: k.reading, left: k.not_searchable }))} />
        </Insight>
        <Insight testId="added" title={addedTitle(d.added)} note={`Papers added each day, the last ${d.added.length} days: ${d.added.reduce((s, x) => s + x.count, 0).toLocaleString("en-US")} in all.`}>
          <DayBars label="Papers added each day" days={d.added.map((x, i) => ({ key: x.day, name: String(dayParts(x.day).date), value: x.count, strong: i >= d.added.length - 2 }))} />
        </Insight>
      </Columns>
      <Columns>
        <Insight testId="missing-standards" title={missing === undefined ? "Missing standards" : missing === null ? "The missing standards could not be read" : missingTitle(gaps, missing.length)}
          note={gaps.length > 5 ? `The five cited most, of ${gaps.length} that our papers cite and the library does not hold.` : gaps.length ? "Our papers cite these and the library does not hold them." : undefined}>
          {missing === undefined ? <Small>Reading which standards our papers cite</Small> : (
            <Stack gap={4}>
              <RankBars rows={gaps.slice(0, 5).map((g) => ({ key: g.identifier, name: g.identifier, value: g.cited_by.length, words: `${g.cited_by.length} ${plural(g.cited_by.length, "citation", "citations")}` }))} />
              <div><LinkButton tone="action" weight="semibold" onClick={() => onOpen({ view: "standards" })}>Open the Standards Library</LinkButton></div>
            </Stack>
          )}
        </Insight>
        <Insight testId="changes" title="What changed since yesterday">
          {changes.length === 0 ? <Small>Nothing has changed since yesterday morning.</Small> : (
            <Feed rows={changes.slice(0, CHANGES).map((c, i) => ({
              key: `${c.what}-${c.query_id ?? ""}-${c.at}-${i}`, when: changedAt(c.at, brief.today),
              text: c.query_id ? <OpenButton title={formatWhen(c.at)} onClick={() => onOpen({ view: "technicalQueries", id: c.query_id! })}>{c.words}</OpenButton> : c.words,
            }))} />
          )}
          {changes.length > CHANGES ? <Small>The newest {CHANGES} of {changes.length} are shown.</Small> : null}
        </Insight>
      </Columns>
      <Small>{d.boundary} Queries: the ones you may open. A figure that could not be read says so; it is never shown as 0.</Small>
    </Stack>
  );
}

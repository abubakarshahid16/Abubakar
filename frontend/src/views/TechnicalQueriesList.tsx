/**
 * The Technical Queries list column, built ONLY from the shared kit (owner, 27 Nov 2026 03:30; standing rule R1; listed in kitPages.ts):
 * the page header, the mailbox chip, the inbox filters, one toolbar, and THE CORRESPONDENCE INBOX (owner, 23 Dec 2026): one row a query, the
 * newest e-mail first, grouped by its Saudi day. Every value of a row is the server's (`technicalQueryInbox.ts` only says it in words).
 * The mailbox panel, the filters, the new-query form and the More menu's contents are the page's own and come in as `panels`.
 */
import { useState, type ReactNode } from "react";

import { Button, ChipButton, Filters, GroupedTable, LinkButton, MoreMenu, Notice, OneLine, OpenButton, PageHeader, Small, Stack, StatusChip, Tag, TextField } from "../components/kit/Kit";
import type { TechnicalQuery, TechnicalQueryAssignee } from "../api/client";
import { findIn } from "../format/findIn";
import { formatSaudi, saudiDay } from "../format/when";
import { subjectView } from "../format/plainWords";
import { NEW_LOOK } from "../look";
import { evenTag, listSubject, numberWidth, queryTag, replyChip } from "./technicalQueryQuestion";
import { CHIPS, asksDeadline, recordWords, countLine, dayHeading, daysWords, deadlineWords, inboxOf, newestFirst, answerFirst, stillOwed, quickMatch, chipStatus, type QuickView } from "./technicalQueryInbox";
import { DeadlineEditor } from "./TechnicalQueryDeadline";
import { approvalChipWords, type ApprovalMode } from "../api/replyApproval";

const COLUMNS = [
  { key: "ref", label: "TQ/CFC number" },
  { key: "subject", label: "Subject" },
  { key: "received", label: <>Received<br />(Saudi time)</>, card: "Received" },
  { key: "follow", label: <>Latest<br />follow-up</>, card: "Latest follow-up" },
  { key: "deadline", label: <>Response<br />deadline</>, card: "Response deadline" },
  { key: "days", label: "Days left" },
  { key: "status", label: "Status" },
  { key: "next", label: "Next action", card: "Next" },
];

/** "23 Dec 2026," over "11:57": a narrow column keeps the day and the time whole. */
function Time({ at }: { at: string | null }) {
  const [day, time] = formatSaudi(at).split(", ");
  return <><span className="kit-nowrap">{day}{time ? "," : ""}</span> {time ? <><br /><span className="kit-nowrap">{time}</span></> : null}</>;
}

export interface ListPanels {
  /** The mailbox's details, shown when its chip is open. */
  mailbox: ReactNode;
  /** Messages about the Gmail connection and any error, above the count line. */
  messages: ReactNode;
  /** The More menu's contents (finding sources for all, the routing rules); null: no More menu. */
  more: ReactNode | null;
  /** The new-query form and the filters, shown under the toolbar when open. */
  handForm: ReactNode;
  filters: ReactNode;
}

/** The mailbox chip's word and detail, from `mailboxChip`'s words ("Mailbox connected · checked 4 min ago"). */
export function mailboxWords(words: string): { word: string; detail?: string } {
  const importing = words.match(/^Mailbox: importing, (.*)$/);
  if (importing) return { word: "Importing", detail: importing[1] };
  const [word, detail] = words.split(" · ");
  return { word, detail };
}

/** The kind named in the address; one that no question has is not a filter. */
const kindFromAddress = () => new URLSearchParams(window.location.search).get("kind");
const kindOf = (item: TechnicalQuery): string => item.ref_type?.toUpperCase() || "other";
const IN_SIGHT: readonly QuickView[] = ["due", "overdue", "waiting", "compare", "held", "ready"]; // what a manager looks for; the rest is under Filters
const FIRST_KINDS = ["TQ", "CFC"]; // then every other kind the questions have, those without one last

export function TechnicalQueriesList(props: {
  chip: { words: string } | null; mailboxOpen: boolean; onToggleMailbox: () => void;
  loading: boolean; items: TechnicalQuery[]; activeFilters: number; quick: QuickView | null; onQuick: (view: QuickView | null) => void;
  handOpen: boolean; onHand: () => void; filtersOpen: boolean; onFilters: () => void;
  importing: boolean; selectedId: string | null; onOpen: (id: string) => void; assignees: TechnicalQueryAssignee[];
  panels: ListPanels;
  /** An administrator sees the setup hints (who a query goes to); everyone else sees the work. */
  isAdmin?: boolean;
  /** How replies are approved (null: switched off): in Optional mode a waiting reply's chip reads "Draft (not approved)". */
  approvalMode?: ApprovalMode | null;
  /** The Saudi day the server read the list on: "today" for every filter and heading. */
  today?: string | null;
  /** A query changed from its row (its deadline was confirmed): the row the server now has. */
  onChanged?: (query: TechnicalQuery) => void;
  /** While replies are being selected for approval, that list stands in place of these rows (never two lists stacked). */
  rowsHidden?: boolean;
  /** A query is open: on a window where the list stands above it, the rows scroll in their own short area. */
  shortList?: boolean;
}) {
  const { chip, items, quick } = props;
  const today = props.today ?? saudiDay(new Date().toISOString()) ?? "";
  // TQs AND CFCs APART (owner, 23 Dec 2026): one press, always in sight
  const [kind, setKind] = useState<string | null>(kindFromAddress); // "?kind=TQ": the Dashboard opens the kind that was pressed
  const [byNumber, setByNumber] = useState(false);
  const [words, setWords] = useState("");
  const [confirming, setConfirming] = useState<string | null>(null); // the query whose deadline is being confirmed
  const real = items.filter((item) => !inboxOf(item).test); // a record made to try the app is in no figure
  const ofKind = (k: string) => real.filter((item) => kindOf(item) === k).length;
  const held = [...new Set(items.map(kindOf))];
  const kinds = [...FIRST_KINDS.filter((k) => held.includes(k)), ...held.filter((k) => !FIRST_KINDS.includes(k) && k !== "other").sort(), ...held.filter((k) => k === "other")];
  const mixed = kinds.length > 1;
  // the filters count what a press shows: the chosen kind only
  const pool = items.filter((item) => !kind || !held.includes(kind) || kindOf(item) === kind);
  const line = countLine(pool);
  const count = (view: QuickView) => pool.filter((item) => quickMatch(view, item, today)).length;
  const found = findIn(items, words, findWords);
  const shown = pool.filter((item) => found.includes(item) && (!quick || quickMatch(quick, item, today)))
    .sort((a, b) => (byNumber ? 0 : firstThings(a, b)) || byNumberOrder(a, b));
  const elsewhere = shown.length === 0 && words.trim() ? found.length : 0; // "none" is no answer where another list has it
  const width = numberWidth(items);
  const noContractor = real.filter((item) => !item.contractor_name).length;
  const nobodyAll = real.length > 1 && real.every((i) => !i.assignee_user_id);
  const toggle = (view: QuickView) => props.onQuick(quick === view ? null : view);
  const chipOf = ({ view, words }: { view: QuickView; words: string }) => <Button key={view} size="sm" aria-pressed={quick === view} onClick={() => toggle(view)}>{words} {count(view)}</Button>;
  const otherWords = (view: QuickView) => ({ soon: "Due within a week", record: "Reply on record", confirm: "Deadline to confirm", person: "Needs a query number" } as Partial<Record<QuickView, string>>)[view]
    ?? line.parts.find((part) => part.view === view)?.words.replace(/^./, (c) => c.toUpperCase()) ?? "Chosen";
  const row = (item: TechnicalQuery) => {
    const said = inboxOf(item);
    const tag = evenTag(queryTag(item), width);
    const reply = replyChip(item);
    const who = item.assignee_user_id ? (props.assignees.find((p) => p.id === item.assignee_user_id)?.display_name ?? "a person") : nobodyAll ? "" : "Nobody assigned";
    // the subject as words: underscores read as spaces; scan noise says it cannot be read (stored text is not changed)
    const own = listSubject(item);
    const title = (own ? subjectView(own).text || own : "") || tag || "No subject";
    // a discipline code that only repeats the query's type ("TQ" beside "TQ-80") is not said again
    const discipline = item.discipline_code && item.discipline_code.toUpperCase() !== (item.ref_type ?? "").toUpperCase() ? item.discipline_code : null;
    const days = daysWords(said.days_left);
    const people = [item.contractor_name, who].filter(Boolean).join(" · ");
    return {
      key: item.id, selected: props.selectedId === item.id, onOpen: () => props.onOpen(item.id),
      cells: {
        ref: tag || discipline ? <>{tag ? <span data-testid="query-tag" className="kit-nowrap">{tag}</span> : null} {discipline ? <Tag>{discipline}</Tag> : null}</> : null,
        subject: <><OpenButton onClick={() => props.onOpen(item.id)}><OneLine title={title} lines={2}>{title}</OneLine></OpenButton>{people ? <span className="kit-meta">{people}</span> : null}</>,
        received: said.received_at ? <span data-testid="row-received"><Time at={said.received_at} /></span> : "Date not readable",
        follow: said.follow_up_at ? <span data-testid="row-follow-up"><Time at={said.follow_up_at} /></span> : <span className="kit-none">None</span>,
        deadline: <span data-testid="row-deadline" title={said.deadline_note ?? undefined}><span className={said.deadline ? "kit-nowrap" : undefined}>{deadlineWords(said)}</span>{asksDeadline(said) ? <> <LinkButton aria-expanded={confirming === item.id} onClick={() => setConfirming(confirming === item.id ? null : item.id)}>Please confirm</LinkButton></> : null}</span>,
        days: days ? <span data-testid="row-days" className={days.tone ? `kit-${days.tone}` : undefined}>{days.words}</span> : null,
        status: <>{said.test ? <><Tag>Test</Tag> </> : null}<StatusChip word={chipStatus(approvalChipWords(item.status, props.approvalMode ?? null, said.status))} testId="status-chip" />{reply ? <> <StatusChip word={reply} testId="reply-chip" /></> : null}</>,
        next: <>{said.next_action || null}{said.on_record ? <span className="kit-meta">{recordWords(said.on_record)}</span> : null}</>,
      },
      below: confirming === item.id ? <DeadlineEditor query={item} onSaved={(saved) => props.onChanged?.(saved)} onClose={() => setConfirming(null)} /> : undefined,
    };
  };
  return (
    <Stack gap={3}>
      <PageHeader column={props.shortList} title="Technical Queries and CFCs" titleId="technical-queries-title" lead="Technical questions and reports of conflicts between papers, sent by the contractor, each with a drafted reply for an engineer to check." />
      {chip ? (() => { const m = mailboxWords(chip.words); return (
        <div>
          <ChipButton word={m.word} detail={m.detail} expanded={props.mailboxOpen} controls="mailbox-panel" onClick={props.onToggleMailbox} testId="mailbox-chip" />
          {/* what the problem means and what to do, in words (walk of 22 Dec 2026: "Mailbox problem" alone explained nothing) */}
          {m.word === "Mailbox problem" && !props.mailboxOpen ? (
            <p className="mt-1 text-sm text-slateish-300" data-testid="mailbox-problem-help">
              {props.isAdmin
                ? "New e-mails are not coming in. Press it to see why and connect the mailbox again."
                : "New e-mails are not coming in. An administrator connects the mailbox again; the queries already here can still be answered."}
            </p>
          ) : null}
          {props.mailboxOpen ? <div id="mailbox-panel" data-testid="mailbox-panel">{props.panels.mailbox}</div> : null}
        </div>
      ); })() : null}
      {props.panels.messages}
      {props.loading ? <Small>Loading queries</Small> : <>
        {mixed ? <div role="group" aria-label="Show TQs or CFCs" className="kit-row kit-gap-2">
          {([[null, `All ${real.length}`], ...kinds.map((k) => [k, `${k === "other" ? "Other" : k} ${ofKind(k)}`])] as Array<[string | null, string]>).map(([k, words]) => (
            <Button key={words} size="sm" variant={kind === k && !(k === null && quick) ? "primary" : "secondary"} aria-pressed={kind === k && !(k === null && quick)} onClick={() => { setKind(k); if (k === null) props.onQuick(null); }}>{words}</Button>))}
        </div> : null}
        {items.length > 0 ? <TextField id="query-find" type="search" label="Find a question" value={words} placeholder="Number or words of the subject" onChange={(e) => setWords(e.target.value)} /> : null}
        {/* A FEW BY SIGHT, THE REST BEHIND "FILTERS" (owner, 25 Dec 2026: the rows of counters were confusing): the work that waits; every other
            figure is one press away, and a filter that is on always stays in sight */}
        {items.length > 0 ? <Filters label="Inbox filters">
          {CHIPS.filter(({ view }) => quick === view || (IN_SIGHT.includes(view) && count(view) > 0)).map(chipOf)}
          {quick && !CHIPS.some(({ view }) => view === quick) ? <Button size="sm" aria-pressed onClick={() => toggle(quick)}>{otherWords(quick)} {count(quick)}</Button> : null}
          {quick ? <LinkButton onClick={() => props.onQuick(null)}>show all</LinkButton> : null}
        </Filters> : null}
      </>}
      <div role="toolbar" aria-label="Query actions" className="kit-row kit-gap-2">
          <Button size="sm" onClick={props.onHand} aria-expanded={props.handOpen}>New query</Button>
          <Button size="sm" onClick={props.onFilters} aria-expanded={props.filtersOpen} aria-controls="query-filters">{props.activeFilters > 0 ? `Filters (${props.activeFilters} active)` : "Filters"}</Button>
          {items.length > 0 ? <Button size="sm" aria-pressed={byNumber} onClick={() => setByNumber((on) => !on)}>Sort by number</Button> : null}
          {props.panels.more !== null ? <MoreMenu testId="more-menu">{props.panels.more}</MoreMenu> : null}
      </div>
      {props.panels.handForm}
      {props.filtersOpen && !props.loading && items.length > 0 ? <div data-testid="more-filters" className="kit-stack kit-gap-2">
        <Filters label="More filters">
          {CHIPS.filter(({ view }) => !IN_SIGHT.includes(view) && (view === "today" || count(view) > 0)).map(chipOf)}
          {(["soon", "record", "confirm"] as const).filter((view) => count(view) > 0).map((view) => <Button key={view} size="sm" data-tone={view === "confirm" ? "check" : undefined} aria-pressed={quick === view} onClick={() => toggle(view)}>{otherWords(view)} {count(view)}</Button>)}
        </Filters>
        {/* EVERY STATUS WITH ITS NUMBER, EACH A FILTER: the parts add up to the total; "of them" is said apart, never added */}
        <p data-testid="count-line" className="kit-small">
          <strong>{line.total} quer{line.total === 1 ? "y" : "ies"}{props.activeFilters > 0 ? " match the filters" : ""}</strong>{line.parts.length ? ": " : ""}
          {line.parts.map((part, index) => <span key={part.view}>{index ? ", " : ""}<LinkButton pressed={quick === part.view} onClick={() => toggle(part.view)}>{part.n} {part.words}</LinkButton></span>)}
          {line.tests ? `. ${line.tests} test record${line.tests === 1 ? " is" : "s are"} not counted` : null}
          {line.ofThem ? <>. <LinkButton pressed={quick === "person"} onClick={() => toggle("person")}>{line.ofThem.n} of them {line.ofThem.words}</LinkButton></> : null}
        </p>
      </div> : null}
      {props.panels.filters}
      {/* a problem every query shares is said ONCE, never as a chip on every row (H's audit, 27 Nov 2026, (d)); setup advice sits
          UNDER the list as quiet lines, not as boxes above the work (walk of 22 Dec 2026) */}
      {!NEW_LOOK ? setupNotes(noContractor, nobodyAll, real.length, props.isAdmin) : null}
      {props.rowsHidden ? null : <div className={`kit-stack kit-gap-2${props.shortList ? " kit-short-list" : ""}`} aria-label="Technical query list">
        {items.length === 0 && !props.loading ? <Small>{props.importing ? "The import is running: queries appear here as their messages arrive." : "No technical queries have been imported."}</Small> : null}
        {items.length > 0 && shown.length === 0 ? <Small>{words.trim() ? "No question here has these words." : "None right now."}{elsewhere > 0 ? <> <LinkButton tone="action" onClick={() => { setKind(null); props.onQuick(null); }}>Show the {elsewhere} found among all questions</LinkButton></> : null}</Small> : null}
        {shown.length > 0 ? <GroupedTable caption="Technical queries and CFCs: late or due within a week first, then the newest e-mail first. Times are Saudi time." columns={COLUMNS}
          groups={groups(shown, byNumber).map(({ day, rows }) => ({
            key: day ?? "none",
            title: byNumber ? undefined : <span data-testid="day-heading">{day === FIRST ? "Do first: late or due within a week" : dayHeading(day, today)} <span className="kit-grouped__count">({rows.length})</span></span>,
            rows: rows.map((item) => row(item)),
          }))} /> : null}
      </div>}
      {NEW_LOOK ? setupNotes(noContractor, nobodyAll, real.length, props.isAdmin) : null}
    </Stack>
  );
}

/** The setup advice every query shares, said once: above the list in the classic look (a box), under it in the new look (quiet lines). */
function setupNotes(noContractor: number, nobodyAll: boolean, total: number, isAdmin?: boolean): ReactNode {
  const contractor = noContractor > 0 && isAdmin ? (
    <span data-testid="no-contractor-note">{noContractor === total
      ? `None of the ${total} quer${total === 1 ? "y has" : "ies has"} a contractor yet.`
      // "3 of the 6 have NO contractor" (review A of #2323: the older "have a contractor yet" said the opposite of the count)
      : `${noContractor} of the ${total} queries ${noContractor === 1 ? "has" : "have"} no contractor yet.`} Add the contractor&rsquo;s code once, under More, &ldquo;Rules for who it goes to&rdquo;. Every query with that code then gets its contractor.</span>
  ) : null;
  const nobody = nobodyAll ? <span data-testid="nobody-assigned-note">Nobody is assigned to any of these {total} queries yet.</span> : null;
  if (!contractor && !nobody) return null;
  if (!NEW_LOOK) return <>{contractor ? <Notice tone="warn">{contractor}</Notice> : null}{nobody ? <Small>{nobody}</Small> : null}</>;
  return (
    <div className="space-y-1 border-t border-ink-700 pt-3 text-sm text-slateish-300" data-testid="list-setup-notes">
      {nobody ? <p>{nobody}</p> : null}
      {contractor ? <p>{contractor}</p> : null}
    </div>
  );
}

/** What a question can be found by: its number, the subject, the contractor. */
function findWords(item: TechnicalQuery): string {
  return [queryTag(item), item.ref_number && `${item.ref_type ?? ""}-${item.ref_number}`, listSubject(item), item.subject, item.contractor_name].filter(Boolean).join(" ");
}

/** The key of the group above the days. */
const FIRST = "answer-first";
const groupOf = (item: TechnicalQuery) => (answerFirst(item) ? FIRST : inboxOf(item).day);

/** What to answer first, the most overdue on top; then the days, the newest first, and in a day what is still owed before what is done. */
function firstThings(a: TechnicalQuery, b: TechnicalQuery): number {
  const [x, y] = [answerFirst(a), answerFirst(b)];
  if (x !== y) return x ? -1 : 1;
  if (x) return (inboxOf(a).days_left ?? 0) - (inboxOf(b).days_left ?? 0) || newestFirst(a, b);
  const sameDay = inboxOf(a).day === inboxOf(b).day;
  return (sameDay ? Number(!stillOwed(a)) - Number(!stillOwed(b)) : 0) || newestFirst(a, b);
}

/** The rows under each heading, in the order given; one group when they stand by number. */
function groups(shown: TechnicalQuery[], byNumber: boolean): Array<{ day: string | null; rows: TechnicalQuery[] }> {
  if (byNumber) return [{ day: null, rows: shown }];
  const out: Array<{ day: string | null; rows: TechnicalQuery[] }> = [];
  for (const item of shown) {
    const day = groupOf(item);
    if (out.at(-1)?.day === day && out.length) out.at(-1)!.rows.push(item);
    else out.push({ day, rows: [item] });
  }
  return out;
}

/** By number: the kind, then the number as a number (CFC 9 before CFC 10); one without a number comes last. */
function byNumberOrder(a: TechnicalQuery, b: TechnicalQuery): number {
  if (!a.ref_number || !b.ref_number) return Number(!a.ref_number) - Number(!b.ref_number);
  return (a.ref_type ?? "").localeCompare(b.ref_type ?? "") || Number(a.ref_number) - Number(b.ref_number) || 0;
}

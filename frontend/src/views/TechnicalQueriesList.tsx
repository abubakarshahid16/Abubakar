/**
 * The Technical Queries list column, built ONLY from the shared kit (owner, 27 Nov 2026 03:30; standing rule R1; listed in kitPages.ts):
 * the page header, the mailbox chip, the count line that filters, one toolbar, and the queries as one- or two-line rows.
 * The mailbox panel, the filters, the new-query form and the More menu's contents are the page's own and come in as `panels`.
 */
import { useState, type ReactNode } from "react";

import { ChipButton, LinkButton, MoreMenu, Notice, PageHeader, RowButton, Button, Small, Stack, StatusChip, Tag, OneLine } from "../components/kit/Kit";
import type { TechnicalQuery, TechnicalQueryAssignee } from "../api/client";
import { formatWhen } from "../format/when";
import { subjectView } from "../format/plainWords";
import { NEW_LOOK } from "../look";
import { countLine, evenTag, listSubject, numberWidth, queryTag, quickMatch, replyChip, statusChip, type QuickView } from "./technicalQueryQuestion";
import { approvalChipWords, type ApprovalMode } from "../api/replyApproval";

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
  /** While replies are being selected for approval, that list stands in place of these rows (never two lists stacked). */
  rowsHidden?: boolean;
  /** A query is open: on a window where the list stands above it, the rows scroll in their own short area. */
  shortList?: boolean;
}) {
  const { chip, items, quick } = props;
  const line = countLine(items);
  // TQs AND CFCs APART (owner, 23 Dec 2026): one press, always in sight
  const [kind, setKind] = useState<"TQ" | "CFC" | null>(null);
  const ofKind = (k: "TQ" | "CFC") => items.filter((item) => item.ref_type === k).length;
  const mixed = ofKind("TQ") > 0 && ofKind("CFC") > 0;
  const shown = items.filter((item) => (!quick || quickMatch(quick, item)) && (!mixed || !kind || item.ref_type === kind));
  const width = numberWidth(items);
  const noContractor = items.filter((item) => !item.contractor_name).length;
  const nobodyAll = items.length > 1 && items.every((i) => !i.assignee_user_id);
  const toggle = (view: QuickView) => props.onQuick(quick === view ? null : view);
  // SAID ONCE (owner, 27 Nov 2026 12:32: 21 rows each carried the same "Waiting for approval"): the state most of the shown rows share
  // is not repeated on each row; a row shows its chip only when its state differs. The count line names every state with its number,
  // and when the rows are mixed one line says which state an unmarked row is in (new look; the classic look keeps a chip on every row).
  const shownWords = shown.map((item) => statusChip(item.status, item.waiting_on_person).words);
  // only a CLEAR majority loses its chips: near a half/half split hiding one group saves little and adds words (F's gate on #1987)
  const top = NEW_LOOK && shownWords.length > 1 ? mostCommon(shownWords) : null;
  const common = top !== null && shownWords.filter((w) => w === top).length * 2 > shownWords.length ? top : null;
  return (
    <Stack gap={3}>
      <PageHeader title="Technical Queries and CFCs" titleId="technical-queries-title" lead="Questions and change requests from contractors, each with a drafted reply for an engineer to check." />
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
      {/* THE COUNT LINE IS A FILTER: the status parts add up to the total; "of them" is said apart, never added */}
      {props.loading ? <Small>Loading queries</Small> : (
        <p data-testid="count-line" className="kit-lead">
          <strong>{line.total} quer{line.total === 1 ? "y" : "ies"}{props.activeFilters > 0 ? " match the filters" : ""}</strong>{line.parts.length ? ": " : ""}
          {/* a row with no chip is in the state most rows share: the count line names every state with its number (owner, 7 Dec 2026: no
              "(no label)" words) */}
          {line.parts.map((part, index) => <span key={part.view}>{index ? ", " : ""}<LinkButton pressed={quick === part.view} onClick={() => toggle(part.view)}>{part.n} {part.words}</LinkButton></span>)}
          {line.ofThem ? <>. <LinkButton pressed={quick === "person"} onClick={() => toggle("person")}>{line.ofThem.n} of them {line.ofThem.words}</LinkButton></> : null}
          {quick ? <> · <LinkButton onClick={() => props.onQuick(null)}>show all</LinkButton></> : null}
        </p>
      )}
      {mixed ? <div role="group" aria-label="Show TQs or CFCs" className="kit-row kit-gap-2">
        {([[null, `All ${items.length}`], ["TQ", `TQ ${ofKind("TQ")}`], ["CFC", `CFC ${ofKind("CFC")}`]] as const).map(([k, words]) => (
          <Button key={words} size="sm" variant={kind === k ? "primary" : "secondary"} aria-pressed={kind === k} onClick={() => setKind(k)}>{words}</Button>))}
      </div> : null}
      <div role="toolbar" aria-label="Query actions" className="kit-row kit-gap-2">
          <Button size="sm" onClick={props.onHand} aria-expanded={props.handOpen}>New query</Button>
          <Button size="sm" onClick={props.onFilters} aria-expanded={props.filtersOpen} aria-controls="query-filters">{props.activeFilters > 0 ? `Filters (${props.activeFilters} active)` : "Filters"}</Button>
          {props.panels.more !== null ? <MoreMenu testId="more-menu">{props.panels.more}</MoreMenu> : null}
      </div>
      {props.panels.handForm}
      {props.panels.filters}
      {/* a problem every query shares is said ONCE, never as a chip on every row (H's audit, 27 Nov 2026, (d)); setup advice sits
          UNDER the list as quiet lines, not as boxes above the work (walk of 22 Dec 2026) */}
      {!NEW_LOOK ? setupNotes(noContractor, nobodyAll, items.length, props.isAdmin) : null}
      {props.rowsHidden ? null : <div className={`kit-stack kit-gap-2${props.shortList ? " kit-short-list" : ""}`} aria-label="Technical query list">
        {items.length === 0 ? <Small>{props.importing ? "The import is running: queries appear here as their messages arrive." : "No technical queries have been imported."}</Small> : null}
        {items.length > 0 && shown.length === 0 ? <Small>None right now.</Small> : null}
        {shown.map((item) => {
          const tag = evenTag(queryTag(item), width);
          const reply = replyChip(item);
          const who = item.assignee_user_id ? (props.assignees.find((p) => p.id === item.assignee_user_id)?.display_name ?? "a person") : nobodyAll ? "" : "Nobody assigned";
          // the subject as words: underscores read as spaces; scan noise says it cannot be read (stored text is not changed)
          const own = listSubject(item);
          const title = own ? subjectView(own).text || own : "";
          // a discipline code that only repeats the query's type ("TQ" beside "TQ-80") is not said again
          const discipline = item.discipline_code && item.discipline_code.toUpperCase() !== (item.ref_type ?? "").toUpperCase() ? item.discipline_code : null;
          // SUBJECT FIRST, NUMBER SMALL (walk of 22 Dec 2026): in the new look a row with a subject leads with it and says its number
          // small on the second line; a row with no subject leads with its number
          const numberSmall = NEW_LOOK && Boolean(title);
          return (
            <RowButton key={item.id} selected={props.selectedId === item.id} onClick={() => props.onOpen(item.id)}
              first={numberSmall ? <OneLine title={title} lines={2}>{title}</OneLine>
                : <>{tag ? <Tag testId="query-tag">{tag}</Tag> : null}{discipline ? <Tag>{discipline}</Tag> : null}{title ? <OneLine title={title} lines={NEW_LOOK ? 2 : 1}>{title}</OneLine> : null}</>}
              second={((numberSmall && (tag || discipline)) || common === null || statusChip(item.status, item.waiting_on_person).words !== common || reply || item.contractor_name || who || item.due_at) ? <>
                {numberSmall && tag ? <span data-testid="query-tag" className="tabular-nums">{tag}</span> : null}
                {numberSmall && discipline ? <span>{discipline}</span> : null}
                {common === null || statusChip(item.status, item.waiting_on_person).words !== common ? <StatusChip word={approvalChipWords(item.status, props.approvalMode ?? null, statusChip(item.status, item.waiting_on_person).words)} testId="status-chip" /> : null}
                {reply ? <StatusChip word={reply} testId="reply-chip" /> : null}
                {item.contractor_name || who ? <span>{[item.contractor_name, who].filter(Boolean).join(" · ")}</span> : null}
                {item.due_at ? <span>due {formatWhen(item.due_at).split(",")[0]}</span> : null}
                {/* SAID ONCE, NOT ON EVERY ROW (owner's written order, 27 Nov 2026 10:59): "No query number" is the count line's "N of them need a
                    query number" (it filters to them) and "No contractor" is the notice above; a row carries neither, and the opened query
                    still says its own problems in full */}
              </> : null} />
          );
        })}
      </div>}
      {NEW_LOOK ? setupNotes(noContractor, nobodyAll, items.length, props.isAdmin) : null}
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

/** The word most of the list shares (the first one met wins a tie, so the choice is stable as the list is read top to bottom). */
export function mostCommon(words: string[]): string | null {
  const n = new Map<string, number>();
  for (const w of words) n.set(w, (n.get(w) ?? 0) + 1);
  let best: string | null = null;
  for (const w of words) if (best === null || n.get(w)! > n.get(best)!) best = w;
  return best;
}

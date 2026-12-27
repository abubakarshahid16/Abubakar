/**
 * THE DOCUMENT REGISTER (owner, 2 Dec 2026 20:15 PKT): the Documents page as a document controller's register. One table (number,
 * title, revision, type, discipline, originator, status, date, and whether a revision is current), sorted and filtered by any
 * column, paged, all ON THE SERVER. The type buttons are plain words and each button's number is the number of rows its list holds:
 * the server counts both from the same rows. A team filter that hides documents says so on the button ("12, 3 more hidden by your
 * team filter"). A value that could not be read is shown as such, never filled in. Kit parts only (kitPages).
 *
 * `onAvailable(false)` when the server has no register (switched off, or an older server): the page then shows its earlier list.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import {
  REGISTER_FIELDS,
  registerPage,
  type RegisterField,
  type RegisterFlag,
  type RegisterNeedId,
  type RegisterPage,
  type RegisterRow,
  type RegisterSort,
} from "../../api/register";
import { formatDay } from "../../format/when";
import { Button, Fold, LinkButton, Notice, Row, SelectField, Small, Stack, StatusChip, Table, Tag, TextField } from "../kit/Kit";
import { RecordTable, RowNote, TypeLabel } from "../kit/KitInsight";
import { Waiting } from "../kit/KitWaiting";
import { PaperSign } from "../kit/PaperSign";
import { emptyWords, fromFileName, kindWords, numberWords, standing, titleLine } from "./needWords";
import { useFolded } from "./foldedRows";
import { familyOf, signOf } from "./typeFamily";

const PAGE = 100;
/** "Read from the file name", and "Read from the document's role" (a place that already starts with "the" is not given a second one). */
export function readFrom(where: string): string {
  return `Read from ${/^the\s/i.test(where) ? "" : "the "}${where}`;
}

export const COLUMN_WORDS: Record<RegisterField | "state", string> = {
  number: "Number",
  title: "Title",
  revision: "Revision",
  type: "Type",
  discipline: "Discipline",
  originator: "Originator",
  status: "Status",
  date: "Date",
  state: "Current or superseded",
};
const FILTER_COLUMNS = [...REGISTER_FIELDS, "state"] as const;
type FilterColumn = (typeof FILTER_COLUMNS)[number];

/** What a button says: its count, and what a team filter hides ("12, 3 more hidden by your team filter"). */
export function buttonWords(label: string, count: number, hidden: number): string {
  return hidden > 0 ? `${label} ${count}, ${hidden} more hidden by your team filter` : `${label} ${count}`;
}

/** A quiet mark for an empty cell (walk of 22 Dec 2026: "could not be read" / "not on this kind of paper" repeated in most cells of
 *  correspondence rows). The two facts stay apart: a dash is a value this kind of paper does not carry, a question mark one that is
 *  on the paper but could not be read. The legend above the table says so in words; each mark carries its words as hidden text (a
 *  screen reader reads them, a copy of the cell takes them) and its reason on pointing. A value is never filled in. */
export const EMPTY_MARK: Record<RegisterFlag["state"], string> = { not_applicable: "–", by_date: "=", piece: "+", not_read: "?", not_yet: "…", not_found: "×", waiting: "…" };

/** The Type cell: the recorded type, else the kind the one decision gave, marked as such (so the cell, the filter and the sort agree). */
export function typeCell(row: { type: string | null; type_words: string }): string | null {
  if (row.type) return row.type_words;
  return row.type_words && row.type_words !== "Unknown" && !row.type_words.endsWith("type unclear") ? `${row.type_words} (read from the paper)` : null;
}

function Cell({ row, field }: { row: RegisterRow; field: RegisterField }) {
  const value = field === "type" ? typeCell(row) : row[field];
  const flag = row.flags[field];
  if (value) {
    return <span title={row.where[field] ? readFrom(row.where[field]) : undefined}>{value}</span>;
  }
  if (flag) {
    const why = flag.seen ? `${flag.why} (seen: ${flag.seen})` : flag.why;
    // the Type cell says "Unknown" in plain words; the reason it is unknown is its hidden text and its pointer text
    if (field === "type") {
      return (
        <span className="text-slateish-300" title={`Unknown, ${flag.words}: ${why}`} data-testid="empty-mark" data-state={flag.state}>
          Unknown<span className="sr-only">, {flag.words}</span>
        </span>
      );
    }
    return (
      <span className="text-slateish-300" title={`${flag.words}: ${why}`} data-testid="empty-mark" data-state={flag.state}>
        <span aria-hidden="true">{EMPTY_MARK[flag.state] ?? "?"}</span><span className="sr-only">{flag.words}</span>
      </span>
    );
  }
  return <span />;
}

/** The columns of the wide list on the Documents page, after the title; the first three stand as in "List and record". */
const WIDE: ReadonlyArray<readonly [RegisterField, string]> = [["type", "Type"], ["revision", "Revision"], ["date", "Issued"], ["discipline", "Discipline"], ["originator", "Originator"], ["status", "Status"]];

function wideCell(row: RegisterRow, field: RegisterField) {
  if (field === "type") return <TypeLabel key={field} family={familyOf(signOf(row))}>{kindWords(row, typeCell(row))}</TypeLabel>;
  const value = field === "date" ? formatDay(row.date) || row.date : row[field];
  return value ? <span key={field} title={row.where[field] ? readFrom(row.where[field]) : undefined}>{value}</span> : <Small key={field}>{emptyWords(row.flags[field])}</Small>;
}

/** The one legend line for the marks the shown rows use (null when no cell is empty). */
export function legendWords(rows: RegisterRow[]): string | null {
  const used = new Set<string>();
  for (const r of rows) for (const f of Object.values(r.flags)) if (f) used.add(f.state);
  const parts: string[] = [];
  if (used.has("not_applicable")) parts.push("– not on this kind of paper (a query or a letter has no revision or status)");
  if (used.has("by_date")) parts.push("= a standard known by its issue date, it has no revision");
  if (used.has("piece")) parts.push("+ pages cut from one merged contract file, no revision was read on them");
  if (used.has("not_read")) parts.push("? on the paper but could not be read");
  if (used.has("not_found")) parts.push("× not found on the paper");
  if (used.has("not_yet") || used.has("waiting")) parts.push(!used.has("waiting") ? "… not checked" : used.has("not_yet") ? "… not checked, or not read yet" : "… not read yet");
  return parts.length ? `In the table: ${parts.join("; ")}. Point at a mark for the reason. Nothing is filled in.` : null;
}

/** The order, the page and the column filters of the wide list, for the scope they were chosen in. */
export interface Place { scope: string; sort: RegisterSort; direction: "asc" | "desc"; offset: number; filters: Partial<Record<FilterColumn, string>>; teams: string[] }

const ORDERS: ReadonlyArray<readonly [string, string]> = [["title-asc", "Title, A to Z"], ["number-asc", "Number"], ["type-asc", "Type"], ["date-desc", "Newest issued"], ["uploaded_at-desc", "Newest added"]];

export function RegisterTable({
  onAvailable,
  onOpen,
  onDetails,
  onReview,
  refreshKey = 0,
  scope,
  onPage,
  onChoose,
  pick,
  place,
}: {
  /** In the wide list a row opens this paper's record, where every action stands. */
  onChoose?: (documentId: string) => void;
  /** Ticking papers, to say at once what several are for (an administrator's). */
  pick?: { ids: readonly string[]; onToggle: (documentId: string) => void; /** Only ticks on papers that are shown stay: a bulk change never reaches one out of sight. */ keep: (shown: readonly string[]) => void };
  /** Where the reader was in the wide list, kept by the page while a record is open. */
  place?: { current: Place | null };
  /** Each answer, so the page around the table says the count of the list it holds, its own filters included. */
  onPage?: (page: RegisterPage) => void;
  /** The page around the table already chose the kind, the need and the words to find: its own buttons and Find field are left out. */
  scope?: { button: string; needs: RegisterNeedId | null; q: string };
  /** Walk finding W18: go to the review page with this document chosen. Absent: no button. */
  onReview?: (documentId: string) => void;
  onAvailable?: (available: boolean) => void;
  /** Open the document itself (its preview). */
  onOpen: (documentId: string) => void;
  /** Open its register record: where each value was read, the correction form and the history. */
  onDetails: (documentId: string) => void;
  /** Bumped by the page after a correction, so the table reads again. */
  refreshKey?: number;
}) {
  const [page, setPage] = useState<RegisterPage | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [ownButton, setButton] = useState("all");
  const [sort, setSort] = useState<RegisterSort>(place?.current?.sort ?? (scope ? "title" : "number"));
  const [direction, setDirection] = useState<"asc" | "desc">(place?.current?.direction ?? "asc");
  const scoped = scope ? JSON.stringify([scope.button, scope.needs, scope.q]) : "";
  const [offset, setOffset] = useState(place?.current?.scope === scoped ? place.current.offset : 0);
  const [ownQ, setQ] = useState("");
  const button = scope?.button ?? ownButton, q = scope?.q ?? ownQ, need = scope?.needs ?? null;
  const [teams, setTeams] = useState<string[]>(place?.current?.teams ?? []);
  const [filters, setFilters] = useState<Partial<Record<FilterColumn, string>>>(place?.current?.filters ?? {});
  const was = useRef(scoped);
  useEffect(() => { if (was.current !== scoped) { was.current = scoped; setOffset(0); } }, [scoped]);
  useEffect(() => { if (place) place.current = { scope: scoped, sort, direction, offset, filters, teams }; }, [place, scoped, sort, direction, offset, filters, teams]);
  const keep = pick?.keep;
  const folded = useFolded(page?.rows ?? [], { all: need !== null || !scope });
  const seen = page ? folded.list.map((r) => r.row.document_id).join("\n") : null;
  useEffect(() => { if (seen !== null) keep?.(seen ? seen.split("\n") : []); }, [seen, keep]);
  useEffect(() => () => keep?.([]), [keep]);
  const seq = useRef(0);
  const told = useRef(false);

  const read = useCallback(async () => {
    const mine = ++seq.current;
    const r = await registerPage({ button, needs: need, sort, direction, offset, limit: PAGE, q, team: teams, filters });
    if (mine !== seq.current) return;
    if (r.ok) {
      if (r.data.total > 0 && r.data.rows.length === 0 && offset > 0) { setOffset(Math.floor((r.data.total - 1) / PAGE) * PAGE); return; } // the last page was cleared
      setPage(r.data);
      onPage?.(r.data);
      setFailed(null);
      if (!told.current) { told.current = true; onAvailable?.(true); }
    } else if (!told.current && !scope) {
      told.current = true;
      onAvailable?.(false);
    } else {
      setFailed(r.error.message);
    }
  }, [button, need, sort, direction, offset, q, teams, filters, onAvailable, onPage, Boolean(scope)]);

  useEffect(() => {
    const timer = window.setTimeout(() => { void read(); }, page ? 200 : 0);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `page` only decides the first read's delay
  }, [read, refreshKey]);

  if (!page) return failed ? <Notice tone="problem">{failed} <LinkButton tone="inherit" onClick={() => { setFailed(null); void read(); }}>Try again</LinkButton></Notice> : <Waiting label="Loading your papers" />;

  const choose = (id: string) => { setButton(id); setOffset(0); };
  const toggleTeam = (t: string) => { setTeams((now) => (now.includes(t) ? now.filter((x) => x !== t) : [...now, t])); setOffset(0); };
  const setFilter = (c: FilterColumn, v: string) => { setFilters((now) => ({ ...now, [c]: v })); setOffset(0); };
  const sortable = (key: RegisterSort, label: string) => ({
    key, label, sort: sort === key ? (direction === "asc" ? "ascending" as const : "descending" as const) : null,
    onSort: () => { setDirection(sort === key && direction === "asc" ? "desc" : "asc"); setSort(key); setOffset(0); },
  });
  const narrowed = Object.values(filters).filter((v) => v?.trim()).length + teams.length; // said on the closed fold: a narrowed list never hides why
  const shownFrom = page.total === 0 ? 0 : page.offset + 1;
  const shownTo = page.offset + page.rows.length;

  return (
    <Stack gap={3}>
      {scope ? null : <><Row gap={2} label="Document types">
        {page.buttons.map((b) => (
          <Button key={b.id} size="sm" aria-pressed={button === b.id} onClick={() => choose(b.id)}
            data-testid={`register-button-${b.id}`}>
            {buttonWords(b.label, b.count, b.hidden_by_team)}
          </Button>
        ))}
      </Row>
      <Small>{page.boundary} Each number is the number of documents its list shows.</Small></>}
      {scope ? null : <Row gap={3} label="Find and sort">
        <TextField id="register-find" label="Find" placeholder="Any words: title, type, number or equipment tag" value={q}
          onChange={(e) => { setQ(e.target.value); setOffset(0); }} />
        <SelectField id="register-sort" label="Sort by" value={sort} onChange={(e) => { setSort(e.target.value as RegisterSort); setOffset(0); }}>
          {FILTER_COLUMNS.map((c) => <option key={c} value={c}>{COLUMN_WORDS[c]}</option>)}
          <option value="name">File name</option>
          <option value="uploaded_at">Date added</option>
        </SelectField>
        <SelectField id="register-direction" label="Order" value={direction}
          onChange={(e) => { setDirection(e.target.value as "asc" | "desc"); setOffset(0); }}>
          <option value="asc">A to Z, oldest first</option>
          <option value="desc">Z to A, newest first</option>
        </SelectField>
      </Row>}
      {scope ? (
        <Row gap={3} label="Sort">
          <SelectField id="register-order" label="Order" value={`${sort}-${direction}`} onChange={(e) => { const [s, d] = e.target.value.split("-") as [RegisterSort, "asc" | "desc"]; setSort(s); setDirection(d); setOffset(0); }}>
            {ORDERS.map(([value, words]) => <option key={value} value={value}>{value === "title-asc" && button === "contract" ? "The contract's own order" : words}</option>)}
            {ORDERS.some(([value]) => value === `${sort}-${direction}`) ? null : <option value={`${sort}-${direction}`}>By the column pressed</option>}
          </SelectField>
        </Row>
      ) : null}
      <Fold title={narrowed > 0 ? `Filter by column or team (${narrowed} on)` : "Filter by column or team"} testId="register-filters">
        <Stack gap={3}>
          <Row gap={3} label="Filter by column">
            {FILTER_COLUMNS.map((c) => (
              <TextField key={c} id={`register-filter-${c}`} label={`${COLUMN_WORDS[c]} contains`} value={filters[c] ?? ""}
                onChange={(e) => setFilter(c, e.target.value)} />
            ))}
          </Row>
          {page.teams.length > 0 && (
            <Row gap={2} label="Teams">
              {page.teams.map((t) => (
                <Button key={t} size="sm" aria-pressed={teams.includes(t)} onClick={() => toggleTeam(t)}>{t}</Button>
              ))}
            </Row>
          )}
        </Stack>
      </Fold>
      {failed && <Notice tone="problem">{failed}</Notice>}
      {page.rows.length === 0 ? (
        <Notice tone="quiet">No document matches these choices.</Notice>
      ) : scope ? (
        <RecordTable wide caption="Papers, all columns"
          columns={[sortable("title", "Title and number"), ...WIDE.map(([field, words]) => sortable(field, words))]}
          rows={folded.list.map(({ row: r, under, more }) => {
            const stand = more && standing(r)?.word === "Same part" ? null : standing(r);
            return {
              key: r.document_id, chosen: false, under, more, onChoose: () => (onChoose ?? onOpen)(r.document_id),
              pick: pick ? { label: `Tick ${titleLine(r)}, ${r.number ?? r.name}`, on: pick.ids.includes(r.document_id), onToggle: () => pick.onToggle(r.document_id) } : undefined,
              sign: <PaperSign type={signOf(r)} family={familyOf(signOf(r))} />, first: titleLine(r),
              second: <>{numberWords(r)}{fromFileName(r) ? ", title from file name" : ""}{r.duplicate_of.length > 0 ? ", same content as another file" : ""}</>,
              tight: r.revision ? `revision ${r.revision}` : undefined, note: stand ? <RowNote why={stand.why}>{stand.word}</RowNote> : undefined,
              cells: WIDE.map(([field]) => wideCell(r, field)),
            };
          })} />
      ) : (<>
        {legendWords(page.rows) ? <p className="text-sm text-slateish-300" data-testid="register-legend">{legendWords(page.rows)}</p> : null}
        <Table
          caption="Document register"
          columns={["Number", "Title", "Revision", "Type", "Discipline", "Originator", "Status", "Date", "Current", ""]}
          rows={page.rows.map((r) => ({
            key: r.document_id,
            cells: [
              <Cell key="n" row={r} field="number" />,
              r.title ? <span title={r.name}>{r.title}</span> : <span title={r.flags.title?.why}>{r.name}</span>,
              <Cell key="r" row={r} field="revision" />,
              <Cell key="t" row={r} field="type" />,
              <Cell key="d" row={r} field="discipline" />,
              <Cell key="o" row={r} field="originator" />,
              <Cell key="s" row={r} field="status" />,
              <Cell key="dt" row={r} field="date" />,
              <span key="c">
                {r.state_words ? <StatusChip word={r.state === "current" ? "Current" : "Superseded"} why={r.state_words} /> : null}
                {r.duplicate_of.length > 0 ? <Tag>Same content as another document</Tag> : null}
              </span>,
              <Row key="a" gap={2}>
                <Button size="sm" onClick={() => onOpen(r.document_id)}>Open</Button>
                {onReview && <Button size="sm" variant="secondary" aria-label={`Review ${r.title || r.name}`} onClick={() => onReview(r.document_id)}>Review</Button>}
                <Button size="sm" variant="secondary" onClick={() => onDetails(r.document_id)}>Details</Button>
              </Row>,
            ],
          }))}
        />
      </>)}
      <Row gap={3} label="Pages">
        <Small>Showing {shownFrom} to {shownTo} of {page.total}{folded.words}.</Small>
        <Button size="sm" variant="secondary" disabled={page.offset === 0} onClick={() => setOffset(Math.max(0, page.offset - PAGE))}>
          Previous
        </Button>
        <Button size="sm" variant="secondary" disabled={shownTo >= page.total} onClick={() => setOffset(page.offset + PAGE)}>
          Next
        </Button>
      </Row>
    </Stack>
  );
}

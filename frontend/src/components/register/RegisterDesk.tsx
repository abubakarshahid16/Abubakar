/**
 * THE DOCUMENTS PAGE AS A DOCUMENT CONTROLLER'S DESK (owner, 24 Dec 2026; the design he approved): the lists that still need a person,
 * then the register, newest first, with the chosen paper's record beside it. Every figure is the server's own (`/api/register`): a tile
 * or a kind button shows the number of rows its list holds. The view is kept in the page's address, so a list can be linked to and comes
 * back after a refresh. "All columns" is the same list with every column, where an administrator can tick several papers. Kit parts only (kitPages).
 *
 * `onAvailable(false)` when the server has no register: the page then shows its earlier list.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { useRoomAtLeast } from "../../room";
import { REGISTER_NEEDS, registerPage, registerRecord, type RegisterNeedId, type RegisterPage, type RegisterRow, type RegisterSort } from "../../api/register";
import { formatDay } from "../../format/when";
import { cameTo, markOf, writeOpen } from "../../hooks/openEntry";
import { IDLE_MS, tabHidden } from "../../hooks/usePoll";
import type { DocumentRole } from "../../types/api";
import { Button, LinkButton, Notice, Row, SelectField, Small, Stack } from "../kit/Kit";
import { Band, BandSearch, ListAndRecord, ListBar, NeedTiles, ReadTiles, RecordTable, RowNote, TypeLabel } from "../kit/KitInsight";
import { Waiting } from "../kit/KitWaiting";
import { PaperSign } from "../kit/PaperSign";
import { familyOf, signOf } from "./typeFamily";
import { RegisterDeskRecord } from "./RegisterDeskRecord";
import { useFolded } from "./foldedRows";
import { RegisterTable, typeCell, type Place } from "./RegisterTable";
import { TypeGroups } from "./TypeGroups";
import { NavLink } from "../NavLink";
import { BEST, NEED_WORDS, READ_BY_APP, TO_DECIDE, decideTile, emptyWords, firstSort, fromFileName, kindWords, listWords, missingWords, readTile, numberWords, standing, titleLine, type Order } from "./needWords";

const PAGE = 50;
const ORDERS: ReadonlyArray<readonly [string, string]> = [["uploaded_at-desc", "Newest added"], ["date-desc", "Newest issued"], ["title-asc", "Title, A to Z"], ["number-asc", "Number"], ["type-asc", "Type"]];
type Shown = "desk" | "columns";
interface Answer { page: RegisterPage; button: string; need: RegisterNeedId | null; q: string; type?: string }
interface View { shown: Shown; need: RegisterNeedId | null; button: string; q: string; open: string | null; /** Only papers of this type, by its words (the Dashboard opens the letters with it). */ type?: string }

export function viewFrom(search: string): View {
  const p = new URLSearchParams(search);
  const need = p.get("needs"), shown = p.get("view");
  return {
    shown: shown === "columns" ? shown : "desk",
    need: (REGISTER_NEEDS as readonly string[]).includes(need ?? "") ? (need as RegisterNeedId) : null,
    button: p.get("kind") || "all", q: p.get("find") ?? "", open: p.get("open"), ...(p.get("type") ? { type: p.get("type")! } : {}),
  };
}
export function searchOf(v: View): string {
  const p = new URLSearchParams();
  if (v.need) p.set("needs", v.need);
  if (v.button !== "all") p.set("kind", v.button);
  if (v.type) p.set("type", v.type);
  if (v.q.trim()) p.set("find", v.q.trim());
  if (v.shown !== "desk") p.set("view", v.shown);
  if (v.open) p.set("open", v.open);
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** This list's name in the browser's history. */
const LIST = "documents";

/** With less room (50rem, the same width as in kitInsight.css) the record stands above the list, so nothing is chosen until a person chooses. */
const BESIDE = 50;

export interface RegisterDeskProps {
  /** The address's own query ("?needs=role"), read when the page opens. */
  initialSearch?: string;
  /** Changes with every visit to the page, also one to the address already shown. */
  visit?: unknown;
  isAdmin: boolean;
  onAvailable: (available: boolean) => void;
  onOpen: (id: string) => void;
  onDetails: (id: string) => void;
  onReview?: (id: string) => void;
  onRole: (id: string, role: DocumentRole) => void;
  refreshKey: number;
  /** Adding papers: shown when asked for. */
  adding: ReactNode;
  /** Ticking several papers in "All columns" to say what they are for, and the bar that does it (an administrator's). */
  pick?: { ids: readonly string[]; onToggle: (id: string) => void; keep: (shown: readonly string[]) => void; bar: ReactNode };
  /** The file behind a paper: rename, remove, read again, how it was read. */
  onFile: (id: string) => void;
  /** What the last action on a paper did. */
  notice?: ReactNode;
}

export function RegisterDesk({ initialSearch = "", visit, isAdmin, onAvailable, onOpen, onDetails, onReview, onRole, refreshKey, adding, pick, onFile, notice }: RegisterDeskProps) {
  const [view, setView] = useState<View>(() => viewFrom(initialSearch));
  const [order, setOrder] = useState(() => { const v = viewFrom(initialSearch); return firstSort(v.need, v.button); });
  const [searched, setSearched] = useState<Order>(BEST); // while words are searched: the paper that fits them best first
  const [offset, setOffset] = useState(0);
  // an answer keeps the question it answers, so a heading never names a list that is not the one shown
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [columns, setColumns] = useState<Answer | null>(null); // "All columns" has filters of its own: its counts are its own answer's
  const [held, setHeld] = useState<string | null>(null); // the paper shown while nobody has chosen one: it stays when newer papers arrive
  const [failed, setFailed] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [asked, setAsked] = useState(0);
  const place = useRef<Place | null>(null); // the wide list is found again as it was left
  const [other, setOther] = useState<RegisterRow | null>(null); // a chosen paper that is not on the page of rows shown
  const [otherProblem, setOtherProblem] = useState<{ id: string; gone: boolean; words: string } | null>(null);
  const seq = useRef(0);
  const told = useRef(false);

  // A paper opened from the list: the browser's Back closes it and leaves the list as it stands (`openEntry.ts`; walk of 28 Dec 2026)
  const at = useRef(markOf(LIST));
  const drawn = useRef(view);
  const shownAlready = useRef(false); // the first paper stands beside the list before anybody presses it: nothing for Back to undo
  useEffect(() => {
    const from = view.open && !drawn.current.open ? drawn.current.shown : undefined; // a row of "All columns" opens beside the list; Back returns to the columns
    drawn.current = view;
    if (import.meta.env.MODE === "test") return; // a rendered test does not own the address bar
    at.current = writeOpen(LIST, view.open, { arrived: shownAlready.current || !markOf(LIST), url: window.location.pathname + searchOf(view), from });
    shownAlready.current = false;
  }, [view]);
  useEffect(() => {
    const back = () => {
      const from = at.current?.from as Shown | undefined, came = cameTo(LIST, at.current);
      if (!came) return;
      at.current = came.mark;
      if (came.same) setView((v) => ({ ...v, open: came.mark.open, shown: came.mark.top ? "desk" : from ?? v.shown }));
      else visitList(viewFrom(window.location.search));
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  const { need, button, q, shown, open, type } = view;
  const searching = q.trim() !== "" && need !== "same_number"; // the files of one number stay together, searched or not
  const { sort, direction } = searching ? searched : order; // strings, so a new object never asks the server again
  // what is asked for now, and what the list shown answers: while they differ the page says that it is loading
  const asking = JSON.stringify([button, need, q, type, sort, direction, offset]);
  const [answered, setAnswered] = useState<string | null>(null);
  const read = useCallback(async () => {
    const mine = ++seq.current;
    const r = await registerPage({ button, needs: need, q, sort, direction, offset, limit: PAGE, filters: type ? { type } : undefined });
    if (mine !== seq.current) return;
    if (r.ok) {
      setFailed(null);
      if (r.data.total > 0 && r.data.rows.length === 0 && offset > 0) { setOffset(Math.floor((r.data.total - 1) / PAGE) * PAGE); return; } // the last page was cleared
      setAnswer({ page: r.data, button, need, q, type }); setAnswered(asking);
      if (!told.current) { told.current = true; onAvailable(true); }
    } else if (!told.current && button !== "all" && r.error.code === "invalid_parameter") {
      setView((v) => ({ ...v, button: "all" })); // an address naming a type this server does not know
    } else if (!told.current) {
      told.current = true;
      onAvailable(false);
    } else setFailed(r.error.message);
  }, [button, need, q, type, sort, direction, offset, asking, onAvailable]);
  const started = useRef(false);
  useEffect(() => {
    const timer = window.setTimeout(() => { started.current = true; void read(); }, started.current ? 200 : 0);
    const again = window.setInterval(() => { if (!tabHidden()) void read(); }, IDLE_MS); // papers arrive and are read by themselves
    return () => { window.clearTimeout(timer); window.clearInterval(again); };
  }, [read, refreshKey]);

  // another visit to this page (the menu, a link) opens the list its address names; Back and Forward are answered above
  const visitList = (next: View) => {
    place.current = null; // a new visit begins with the whole list
    setView(next); setOrder(firstSort(next.need, next.button)); setOffset(0); setHeld(null);
  };
  const visited = useRef({ initialSearch, visit });
  useEffect(() => {
    if (visited.current.initialSearch === initialSearch && visited.current.visit === visit) return;
    visited.current = { initialSearch, visit };
    if (!markOf(LIST)) visitList(viewFrom(initialSearch));
  }, [initialSearch, visit]);

  // the paper just settled stays in view though its list no longer holds it: a second press never lands on the next paper's button
  // It is held when the save starts, so a save that ends late cannot take the place of a paper chosen since.
  const hold = (id: string) => { shownAlready.current = !open && id === chosenId; setView((v) => ({ ...v, open: id })); setAsked(0); };
  const page = answer?.page ?? null;
  const loading = shown === "desk" && answered !== null && answered !== asking && !failed;
  const rows = page?.rows ?? [];
  const first = rows.some((r) => r.document_id === held) ? held : rows[0]?.document_id ?? null;
  const beside = useRoomAtLeast(BESIDE);
  const chosenId = open ?? (beside ? first : null);
  const folded = useFolded(rows, { all: need !== null, chosen: chosenId });
  if (held !== first) setHeld(first); // during the draw, not after it: a newer paper can arrive before an effect has run
  const listed = shown === "columns" ? columns ?? answer : answer; // what the tiles, the types and the heading speak of
  const onColumns = useCallback((p: RegisterPage) => setColumns({ page: p, button, need, q }), [button, need, q]);
  const onPage = rows.find((r) => r.document_id === chosenId);
  if (onPage && other !== onPage) setOther(onPage); // kept, so the record and what was typed in it stay when newer papers push it off this page
  const elsewhere = chosenId && page && !onPage ? chosenId : null;
  useEffect(() => {
    if (!elsewhere) return;
    let cancelled = false;
    setOtherProblem(null);
    void registerRecord(elsewhere).then((r) => {
      if (cancelled) return;
      if (r.ok) setOther(r.data.row); else setOtherProblem({ id: elsewhere, gone: r.error.code === "not_found", words: r.error.message });
    });
    return () => { cancelled = true; };
  }, [elsewhere, refreshKey]);
  const problem = otherProblem?.id === elsewhere ? otherProblem : null; // never said of another paper
  const chosen = onPage ?? (other?.document_id === chosenId ? other : undefined);

  const change = (next: Partial<View>) => { setView((v) => ({ ...v, open: null, ...next })); setOffset(0); setHeld(null); setColumns(null); };
  const chooseNeed = (id: RegisterNeedId) => {
    const next = need === id ? null : id;
    change({ need: next, button: "all", shown, type: undefined }); // every kind, so the list holds the tile's own figure
    setOrder(firstSort(next));
  };
  const choose = (id: string) => { shownAlready.current = !open && id === chosenId; setView((v) => ({ ...v, open: id })); setAsked((x) => x + 1); };
  const putInOrder = searching ? setSearched : setOrder; // an order chosen for a search ends with the search
  const sortBy = (by: RegisterSort) => {
    putInOrder({ sort: by, direction: sort === by ? (direction === "asc" ? "desc" : "asc") : by === "uploaded_at" ? "desc" : "asc" });
    setOffset(0);
  };
  const column = (label: string, by: RegisterSort) => ({
    key: by, label, onSort: () => sortBy(by), sort: sort === by ? (direction === "asc" ? "ascending" as const : "descending" as const) : null,
  });
  const orders = searching ? [[`${BEST.sort}-${BEST.direction}`, "Best match"] as const, ...ORDERS] : button === "contract" ? ORDERS.map(([value, words]) => [value, value === "title-asc" ? "The contract's own order" : words] as const) : ORDERS;

  const pressed = (id: RegisterNeedId) => need === id;
  const needsNow = listed?.page.needs ?? [];
  const inOrder = (ids: readonly RegisterNeedId[]) => ids.flatMap((id) => needsNow.filter((x) => x.id === id));
  const toDecide = inOrder(TO_DECIDE).filter((x) => x.count > 0 || pressed(x.id)); // nothing to settle: no tile
  const readByApp = inOrder(READ_BY_APP);
  const last = page ? page.offset + rows.length : 0;
  return (
    <>
      <Band titleId="documents-title" title="Documents"
        lead={page ? undefined : "Reading the register"}
        actions={<>
          <BandSearch id="desk-find" label="Find a paper" placeholder="Any words: title, type, number or equipment tag" value={q} onChange={(v) => { change({ q: v }); if (v.trim() === "") setSearched(BEST); }} />
          <Button variant="primary" aria-expanded={addOpen} onClick={() => setAddOpen((x) => !x)}>{addOpen ? "Close adding" : "Add papers"}</Button>
        </>}>
        {toDecide.length > 0 ? (
          <NeedTiles label={isAdmin ? "For you to settle" : "For an administrator to settle"} tiles={toDecide.map((x) => ({ id: x.id, ...decideTile(x), pressed: pressed(x.id), onPress: () => chooseNeed(x.id) }))} />
        ) : null}
      </Band>
      <Stack gap={4}>
        {addOpen ? adding : null}
        {notice}
        {!listed ? null : <TypeGroups buttons={listed.page.buttons} chosen={button} onChoose={(id) => { change({ button: id, type: undefined }); if ((id === "contract") !== (button === "contract")) setOrder(firstSort(need, id)); }} />}
        <ListBar label="Show the documents as" views={([["desk", "List and record"], ["columns", "All columns"]] as const).map(([id, words]) => (
          <Button key={id} size="sm" aria-pressed={shown === id} onClick={() => change({ shown: id })}>{words}</Button>
        ))}>
          {listed ? <strong data-testid="desk-list-words">{listWords(listed.page, listed.button, listed.need, listed.q, listed.type)}</strong> : null}
          {shown === "desk" ? (
            <SelectField id="desk-order" label="Order" value={`${sort}-${direction}`} onChange={(e) => { const [by, way] = e.target.value.split("-") as [RegisterSort, "asc" | "desc"]; putInOrder({ sort: by, direction: way }); setOffset(0); }}>
              {orders.map(([value, words]) => <option key={value} value={value}>{words}</option>)}
              {orders.some(([value]) => value === `${sort}-${direction}`) ? null : <option value={`${sort}-${direction}`}>By the column pressed</option>}
            </SelectField>
          ) : null}
          {need ? <LinkButton tone="action" onClick={() => chooseNeed(need)}>Show every paper</LinkButton> : type ? <LinkButton tone="action" onClick={() => change({ type: undefined })}>Show every type here</LinkButton> : null}
        </ListBar>
        {need ? <Small>{NEED_WORDS[need].about}</Small> : null}
        {listed?.page.read_as?.length && listed.q.trim() !== "" ? <Small>{listed.page.read_as.map((w) => `"${w.typed}" was read as "${w.read}".`).join(" ")}</Small> : null}
        {listed?.page.partial_match && listed.q.trim() !== "" ? <Small>{missingWords(listed.page)}</Small> : null}
        {listed && listed.q.trim() !== "" ? <Small>This box looks at titles, numbers, types and tags. <NavLink view="chat" className="kit-link">Ask in Chat</NavLink> to find words inside a paper.</Small> : null}
        {failed ? <Notice tone="problem" title="The list could not be read again">{failed} What you see is the last answer.</Notice> : null}

        {shown === "columns" ? (<>
          {pick?.bar}
          <RegisterTable onChoose={(id) => { setView((v) => ({ ...v, shown: "desk", open: id })); setAsked((x) => x + 1); }} pick={pick} place={place} scope={{ button, needs: need, q }} onPage={onColumns} onOpen={onOpen} onDetails={onDetails} onReview={onReview} refreshKey={refreshKey} />
        </>) : !page ? <Waiting label="Loading your papers" /> : (
          <ListAndRecord label="The chosen paper" busy={loading ? "Loading the list you chose\u2026" : undefined}
            list={rows.length === 0 ? (
              <Notice tone="quiet">{answer?.need && !answer.q.trim() && answer.button === "all" ? "Nothing is left on this list." : "No paper matches these choices."}</Notice>
            ) : (
              <Stack gap={4}>
                <RecordTable caption={answer ? listWords(page, answer.button, answer.need, answer.q) : "Papers"}
                  columns={[column("Title and number", "title"), column("Type", "type"), column("Revision", "revision"), column("Issued", "date")]}
                  rows={folded.list.map(({ row: r, under, more }) => {
                    const stand = more && standing(r)?.word === "Same part" ? null : standing(r);
                    return {
                      key: r.document_id, chosen: r.document_id === chosenId, under, more, onChoose: () => choose(r.document_id),
                      sign: <PaperSign type={signOf(r)} family={familyOf(signOf(r))} />, first: titleLine(r), second: <>{numberWords(r)}{fromFileName(r) ? ", title from file name" : ""}</>, tight: r.revision ? `revision ${r.revision}` : undefined, note: stand ? <RowNote why={stand.why}>{stand.word}</RowNote> : undefined,
                      cells: [
                        <TypeLabel key="t" family={familyOf(signOf(r))}>{kindWords(r, typeCell(r))}</TypeLabel>,
                        // an empty value says why in two words; the record beside the list says it in full
                        r.revision ?? <Small key="r">{emptyWords(r.flags.revision)}</Small>,
                        r.date ? formatDay(r.date) || r.date : <Small key="d">{emptyWords(r.flags.date)}</Small>,
                      ],
                    };
                  })} />
                <Row gap={3} label="Pages">
                  <Small>{(page.offset + 1).toLocaleString("en-US")} to {last.toLocaleString("en-US")} of {page.total.toLocaleString("en-US")}{folded.words}</Small>
                  <Button size="sm" disabled={page.offset === 0} onClick={() => { setView((v) => ({ ...v, open: null })); setOffset(Math.max(0, page.offset - PAGE)); }}>Previous</Button>
                  <Button size="sm" disabled={last >= page.total} onClick={() => { setView((v) => ({ ...v, open: null })); setOffset(page.offset + PAGE); }}>Next</Button>
                </Row>
                <Small>{page.boundary}</Small>
              </Stack>
            )}
            record={problem?.gone ? <Notice tone="problem" title="This paper cannot be opened any more">{problem.words}</Notice> : chosen ? (<>
              {problem ? <Notice tone="problem" title="This record could not be read again">{problem.words} What you see is the last answer.</Notice> : null}
              <RegisterDeskRecord key={chosen.document_id} row={chosen} isAdmin={isAdmin} asked={open === chosen.document_id ? asked : 0} onOpen={onOpen} onReview={onReview} onDetails={onDetails} onFile={onFile} onChoose={choose} onSaving={hold} onRole={onRole} />
            </>) : problem ? <Notice tone="problem">{problem.words}</Notice> : chosenId ? <Small>Loading the record…</Small> : null} />
        )}
        {readByApp.length > 0 ? (
          <ReadTiles label="What the app has read from the papers" tiles={readByApp.map((x) => ({
            id: x.id, ...readTile(x), pressed: pressed(x.id), onPress: x.count > 0 || pressed(x.id) ? () => chooseNeed(x.id) : undefined,
          }))} />
        ) : null}
      </Stack>
    </>
  );
}

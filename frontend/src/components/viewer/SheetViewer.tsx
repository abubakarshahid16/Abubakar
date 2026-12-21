/**
 * "Open" beside each CRS download (owner, 17 Dec 2026: "I cannot open the CRS in the live app").
 *
 * The rows come from `GET .../general/sheet/view`, which the server reads back from the very bytes the download gives. So this shows
 * exactly what the Excel file holds, and refuses exactly where the download refuses (the completeness 409 with its sentence, the
 * contractor copy before sign-off, a paper the reader may not open). Nothing here builds or changes a sheet.
 *
 * Layout: the first sheet's count sentence on top (said once: a tab's line repeating it is not drawn again), then one tab per sheet.
 * A table's row is a compact card ("1 · Major · page 2 · Field", the comment, Rule says, "Rule: standard, clause" (read from the hidden cells too), Paper says, the rest under More), so a
 * seven-column sheet stays readable on a phone. Every value is the file's cell, unchanged. The columns the file hides when it opens are hidden here too, one press away.
 */
import { useCallback, useEffect, useState } from "react";
import { type SheetCell, type SheetCopy, type SheetTab, type SheetView, downloadGeneralSheetWithCode, sheetView } from "../../api/generalReview";
import { FullscreenDialog } from "../chat/FullscreenDialog";
import columnsFile from "./sheetColumns.json";
import { Button, Fold, LinkButton, Notice, Row, ShowMore, Small, Stack } from "../kit/Kit";

const STEP = 50;

const ROUGH_WORDS = "This review is a rough draft by the AI on this computer (earlier version). Check every comment before you use it.";

type Load =
  | { state: "loading" }
  | { state: "ready"; view: SheetView }
  | { state: "refused"; message: string; code: string | null };

function text(cell: SheetCell): string {
  if (cell === null) return "";
  if (typeof cell === "boolean") return cell ? "Yes" : "No";
  return String(cell);
}

const filled = (cell: SheetCell) => text(cell).trim() !== "";

/** A line above a table: "Label: value" when it has a label and a value; the cells joined otherwise. */
function Line({ cells }: { cells: SheetCell[] }) {
  const parts = cells.filter(filled).map(text);
  if (parts.length >= 2) {
    return (
      <p className="whitespace-pre-wrap break-words text-sm text-slateish-200">
        <strong className="text-slateish-100">{parts[0].replace(/:$/, "")}:</strong> {parts.slice(1).join(" · ")}
      </p>
    );
  }
  return <p className="whitespace-pre-wrap break-words text-sm text-slateish-200">{parts[0] ?? ""}</p>;
}

/** The card slot of each header the backend's builders write, per sheet kind (`sheetColumns.json`; exact header words, case and spaces
 *  folded). A header not listed goes under More: a guess never puts a column in the wrong place. */
type Slot = "no" | "tag" | "page" | "where" | "title" | "comment" | "rule" | "standard" | "clause" | "quote";
interface Kind { slots: Record<string, Slot>; more: string[] }
const KINDS = (columnsFile as { kinds: Record<string, Kind> }).kinds;

const fold = (header: string) => header.toLocaleLowerCase("en-US").split(/\s+/).filter(Boolean).join(" ");

/** The slot of each column (by index), from the one kind whose listed headers hold every header of this sheet; none for an unknown
 *  sheet. When two kinds fit, the one listing the fewest headers is the closer one. */
function slotsOf(headers: string[]): Partial<Record<Slot, number>> {
  const mine = headers.map(fold).filter(Boolean);
  let best: Kind | null = null;
  let size = Infinity;
  for (const kind of Object.values(KINDS)) {
    const listed = new Set([...Object.keys(kind.slots), ...kind.more].map(fold));
    if (mine.every((h) => listed.has(h)) && listed.size < size) { best = kind; size = listed.size; }
  }
  const out: Partial<Record<Slot, number>> = {};
  if (!best) return out;
  const bySlot = new Map(Object.entries(best.slots).map(([h, s]) => [fold(h), s]));
  headers.forEach((h, i) => {
    const slot = bySlot.get(fold(h));
    if (slot && out[slot] === undefined) out[slot] = i;
  });
  return out;
}

/** One row as a compact card, like the review page's cards: "1 · Major · page 2 · Title", the comment, "Rule says", "Rule: standard, clause",
 *  "Paper says", and every other filled column under "More". Each value is the file's cell, unchanged. */
function RowCard({ row, columns, slots, hidden }: {
  row: SheetCell[]; columns: { name: string; i: number }[]; slots: Partial<Record<Slot, number>>;
  /** the columns the file hides when it opens: a slot still reads its cell (every comment shows its standard and clause), and the raw
   *  column stays under "Show the technical columns" */
  hidden: Set<number>;
}) {
  const cell = (slot: Slot) => {
    const i = slots[slot];
    return i === undefined ? "" : text(row[i] ?? null).trim();
  };
  const page = cell("page");
  const head = [cell("no"), cell("tag"), page && `page ${page}`, cell("where"), cell("title")].filter(Boolean);
  const basis = [cell("standard"), cell("clause") && `clause ${cell("clause")}`].filter(Boolean).join(", ");
  const used = new Set(Object.values(slots).filter((i) => !hidden.has(i)));
  const rest = columns.filter((c) => !used.has(c.i) && filled(row[c.i] ?? null));
  const list = (
    <dl className="space-y-1">
      {rest.map((c) => (
        <div key={c.i}>
          <dt className="text-xs font-semibold text-slateish-300">{c.name}</dt>
          <dd className="whitespace-pre-wrap break-words text-slateish-100">{text(row[c.i] ?? null)}</dd>
        </div>
      ))}
    </dl>
  );
  return (
    <li data-testid="sheet-row" className="kit-card space-y-1 text-sm">
      {head.length > 0 && <p className="font-semibold text-slateish-100">{head.join(" · ")}</p>}
      {cell("comment") && <p className="whitespace-pre-wrap break-words text-slateish-100">{cell("comment")}</p>}
      {cell("rule") && <p className="whitespace-pre-wrap break-words text-slateish-300">Rule says: {cell("rule")}</p>}
      {basis && <p className="text-slateish-300">Rule: {basis}</p>}
      {cell("quote") && <p className="whitespace-pre-wrap break-words text-slateish-300">Paper says: {cell("quote")}</p>}
      {/* a sheet of an unknown layout has no slots: its columns are listed in the open, never folded away */}
      {rest.length > 0 && (used.size === 0 ? list : <Fold title={`More (${rest.length})`} testId="sheet-row-more">{list}</Fold>)}
    </li>
  );
}

/** A line saying the count the box on top already says ("... points reviewed ...") is shown once, in the box. */
const saysTheCount = (cells: SheetCell[]) => cells.some((c) => typeof c === "string" && /\b\d[\d,]* points? reviewed\b/.test(c));

function TabBody({ tab, countOnTop = false }: { tab: SheetTab; countOnTop?: boolean }) {
  const [shown, setShown] = useState(STEP);
  const [technical, setTechnical] = useState(false);
  const hidden = new Set(technical ? [] : tab.hidden);
  const columns = tab.headers.map((h, i) => ({ name: text(h) || `Column ${i + 1}`, i })).filter((c) => !hidden.has(c.i));
  const slots = slotsOf(tab.headers.map(text));
  const fileHides = new Set(tab.hidden);
  return (
    <Stack gap={3}>
      {tab.lines.map((cells, i) => (countOnTop && saysTheCount(cells) ? null : <Line key={`l${i}`} cells={cells} />))}
      {tab.headers.length > 0 && (
        <>
          <Row gap={2}>
            <Small>{tab.rows.length.toLocaleString("en-US")} row{tab.rows.length === 1 ? "" : "s"} on this sheet.</Small>
            {tab.hidden.length > 0 && (
              <LinkButton tone="action" size="xs" onClick={() => setTechnical((t) => !t)} data-testid="sheet-technical">
                {technical ? "Hide the technical columns" : `Show the technical columns (${tab.hidden.length})`}
              </LinkButton>
            )}
          </Row>
          {tab.rows.length === 0 ? <Small>No rows on this sheet.</Small> : (
            <ol className="space-y-2" aria-label={`Rows of ${tab.name}`}>
              {tab.rows.slice(0, shown).map((row, r) => <RowCard key={r} row={row} columns={columns} slots={slots} hidden={fileHides} />)}
            </ol>
          )}
          <ShowMore shown={Math.min(shown, tab.rows.length)} total={tab.rows.length} step={STEP} onMore={() => setShown((n) => n + STEP)} />
        </>
      )}
    </Stack>
  );
}

export function SheetViewer({ documentId, runId, copy, title, roughDraftOk = false, onClose }: {
  documentId: string;
  runId?: string;
  copy: SheetCopy;
  /** the dialog's title, e.g. "CRS for your team" */
  title: string;
  /** the reader already confirmed a rough draft on this page */
  roughDraftOk?: boolean;
  onClose: () => void;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [roughOk, setRoughOk] = useState(roughDraftOk);
  const [tab, setTab] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void sheetView(documentId, runId, copy, roughOk).then((r) => {
      if (!live) return;
      if (r.ok) setLoad({ state: "ready", view: r.data });
      else setLoad({ state: "refused", message: r.error.message, code: r.error.code ?? null });
    });
    return () => { live = false; };
  }, [documentId, runId, copy, roughOk]);

  const download = useCallback(async () => {
    setProblem(null);
    const { message } = await downloadGeneralSheetWithCode(documentId, runId, copy, roughOk);
    if (message) setProblem(message);
  }, [documentId, runId, copy, roughOk]);

  const view = load.state === "ready" ? load.view : null;
  const active = view?.sheets[Math.min(tab, view.sheets.length - 1)];
  return (
    <FullscreenDialog title={title} onClose={onClose}>
      <div data-testid="sheet-viewer" className="mx-auto max-w-5xl space-y-4">
        {load.state === "loading" && <Small>Opening the file…</Small>}
        {load.state === "refused" && load.code === "confirm_required" && (
          <Notice tone="warn">
            {ROUGH_WORDS}
            <div className="mt-2"><Button size="sm" variant="primary" onClick={() => { setLoad({ state: "loading" }); setRoughOk(true); }} data-testid="sheet-rough-ok">I will check every comment: open</Button></div>
          </Notice>
        )}
        {load.state === "refused" && load.code !== "confirm_required" && (
          <p role="alert" data-testid="sheet-refused" className="text-sm text-danger-500">{load.message}</p>
        )}
        {view && (
          <>
            {view.statement && <Notice tone="info" title={view.statement}>This is the file the download gives, shown here.</Notice>}
            <Row gap={2}>
              <Button size="sm" variant="secondary" onClick={() => void download()} data-testid="sheet-download">Download Excel</Button>
              <Small>{view.filename}</Small>
            </Row>
            {problem && <p role="alert" className="text-sm text-danger-500">{problem}</p>}
            <div role="tablist" aria-label="Sheets of the file" className="flex flex-wrap gap-1.5">
              {view.sheets.map((s, i) => (
                <Button key={s.name} size="sm" variant={s === active ? "primary" : "secondary"} role="tab" aria-selected={s === active}
                  onClick={() => setTab(i)} data-testid="sheet-tab">
                  {s.headers.length > 0 ? `${s.name} (${s.rows.length})` : s.name}
                </Button>
              ))}
            </div>
            {active && <div role="tabpanel" aria-label={active.name}><TabBody key={active.name} tab={active} countOnTop={Boolean(view.statement)} /></div>}
          </>
        )}
      </div>
    </FullscreenDialog>
  );
}

/** An "Open" button and the viewer it opens: one self-contained piece, so a page adds one line beside its download. */
export function OpenSheet({ documentId, runId, copy, title, label = "Open", ariaLabel, roughDraftOk, disabled, testId }: {
  documentId: string;
  runId?: string;
  copy: SheetCopy;
  title: string;
  label?: string;
  ariaLabel?: string;
  roughDraftOk?: boolean;
  disabled?: boolean;
  testId?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant="secondary" disabled={disabled} aria-label={ariaLabel} onClick={() => setOpen(true)} data-testid={testId ?? "sheet-open"}>{label}</Button>
      {open && <SheetViewer documentId={documentId} runId={runId} copy={copy} title={title} roughDraftOk={roughDraftOk} onClose={() => setOpen(false)} />}
    </>
  );
}

/**
 * OWNER: builder C. The workspace's comment sheet: the existing CrsTable
 * over `plainRow(rows)`, with the depth / show-met / selection / edit and
 * remove state and the keyboard (J / K, E, R, Enter) kept exactly as
 * the old comment sheet keeps them, and WorkspaceEvidence on the right for the open
 * row. The only comment list on the workspace screen.
 *
 * The open row lives in the URL (`row` + `panel=evidence`), so it is a prop:
 * opening a row, moving with Previous / Next (or J / K in the drawer), a page
 * jump and closing all report through `onOpenRow`; the screen above writes
 * the URL and hands the new key back as `openRowKey`.
 *
 * Counts are not made here: the header line, the table's folded line (from
 * the `numbers` prop) and the sign-off panel (the `footer`) take theirs from
 * computeReviewNumbers.
 *
 * v2.1 round 2:
 *  - `readOnly` (a signed review): no Keep / Edit / Remove in the table, no
 *    decision panel, and the table's keys (useCrsKeys) are off.
 *  - The evidence panel says "Comment N of M", counted over the comments
 *    (M is the one count of comments), not over the lines in the list.
 *  - A row opened from outside ("Decide comments", or the move to the next
 *    comment after a decision) that the current "Show" choice hides widens
 *    the choice, so the open comment is always in the list.
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import type { RowMode } from "../crs/CrsRow";
import { CrsTable } from "../crs/CrsTable";
import { SheetGroupingNote } from "../crs/SheetGroupingNote";
import { type CrsRow, type Depth, spotCheckKeys, visibleRows } from "../crs/crsRows";
import type { TierCounts } from "../crs/tiers";
import { commentPages, firstRowOnPage, stepRow } from "../crs/evidenceNav";
import { useCrsKeys } from "../crs/useCrsKeys";
import type { WorkspaceSheetProps as SheetContractProps } from "./contract";
import { WorkspaceEvidence } from "./WorkspaceEvidence";
import { plainRow } from "./plainWords";
import { DecisionPanel } from "./decide/DecisionPanel";
import { nextUndecided } from "./decide/nextUndecided";

export type WorkspaceSheetProps = SheetContractProps & {
  /** A signed review: the sheet is a record to read, nothing to decide. */
  readOnly?: boolean;
  /** v2.2 round 2: key hints ("J / K ...") are drawn in Detailed view only;
   *  Simple view shows none. The keys themselves keep working. */
  showKeys?: boolean;
  /** Order 139 part 2: how many findings the file lists in its Review notes
   *  instead of as rows (`serverNoteCount`); said once under the table. */
  serverNotes?: number;
  /** Release 1b: the grouping shown is the last one that could be read. */
  groupingStale?: boolean;
  /** Order 164.1: values were confirmed on a page; the workspace reads the run again. */
  onValuesConfirmed?: () => void;
};

/** The narrowest "Show" choice that still lists `row` (as visibleRows). */
function choiceShowing(row: CrsRow, depth: Depth, showMet: boolean, spot: Set<string>): { depth: Depth; showMet: boolean } {
  if (visibleRows([row], depth, showMet, spot).length > 0) return { depth, showMet };
  if (row.tier.tier === "A") return { depth, showMet: true };
  return { depth: depth === "critical" ? "standard" : depth, showMet };
}

/** Where the keyboard goes back to when the drawer closes (as the old comment sheet). */
function returnTarget(prev: HTMLElement | null, rowKey: string): HTMLElement | null {
  const active = document.activeElement as HTMLElement | null;
  if (active?.closest?.("[role=dialog]")) return prev;
  if (active && active !== document.body) return active;
  const tr = Array.from(document.querySelectorAll<HTMLElement>("tr[data-row-key]")).find((el) => el.dataset.rowKey === rowKey);
  return tr?.querySelector<HTMLElement>("button") ?? prev;
}

export function WorkspaceSheet({
  runId, rows, submittal, standardNames, decisions, openRowKey, onOpenRow, numbers, footer, readOnly = false, showKeys = true,
  serverNotes = 0, groupingStale = false, onValuesConfirmed,
}: WorkspaceSheetProps) {
  const [depth, setDepth] = useState<Depth>("standard");
  const [showMet, setShowMet] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(openRowKey);
  const [mode, setMode] = useState<{ key: string; kind: RowMode } | null>(null);
  const [returnTo, setReturnTo] = useState<HTMLElement | null>(null);

  const plain = useMemo(() => rows.map(plainRow), [rows]);
  const spot = useMemo(() => spotCheckKeys(rows, runId), [rows, runId]);

  // A row opened from outside (the URL, "Decide comments", the move after a
  // decision) is selected too, and the "Show" choice widens if it hid it.
  const [openFor, setOpenFor] = useState<string | null>(null);
  if (openFor !== openRowKey) {
    setOpenFor(openRowKey);
    if (openRowKey) {
      setSelectedKey(openRowKey);
      const target = plain.find((r) => r.key === openRowKey);
      if (target) {
        const wide = choiceShowing(target, depth, showMet, spot);
        if (wide.depth !== depth) setDepth(wide.depth);
        if (wide.showMet !== showMet) setShowMet(wide.showMet);
      }
    }
  }

  // The folded "met / not applicable" line shows the workspace's one set of
  // numbers (computeReviewNumbers), so it matches the count line above.
  // These are ROW counts, as the old comment sheet hands its table `rowCounts(rows)`;
  // the clause count goes to the table's own clause line.
  const counts = useMemo<TierCounts>(() => ({
    met: numbers.met, notApplicable: numbers.notApplicableRows, anotherDocument: numbers.anotherDocument,
    comment: numbers.comments - numbers.needsYou, needsYou: numbers.needsYou, stated: numbers.stated,
  }), [numbers.stated, numbers.met, numbers.notApplicableRows, numbers.anotherDocument, numbers.comments, numbers.needsYou]);
  const shown = useMemo(() => visibleRows(plain, depth, showMet, spot), [plain, depth, showMet, spot]);
  const pagesWithComments = useMemo(() => commentPages(shown), [shown]);
  const drawerRow = openRowKey === null ? null : plain.find((r) => r.key === openRowKey) ?? null;

  const { markOpened, keep } = decisions;
  // An open row counts as opened, however it was opened.
  const drawerKey = drawerRow?.key ?? null;
  useEffect(() => { if (drawerKey) markOpened(drawerKey); }, [drawerKey, markOpened]);

  const openEvidence = useCallback((row: CrsRow) => {
    setReturnTo((prev) => returnTarget(prev, row.key));
    markOpened(row.key);
    onOpenRow(row.key);
  }, [markOpened, onOpenRow]);
  const moveTo = useCallback((row: CrsRow) => {
    markOpened(row.key);
    setSelectedKey(row.key);
    onOpenRow(row.key);
  }, [markOpened, onOpenRow]);
  const selectRow = useCallback((row: CrsRow) => setSelectedKey(row.key), []);
  const changeMode = useCallback((key: string, kind: RowMode) => setMode(kind ? { key, kind } : null), []);
  const closeDrawer = useCallback(() => onOpenRow(null), [onOpenRow]);

  // D1: after a decision in the panel, move to the next comment still to
  // decide (the one source's undecidedKeys, in sheet order); when none is
  // left, stay and say so.
  const [doneNote, setDoneNote] = useState<{ key: string; text: string } | null>(null);
  const orderKeys = useMemo(() => plain.map((r) => r.key), [plain]);
  const onDecided = useCallback((rowKey: string) => {
    const next = nextUndecided(orderKeys, numbers.undecidedKeys, rowKey);
    if (next) {
      setDoneNote(null);
      markOpened(next);
      setSelectedKey(next);
      onOpenRow(next);
    } else {
      setDoneNote({ key: rowKey, text: "That was the last comment to decide." });
    }
  }, [orderKeys, numbers.undecidedKeys, markOpened, onOpenRow]);

  const keyActions = useMemo(() => ({
    select: (row: CrsRow) => setSelectedKey(row.key),
    edit: (row: CrsRow) => { if (row.tier.tier !== "A") setMode({ key: row.key, kind: "edit" }); },
    remove: (row: CrsRow) => { if (row.tier.tier !== "A") setMode({ key: row.key, kind: "remove" }); },
    keep: (row: CrsRow) => { if (row.tier.tier !== "A") keep(row.key); },
  }), [keep]);
  useCrsKeys(shown, selectedKey, keyActions, drawerRow === null && !readOnly);

  // "Comment N of M": N among the comments in sheet order, M the one count.
  const commentKeys = useMemo(() => plain.filter((r) => r.tier.tier !== "A").map((r) => r.key), [plain]);

  const nav = useMemo(() => {
    if (!drawerRow) return undefined;
    const index = shown.findIndex((r) => r.key === drawerRow.key);
    if (index < 0) return undefined;
    const prev = stepRow(shown, drawerRow.key, -1);
    const next = stepRow(shown, drawerRow.key, 1);
    const at = commentKeys.indexOf(drawerRow.key);
    const position = at >= 0 && numbers.comments > 0 ? `Comment ${at + 1} of ${numbers.comments.toLocaleString()}` : undefined;
    return {
      index, total: shown.length, position,
      onPrev: prev ? () => moveTo(prev) : null, onNext: next ? () => moveTo(next) : null,
    };
  }, [drawerRow, shown, moveTo, commentKeys, numbers.comments]);
  const pager = useMemo(() => ({
    pageCount: submittal?.page_count ?? null,
    commentPages: pagesWithComments,
    onPage: (page: number) => {
      const row = firstRowOnPage(shown, page);
      if (row) moveTo(row);
      return row !== null;
    },
  }), [submittal, pagesWithComments, shown, moveTo]);

  return (
    <div className="space-y-4" data-testid="ws-sheet" data-rows={rows.length}>
      <CrsTable
        rows={shown} allRows={plain} counts={counts} depth={depth} onDepth={setDepth} showMet={showMet} onShowMet={setShowMet}
        spot={spot} selectedKey={selectedKey} onSelect={selectRow} onOpenEvidence={openEvidence}
        mode={mode} onMode={changeMode} decisions={decisions}
        clausesNotApplicable={numbers.notApplicableClauses}
        tierHeader="Type" readOnly={readOnly} showKeys={showKeys}
      />
      <SheetGroupingNote rows={rows} notes={serverNotes} stale={groupingStale} />
      {footer}
      {drawerRow && (
        <WorkspaceEvidence row={drawerRow} runId={runId} standardNames={standardNames} returnTo={returnTo}
          onClose={closeDrawer} nav={nav} pager={pager} showKeys={showKeys} onValuesConfirmed={onValuesConfirmed}
          decide={drawerRow.tier.tier !== "A" && !readOnly ? (
            <DecisionPanel row={drawerRow} decisions={decisions} onDecided={onDecided} showKeys={showKeys}
              note={doneNote?.key === drawerRow.key ? doneNote.text : null} />
          ) : null} />
      )}
    </div>
  );
}

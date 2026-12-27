/**
 * ONE PAPER ONCE (owner, 25 Dec 2026, the manager's test): files of the same contract part in the same revision stand under the first
 * of them, folded. Nothing is left out: the folded files are counted beside the list and open with one press. A list that asks
 * somebody to settle something shows every file, so it is given `all`.
 */
import { useState } from "react";

import type { RegisterRow } from "../../api/register";

export interface FoldedRow { row: RegisterRow; /** Stands under the row before it. */ under: boolean; /** The files folded under this row. */ more?: { label: string; open: boolean; onToggle: () => void } }

/** Each row that is shown first, with the later rows that are the same part in the same revision. */
export function groups(rows: readonly RegisterRow[]): RegisterRow[][] {
  const out: RegisterRow[][] = [];
  for (const row of rows) {
    const home = row.also_held?.length ? out.find((g) => g.every((r) => row.also_held?.includes(r.document_id))) : undefined;
    if (home) home.push(row); else out.push([row]);
  }
  return out;
}

export function useFolded(rows: readonly RegisterRow[], { all = false, chosen = null }: { all?: boolean; chosen?: string | null } = {}): { list: FoldedRow[]; words: string } {
  const [pressed, setPressed] = useState<Readonly<Record<string, { open: boolean; chosen: string | null }>>>({});
  const list: FoldedRow[] = [];
  let away = 0;
  for (const [row, ...others] of all ? rows.map((r) => [r]) : groups(rows)) {
    if (others.length === 0) { list.push({ row, under: false }); continue; }
    // a file chosen since the last press is never out of sight
    const holds = others.some((r) => r.document_id === chosen), press = pressed[row.document_id];
    const open = press && (press.chosen === chosen || !holds) ? press.open : holds;
    const files = `${others.length} more ${others.length === 1 ? "file" : "files"} of this part`;
    list.push({ row, under: false, more: { label: open ? `Hide ${files}` : files, open, onToggle: () => setPressed((now) => ({ ...now, [row.document_id]: { open: !open, chosen } })) } });
    if (open) list.push(...others.map((r) => ({ row: r, under: true }))); else away += others.length;
  }
  return { list, words: away === 0 ? "" : `, ${away} of them folded under the same part` };
}

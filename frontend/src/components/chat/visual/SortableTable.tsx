/**
 * A markdown table as a real table: header buttons sort it (numbers as numbers, words as words), and the sort state is said to
 * assistive technology (`aria-sort`). Every cell is a text node. A source marker in a cell ("[S2]") becomes a small source button.
 */
import { useMemo, useState, type ReactNode } from "react";

import { sortKey, type TableSpec } from "./visualSpec";

function CellText({ text, onCite }: { text: string; onCite?: (index: number) => void }) {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(/\[S(\d+(?:\s*,\s*S?\d+)*)(?:\s+"[^"\n]*")?\]/g)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    last = at + m[0].length;
    if (!onCite) continue;
    for (const d of m[1].matchAll(/\d+/g)) {
      const n = Number(d[0]);
      out.push(
        <button key={`${at}-${n}`} type="button" aria-label={`Source ${n}`} onClick={() => onCite(n - 1)}
          className="mx-px min-h-0 rounded px-0.5 align-super font-mono text-[0.7em] font-semibold text-signal-400 hover:text-signal-300">
          {n}
        </button>,
      );
    }
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out.length ? out : text}</>;
}

export function SortableTable({ table, onCite, caption }: { table: TableSpec; onCite?: (index: number) => void; caption?: string }) {
  const [sort, setSort] = useState<{ col: number; dir: "asc" | "desc" } | null>(null);
  const rows = useMemo(() => {
    if (!sort) return table.rows;
    const keyed = table.rows.map((r, i) => ({ r, i, k: sortKey(r[sort.col] ?? "") }));
    keyed.sort((a, b) => {
      // a number sorts before a word; an empty cell goes last in either direction
      const ae = a.k === "";
      const be = b.k === "";
      if (ae || be) return ae === be ? a.i - b.i : ae ? 1 : -1;
      const c = typeof a.k === "number" && typeof b.k === "number" ? a.k - b.k : typeof a.k === "number" ? -1 : typeof b.k === "number" ? 1 : String(a.k).localeCompare(String(b.k));
      return (sort.dir === "asc" ? c : -c) || a.i - b.i;
    });
    return keyed.map((x) => x.r);
  }, [table.rows, sort]);

  return (
    <div className="kit-table-wrap relative overflow-x-auto">
      <table className="kit-table min-w-max" data-testid="sortable-table">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {table.header.map((h, c) => {
              const active = sort?.col === c;
              return (
                <th key={c} scope="col" aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : "none"} className="py-0">
                  <button
                    type="button"
                    onClick={() => setSort(active && sort!.dir === "asc" ? { col: c, dir: "desc" } : active ? null : { col: c, dir: "asc" })}
                    className="flex w-full items-center gap-1 py-2 text-left font-semibold hover:text-signal-300"
                  >
                    <span>{h || " "}</span>
                    <span aria-hidden="true" className="text-xs text-slateish-500">{active ? (sort!.dir === "asc" ? "▲" : "▼") : "↕"}</span>
                    <span className="sr-only">{active ? `sorted ${sort!.dir === "asc" ? "ascending" : "descending"}, press to change` : "press to sort"}</span>
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((cell, c) => (
                <td key={c}><CellText text={cell} onCite={onCite} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-slateish-500" data-testid="table-row-count">{table.rows.length} row{table.rows.length === 1 ? "" : "s"}</p>
    </div>
  );
}

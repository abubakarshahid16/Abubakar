/**
 * WHAT THE CONTRACT ASKS FOR (25 Dec 2026: 269 lines from any paper with the word "submit" helped nobody). Each row is one paper the
 * contractor owes: its name, the contract's own words for by when, the sentence, and the page it stands on. One press puts it on the list.
 */
import { useState } from "react";

import type { ExpectedDeliverable } from "../../types/api";
import { Button, Fold, LinkButton, Tag } from "../kit/Kit";
import { openPage } from "../openPage";

/** Rows shown before the folds: those whose sentence says by when come first. */
export const ASKED_SHOWN = 8;

const nameOf = (d: ExpectedDeliverable) => d.source_title || d.source_name || "A contract paper";

/** Rows under the first ones, a group a paper, in the order the papers come. */
export function restByPaper(rows: ExpectedDeliverable[]): { key: string; name: string; rows: ExpectedDeliverable[] }[] {
  const groups = new Map<string, { key: string; name: string; rows: ExpectedDeliverable[] }>();
  for (const row of rows) {
    const key = row.source_document_id ?? "by-hand";
    const group = groups.get(key) ?? { key, name: row.origin === "manual" ? "Added by hand" : nameOf(row), rows: [] };
    group.rows.push(row);
    groups.set(key, group);
  }
  return [...groups.values()];
}

function AskedRow({ row, onAdd }: { row: ExpectedDeliverable; onAdd: (row: ExpectedDeliverable) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const page = row.source_page;
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 py-3" data-testid="asked-row">
      <div className="min-w-0 max-w-[80ch] flex-[1_1_24rem]">
        <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slateish-100">{row.title}{row.by_when ? <Tag>{row.by_when}</Tag> : null}</p>
        {row.asks ? <p className="mt-1 text-sm text-slateish-300">{row.asks}</p> : null}
        {row.source_document_id ? (
          <p className="mt-1 text-sm text-slateish-400">
            <LinkButton title={nameOf(row)} onClick={() => openPage({ documentId: row.source_document_id ?? "", page: page ?? 1, name: nameOf(row), quote: page ? row.asks?.replace(/ …$/, "") : undefined })}>
              {nameOf(row)}{page ? `, page ${page}` : ""}
            </LinkButton>
          </p>
        ) : null}
      </div>
      <Button variant="secondary" size="sm" aria-label={`Add ${row.title} to my list`} disabled={busy} onClick={() => { setBusy(true); void onAdd(row).finally(() => setBusy(false)); }}>Add to my list</Button>
    </li>
  );
}

export function AskedByContract({ rows, onAdd }: { rows: ExpectedDeliverable[]; onAdd: (row: ExpectedDeliverable) => Promise<void> }) {
  const open = rows.filter((r) => r.state === "missing");
  const listed = rows.length - open.length;
  const ordered = [...open.filter((r) => r.by_when), ...open.filter((r) => !r.by_when)];
  const first = ordered.slice(0, ASKED_SHOWN);
  return (
    <>
      <p data-testid="asked-count" className="text-sm text-slateish-300">
        {open.length === 0 ? `${rows.length === 1 ? "The one we found is" : `All ${rows.length} are`} on your list.` : `${open.length} ${open.length === 1 ? "is" : "are"} not on your list yet${listed ? `, ${listed} ${listed === 1 ? "is" : "are"}` : ""}. Found by the app in the contract papers you may open; open the page before you rely on it.`}
      </p>
      {first.length ? <ul className="divide-y divide-ink-700/70">{first.map((r) => <AskedRow key={r.id} row={r} onAdd={onAdd} />)}</ul> : null}
      {restByPaper(ordered.slice(ASKED_SHOWN)).map((g) => (
        <Fold key={g.key} testId="asked-more" title={`${g.name}: ${g.rows.length} more`}>
          <ul className="divide-y divide-ink-700/70">{g.rows.map((r) => <AskedRow key={r.id} row={r} onAdd={onAdd} />)}</ul>
        </Fold>
      ))}
    </>
  );
}

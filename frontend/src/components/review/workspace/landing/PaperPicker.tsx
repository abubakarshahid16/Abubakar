/**
 * The review page's paper picker (owner correction C.10, 6 Dec 2026): a searchable list of every document the reader may open, in six
 * groups (Submittals, Contracts and Specifications, Drawings, Letters and messages, Other), each with its count. Typing narrows the lists by
 * title, file name or number. There is no cap: a long group shows its first rows and "Show more" reaches the rest; the counts are the
 * lists' own lengths. The server decides who may read what (`GET /api/reviews/paper-picker`); nothing here widens it.
 */
import { useCallback, useEffect, useId, useMemo, useState } from "react";

import { paperPicker, type PaperPickerList, type PickerGroup, type PickerItem } from "../../../../api/paperPicker";
import { InfoTip } from "../../../look/LookParts";
import { Button, LinkButton, RowButton, ShowMore, Small, Stack, TextField } from "../../../kit/Kit";

/** Rows drawn per group at first, and added by each press of "Show more". */
export const PICKER_PAGE = 50;

/** The search waits this long after the last key, and reads this much of a pasted text. */
const FIND_WAIT_MS = 250;
const FIND_LONGEST = 200;

export function matches(item: PickerItem, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const hay = `${item.name} ${item.file_name ?? ""} ${item.title ?? ""} ${item.number ?? ""}`.toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** The title first, as in every list (owner, 24 Dec 2026); a name a person gave the file stands before it, and a paper without either keeps
 *  its file name. */
const renamed = (item: PickerItem) => Boolean(item.file_name && item.file_name !== item.name);
const firstLine = (item: PickerItem): string => (renamed(item) ? item.name : item.title || item.name);
function secondLine(item: PickerItem): string | undefined {
  const file = item.file_name ?? item.name;
  const parts = [item.number, renamed(item) && item.title !== item.name ? item.title : null, file !== firstLine(item) ? `File: ${file}` : null].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

/** "573 documents you may open": the count stays in the line; what it leaves out (the CRS template, merged files kept as the original) moves behind an info icon. */
const LEFT_OUT = /(, not counting the CRS template)?(; \d+ merged files? kept as the original (?:is|are) left out[^;]*)?$/;
function boundaryHead(boundary: string): string {
  return boundary.replace(LEFT_OUT, "");
}
function leftOut(boundary: string): string | null {
  const m = LEFT_OUT.exec(boundary);
  if (!m || (!m[1] && !m[2])) return null;
  return [m[1] ? "The CRS template is not counted." : "", m[2] ? `${m[2].replace(/^; /, "")}.`.replace(/^./, (c) => c.toUpperCase()) : ""].filter(Boolean).join(" ");
}
/** The Submittals group is the papers whose ROLE is contractor submittal, whatever sort of paper they are: the Documents page counts those under their kind. */
const SUBMITTALS_NOTE = "Papers a contractor sent for review, of any type: a datasheet, a procedure, a study.";

export function PaperPicker({ chosen, onChoose, onLoaded }: {
  chosen: string;
  /** Said once the list is known: how many papers it holds (null when it could not be loaded). */
  onLoaded?: (total: number | null) => void;
  /** The paper chosen, or null when the choice is cleared. */
  onChoose: (item: PickerItem | null) => void;
}) {
  const fieldId = useId();
  const [list, setList] = useState<PaperPickerList | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const [limits, setLimits] = useState<Record<string, number>>({});

  const load = useCallback(async () => {
    setFailed(null);
    const result = await paperPicker.load();
    if (result.ok) setList(result.data);
    else setFailed(result.error.message);
    onLoaded?.(result.ok ? result.data.total : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the callback is only told the outcome
  }, []);
  useEffect(() => { void load(); }, [load]);
  // a new search starts every group again from its first rows
  useEffect(() => setLimits({}), [query]);

  const searching = query.trim() !== "";
  // THE DOCUMENTS PAGE'S OWN SEARCH AS WELL (walk of 24 Dec 2026: "fire water pump" found six papers there and none here): the names the
  // list holds answer at once, and what the server finds in the titles and tags it has read joins them.
  const [found, setFound] = useState<{ words: string; ids: Set<string>; partial: boolean } | null>(null);
  useEffect(() => {
    const words = query.trim().slice(0, FIND_LONGEST);
    if (words.length < 2) { setFound(null); return undefined; }
    let current = true;
    const wait = window.setTimeout(() => void paperPicker.find(words).then((r) => {
      if (current) setFound(r.ok ? { words, ids: new Set(r.data.ids), partial: r.data.partial } : null);
    }), FIND_WAIT_MS);
    return () => { current = false; window.clearTimeout(wait); };
  }, [query]);
  const byServer = found?.words === query.trim().slice(0, FIND_LONGEST) ? found : null;
  const shown = useMemo(
    () => (list?.groups ?? []).map((g): { group: PickerGroup; items: PickerItem[] } => ({ group: g, items: g.items.filter((i) => matches(i, query) || (byServer?.ids.has(i.id) ?? false)) })),
    [list, query, byServer],
  );
  const matching = shown.reduce((n, g) => n + g.items.length, 0);
  /** No paper has every word: what is shown misses one of them, and the page says so. */
  const nearest = searching && matching > 0 && byServer?.partial === true && !list?.groups.some((g) => g.items.some((i) => matches(i, query)));
  const chosenItem = useMemo(() => list?.groups.flatMap((g) => g.items).find((i) => i.id === chosen) ?? null, [list, chosen]);
  // the first group that holds papers is open on arrival; a search opens every group that has a match
  // (Standards, the rule books, stay folded until asked for or searched)
  const firstFull = list?.groups.find((g) => g.count > 0 && g.name !== "Standards")?.name ?? null;
  const isOpen = (name: string, matchesHere: number) => (searching ? matchesHere > 0 && opened[name] !== false : opened[name] ?? name === firstFull);

  if (failed !== null) {
    return (
      <Stack gap={2}>
        <p role="alert" className="kit-small">The list of documents could not be loaded. {failed}</p>
        <div><Button size="sm" onClick={() => void load()}>Try again</Button></div>
      </Stack>
    );
  }
  if (list === null) return <Small>Loading the documents you may open…</Small>;
  if (list.total === 0) return <Small>No documents to choose from yet. Drop a file below instead.</Small>;

  return (
    <Stack gap={3}>
      <TextField
        id={`${fieldId}-find`}
        label="Find a document"
        hint="Type part of a name, a file name, a title or a number"
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <Small>
        {searching ? `${matching.toLocaleString("en-US")} of ${list.total.toLocaleString("en-US")} match${nearest ? ". None has every word: these miss one of them" : ""}` : boundaryHead(list.boundary)}
        {!searching && leftOut(list.boundary) !== null && <InfoTip label="What is not counted">{leftOut(list.boundary)}</InfoTip>}
      </Small>
      {/* the lists scroll inside their own box, so the Start button stays near the find box however long a group is */}
      <div role="group" aria-label="Choose a document" className="max-h-[26rem] overflow-y-auto pr-1">
        <Stack gap={3}>
          {shown.map(({ group, items }) => {
            const open = isOpen(group.name, items.length);
            const count = searching ? `${items.length.toLocaleString("en-US")} of ${group.count.toLocaleString("en-US")}` : group.count.toLocaleString("en-US");
            const limit = limits[group.name] ?? PICKER_PAGE;
            return (
              <div key={group.name} data-testid={`picker-group-${group.name}`}>
                {items.length === 0 ? (
                  <Small>{group.name} ({count}){group.count === 0 ? ": none yet" : ": no match"}</Small>
                ) : (
                  <LinkButton tone="action" aria-expanded={open}
                    onClick={() => setOpened((o) => ({ ...o, [group.name]: !open }))}>
                    {group.name} ({count})
                  </LinkButton>
                )}
                {open && items.length > 0 && (
                  <Stack gap={2} label={group.name}>
                    {group.name === "Submittals" && <Small>{SUBMITTALS_NOTE}</Small>}
                    {items.slice(0, limit).map((item) => (
                      <RowButton key={item.id} selected={item.id === chosen} first={firstLine(item)} second={secondLine(item)}
                        onClick={() => onChoose(item.id === chosen ? null : item)} />
                    ))}
                    <ShowMore shown={Math.min(limit, items.length)} total={items.length} step={PICKER_PAGE}
                      onMore={() => setLimits((l) => ({ ...l, [group.name]: limit + PICKER_PAGE }))} />
                  </Stack>
                )}
              </div>
            );
          })}
        </Stack>
      </div>
      {chosenItem && <Small>Chosen: {firstLine(chosenItem)}</Small>}
    </Stack>
  );
}

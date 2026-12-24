/**
 * THE LETTERS (owner, 25 Dec 2026: "for letter and answer tracking is required"): every project letter, where it stands, who has it and
 * which letter answers it. It tracks only: nothing here writes, approves or sends a reply. Built from the shared kit.
 */
import { useCallback, useEffect, useState } from "react";
import { lettersApi, type Letter, type Letters } from "../../api/letters";
import type { Result } from "../../api/client";
import { formatDay } from "../../format/when";
import { Button, Filters, Fold, GroupedTable, Notice, OpenButton, ShowMore, Small, Stack, StatusChip, TextField } from "../kit/Kit";
import { LetterDetail } from "./LetterDetail";
import { LetterFiles } from "./LetterFiles";
import { byUrgency, daysLate, dueDay, FILTERS, finds, KIND_WORDS, PROBLEM_WORDS, shows, type LetterFilter } from "./letterWords";

const STEP = 25;
const COLUMNS = [
  { key: "letter", label: "Subject" }, { key: "status", label: "Status" }, { key: "due", label: "Reply asked for", card: "Reply asked for" },
  { key: "kind", label: "Kind", card: "Kind" }, { key: "with", label: "With", card: "With" },
];
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

export function LettersList() {
  const [data, setData] = useState<Letters | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<LetterFilter>("work");
  const [words, setWords] = useState("");
  const [shown, setShown] = useState(STEP);
  const [open, setOpen] = useState<string | null>(null);

  const take = useCallback((r: Result<Letters>) => { if (r.ok) { setData(r.data); setError(null); } else setError(r.error.message); }, []);
  useEffect(() => { void lettersApi.list().then(take); }, [take]);

  if (!data) return error ? <Notice tone="problem" title="The letters could not be read">{error}</Notice> : <p role="status">Reading the letters.</p>;
  const picked = data.rows.find((x) => x.letter === open);
  if (picked) return <LetterDetail key={picked.letter} letter={picked} mayChange={data.may_change} error={error} onChange={(r) => take(r)} onBack={() => { setOpen(null); setError(null); }} />;

  const rows = data.rows.filter((x) => shows(filter, x) && finds(words, x)).sort(byUrgency);
  const waiting = data.rows.filter((x) => shows("work", x)).length;
  const problems = (Object.keys(PROBLEM_WORDS) as Array<keyof typeof PROBLEM_WORDS>).filter((k) => data.problems[k]?.length);
  const pick = (to: LetterFilter) => { setFilter(to); setShown(STEP); };
  return (
    <Stack gap={4} label="Letters">
      {error ? <Notice tone="problem">{error}</Notice> : null}
      {data.rows.length > 0 ? <p data-testid="letters-summary">
        <strong>{plural(waiting, "letter")} not answered yet.</strong> {data.late > 0 ? `${data.late} past the date asked for.` : "None is past its date."}
      </p> : <Notice tone="quiet" title="No letters yet">{data.may_change ? "Load the letters and your Excel log below. The app reads each letter's number, date and subject by itself." : "An administrator loads the letters."}</Notice>}
      {data.may_change ? <LetterFiles onDone={() => void lettersApi.read().then(take)} open={data.rows.length === 0} /> : null}
      {data.rows.length > 0 ? <>
        <Filters label="Which letters">
          {FILTERS.map(([key, name]) => <Button key={key} size="sm" aria-pressed={filter === key} onClick={() => pick(key)}>{name} ({data.rows.filter((x) => shows(key, x)).length})</Button>)}
        </Filters>
        <TextField id="letters-find" label="Find a letter" value={words} onChange={(e) => { setWords(e.target.value); setShown(STEP); }} hint="Number, subject, kind or person" />
        {rows.length > 0 ? <GroupedTable caption="Letters" columns={COLUMNS} groups={[{ key: "all", rows: rows.slice(0, shown).map((x) => ({ key: x.letter, onOpen: () => setOpen(x.letter), cells: cells(x, () => setOpen(x.letter)) })) }]} />
          : <p>No letter fits this choice.</p>}
        <ShowMore shown={Math.min(shown, rows.length)} total={rows.length} step={STEP} onMore={() => setShown((n) => n + STEP)} />
      </> : null}
      {problems.length > 0 ? <Fold title={`What does not fit (${problems.reduce((n, k) => n + data.problems[k]!.length, 0)})`} testId="letters-problems">
        {problems.map((k) => <Stack key={k} gap={2}><strong>{PROBLEM_WORDS[k]} ({data.problems[k]!.length})</strong><p>{data.problems[k]!.join(", ")}</p></Stack>)}
      </Fold> : null}
      {data.hidden > 0 ? <Small>{plural(data.hidden, "more letter")} you may not open {data.hidden === 1 ? "is" : "are"} not shown.</Small> : null}
      {data.log_loaded_at ? <Small>Your log was last loaded on {formatDay(data.log_loaded_at)}.</Small> : null}
    </Stack>
  );
}

function cells(x: Letter, onOpen: () => void) {
  return {
    letter: <><OpenButton onClick={onOpen}>{x.subject ?? "The subject could not be read"}</OpenButton><Small>{x.reference}{x.dated ? `, ${formatDay(x.dated)}` : ", no date read"}</Small></>,
    status: x.state ? <span className="kit-nowrap"><StatusChip word={x.state} /></span> : x.side === "out" ? "Our letter" : "",
    due: x.side === "out" ? "" : <><span className="kit-nowrap">{dueDay(x)}</span>{x.days_late > 0 ? <Small><span className="kit-nowrap">{daysLate(x)}</span></Small> : null}</>,
    kind: KIND_WORDS[x.kind],
    with: x.person ?? "Nobody yet",
  };
}

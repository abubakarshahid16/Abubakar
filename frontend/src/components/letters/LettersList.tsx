/**
 * THE LETTERS (owner, 25 Dec 2026: "for letter and answer tracking is required"; "world class"): what matters in one sentence, what to do
 * first, then every letter with the chosen one beside the list. It tracks only: nothing here writes, approves or sends a reply. A written
 * reply that is not sent is neither our work nor an answer: it stands in a quiet list of its own. Kit parts only (kitPages).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { Result } from "../../api/client";
import { lettersApi, type Letter, type LetterKind, type Letters } from "../../api/letters";
import { formatDay } from "../../format/when";
import { Fold, LinkButton, Notice, ShowMore, Small, Stack, StatusChip, TextField } from "../kit/Kit";
import { Band, ChipGroups, CountChip, ListAndRecord, ListBar, RecordTable, TypeLabel } from "../kit/KitInsight";
import { PaperSign } from "../kit/PaperSign";
import { LetterDetail } from "./LetterDetail";
import { LetterFiles } from "./LetterFiles";
import { LettersBand, LettersFirst, LettersPictures } from "./LettersTop";
import { byUrgency, calmTitle, daysLate, dueDay, FILTERS, finds, KINDS, plural, PROBLEM_WORDS, shows, type LetterFilter } from "./letterWords";

const STEP = 25;

export function LettersList() {
  const [data, setData] = useState<Letters | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<LetterFilter>("open");
  const [kind, setKind] = useState<LetterKind | null>(null);
  const [words, setWords] = useState("");
  const [shown, setShown] = useState(STEP);
  const [open, setOpen] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const take = useCallback((r: Result<Letters>) => { if (r.ok) { setData(r.data); setError(null); } else setError(r.error.message); }, []);
  useEffect(() => { void lettersApi.list().then(take); }, [take]);

  if (!data) return error ? <Notice tone="problem" title="The letters could not be read">{error}</Notice> : <p role="status">Reading the letters.</p>;
  const files = data.may_change ? <LetterFiles onDone={() => void lettersApi.read().then(take)} open={data.rows.length === 0} /> : null;
  if (data.rows.length === 0) return (
    <>
      <Band titleId="letters-title" title="No letters yet" lead={data.may_change ? "Load the letters and your Excel log. The app reads each letter's number, date and subject by itself." : "An administrator loads the letters."} />
      <div className="kit-manager">{error ? <Notice tone="problem">{error}</Notice> : null}{files}</div>
    </>
  );

  const go = (to: LetterFilter, of: LetterKind | null = null) => { setFilter(to); setKind(of); setWords(""); setShown(STEP); setOpen(null); };
  const goToList = (to: LetterFilter, of: LetterKind | null = null) => { go(to, of); listRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); };
  const openOne = (letter: string) => { goToList("open"); setOpen(letter); };
  const picked = data.rows.find((x) => x.letter === open);
  const rows = data.rows.filter((x) => shows(filter, x) && (!kind || x.kind === kind) && finds(words, x)).sort(byUrgency);
  const count = (f: LetterFilter) => data.rows.filter((x) => shows(f, x)).length;
  const chips = (names: LetterFilter[]) => FILTERS.filter(([f]) => names.includes(f) && (count(f) > 0 || f === filter)).map(([f, name]) =>
    <CountChip key={f} name={name} count={String(count(f))} pressed={filter === f} onPress={() => go(f)} testId={`letters-${f}`} />);
  const ours = filter === "open" || filter === "late"; // every row of these lists has the same status: who has it says more
  const problems = (Object.keys(PROBLEM_WORDS) as Array<keyof typeof PROBLEM_WORDS>).filter((k) => data.problems[k]?.length);
  return (
    <>
      <LettersBand rows={data.rows} eyebrow={data.log_loaded_at ? `Letters. Your log is from ${formatDay(data.log_loaded_at)}` : "Letters"} />
      <div className="kit-manager">
        {error ? <Notice tone="problem">{error}</Notice> : null}
        <LettersFirst rows={data.rows} onKind={(k) => goToList("open", k)} onFilter={goToList} onOpen={openOne} />
        <Small>Late means past the reply date in your log or in the letter itself. It does not mean late by the contract.</Small>
        <LettersPictures rows={data.rows} />
        <div ref={listRef}>
          <Stack gap={4} label="Every letter">
            <ChipGroups label="Which letters" groups={[{ name: "Ours to do", chips: chips(["open", "late", "confirm"]) }, { name: "Under way and finished", chips: chips(["written", "done"]) }, { name: "Other lists", chips: chips(["ours", "all"]) }]} />
            <ListBar label="Find a letter" views={<TextField id="letters-find" label="Find" value={words} placeholder="Number, subject or person" onChange={(e) => { setWords(e.target.value); setShown(STEP); }} />}>
              <strong data-testid="letters-count">{plural(rows.length, "letter")}</strong>
              {kind ? <span>{KINDS[kind].name}. <LinkButton tone="action" onClick={() => setKind(null)}>Show every kind</LinkButton></span> : null}
            </ListBar>
            <ListAndRecord label="The chosen letter"
              record={picked ? <LetterDetail key={picked.letter} letter={picked} mayChange={data.may_change} onChange={take} onClose={() => setOpen(null)} /> : null}
              list={rows.length > 0 ? <Stack gap={3}>
                <RecordTable caption="Letters" columns={[{ key: "letter", label: "Letter" }, { key: "due", label: filter === "ours" ? "" : "Reply asked for" }, { key: "status", label: ours ? "Who has it" : "Status" }]}
                  rows={rows.slice(0, shown).map((x) => row(x, ours, x.letter === open, () => setOpen(x.letter)))} />
                <ShowMore shown={Math.min(shown, rows.length)} total={rows.length} step={STEP} onMore={() => setShown((n) => n + STEP)} />
              </Stack> : <p>No letter fits this choice.</p>} />
          </Stack>
        </div>
        <Stack gap={3}>
          {files}
          {problems.length > 0 ? <Fold title={`What does not fit between the numbers, the log and the files (${problems.reduce((n, k) => n + data.problems[k]!.length, 0)})`} testId="letters-problems">
            {problems.map((k) => <Stack key={k} gap={2}><strong>{PROBLEM_WORDS[k]} ({data.problems[k]!.length})</strong><p>{data.problems[k]!.join(", ")}</p></Stack>)}
          </Fold> : null}
          {data.hidden > 0 ? <Small>{plural(data.hidden, "more letter")} you may not open {data.hidden === 1 ? "is" : "are"} not shown.</Small> : null}
        </Stack>
      </div>
    </>
  );
}

function row(x: Letter, withPerson: boolean, chosen: boolean, onChoose: () => void) {
  const { name, type, family } = KINDS[x.kind];
  const ours = x.side === "out";
  return {
    key: x.letter, chosen, onChoose, sign: <PaperSign type={ours ? "correspondence" : type} family={ours ? "unclear" : family} />, first: calmTitle(x.subject),
    second: <>{x.reference}{x.dated ? `, ${formatDay(x.dated)}` : ", no date read"}{ours ? null : <>{" · "}<TypeLabel family={family}>{name}</TypeLabel></>}</>,
    cells: [
      ours ? "" : <span key="due"><span className="kit-nowrap">{dueDay(x)}</span>{x.days_late > 0 ? <><br /><span className="kit-nowrap kit-late">{daysLate(x)}</span></> : x.due_doubt ? <><br /><span className="kit-nowrap">Check the date</span></> : null}</span>,
      withPerson ? x.person ?? "Nobody yet" : x.state ? <StatusChip key="state" word={x.state} /> : ours ? "Our letter" : "",
    ],
  };
}

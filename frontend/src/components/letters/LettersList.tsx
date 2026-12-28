/**
 * THE LETTERS (owner, 25 Dec 2026: "for letter and answer tracking is required"; "world class"): what matters in one sentence, what to do
 * first, then every letter with the chosen one beside the list, with the reply the app writes to it. Nothing here sends anything. A written
 * reply that is not sent is neither our work nor an answer: it stands in a quiet list of its own. Kit parts only (kitPages).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { Result } from "../../api/client";
import { lettersApi, type Letter, type LetterKind, type Letters } from "../../api/letters";
import { findIn } from "../../format/findIn";
import { formatDay } from "../../format/when";
import { Fold, LinkButton, Notice, ShowMore, SectionTitle, Small, Stack, StatusChip, TextField, ButtonLink, Row } from "../kit/Kit";
import { Band, ChipGroups, CountChip, ListAndRecord, ListBar, RecordTable, TypeLabel } from "../kit/KitInsight";
import { PaperSign } from "../kit/PaperSign";
import { ReadTheLetters } from "./LetterAsks";
import { LetterDetail } from "./LetterDetail";
import { LetterFiles } from "./LetterFiles";
import { draftWords, hasText, WriteTheLetters } from "./LetterReply";
import { markOf } from "../../hooks/openEntry";
import { useOpenInHistory } from "../../hooks/useOpenInHistory";
import { LettersBand, LettersFirst, LettersPictures } from "./LettersTop";
import { byUrgency, calmTitle, daysLate, dueDay, FILTERS, findWords, initials, KINDS, plural, PROBLEM_WORDS, shows, type LetterFilter } from "./letterWords";

const STEP = 25;

/** The list a letter stands in, and how long it must be to show it. */
function homeOf(data: Letters, letter: string): { list: LetterFilter; shown: number } | null {
  const x = data.rows.find((r) => r.letter === letter);
  if (!x) return null;
  const list = (["open", "confirm", "written", "done", "ours"] as const).find((f) => shows(f, x)) ?? "all";
  return { list, shown: Math.max(STEP, data.rows.filter((r) => shows(list, r)).sort(byUrgency).findIndex((r) => r.letter === letter) + 1) };
}
/** `start`: the list that is chosen when the page opens; a press on the Dashboard's late letters opens those. */
export function LettersList({ start = "open", asked = null }: { start?: LetterFilter; /** The letter a press elsewhere asked for: it opens in its own list. */ asked?: string | null } = {}) {
  const [data, setData] = useState<Letters | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<LetterFilter>(start);
  const [kind, setKind] = useState<LetterKind | null>(null);
  const [words, setWords] = useState("");
  const [shown, setShown] = useState(STEP);
  const [open, setOpen] = useOpenInHistory("letters");
  const [read, setRead] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const take = useCallback((r: Result<Letters>) => { if (r.ok) { setData(r.data); setError(null); } else setError(r.error.message); }, []);
  useEffect(() => { void lettersApi.list().then(take); }, [take]);
  const held = data !== null;
  // "Open letter L-00012" on the Dashboard opens that letter, not the top of the list; one that is not here is looked for by its number
  useEffect(() => {
    if (!asked || !data) return;
    const mark = markOf("letters"), wanted = mark?.open ?? asked; // after a reload what was open then, not what the address began with
    const to = homeOf(data, wanted);
    setFilter(to?.list ?? "all"); if (to) { setShown(to.shown); if (!mark || mark.open) setOpen(wanted, true); } else setWords(wanted);
    listRef.current?.scrollIntoView?.({ block: "start" });
  }, [held, asked]); // once, when the letters have come: a later reading leaves the reader where they are
  // who pressed "47 letters" on the Dashboard wants to see those, not the top of the page
  useEffect(() => { if (held && start === "late") listRef.current?.scrollIntoView?.({ block: "start" }); }, [held, start]);

  if (!data) return error ? <Notice tone="problem" title="The letters could not be read">{error}</Notice> : <p role="status">Reading the letters.</p>;
  const none = data.rows.length === 0;
  // one place on the page for good: what became of each file must outlive the first letters coming in
  const files = data.may_change ? <LetterFiles key="files" onDone={() => void lettersApi.read().then(take)} open={none} /> : null;

  const go = (to: LetterFilter, of: LetterKind | null = null) => { setFilter(to); setKind(of); setWords(""); setShown(STEP); setOpen(null); };
  const goToList = (to: LetterFilter, of: LetterKind | null = null) => { go(to, of); listRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); };
  const openOne = (letter: string) => { // its own list, long enough to show it
    const to = homeOf(data, letter);
    goToList(to?.list ?? "open"); setShown(to?.shown ?? STEP); setOpen(letter);
  };
  const close = (letter: string) => { // the keyboard goes back to the row it came from
    flushSync(() => setOpen(null)); // a wide letter hides the list: only a row that is shown can take the keyboard
    listRef.current?.querySelector<HTMLElement>(`[data-letter="${CSS.escape(letter)}"]`)?.closest("button")?.focus();
    if (document.activeElement === document.body) listRef.current?.querySelector<HTMLElement>("button")?.focus(); // its row left this list
  };
  const picked = data.rows.find((x) => x.letter === open);
  if (picked && hasText(picked) && read !== picked.letter) setRead(picked.letter);
  const wide = !!picked && (hasText(picked) || read === picked.letter); // it stays wide while the AI writes the text again
  const found = findIn(data.rows, words, findWords);
  const rows = found.filter((x) => shows(filter, x) && (!kind || x.kind === kind)).sort(byUrgency);
  const elsewhere = rows.length === 0 && words.trim() ? found.length : 0; // "0 letters" is no answer where another list has it
  const count = (f: LetterFilter) => data.rows.filter((x) => shows(f, x)).length;
  const chips = (names: LetterFilter[]) => FILTERS.filter(([f]) => names.includes(f) && (count(f) > 0 || f === filter)).map(([f, name]) =>
    <CountChip key={f} name={name} count={String(count(f))} pressed={filter === f} onPress={() => go(f)} testId={`letters-${f}`} />);
  const marks = [...new Set(rows.flatMap((x) => initials(x) ?? []))];
  const ours = filter === "open"; // every row of this list has the same status: who has it says more
  const problems = (Object.keys(PROBLEM_WORDS) as Array<keyof typeof PROBLEM_WORDS>).filter((k) => data.problems[k]?.length);
  return (
    <>
      {none ? <Band titleId="letters-title" title={data.hidden > 0 ? "No letter that you may open" : "No letters yet"} lead={data.hidden > 0 ? `The app holds ${plural(data.hidden, "letter")} you may not open.${data.may_change ? "" : " Ask an administrator."}`
        : data.may_change ? "Load the letters and your Excel log. The app reads each letter's number, date and subject by itself." : "An administrator loads the letters."} />
        : <LettersBand rows={data.rows} eyebrow={data.log_loaded_at ? `Letters. Your log was loaded on ${formatDay(data.log_loaded_at)}` : "Letters"} />}
      <div className="kit-manager">
        {error ? <Notice tone="problem">{error}</Notice> : null}
        {none ? null : <><LettersFirst rows={data.rows} mayName={data.may_change} onKind={(k) => goToList("open", k)} onFilter={goToList} onOpen={openOne} />
        <LettersPictures rows={data.rows} />
        <div ref={listRef} className="kit-wrap-last">
          <Stack gap={4} label="Every letter">
            <SectionTitle>Every letter</SectionTitle>
            {data.may_change ? <Row><ButtonLink size="sm" href="/api/letters/register.xlsx">Register as Excel</ButtonLink></Row> : null}
            {data.may_change ? <ReadTheLetters letters={data} onRead={take} /> : null}
            {data.may_change ? <WriteTheLetters letters={data} ours={filter === "ours"} onRead={take} /> : null}
            <ChipGroups label="Which letters" groups={[{ name: "Ours to do", chips: chips(["open", "late", "confirm"]) }, { name: "Under way and finished", chips: chips(["written", "done"]) }, { name: "Other lists", chips: chips(["ours", "all"]) }]} />
            <ListBar label="Find a letter" views={<TextField id="letters-find" label="Find" value={words} placeholder="Number, subject or person" onChange={(e) => { setWords(e.target.value); setShown(STEP); }} />}>
              <strong data-testid="letters-count">{plural(rows.length, "letter")}</strong>
              {kind ? <span>{KINDS[kind].name}. <LinkButton tone="action" onClick={() => setKind(null)}>Show every subject</LinkButton></span> : null}
            </ListBar>
            <ListAndRecord label="The chosen letter" wide={wide}
              record={picked ? <LetterDetail key={picked.letter} letter={picked} mayChange={data.may_change} onChange={take} onClose={() => close(picked.letter)} wide={wide} /> : null}
              list={rows.length > 0 ? <Stack gap={3}>
                {ours && marks.length > 0 ? <Small>Your log gives only initials for who has {rows.every(initials) ? "these letters" : "some letters"}{marks.length === 1 ? `: ${marks[0]}` : ""}. The app does not know whose they are.{data.may_change ? " Open a letter to write the name." : ""}</Small> : null}
                <RecordTable caption="Letters" columns={[{ key: "letter", label: "Letter" }, { key: "due", label: filter === "ours" ? "" : "Reply asked for" }, { key: "status", label: ours ? "Who has it" : "Status" }]}
                  rows={rows.slice(0, shown).map((x) => row(x, ours, marks.length === 1, x.letter === open, () => setOpen(x.letter)))} />
                <ShowMore shown={Math.min(shown, rows.length)} total={rows.length} step={STEP} onMore={() => setShown((n) => n + STEP)} />
              </Stack> : <p>No letter fits this choice.{elsewhere > 0 ? <> <LinkButton tone="action" onClick={() => { setFilter("all"); setKind(null); }}>Show the {elsewhere} found in all letters</LinkButton></> : null}</p>} />
          </Stack>
        </div></>}
        <Stack gap={3}>
          {data.waiting > 0 ? <Notice tone="quiet" title={`${plural(data.waiting, "letter")} still being read`}>Not in the list yet. {data.may_change ? <LinkButton tone="action" onClick={() => void lettersApi.read().then(take)}>Look again</LinkButton> : null}</Notice> : null}
          {files}
          {problems.length > 0 ? <Fold title={`What does not fit between the numbers, the log and the files (${problems.reduce((n, k) => n + data.problems[k]!.length, 0)})`} testId="letters-problems">
            {problems.map((k) => <Stack key={k} gap={2}><strong>{PROBLEM_WORDS[k]} ({data.problems[k]!.length})</strong><p>{data.problems[k]!.join(", ")}</p></Stack>)}
          </Fold> : null}
          {data.hidden > 0 && !none ? <Small>{plural(data.hidden, "more letter")} you may not open {data.hidden === 1 ? "is" : "are"} not shown.</Small> : null}
        </Stack>
      </div>
    </>
  );
}

function row(x: Letter, withPerson: boolean, once: boolean, chosen: boolean, onChoose: () => void) {
  const { name, type, family } = KINDS[x.kind];
  const ours = x.side === "out", who = once && initials(x) ? "No name yet" : x.person ?? "Nobody yet";
  return {
    key: x.letter, chosen, onChoose, sign: <PaperSign type={ours ? "correspondence" : type} family={ours ? "unclear" : family} />, first: calmTitle(x.subject), tight: withPerson ? who : x.state ?? undefined,
    second: <><span data-letter={x.letter}>{x.reference}</span>{x.dated ? `, ${formatDay(x.dated)}` : ", no date read"}{ours ? null : <>{" · "}<TypeLabel family={family}>{name}</TypeLabel></>}{x.step && x.step_name ? ` \u00b7 Step ${x.step}: ${x.step_name}${x.next_date ? `, next by ${formatDay(x.next_date)}` : ""}` : ""}{x.unread ? " \u00b7 Its file is not read yet" : x.document_id ? null : x.with_question ? " \u00b7 Its file is with a TQ or CFC e-mail" : " \u00b7 The letter itself is not in the app"}{x.draft ? <>{" \u00b7 "}<span className="kit-nowrap">{draftWords(x.draft)}</span></> : null}{!ours && x.asks?.stake ? <><br /><span className="kit-late">It can cost us:</span> {x.asks.stake.text ?? "see the letter"}</> : null}</>,
    cells: [
      ours ? "" : <span key="due"><span className="kit-nowrap">{dueDay(x)}</span>{x.days_late > 0 ? <><br /><span className="kit-nowrap kit-late">{daysLate(x)}</span></> : x.on_hold ? <><br /><span className="kit-nowrap">On hold</span></> : x.due_doubt || x.unread_dates?.length ? <><br /><span className="kit-nowrap">Check the date</span></> : null}</span>,
      withPerson ? who : x.state ? <StatusChip key="state" word={x.state} /> : ours ? "Our letter" : "",
    ],
  };
}

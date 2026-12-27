/** The top of the letters page: one sentence on what matters, at most three things to do first, and two pictures. Kit parts only. */
import type { Letter, LetterKind } from "../../api/letters";
import { Small } from "../kit/Kit";
import { Band, Insight, PairBars, ProgressRows } from "../kit/KitInsight";
import { Decisions, OpenBar, Pair } from "../kit/KitManager";
import { PaperSign } from "../kit/PaperSign";
import { byUrgency, calmTitle, dateDoubtful, KIND_ORDER, KINDS, letterWord, overtaken, plural, shortNumber, shows, tasks, textAway, trend, unsentReplies, weeks, type LetterFilter, type Task } from "./letterWords";

const of = (rows: Letter[], f: LetterFilter) => rows.filter((x) => shows(f, x)).length;

/** What a written reply that is not sent means: no writing work, but no answer for the contractor either. */
function writtenWords(rows: Letter[], first: boolean): string {
  const more = first ? "" : " more";
  const late = rows.filter((x) => x.days_late > 0).length;
  // all of them past their date: the headline has counted them and said that they wait
  const past = late === rows.length ? "" : ` The contractor still has no answer${late === 0 ? "" : `, and ${late} of them ${late === 1 ? "is" : "are"} past the date`}.`;
  const replies = unsentReplies(rows);
  if (replies !== null && replies < rows.length) return `${rows.length}${more} ${rows.length === 1 ? "waits" : "wait"} only for ${replies === 1 ? "one reply of ours, which is" : `${replies} replies of ours, which are`} written but not signed and sent.${past}`;
  return `${rows.length === 1 ? `1${more} has a written reply` : `${rows.length}${more} have a written reply`} that is not signed and sent.${past}`;
}

export function LettersBand({ rows, eyebrow }: { rows: Letter[]; eyebrow: string }) {
  const open = of(rows, "open"), late = rows.filter((x) => shows("late", x) && shows("open", x)), written = rows.filter((x) => shows("written", x)), oldest = Math.max(0, ...late.map((x) => x.days_late));
  const theirs = rows.filter((x) => x.side !== "out"), word = letterWord(theirs), toConfirm = rows.filter((x) => x.days_late > 0 && shows("confirm", x)).length;
  const waiting = late.length + written.filter((x) => x.days_late > 0).length; // past the date and nothing sent, as far as the app knows; each letter once
  const undated = theirs.filter((x) => (shows("open", x) || shows("confirm", x)) && (!x.due || x.due_doubt)).length;
  return (
    <Band titleId="letters-title" eyebrow={eyebrow} title={waiting > 0 ? `${plural(waiting, word)} past ${waiting === 1 ? "its" : "their"} date still ${waiting === 1 ? "waits" : "wait"} for an answer` : open > 0 ? `${plural(open, word)} still need${open === 1 ? "s" : ""} a reply` : `No ${word} waits for us to write a reply`}
      lead={<>{late.length > 0 ? <><span className="kit-band__late">{late.length} {late.length === 1 ? "has" : "have"} no reply yet</span>, the oldest by {plural(oldest, "day")}.</>
        : waiting > 0 || toConfirm > 0 ? null : undated === 0 ? "None is past its date." : `No known date has passed. For ${plural(undated, "letter")} no sure reply date is known.`}
        {toConfirm > 0 ? toConfirm === 1 ? " For 1 late letter a reply was found: confirm it." : ` For ${toConfirm} late letters replies were found: confirm them.` : null}
        {word === "letter" ? " For some, the numbers do not say who wrote them: load the letters of both sides, or your log." : null}
        {written.length > 0 ? <> <span data-testid="letters-written-line">{writtenWords(written, open === 0 || (waiting > 0 && late.length === 0))}</span></> : null}
        {waiting > 0 && open > late.length ? ` ${open - late.length} more need${open - late.length === 1 ? "s" : ""} a reply; for ${open - late.length === 1 ? "it" : "them"} no known date has passed.` : null}</>}
      beside={theirs.length === 0 ? undefined : <OpenBar id="letters-bar" title={theirs.length === 1 ? `Where the ${word} stands` : `Where the ${plural(theirs.length, word)} stand`} shares={[
        { key: "engineer", value: open, words: "Need a reply" }, { key: "send", value: of(rows, "confirm"), words: "Reply to confirm" },
        { key: "app", value: written.length, words: "Reply written", note: "not signed and sent" }, { key: "done", value: of(rows, "done"), words: "Finished" }]} />} />
  );
}

/** What answering them gains, where the rows can count it. */
function gain(t: Task, late: number, replyThere: boolean): string {
  if (t.late === 0) return "";
  return late === t.late ? ` Once answered, no letter ${replyThere ? "without a written reply " : ""}is late.` : ` Once answered, the late letters ${replyThere ? "without a written reply " : ""}drop from ${late} to ${late - t.late}.`;
}

export function LettersFirst({ rows, mayName, onKind, onFilter, onOpen }: { rows: Letter[]; mayName: boolean; onKind: (kind: LetterKind) => void; onFilter: (f: LetterFilter) => void; onOpen: (letter: string) => void }) {
  const all = tasks(rows), confirm = rows.filter((x) => shows("confirm", x)), writtenRows = rows.filter((x) => shows("written", x)), written = writtenRows.length, replies = unsentReplies(writtenRows) ?? written, writtenLate = writtenRows.filter((x) => x.days_late > 0).length, late = of(rows, "late") - writtenLate;
  const texts = new Map(writtenRows.flatMap((x) => x.replies.filter((r) => r.step).map((r) => [r.letter, textAway(r)]))), away = [...texts.values()].filter(Boolean).length;
  const first = [...writtenRows].sort((a, b) => Number(!!b.newer?.length) - Number(!!a.newer?.length) || byUrgency(a, b)); // what may be out of date is read first
  const send = written === 0 ? [] : [{ key: "written", title: `Check, then send, ${plural(replies, "written reply", "written replies")}`, sign: <PaperSign type="correspondence" family="contract" />,
    when: writtenLate > 0 ? `${writtenLate} late` : writtenRows.some((x) => x.due) ? "None late" : "No date known", tone: writtenLate > 0 ? "late" as const : undefined, stake: `The writing is done. When ${replies === 1 ? "it goes" : "they go"} out, ${written === 1 ? "1 letter gets its" : `${written} letters get their`} answer.${away > 0 ? ` ${replies === 1 ? "Its text" : away === replies ? "Their texts" : `The text${away === 1 ? "" : "s"} of ${away} of the ${replies}`} can't be read in the app: load the file${away === 1 ? "" : "s"} first.` : ""}`,
    advice: away === 0 ? "First check that each reply still fits the contractor\u2019s newest letters. Then have it signed and sent." : `Load the missing ${away === 1 ? "file" : "files"} first${mayName ? ", at the end of this page under \"Load letters or a newer log\"" : ". An administrator does this"}. Then check that each reply still fits the contractor\u2019s newest letters, and have it signed and sent.`, known: overtaken(first) || undefined, go: written === 1 ? "Show this letter" : `Show these ${written} letters`, onGo: () => onFilter("written"),
    about: first.slice(0, 4).map((x) => ({ key: x.letter, name: shortNumber(x.reference), title: calmTitle(x.subject), onOpen: () => onOpen(x.letter) })) }];
  const now = all.slice(0, 3 - send.length), cards = send.length + now.length;
  const then = [...all.slice(now.length).map((t) => ({ key: t.kind, title: `${plural(t.letters.length, "letter")} ${KINDS[t.kind].about}`, onOpen: () => onKind(t.kind) })),
    ...(confirm.length > 0 ? [{ key: "confirm", title: confirm.length === 1 ? "1 found reply to confirm" : `${confirm.length} found replies to confirm`, onOpen: () => onFilter("confirm") }] : [])];
  if (send.length + all.length + then.length === 0) return null;
  return (
    <Decisions id="letters-first" aside={<Small>Late means past the reply date in the log or the letter, not late by the contract.</Small>} title={cards <= 1 ? "What to do first" : `The ${cards === 2 ? "two" : "three"} things to do first`} then={then} decisions={[...send, ...now.map((t) => ({
      key: t.kind, title: `Answer ${plural(t.letters.length, "letter")} ${KINDS[t.kind].about}`, sign: <PaperSign type={KINDS[t.kind].type} family={KINDS[t.kind].family} />,
      when: t.late > 0 ? `${t.late} late` : t.letters.some((x) => x.due) ? "None late" : "No date known", tone: t.late > 0 ? "late" as const : undefined,
      stake: `${t.late > 0 ? "Waits longest" : "First"}: ${calmTitle(t.oldest.subject)}.${gain(t, late, writtenLate > 0 || confirm.some((x) => x.days_late > 0))}`, advice: KINDS[t.kind].advice,
      who: t.people.length > 0 ? t.people.join(", ") : t.marked ? "no name yet, only initials in your log" : undefined, missing: t.nameless.length === 0 ? undefined : `Nobody has ${t.people.length === 0 && !t.marked ? t.letters.length === 1 ? "it" : "them" : `${t.nameless.length} of the ${t.letters.length}`} yet${mayName ? ": name a person" : ""}`, onMissing: mayName ? () => onOpen(t.nameless[0].letter) : undefined,
      about: t.letters.slice(0, 4).map((x) => ({ key: x.letter, name: shortNumber(x.reference), title: calmTitle(x.subject), onOpen: () => onOpen(x.letter) })),
      go: t.letters.length === 1 ? "Show this letter" : `Show these ${t.letters.length} letters`, onGo: () => onKind(t.kind),
    }))]} />
  );
}

export function LettersPictures({ rows }: { rows: Letter[] }) {
  const line = weeks(rows), came = line.reduce((n, w) => n + w.came, 0), went = line.reduce((n, w) => n + w.went, 0), unsent = line.reduce((n, w) => n + w.unsent, 0);
  const theirs = rows.filter((x) => x.side !== "out"), doubtful = rows.filter((x) => x.side && dateDoubtful(x)).length;
  const kinds = KIND_ORDER.map((k) => { const of_ = theirs.filter((x) => x.kind === k); return { k, all: of_.length, open: of(of_, "open"), written: of(of_, "written") + of(of_, "confirm"), done: of(of_, "done") }; })
    .filter((k) => k.all > 0).sort((a, b) => b.open - a.open || b.all - a.all);
  if (kinds.length === 0) return null;
  return (
    <Pair>
      {line.length === 0 ? null : <Insight title={trend(line)} note={`${came} came in and ${went} of ours were written in the ${plural(line.length, "week")} shown, by the date on each letter.${unsent > 0 ? ` Written is not sent: ${unsent} of ours still ${unsent === 1 ? "has" : "have"} to be signed and sent.` : ""}${doubtful > 0 ? ` Left out: ${plural(doubtful, "letter")} whose own date cannot be right.` : ""}`}>
        <div className="kit-even-weeks"><PairBars label="Letters by week" names={["Came in", "Written by us"]} weeks={line.map((w) => ({ key: w.key, name: w.name, about: `Week from ${w.name}: ${w.came} came in, ${w.went} written by us`, values: [w.came, w.went] }))} /></div>
      </Insight>}
      <Insight title={kinds[0].open > 0 ? kinds[1]?.open === kinds[0].open ? "Open letters by what they are about" : `Most open letters: ${KINDS[kinds[0].k].name.toLowerCase()}` : "No letter waits for a reply"} note={`Every ${letterWord(theirs)} by what it is about.`}>
        <ProgressRows most={Math.max(...kinds.map((k) => k.all))} legend={{ done: "Needs a reply", doing: "Reply written or found, not finished", left: "Finished" }} /* what needs a reply stands first, in the strong colour */
          rows={kinds.map((k) => ({ key: k.k, name: KINDS[k.k].name, sign: <PaperSign type={KINDS[k.k].type} family={KINDS[k.k].family} size="small" />,
            words: [[k.open, k.open === 1 ? "needs a reply" : "need a reply"], [k.written, "written or found"], [k.done, "finished"]].filter(([n]) => n).map((p) => p.join(" ")).join(", "), done: k.open, doing: k.written, left: k.done }))} />
      </Insight>
    </Pair>
  );
}

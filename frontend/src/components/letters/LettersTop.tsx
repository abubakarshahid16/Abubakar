/** The top of the letters page: one sentence on what matters, at most three things to do first, and two pictures. Kit parts only. */
import type { Letter, LetterKind } from "../../api/letters";
import { Small } from "../kit/Kit";
import { Band, Insight, PairBars, ProgressRows } from "../kit/KitInsight";
import { Decisions, OpenBar, Pair } from "../kit/KitManager";
import { PaperSign } from "../kit/PaperSign";
import { calmTitle, KIND_ORDER, KINDS, plural, shortNumber, shows, tasks, trend, weeks, whoHas, type LetterFilter, type Task } from "./letterWords";

const of = (rows: Letter[], f: LetterFilter) => rows.filter((x) => shows(f, x)).length;

/** What a written reply that is not sent means: no writing work, but no answer for the contractor either. */
function writtenWords(rows: Letter[]): string {
  const late = rows.filter((x) => x.days_late > 0).length;
  const past = late === 0 ? "" : late === rows.length ? (late === 1 ? ", and it is past the date" : ", and all of them are past the date") : `, and ${late} of them ${late === 1 ? "is" : "are"} past the date`;
  return `${rows.length === 1 ? "1 more has a written reply" : `${rows.length} more have a written reply`} that is not signed and sent. The contractor still has no answer${past}.`;
}

export function LettersBand({ rows, eyebrow }: { rows: Letter[]; eyebrow: string }) {
  const open = of(rows, "open"), late = rows.filter((x) => shows("late", x)), written = rows.filter((x) => shows("written", x)), oldest = Math.max(0, ...late.map((x) => x.days_late));
  return (
    <Band titleId="letters-title" eyebrow={eyebrow} title={open > 0 ? `${plural(open, "contractor letter")} still need${open === 1 ? "s" : ""} a reply` : "No contractor letter waits for us to write a reply"}
      lead={<>{late.length > 0 ? <><span className="kit-band__late">{late.length} {late.length === 1 ? "is" : "are"} late</span>, the oldest by {plural(oldest, "day")}.</> : "None is past its date."}
        {written.length > 0 ? <> <span data-testid="letters-written-line">{writtenWords(written)}</span></> : null}</>}
      beside={<OpenBar id="letters-bar" title={`Where the ${plural(rows.filter((x) => x.side !== "out").length, "contractor letter")} stand`} shares={[
        { key: "engineer", value: open, words: "Need a reply" }, { key: "send", value: of(rows, "confirm"), words: "Reply to confirm" },
        { key: "app", value: written.length, words: "Reply written", note: "not signed and sent" }, { key: "done", value: of(rows, "done"), words: "Finished" }]} />} />
  );
}

/** What answering them gains, where the rows can count it. */
function gain(t: Task, late: number): string {
  if (t.late === 0) return "";
  return late === t.late ? " Once answered, no letter is late." : ` Once answered, the late letters drop from ${late} to ${late - t.late}.`;
}

export function LettersFirst({ rows, mayName, onKind, onFilter, onOpen }: { rows: Letter[]; mayName: boolean; onKind: (kind: LetterKind) => void; onFilter: (f: LetterFilter) => void; onOpen: (letter: string) => void }) {
  const all = tasks(rows), confirm = rows.filter((x) => shows("confirm", x)), written = of(rows, "written"), late = of(rows, "late");
  const then = [...(written > 0 ? [{ key: "written", title: `Get ${plural(written, "written reply", "written replies")} signed and sent`, onOpen: () => onFilter("written") }] : []),
    ...all.slice(3).map((t) => ({ key: t.kind, title: `${plural(t.letters.length, "letter")} ${KINDS[t.kind].about}`, onOpen: () => onKind(t.kind) })),
    ...(confirm.length > 0 ? [{ key: "confirm", title: confirm.length === 1 ? "1 found reply to confirm" : `${confirm.length} found replies to confirm`, onOpen: () => onFilter("confirm") }] : [])];
  if (all.length + then.length === 0) return null;
  return (
    <Decisions id="letters-first" aside={<Small>Late means past the reply date in the log or the letter, not late by the contract.</Small>} title={all.length <= 1 ? "What to do first" : `The ${["two", "three"][Math.min(all.length, 3) - 2]} things to do first`} then={then} decisions={all.slice(0, 3).map((t) => ({
      key: t.kind, title: `Answer ${plural(t.letters.length, "letter")} ${KINDS[t.kind].about}`, sign: <PaperSign type={KINDS[t.kind].type} family={KINDS[t.kind].family} />,
      when: t.late > 0 ? `${t.late} late` : "None late", tone: t.late > 0 ? "late" as const : undefined,
      stake: `${t.late > 0 ? "Waits longest" : "First"}: ${calmTitle(t.oldest.subject)}.${gain(t, late)}`, advice: KINDS[t.kind].advice, 
      who: `${whoHas(t)}${mayName && t.nameless.length > 0 ? ", name a person" : ""}`, onName: mayName && t.nameless.length > 0 ? () => onOpen(t.nameless[0].letter) : undefined,
      about: t.letters.slice(0, 4).map((x) => ({ key: x.letter, name: shortNumber(x.reference), title: calmTitle(x.subject), onOpen: () => onOpen(x.letter) })),
      go: t.letters.length === 1 ? "Show this letter" : `Show these ${t.letters.length} letters`, onGo: () => onKind(t.kind),
    }))} />
  );
}

export function LettersPictures({ rows }: { rows: Letter[] }) {
  const line = weeks(rows), came = line.reduce((n, w) => n + w.came, 0), went = line.reduce((n, w) => n + w.went, 0), unsent = line.reduce((n, w) => n + w.unsent, 0);
  const theirs = rows.filter((x) => x.side !== "out");
  const kinds = KIND_ORDER.map((k) => { const of_ = theirs.filter((x) => x.kind === k); return { k, all: of_.length, open: of(of_, "open"), written: of(of_, "written") + of(of_, "confirm"), done: of(of_, "done") }; })
    .filter((k) => k.all > 0).sort((a, b) => b.open - a.open || b.all - a.all);
  if (kinds.length === 0) return null;
  return (
    <Pair>
      <Insight title={trend(line)} note={`${came} came in and ${went} of ours were written in the ${plural(line.length, "week")} shown, by the date on each letter.${unsent > 0 ? ` Written is not sent: ${unsent} of ours still ${unsent === 1 ? "has" : "have"} to be signed and sent.` : ""}`}>
        <PairBars label="Letters by week" names={["Came in", "Written by us"]} weeks={line.map((w) => ({ key: w.key, name: w.name, about: `Week from ${w.name}: ${w.came} came in, ${w.went} written by us`, values: [w.came, w.went] }))} />
      </Insight>
      <Insight title={kinds[0].open > 0 ? `Most open letters: ${KINDS[kinds[0].k].name.toLowerCase()}` : "No kind of letter waits for a reply"} note="Every contractor letter by what it is about.">
        <ProgressRows most={Math.max(...kinds.map((k) => k.all))} legend={{ done: "Needs a reply", doing: "Reply written or found, not finished", left: "Finished" }} /* what needs a reply stands first, in the strong colour */
          rows={kinds.map((k) => ({ key: k.k, name: KINDS[k.k].name, sign: <PaperSign type={KINDS[k.k].type} family={KINDS[k.k].family} size="small" />,
            words: [[k.open, k.open === 1 ? "needs a reply" : "need a reply"], [k.written, "written"], [k.done, "finished"]].filter(([n]) => n).map((p) => p.join(" ")).join(", "), done: k.open, doing: k.written, left: k.done }))} />
      </Insight>
    </Pair>
  );
}

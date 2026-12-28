/** A TQ / CFC reply in two layers (owner, 16 Dec 2026: "replies must read like a senior company engineer's reply and be easy to
 *  read"): the LETTER the engineer signs, with no labels, source numbers or process words in it, and beside it the team-only EVIDENCE
 *  panel, one entry per sentence (its class, sources, quotes and checks), keyed by the small number after the sentence. A sentence a
 *  check failed on is counted under the letter, and highlighted and marked in the panel once the checks are shown: it never disappears (rule 4). Words come from the server
 *  (`technical_query_letter`); this view only lays them out. */
import { Notice } from "../components/kit/Kit";
import { useState } from "react";

import { PLACES } from "./TechnicalQueryAtAGlance";
import type { LetterEvidence, LetterPiece, ReplyLetter } from "../api/technicalQueries";
import { InlineQuote, PageLink, SourceText, StoredSource, linkedPieces, pageNumber, pageWords, type SourceRef } from "./TechnicalQuerySourceLinks";
import { boldPieces, boldRuns, bulletText, plainWords, type BoldPiece } from "./technicalQueryReadable";

function Inline({ text, runs, own }: { text?: string; runs?: BoldPiece[]; own?: SourceRef[] }) {
  return <>{(runs ?? boldPieces(text ?? "")).map((p, i) => (p.bold ? <strong key={i} className="font-semibold">{p.text}</strong> : <SourceText key={i} text={p.text} own={own} />))}</>;
}

/** One sentence's own sources, each with the document and page it opens. */
function sourcesOf(evidence: LetterEvidence | undefined): SourceRef[] {
  return (evidence?.sources ?? []).filter((s) => s.document_id).map((s) => ({ label: s.label, name: s.document, documentId: s.document_id!, page: pageNumber(s.page), quote: s.quote }));
}

/** A line of the Basis that names its document in other words than the library: its page is still one press away, at the line's end. */
function BasisPages({ line, evidence }: { line: LetterPiece[]; evidence: Map<number, LetterEvidence> }) {
  const refs = line.flatMap((p) => (p.n === null ? [] : sourcesOf(evidence.get(p.n))));
  const text = line.map((p) => p.t).join(" ");
  const open = refs.filter((r, i) => refs.findIndex((o) => o.documentId === r.documentId && o.page === r.page) === i
    && !linkedPieces(text, [r]).some((p) => p.source));
  return <>{open.map((r) => <span key={`${r.documentId}-${r.page}`}> <PageLink source={r}>{r.page ? `Open page ${r.page}` : "Open the document"}</PageLink></span>)}</>;
}

export const EVIDENCE_TITLE = "Evidence (team only, not sent)";
export const FLAGGED_WORDS = (n: number) => `${n} sentence${n === 1 ? "" : "s"} to check before signing.`;
export const NOTES_WORDS = (n: number) => `${n} note${n === 1 ? "" : "s"} from the app's own checks.`;
export const ENGINEER_NOTES = "Notes for you, the engineer (not sent)";
/** Opens a note that holds a sentence as it was before the letter was shortened (`technical_query_second_look.BEFORE`). */
const BEFORE = "Wording before the letter was shortened: ";
export const SHORTENED = (n: number) => `What was shortened or worded differently (${n})`;
export const SHOW_CHECKS = "Show checks and sources";
export const HIDE_CHECKS = "Hide checks and sources";
/** The reply's own section headings, as the server writes them (`technical_query_reply_format.HEADINGS`). */
const SECTION = /^\**(Company evaluation|Resolution \/ instruction|Basis|Interface reply|Next steps|Information required from [^*\n]{1,80})\**:?$/i;

/** READABLE (owner, 17 Dec 2026): each item is its own block (its heading on a bold line, its sentences under it) and the evidence
 *  number never changes the height of a line: a fixed line height, the number raised by position, not by `vertical-align`. */
function Letter({ letter, active, onPick, checking }: { letter: ReplyLetter; active: number | null; onPick: (n: number) => void; checking: boolean }) {
  const evidence = new Map(letter.evidence.map((e) => [e.n, e]));
  const headings = letter.lines.map((pieces) => (pieces.length === 1 ? SECTION.exec(pieces[0].t.trim()) : null));
  /** The last heading above this line is "Basis". */
  const inBasis = (i: number) => /^basis$/i.test(headings.slice(0, i).reverse().find(Boolean)?.[1] ?? "");
  return (
    <div data-testid="letter-text" className="max-w-prose text-base leading-7 text-slateish-100">
      {letter.lines.map((pieces, i) => {
        if (!pieces.length) return <div key={i} className="h-2" />;
        const first = pieces[0]?.t ?? "";
        const section = headings[i];
        const bullet = bulletText(first);
        // the marks of a whole line are read together: one opened in a sentence and closed in the next never shows as "**"
        const runs = boldRuns(pieces.map((p, j) => (j === 0 && bullet !== null ? bullet : p.t).trim()));
        const head = pieces.length === 1 && Boolean(pieces[0]?.head);
        return (
          <p key={i} data-testid={head ? "letter-item-heading" : undefined}
            className={section ? "mt-5 border-t border-ink-700 pt-3 text-base font-semibold text-slateish-100 first:mt-0 first:border-t-0 first:pt-0"
              : head ? "mt-3 font-semibold text-slateish-100" : `mt-1${bullet !== null ? " pl-4" : ""}`}>
            {pieces.map((piece, j) => {
              // no line under the words (owner, 22 Dec 2026: "underline not looking good"): a soft tint, only while the checks are shown
              // the tint covers that sentence's own words: never the bullet, the space before it or the number after it
              const words = <Inline runs={runs[j]} own={piece.n === null ? undefined : sourcesOf(evidence.get(piece.n))} />;
              const on = checking && piece.n !== null && piece.n === active ? "outline outline-1 outline-ink-500" : undefined;
              return (
                <span key={j} data-testid={piece.flag ? "letter-flagged" : "letter-sentence"} data-n={piece.n ?? undefined}>
                  {j ? " " : bullet !== null ? "• " : ""}
                  {checking && piece.flag ? <mark className={on}>{words}</mark> : <span className={on}>{words}</span>}
                  {checking && piece.numbers?.length ? <span data-testid="letter-number" className="text-xs font-semibold text-warn-500">{` (${piece.numbers.join(", ")}: found on no page, check)`}</span> : null}
                  {checking && piece.picture ? <span data-testid="letter-picture" className="text-xs font-semibold text-warn-500">{" (read from a picture, compare it)"}</span> : null}
                  {checking && piece.n !== null && (
                    <button type="button" onClick={() => onPick(piece.n as number)} aria-label={`Evidence for sentence ${piece.n}`}
                      data-testid="evidence-number"
                      className="inline-note-number relative -top-1.5 ml-0.5 inline-block align-baseline text-[10px] font-normal leading-none text-slateish-500 hover:text-slateish-200">{piece.n}</button>
                  )}
                </span>
              );
            })}
            {!section && inBasis(i) && <BasisPages line={pieces} evidence={evidence} />}
          </p>
        );
      })}
    </div>
  );
}

function Entry({ e, active }: { e: LetterEvidence; active: boolean }) {
  return (
    <li id={`letter-evidence-${e.n}`} data-testid={e.flag ? "evidence-flagged" : "evidence-entry"}
      className={`border-t border-ink-700 pt-2 first:border-t-0 first:pt-0${active ? " rounded ring-1 ring-ink-500" : ""}`}>
      <p className="text-xs"><span className="mr-1 font-semibold text-slateish-200">{e.n}.</span>
        {e.flag && <span className="mr-1 font-semibold text-warn-500">Check:</span>}
        <span className={e.flag ? "font-semibold text-warn-500" : "text-slateish-300"}>{e.class_words}</span>
        {!e.in_letter && <span className="ml-1 text-slateish-500">(not in the letter{e.after ? `; it stands under sentence ${e.after}` : ""})</span>}</p>
      <p className="mt-1 text-sm text-slateish-100">{plainWords(e.sentence)}</p>
      {e.sources.map((s, k) => (
        <div key={k} className="mt-1 text-xs text-slateish-300">
          {(() => {
            const where = [s.label, s.source_kind && s.document ? `${s.source_kind}: ${s.document}` : s.document, pageWords(s.page)].filter(Boolean).join(", ");
            return <StoredSource source={s}>{where}</StoredSource>;
          })()}
          {s.quote ? <span className="text-slateish-400"> <InlineQuote text={s.quote} /></span> : null}
        </div>
      ))}
      {e.checks.map((c) => <p key={c} className="mt-1 text-xs text-warn-500">{plainWords(c)}</p>)}
      {e.why && <p className="mt-1 text-xs text-slateish-300">{plainWords(e.why)}</p>}
    </li>
  );
}

/** The text a note opens with, its bullet taken off. */
const opening = (note: LetterPiece[]) => (bulletText(note[0]?.t ?? "") ?? note[0]?.t ?? "").trimStart();
const wasBefore = (note: LetterPiece[]) => opening(note).startsWith(BEFORE.trim());

/** A point COMPANY's engineer settles before anything else: in plain sight above the letter, never only in the closed notes (24 Dec 2026). */
export const decideFirst = (note: LetterPiece[]) => /\bdecide\s+(this\s+)?first\b/i.test(note.map((p) => p.t).join(" ").replace(/[*_]/g, ""));

/** The app's own line that a letter was written twice (`technical_query_second_reader.REWRITTEN`). Two of three replies have it, so among the points
    to settle it hid the real ones (audit, 28 Dec 2026): it stands apart from them, once. It holds the approval as before, and alone it stays a point. */
const TWICE = /letter was written a second time and nobody has read it again/i;
export const WRITTEN_TWICE = "The AI wrote this letter a second time and nobody has read it since. Compare every decision, hazard and the cost and time with the query before you approve.";
export function decideNotes(notes: LetterPiece[][]): { decide: LetterPiece[][]; twice: boolean } {
  const all = notes.filter(decideFirst);
  const real = all.filter((n) => !TWICE.test(n.map((p) => p.t).join(" ")));
  return real.length ? { decide: real, twice: real.length < all.length } : { decide: all, twice: false };
}

function Notes({ notes }: { notes: LetterPiece[][] }) {
  return (
    <ul className="mt-2 max-w-prose list-disc space-y-1 pl-5">{notes.map((pieces, i) => (
      <li key={i}>{pieces.map((p, j) => (
        <span key={j}>{j ? " " : ""}<Inline text={(j ? p.t : opening(pieces).replace(BEFORE.trim(), "")).trim()} />{p.flag ? " (to be checked)" : ""}</span>))}</li>))}</ul>
  );
}

/** What the server's notes on a decision name, in its own words (`technical_query_second_reader`): each part stands on its own line. */
const PARTS = /\s+(?=(?:The letter|Better|Why|Used|Asks more|Ground given|Before|Now|Answer|In the second letter|The first letter|Decided|Ground|Also possible): )/;
const SETTLE_FIRST = /^\W*decide\s+(?:this\s+)?first(?:, before the letter is approved)?\s*:\s*/i;
/** The app's own warnings behind the readings, word for word as the server writes them: they never go behind the press, only the readings do.
 *  A test on the server's side holds this list and its words together (`test_tq_decide_words.py`). */
const WARNINGS = [
  "It is a matter of safety.",
  "It asks less of the contractor.",
  "It asks less of the contractor, so it was not sent to the writer: the letter keeps its answer until a person decides.",
  "Its words are nearer to an easier reading than to the answer before: see that it asks no less.",
  "It is about cost or time.",
  "A figure, a yes or no, or a direction in it is not the same as before.",
  "Another answer asks more, so this is no proof: read the page before you approve.",
  "The app did not find the words it rests on: read the page yourself.",
  "It did not show that the rule covers this case: read the clause's scope and exemptions.",
  "It says a later contract paper took the item out of the work: check that this paper is later and in force.",
  "The letter was written again after this point was raised: see whether it now settles it.",
  "This point is about safety and is NOT confirmed.",
];
const NOT_IN_LETTER = /THIS WAS NOT FOUND IN THE LETTER(?:: .*?\.(?=\s|$)| in these words\.)/g;
/** One part of a note without the app's warnings, and those warnings. */
function warned(part: string): { rest: string; warnings: string[] } {
  part = WARNINGS.some((w) => part.endsWith(w.slice(0, -1))) ? `${part}.` : part; // a note put inside another one lost its last full stop
  const warnings = [...WARNINGS.filter((w) => part.includes(w)), ...(part.match(NOT_IN_LETTER) ?? [])];
  return { rest: warnings.reduce((left, w) => left.split(w).join(" "), part).replace(/\s+/g, " ").trim(), warnings };
}
const capital = (text: string) => text.slice(0, 1).toUpperCase() + text.slice(1);
export type ToDecide = { question: string | null; points: { what: string; parts: string[]; flag: boolean }[] };
/** The points to settle, one entry per question: a reply can have twenty, and several of them speak of the same question (live check, 28 Dec 2026). */
export function toDecide(notes: LetterPiece[][]): ToDecide[] {
  const out: ToDecide[] = [];
  for (const note of notes) {
    const text = note.map((p) => p.t.trim()).join(" ").replace(SETTLE_FIRST, "");
    const flag = note.some((p) => p.flag);
    const at = text.indexOf(" Question: ");
    if (at < 0) {
      out.push({ question: null, points: [{ what: capital(text), parts: [], flag }] });
      continue;
    }
    const [asked, ...parts] = text.slice(at + " Question: ".length).split(PARTS);
    const question = capital(asked.trim().replace(/\??\.$/, "?"));
    const read = parts.map(warned);
    const point = { what: [capital(text.slice(0, at)), ...new Set(read.flatMap((r) => r.warnings))].join(" "), parts: read.map((r) => r.rest), flag };
    const same = out.find((d) => d.question === question && question !== "Not named?"); // two decisions without a question are not one
    if (same) same.points.push(point);
    else out.push({ question, points: [point] });
  }
  return out;
}

/** The question and what is open on it in plain sight; the two readings with their reasons are one press away. */
function Decide({ notes }: { notes: LetterPiece[][] }) {
  return (
    <ol className="mt-2 max-w-prose list-decimal space-y-2 pl-6">{toDecide(notes).map((d, i) => (
      <li key={i}>
        {d.question && <span className="block font-semibold"><Inline text={d.question} /></span>}
        {d.points.map((p, j) => <span key={j} className="block"><Inline text={p.what} />{p.flag ? " (to be checked)" : ""}</span>)}
        {d.points.some((p) => p.parts.length > 0) && (
          <details data-testid="decide-readings" className="mt-1 text-sm">
            <summary className="cursor-pointer">Show the answers to compare</summary>
            {d.points.flatMap((p, j) => p.parts.map((part, k) => <p key={`${j}-${k}`} className={k ? "mt-1" : "mt-2"}><Inline text={part} /></p>))}
          </details>
        )}
      </li>))}</ol>
  );
}

/** The letter and, beside it on a wide screen (under it on a narrow one), its evidence panel. */
export function LetterWithEvidence({ letter }: { letter: ReplyLetter }) {
  const [active, setActive] = useState<number | null>(null);
  const [checking, setChecking] = useState(false);
  const first = decideNotes(letter.notes ?? []);
  const pick = (n: number) => {
    setActive(n);
    document.getElementById(`letter-evidence-${n}`)?.scrollIntoView?.({ block: "nearest" });
  };
  return (
    <div data-testid="reply-letter" className="mt-2">
      {/* READABILITY (owner, 22 Dec 2026): no box around the letter and none around each evidence entry; one rule parts the letter
          from its evidence (beside it on a wide screen, under it on a narrow one) */}
      <div className="space-y-1">
        {letter.direction && <p data-testid="letter-direction" className="text-sm font-semibold text-slateish-200">{plainWords(letter.direction)}</p>}
        {letter.header && <p data-testid="letter-header" className="text-sm text-slateish-300">{plainWords(letter.header)}</p>}
      </div>
      {/* THE ANSWER ALONE FIRST (owner, 22 Dec 2026: "I can't understand anything because it is too long and the text is not written
          cleanly"): the letter with no marks in it; how many sentences need a check always in plain sight (rule 4: never hidden from the
          person who approves), and the marks with their evidence one click away */}
      {first.decide.length > 0 && <div id={PLACES.decide} data-testid="decide-first" className="mt-3 scroll-mt-4"><Notice tone="warn" title="Decide this before you approve"><Decide notes={first.decide} /></Notice>{first.twice && <p data-testid="written-twice" className="mt-2 text-sm text-slateish-300">{WRITTEN_TWICE}</p>}</div>}
      <div className={`mt-4 grid gap-6${checking ? " lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" : ""}`}>
        <div className="min-w-0">
          <Letter letter={letter} active={active} onPick={pick} checking={checking} />
          <p className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            {letter.flagged > 0 && <span data-testid="letter-flagged-count" className="font-semibold text-warn-500">{FLAGGED_WORDS(letter.flagged)}</span>}
            {(letter.checks?.length ?? 0) > 0 && <span data-testid="letter-notes-count" className="font-semibold text-warn-500">{NOTES_WORDS(letter.checks!.length)}</span>}
            <button type="button" data-testid="letter-checks-toggle" aria-expanded={checking} onClick={() => setChecking((on) => !on)}
              className="font-semibold text-signal-300 hover:underline">{checking ? HIDE_CHECKS : SHOW_CHECKS}</button>
          </p>
          {(letter.notes?.length ?? 0) > 0 && (
            <details data-testid="engineer-notes" className="mt-4 text-sm text-slateish-300">
              <summary className="cursor-pointer font-semibold text-slateish-200">{ENGINEER_NOTES}</summary>
              <Notes notes={letter.notes!.filter((n) => !wasBefore(n) && !decideFirst(n))} />
              {letter.notes!.some(wasBefore) && (
                <details data-testid="shortened-notes" className="mt-3">
                  <summary className="cursor-pointer font-semibold text-slateish-200">{SHORTENED(letter.notes!.filter(wasBefore).length)}</summary>
                  <Notes notes={letter.notes!.filter(wasBefore)} />
                </details>
              )}
            </details>
          )}
        </div>
        {checking && <aside data-testid="evidence-panel" aria-label={EVIDENCE_TITLE} className="max-h-[32rem] min-w-0 overflow-y-auto border-t border-ink-700 pt-3 lg:border-l lg:border-t-0 lg:pl-4 lg:pt-0">
          <p className="text-sm font-semibold text-slateish-200">{EVIDENCE_TITLE}</p>
          {letter.checks?.length ? (
            <div data-testid="evidence-checks" className="mt-1">{letter.checks.map((c) => <p key={c} className="text-xs text-slateish-300">{plainWords(c)}</p>)}</div>
          ) : null}
          <ol className="mt-3 space-y-3">{letter.evidence.map((e) => <Entry key={e.n} e={e} active={e.n === active} />)}</ol>
        </aside>}
      </div>
    </div>
  );
}

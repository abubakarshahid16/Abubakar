/** A TQ / CFC reply in two layers (owner, 16 Dec 2026: "replies must read like a senior company engineer's reply and be easy to
 *  read"): the LETTER the engineer signs, with no labels, source numbers or process words in it, and beside it the team-only EVIDENCE
 *  panel, one entry per sentence (its class, sources, quotes and checks), keyed by the small number after the sentence. A sentence a
 *  check failed on is highlighted in the letter and marked in the panel: it never disappears (rule 4). Words come from the server
 *  (`technical_query_letter`); this view only lays them out. */
import { useRef, useState } from "react";

import type { LetterEvidence, ReplyLetter } from "../api/technicalQueries";
import { boldPieces, bulletText } from "./technicalQueryReadable";

function Inline({ text }: { text: string }) {
  return <>{boldPieces(text).map((p, i) => (p.bold ? <strong key={i} className="font-semibold text-slateish-100">{p.text}</strong> : <span key={i}>{p.text}</span>))}</>;
}

export const EVIDENCE_TITLE = "Evidence (team only, not sent)";
export const FLAGGED_WORDS = (n: number) => `${n} sentence${n === 1 ? "" : "s"} marked with a wavy line to check before signing.`;

/** READABLE (owner, 17 Dec 2026): each item is its own block (its heading on a bold line, its sentences under it) and the evidence
 *  number never changes the height of a line: a fixed line height, the number raised by position, not by `vertical-align`. */
function Letter({ letter, active, onPick }: { letter: ReplyLetter; active: number | null; onPick: (n: number) => void }) {
  return (
    <div data-testid="letter-text" className="text-base leading-7 text-slateish-100">
      {letter.lines.map((pieces, i) => {
        if (!pieces.length) return <div key={i} className="h-2" />;
        const first = pieces[0]?.t ?? "";
        const bullet = bulletText(first);
        const head = pieces.length === 1 && Boolean(pieces[0]?.head);
        return (
          <p key={i} data-testid={head ? "letter-item-heading" : undefined}
            className={head ? "mt-3 font-semibold text-slateish-100" : `mt-1${bullet !== null ? " pl-4" : ""}`}>
            {pieces.map((piece, j) => {
              const text = j === 0 && bullet !== null ? `• ${bullet}` : piece.t;
              const mark = piece.flag ? " text-slateish-100 underline decoration-warn-500 decoration-wavy decoration-2 underline-offset-4" : "";
              const on = piece.n !== null && piece.n === active ? " outline outline-1 outline-ink-500" : "";
              return (
                <span key={j} data-testid={piece.flag ? "letter-flagged" : "letter-sentence"} data-n={piece.n ?? undefined}>
                  {j ? " " : ""}
                  <span className={`${mark}${on}`}><Inline text={text.trim()} /></span>
                  {piece.n !== null && (
                    <button type="button" onClick={() => onPick(piece.n as number)} aria-label={`Evidence for sentence ${piece.n}`}
                      data-testid="evidence-number"
                      className="inline-note-number relative -top-1.5 ml-0.5 inline-block align-baseline text-[11px] font-normal leading-none text-slateish-300 hover:text-slateish-100">{piece.n}</button>
                  )}
                </span>
              );
            })}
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
      <p className="text-sm"><span className="mr-1 font-semibold text-slateish-200">{e.n}.</span>
        {e.flag && <span className="mr-1 font-semibold text-warn-500">Check:</span>}
        <span className={e.flag ? "font-semibold text-warn-500" : "text-slateish-300"}>{e.class_words}</span>
        {!e.in_letter && <span className="ml-1 text-slateish-300">(not in the letter{e.after ? `; it stands under sentence ${e.after}` : ""})</span>}</p>
      <p className="mt-1 text-sm text-slateish-300">{e.sentence}</p>
      {e.sources.map((s, k) => (
        <p key={k} className="mt-1 text-sm text-slateish-300">
          {[s.label, s.source_kind && s.document ? `${s.source_kind}: ${s.document}` : s.document, s.page ? `page ${s.page}` : null].filter(Boolean).join(", ")}
          {s.quote ? <span className="text-slateish-300"> &ldquo;{s.quote}&rdquo;</span> : null}
        </p>
      ))}
      {e.checks.map((c) => <p key={c} className="mt-1 text-sm text-warn-500">{c}</p>)}
      {e.why && <p className="mt-1 text-sm text-slateish-300">{e.why}</p>}
    </li>
  );
}

/** The letter and, beside it on a wide screen (under it on a narrow one), its evidence panel. */
export function LetterWithEvidence({ letter }: { letter: ReplyLetter }) {
  const [active, setActive] = useState<number | null>(null);
  const panel = useRef<HTMLDetailsElement>(null);
  const pick = (n: number) => {
    setActive(n);
    if (panel.current) panel.current.open = true;
    document.getElementById(`letter-evidence-${n}`)?.scrollIntoView?.({ block: "nearest" });
  };
  return (
    <div data-testid="reply-letter" className="mt-2">
      {/* READABILITY (owner, 22 Dec 2026): no box around the letter and none around each evidence entry. The evidence is team-only, so
          it is folded under the letter, closed, with its count; a sentence a check failed on stays marked IN the letter (and counted
          above it), and its small number opens the fold at its entry. Nothing is removed. */}
      <div className="space-y-1">
        {letter.direction && <p data-testid="letter-direction" className="text-base font-semibold text-slateish-200">{letter.direction}</p>}
        {letter.header && <p data-testid="letter-header" className="text-sm text-slateish-300">{letter.header}</p>}
        {letter.flagged > 0 && <p data-testid="letter-flagged-count" className="text-base font-semibold text-warn-500">{FLAGGED_WORDS(letter.flagged)}</p>}
      </div>
      <div className="mt-4 min-w-0"><Letter letter={letter} active={active} onPick={pick} /></div>
      <details ref={panel} data-testid="evidence-panel" aria-label={EVIDENCE_TITLE} className="mt-4 min-w-0">
        <summary className="cursor-pointer text-base font-semibold text-slateish-200">{EVIDENCE_TITLE} ({letter.evidence.length})</summary>
        {letter.checks?.length ? (
          <div data-testid="evidence-checks" className="mt-2">{letter.checks.map((c) => <p key={c} className="text-sm text-slateish-300">{c}</p>)}</div>
        ) : null}
        <ol className="mt-3 space-y-3">{letter.evidence.map((e) => <Entry key={e.n} e={e} active={e.n === active} />)}</ol>
      </details>
    </div>
  );
}

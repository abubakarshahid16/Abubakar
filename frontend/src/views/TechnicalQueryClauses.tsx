/** THE CLAUSES A REPLY DECIDES BY, EACH WHOLE (28 Dec 2026): of 37 points that a marking missed, 11 stood in the very clause the letter names, and
 *  no more thinking of the AI brought them in. The person who approves reads that clause to its end, with the words the letter quotes marked.
 *  It lays out and never judges: it does not say that a clause is followed, nor that nothing else decides (`technical_query_deciding`). */
import { useEffect, useState } from "react";

import { letterClauses, type LetterClause, type LetterClauses } from "../api/technicalQueries";
import { Button, ShowMore } from "../components/kit/Kit";
import { plainWords } from "./technicalQueryReadable";
import { InlineQuote, PageLink } from "./TechnicalQuerySourceLinks";

export const CLAUSES_TITLE = "Read the clauses to their end";
export const CLAUSES_WHY = "The AI can miss a condition in the very clause it quotes. The marked words are the ones the letter quotes. Does the rest hold a condition, a limit or an exception that the letter does not say?";
export const CLAUSES_LIMIT = "Only clauses that the letter names stand here. Another clause or a later paper may still change the answer.";

const placeOf = (c: LetterClause) => [c.document.replace(/\.(pdf|docx?|xlsx?)$/i, "") || "Source", c.clause && `clause ${c.clause}`, `page ${c.page}`].filter(Boolean).join(", ");
/** What the remark opens with; the person ends the sentence. */
export const MISSING = (c: LetterClause) => `${placeOf(c)}: the reply does not say this: `;
export const LATER = "A later paper changes this. Look also at: ";

function Clause({ clause, busy, onRemark }: { clause: LetterClause; busy: boolean; onRemark: ((words: string) => void) | null }) {
  return (
    <li>
      <details data-testid="letter-clause" className="border-t border-ink-700 py-3">
        <summary className="cursor-pointer text-base text-slateish-100">
          <span className="font-semibold">{placeOf(clause)}</span>
          {clause.sentences[0] ? <span className="mt-1 block text-sm text-slateish-300">The letter says: {plainWords(clause.sentences[0])}</span> : <span className="mt-1 block text-sm text-slateish-300">Named under Basis only.</span>}
        </summary>
        <div className="mt-2 max-w-prose">
          {clause.pieces.length
            ? <>
              <p data-testid="letter-clause-text" className="max-h-96 overflow-y-auto whitespace-pre-wrap border-l-2 border-ink-500 pl-3 text-sm leading-6 text-slateish-100">{clause.pieces.map((p, i) => (p.used ? <mark key={i}>{p.t}</mark> : <span key={i}>{p.t}</span>))}</p>
              <p data-testid="letter-clause-end" className={`mt-2 text-sm ${clause.whole ? "text-slateish-300" : "text-warn-500"}`}>{clause.note}</p>
            </>
            : <div className="text-sm text-warn-500">The app could not lay out this clause: read it on its page.{clause.quotes[0] ? <> The letter quotes: <InlineQuote text={clause.quotes[0]} /></> : null}</div>}
          {clause.sentences.length > 1 && <>
            <p className="mt-3 text-sm text-slateish-300">The letter also rests on it here:</p>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slateish-300">{clause.sentences.slice(1).map((s) => <li key={s}>{plainWords(s)}</li>)}</ul>
            {clause.more_sentences > 0 && <p className="mt-1 text-sm text-slateish-300">And in {clause.more_sentences} more.</p>}
          </>}
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <PageLink source={{ name: clause.document, documentId: clause.document_id, page: clause.page, quote: clause.quotes[0] }}>Open page {clause.page}</PageLink>
            {onRemark && <Button size="sm" variant="secondary" disabled={busy} onClick={() => onRemark(MISSING(clause))}>Something is missing in the reply</Button>}
          </div>
        </div>
      </details>
    </li>
  );
}

/** `onRemark`: the page's own "Ask the AI to correct this reply", opened with these words; null when this reply cannot be corrected so. */
export function DecidingClauses({ queryId, draftId, busy, onRemark }: { queryId: string; draftId: string; busy: boolean; onRemark: ((words: string) => void) | null }) {
  const [found, setFound] = useState<LetterClauses | "failed" | null>(null);
  const [shown, setShown] = useState(0);
  useEffect(() => {
    let live = true;
    void letterClauses(queryId).then((r) => { if (live) setFound(r.ok ? r.data : "failed"); });
    return () => { live = false; };
  }, [queryId, draftId]);
  if (found === "failed") return <p data-testid="clauses-failed" className="mt-6 text-sm text-slateish-300">The clauses could not be laid out here. Open the sources below and read each to its end.</p>;
  if (!found || found.draft_id !== draftId || (!found.clauses.length && !found.closed)) return null;
  const many = Math.max(shown, found.first);
  return (
    <section data-testid="deciding-clauses" aria-label={CLAUSES_TITLE} className="mt-6 border-t border-ink-700 pt-4">
      <h4 className="text-base font-semibold text-slateish-100">{CLAUSES_TITLE}</h4>
      <p className="mt-1 max-w-prose text-sm text-slateish-300">{CLAUSES_WHY}</p>
      <ol className="mt-3">{found.clauses.slice(0, many).map((c, i) => <Clause key={`${draftId}-${i}`} clause={c} busy={busy} onRemark={onRemark} />)}</ol>
      <ShowMore shown={Math.min(many, found.clauses.length)} total={found.clauses.length} step={found.clauses.length} onMore={() => setShown(found.clauses.length)} testId="more-clauses" />
      {found.closed > 0 && <p className="mt-2 text-sm text-warn-500">{found.closed} source{found.closed === 1 ? "" : "s"} of this letter stand{found.closed === 1 ? "s" : ""} in papers that you may not open.</p>}
      <p className="mt-3 max-w-prose text-sm text-slateish-300">{CLAUSES_LIMIT}</p>
      {onRemark && <div className="mt-2"><Button size="sm" variant="secondary" disabled={busy} onClick={() => onRemark(LATER)}>I know a later paper on this</Button></div>}
    </section>
  );
}

/** THE SENTENCES THAT HOLD A REPLY FROM APPROVAL, one by one (23 Dec 2026: ten of ten replies were held, and the only way on was to type
 *  the letter again). Each stands beside its reason and its source; a reviewer who read it presses "I checked this" and its label goes, in a
 *  new version of the reply that says who checked it. A false quotation has no such button: it is corrected. Approving stays its own step. */
import type { HeldSentence, LetterEvidence } from "../api/technicalQueries";
import { Button } from "../components/kit/Kit";
import { plainWords } from "./technicalQueryReadable";
import { InlineQuote, StoredSource, pageWords } from "./TechnicalQuerySourceLinks";

export const HELD_TITLE = (n: number) => `${n} sentence${n === 1 ? "" : "s"} to check before you approve`;
export const CHECKED_IT = "I checked this";

type Source = LetterEvidence["sources"][number];

function whereItIs(source: Source): string {
  return [source.document, pageWords(source.page)].filter(Boolean).join(", ");
}

export function HeldSentences({ points, evidence, busy, onCheck }: {
  points: HeldSentence[]; evidence: LetterEvidence[]; busy: boolean; onCheck: (point: { n: number; sentence: string }) => void;
}) {
  if (!points.length) return null;
  const known = evidence.flatMap((e) => e.sources);
  return (
    <section data-testid="held-sentences" aria-label={HELD_TITLE(points.length)} className="mt-6 border-t border-ink-700 pt-4">
      <h4 className="text-base font-semibold text-slateish-100">{HELD_TITLE(points.length)}</h4>
      <p className="mt-1 text-sm text-slateish-300">Read each one beside its source. Press the button only when it is right.</p>
      <ol className="mt-3 max-w-prose list-decimal space-y-4 pl-5">
        {points.map((p) => {
          const sources = (p.sources ?? []).map((label) => known.find((s) => s.label === label && s.document)).filter((s): s is Source => Boolean(s));
          return (
            <li key={`${p.n}:${p.sentence}`} data-testid="held-sentence" className="text-base text-slateish-100">
              <p>{plainWords(p.sentence)}</p>
              <p className="mt-1 text-sm text-warn-500">{p.why}</p>
              {sources.map((s) => (
                <div key={s.label} className="mt-1 text-sm text-slateish-300">Source: <StoredSource source={s}>{whereItIs(s)}</StoredSource>{s.quote ? <> <InlineQuote text={s.quote} /></> : null}</div>
              ))}
              {p.can_check
                ? <div className="mt-2"><Button variant="secondary" size="sm" disabled={busy} onClick={() => onCheck({ n: p.n, sentence: p.sentence })}>{CHECKED_IT}</Button></div>
                : <p className="mt-1 text-sm text-slateish-300">Correct it with &ldquo;Edit the response&rdquo;, or have the reply written again.</p>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

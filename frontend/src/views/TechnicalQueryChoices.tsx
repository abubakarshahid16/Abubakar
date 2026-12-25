/** A DECISION THAT IS COMPANY'S OWN CHOICE (25 Dec 2026): the letter holds an open place, and both ready texts stand here with what speaks
 *  for each. A reviewer picks one; code puts it in the letter as it was written, in a new version. Approving stays its own step. */
import type { ReplyChoice } from "../api/technicalQueries";
import { Button } from "../components/kit/Kit";
import { SourceText } from "./TechnicalQuerySourceLinks";
import { plainWords } from "./technicalQueryReadable";

export const CHOICES_TITLE = (n: number) => (n === 1 ? "COMPANY decides one point: choose the text" : `COMPANY decides ${n} points: choose the texts`);

function Text({ side, text, reason, busy, onPick }: { side: "A" | "B"; text: ReplyChoice["a"]; reason: string; busy: boolean; onPick: (() => void) | null }) {
  const label = "text-xs font-semibold text-slateish-400";
  return (
    <div data-testid={`choice-${side}`} className="flex min-w-0 flex-col gap-3 rounded-lg border border-ink-600 p-4">
      <h5 className="text-base font-semibold text-slateish-100">Text {side}</h5>
      <p className="text-base text-slateish-100"><SourceText text={plainWords(text.evaluation)} /></p>
      <div><p className={label}>What the contractor does next</p>{text.instruction.length ? text.instruction.map((x) => <p key={x} className="text-base text-slateish-100"><SourceText text={plainWords(x)} /></p>) : <p className="text-base text-slateish-100">Nothing more for this point.</p>}</div>
      {text.papers.length ? <p className="text-sm text-slateish-300">It also rests on: {text.papers.join("; ")}</p> : null}
      {reason ? <div><p className={label}>What speaks for it</p><p className="text-sm text-slateish-300"><SourceText text={plainWords(reason)} /></p></div> : null}
      {onPick ? <div className="mt-auto pt-1"><Button variant="secondary" disabled={busy} onClick={onPick}>Use text {side}</Button></div> : null}
    </div>
  );
}

export function Choices({ choices, busy, onPick }: { choices: ReplyChoice[]; busy: boolean; onPick: ((pick: { n: number; side: "A" | "B"; question: string }) => void) | null }) {
  if (!choices.length) return null;
  return (
    <section data-testid="reply-choices" aria-label={CHOICES_TITLE(choices.length)} className="mt-6 border-t border-ink-700 pt-4">
      <h4 className="text-base font-semibold text-slateish-100">{CHOICES_TITLE(choices.length)}</h4>
      <p className="mt-1 text-sm text-slateish-300">The papers do not settle this. The text you choose goes into the reply. You approve the reply after that.</p>
      {choices.map((c) => (
        <div key={c.n} className="mt-4">
          <p className="max-w-prose text-base font-semibold text-slateish-100"><SourceText text={plainWords(c.question)} /></p>
          <div className="mt-3 grid gap-4 md:grid-cols-2">
            <Text side="A" text={c.a} reason={c.for_a} busy={busy} onPick={onPick ? () => onPick({ n: c.n, side: "A", question: c.question }) : null} />
            <Text side="B" text={c.b} reason={c.for_b} busy={busy} onPick={onPick ? () => onPick({ n: c.n, side: "B", question: c.question }) : null} />
          </div>
        </div>
      ))}
    </section>
  );
}

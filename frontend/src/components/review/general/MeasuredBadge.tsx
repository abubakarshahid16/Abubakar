/**
 * The measured score of a paper KIND, shown on the general review's page (order 14, piece G).
 *
 * The sentence comes from the server (`aim_review_measured.for_run`) and is drawn as written, under the fold. "below target" is marked
 * visibly (a word on a chip, so it never depends on colour alone); "not measured" is shown as a plain note, never as a score. A null
 * `measured` renders nothing. No number is made up here: nothing is computed on this side.
 *
 * Plain words (owner, 17 Dec 2026, "not world class"; the readability pass the same day): one headline, ONE line of score in everyday
 * words ("found 5 of 10 known mistakes (goal 9)"), the method under "How this is measured".
 */

export interface GeneralMeasured {
  kind_label: string;
  found: number | null;
  target: number;
  /** The target this score was measured against, when the server says it (owner, 30 Nov 2026: the target is 9; older scores were
   *  measured when it was 7). Absent on an older answer. */
  measured_against?: number | null;
  verdict: "at or above target" | "below target" | "not measured";
  sentence: string;
  /** The strict reader's wrong-comment share, only when both counts were recorded (the sentence already says it in words). */
  false_alarm?: { wrong: number; of: number; percent: number; target_percent: number; within_target: boolean; sentence: string } | null;
}

/** The kind's name in a sentence ("contract document" stays lower case inside "Quality of contract document reviews"). */
function kindWords(m: GeneralMeasured): string {
  const k = (m.kind_label ?? "").trim();
  return k ? `${k} reviews` : "reviews of this kind of paper";
}

/** The headline of the quality card: one short sentence that says where this kind of review stands. */
export function measuredHeadline(m: GeneralMeasured): string {
  if (m.verdict === "not measured" || m.found === null) return `Quality of ${kindWords(m)}: not checked on test copies yet.`;
  return m.verdict === "below target" ? `Quality of ${kindWords(m)}: below goal.` : `Quality of ${kindWords(m)}: meets the goal.`;
}

/** The score in plain words, from the fields themselves (never rounded up: 6.96 is said as 6.9, as the server does). Short sentences,
 *  every count with its denominator and what it counts (rule 4). The found figure is the server's mean per copy, so it says "on average"
 *  when there is more than one copy. The wrong share is the server's own per cent, beside its N of M, with "over" or "within" the limit
 *  from the server's `within_target` (never recomputed here). The M is the comments a strict reader judged on the TEST copies, not this
 *  paper's comments, and the line says so. */
export function plainMeasured(m: GeneralMeasured): string {
  if (m.verdict === "not measured" || m.found === null) return "No score yet.";
  const found = Math.floor(Math.round(m.found * 10 * 1e6) / 1e6) / 10;
  // a sample says its size (CLAUDE.md rule 4; F's gate): the count of copies the server's own sentence names
  const copies = m.sentence.match(/(\d+) planted test cop(?:y|ies)/);
  const one = copies?.[1] === "1";
  const on = copies ? `On ${copies[1]} test cop${one ? "y" : "ies"}` : "On test copies";
  const fa = m.false_alarm;
  const wrong = fa
    ? ` A strict reader checked ${fa.of} of its comments on ${one ? "that copy" : "those copies"}: ${fa.wrong} ${fa.wrong === 1 ? "was" : "were"} wrong, ${fa.percent}%, ${fa.within_target ? "within" : "over"} the ${fa.target_percent}% limit.`
    : "";
  return `${on} it found ${found} of 10 known mistakes${one ? "" : " per copy, on average"} (goal ${m.target}).${wrong}`;
}

/** Under the fold: the target the score was checked against, when that was an earlier one. The headline already judges against
 *  TODAY's goal, so an older score is never shown as meeting today's goal by silence. */
export function earlierTarget(m: GeneralMeasured): string | null {
  return m.measured_against != null && m.measured_against !== m.target ? `When it was checked, the goal was ${m.measured_against}. Today it is ${m.target}.` : null;
}

export function MeasuredBadge({ measured }: { measured: GeneralMeasured | null | undefined }) {
  if (!measured || !measured.sentence) return null; // null renders as nothing
  const below = measured.verdict === "below target";
  const tone = below ? "border-warn-500 text-slateish-200" : "border-ink-500 text-slateish-200";
  const earlier = earlierTarget(measured);
  return (
    <div
      role="note"
      data-testid="general-measured"
      data-verdict={measured.verdict}
      className={`space-y-1 rounded-[var(--radius-md)] border px-4 py-3 text-sm ${tone}`}
    >
      <p className="flex flex-wrap items-center gap-2">
        {below && (
          <strong data-testid="general-measured-below" className="rounded-full border border-warn-500 px-2 py-0.5 text-xs text-warn-500">
            Below goal
          </strong>
        )}
        <span data-testid="general-measured-headline" className="font-semibold text-slateish-100">{below ? measuredHeadline(measured).replace(/: below goal\.$/, "") : measuredHeadline(measured)}</span>{/* round 3: the chip already says "Below goal"; the line does not say it twice */}
      </p>
      {/* PLAIN WORDS FIRST: the score in one short line; the server's full sentence, with its date, version and round, under the fold.
          Nothing is dropped, and this note is never part of a comment. */}
      <p data-testid="general-measured-plain">{plainMeasured(measured)}</p>
      <details className="text-xs text-slateish-300"><summary className="cursor-pointer">How this is measured</summary>
        {earlier && <span data-testid="general-measured-earlier" className="mt-1 block">{earlier}</span>}        <span data-testid="general-measured-sentence" className="mt-1 block">{measured.sentence}</span>
      </details>
    </div>
  );
}

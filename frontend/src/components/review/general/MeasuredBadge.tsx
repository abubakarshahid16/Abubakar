/**
 * The measured score of a paper KIND, shown on the general review's page (order 14, piece G).
 *
 * The sentence comes from the server (`aim_review_measured.for_run`) and is drawn as written, under "Details". "below target" is marked
 * visibly (warning colour, a word, and an icon-free text label so it never depends on colour alone); "not measured" is shown as a plain
 * note, never as a score. A null `measured` renders nothing. No number is made up here: nothing is computed on this side.
 *
 * Plain words (owner, 17 Dec 2026, "not world class"): a one-line headline, then the score in short sentences; the rest under Details.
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

/** The kind's name with a capital first letter ("contract document" -> "Contract document"). */
function kindWords(m: GeneralMeasured): string {
  const k = (m.kind_label ?? "").trim();
  return k ? `${k.charAt(0).toUpperCase()}${k.slice(1)}` : "This kind of paper";
}

/** The headline of the quality card: one short sentence that says where this kind of review stands. */
export function measuredHeadline(m: GeneralMeasured): string {
  if (m.verdict === "not measured" || m.found === null) return `${kindWords(m)}: this kind of review has not been checked on test copies yet.`;
  return m.verdict === "below target"
    ? `${kindWords(m)}: this kind of review is below target.`
    : `${kindWords(m)}: this kind of review meets its target.`;
}

/** The score in plain words, from the fields themselves (never rounded up: 6.96 is said as 6.9, as the server does). Short sentences,
 *  every count with its denominator (rule 4). Owner, 17 Dec 2026: "On test copies it found 5 of 10 planted mistakes (target 9)." */
export function plainMeasured(m: GeneralMeasured): string {
  if (m.verdict === "not measured" || m.found === null) return "No score yet.";
  const found = Math.floor(Math.round(m.found * 10 * 1e6) / 1e6) / 10;
  // a sample says its size (CLAUDE.md rule 4; F's gate): the count of copies the server's own sentence names
  const copies = m.sentence.match(/(\d+) planted test cop(?:y|ies)/);
  const on = copies ? `On ${copies[1]} test cop${copies[1] === "1" ? "y" : "ies"}` : "On test copies";
  const fa = m.false_alarm;
  // the share is the server's own number, always beside its N of M (no percentage without a denominator)
  const wrong = fa ? ` ${fa.wrong} of its ${fa.of} comments ${fa.wrong === 1 ? "was" : "were"} wrong, ${fa.percent}% (limit ${fa.target_percent}%).` : "";
  return `${on} it found ${found} of 10 planted mistakes (target ${m.target}).${wrong}`;
}

/** Folded under "Details": the target the score was checked against, when that was an earlier one. The headline already judges against
 *  TODAY's target, so an older score is never shown as meeting today's target by silence. */
export function earlierTarget(m: GeneralMeasured): string | null {
  return m.measured_against != null && m.measured_against !== m.target ? `When it was checked, the target was ${m.measured_against}. Today it is ${m.target}.` : null;
}

export function MeasuredBadge({ measured }: { measured: GeneralMeasured | null | undefined }) {
  if (!measured || !measured.sentence) return null; // null renders as nothing
  const below = measured.verdict === "below target";
  const tone = below
    ? "border-warn-500 text-slateish-100"
    : "border-ink-500 text-slateish-200";
  const earlier = earlierTarget(measured);
  return (
    <div
      role="note"
      data-testid="general-measured"
      data-verdict={measured.verdict}
      className={`space-y-1 rounded-[var(--radius-md)] border p-3 text-sm ${tone}`}
    >
      <p className="flex flex-wrap items-center gap-2">
        {below && (
          <strong data-testid="general-measured-below" className="rounded-[var(--radius-sm)] border border-warn-500 px-2 py-0.5 text-xs uppercase text-warn-500">
            Below target
          </strong>
        )}
        <span data-testid="general-measured-headline" className="font-semibold">{measuredHeadline(measured)}</span>
      </p>
      {/* PLAIN WORDS FIRST: the score in short sentences; the server's full sentence, with its date, version and round, one click
          away under "Details". Nothing is dropped, and this note is never part of a comment. */}
      <p data-testid="general-measured-plain">{plainMeasured(measured)}</p>
      <details className="text-xs text-slateish-300"><summary className="cursor-pointer">Details</summary>
        {earlier && <span data-testid="general-measured-earlier" className="block">{earlier}</span>}
        <span data-testid="general-measured-sentence" className="block">{measured.sentence}</span>
      </details>
    </div>
  );
}

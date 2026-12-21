/**
 * The general review's results page (order 14, piece C; laid out as the owner's picture of 28 Nov 2026, round 1).
 *
 * Four tabs: Comments, To confirm, All points, How this review was made. The Comments tab carries ONE status box (the mark, the
 * verdict, what did not run, the team file) beside ONE sign-off box; the other tabs carry one short line, so their own content
 * starts at the top. On a signed review the sign-off warning is said ONCE, at the top of the page.
 *
 * Honest by construction: the mark "AI, to be checked" is on the header and on every row; the labels shown are the server's
 * `shown_label` (a Pass or Fail only where code compared a value, every other verdict says it is an AI opinion); the Download
 * button gives the team file and the server refuses it when the page, the database and the file rows differ, and this page says so.
 */
import { type ReactNode, useEffect, useState } from "react";

import { type GeneralLine, type GeneralReview, downloadGeneralSheet, generalReview } from "../../../api/generalReview";
import { OpenSheet } from "../../viewer/SheetViewer";
import { joinsSentence } from "./joined";
import { AskText, CommentCards } from "./CommentCards";
import { draftMark } from "./plainCard";
import { SignBar } from "./SignBar";
import { HowReviewMade } from "./HowReviewMade";
import { MeasuredBadge } from "./MeasuredBadge";
import { useViewLine } from "../sides";
import { Button, LinkButton, MoreMenu, Notice, ShowMore, StatusChip } from "../../kit/Kit";
import { formatDay } from "../../../format/when";
import { reviewChips } from "../../../format/reviewChips";

const MARK_FALLBACK = "AI, to be checked";
/** Points drawn at first on the "All points" tab, and added per press of "Show more". */
const POINTS_PAGE = 50;
type Tab = "comments" | "confirm" | "all" | "how";

function PageLink({ page, onViewPage }: { page: number | null; onViewPage: (page: number) => void }) {
  if (page == null) return null; // a null page renders as nothing, never "page 0"
  return (
    <LinkButton tone="action" onClick={() => onViewPage(page)}>
      page {page}
    </LinkButton>
  );
}

function Row({ line, mark, onViewPage }: { line: GeneralLine; mark: string; onViewPage: (page: number) => void }) {
  const view = useViewLine(onViewPage); // the side-by-side view where the page owns one
  // the same plain layout as a comment card (owner, 17 Dec 2026): a small header with the page and ONE type chip, what was checked,
  // the AI's words cut only at their own request sentence (never reworded), the paper's words, ONE mark, the rule under Details
  return (
    <li data-testid="general-row" className="space-y-2 rounded-[var(--radius-md)] border border-ink-600 bg-ink-850 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2 text-xs text-slateish-300">
        <span>Point {line.n}{line.page != null ? <> · <PageLink page={line.page} onViewPage={(page) => view(line, page)} /></> : null}</span>
        <span data-testid="row-type" className="ml-auto rounded-full border border-ink-500 px-2 py-0.5 text-slateish-200">{line.shown_label}</span>
      </div>
      <p data-testid="row-checked" className="text-slateish-300"><span className="text-slateish-400">Checked: </span><span className="font-semibold text-slateish-100">{line.field || line.item_id}</span></p>
      {line.comment && <AskText text={line.comment} testId="row-comment" />}
      {line.quote && (
        <p data-testid="row-paper-says" className="text-slateish-200">
          <span className="text-slateish-400">Paper says: </span>“{line.quote}”
          {line.quote_unverified && <span className="text-xs text-slateish-400"> Code could not find this quote on the page.</span>}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2 text-xs text-slateish-400">
        <span data-testid="row-mark" className="rounded-[var(--radius-sm)] border border-dashed border-ink-500 px-2 py-0.5">{draftMark(mark)}</span>
      </div>
      <details className="text-xs text-slateish-300"><summary className="cursor-pointer">Details</summary>
        <p data-testid="row-basis">{line.standard || line.clause ? `Rule: ${[line.standard, line.clause].filter(Boolean).join(", clause ")}` : "Basis: engineering knowledge, no held rule book."}</p>
      </details>
    </li>
  );
}

/** "Written by Claude (claude-opus-5-5)." in one line; the server's full sentence (each step and its AI, numbers and quotes by code)
 *  one click away under Details (owner, 17 Dec 2026). The names come from the run's own calls, never from a setting. */
type WrittenByAnswer = { sentence?: string | null; steps?: { step: string; words: string }[] | null } | null | undefined;
export function writtenByShort(w: WrittenByAnswer): string | null {
  if (!w?.sentence) return null;
  const names = [...new Set((w.steps ?? []).map((s) => s.words).filter((x) => x && x !== "code"))]
    .map((x) => x.replace(/ through the Claude (app|API)$/, ""));
  if (names.length > 0) return `Written by ${names.join(" and ")}.`;
  // an answer without the step list: the server sentence's own head ("Written by X.")
  const head = w.sentence.match(/^Written by .*?\.(?= Steps:|$)/);
  return head ? head[0] : null;
}

/** A model id in everyday words: "Claude (claude-opus-5-5)" -> "Claude Opus 5.5" (the same model, said the way the owner says it).
 *  Only that exact id pattern is renamed; any other engine's words are kept as the server wrote them. */
export function engineWords(words: string): string {
  return words.replace(/\bClaude \(claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)\)/gi,
    (_m, fam: string, major: string, minor: string) => `Claude ${fam.charAt(0).toUpperCase()}${fam.slice(1).toLowerCase()} ${major}.${minor}`);
}

/** READABILITY (owner, 17 Dec 2026: the "Written by" paragraph repeated one engine nine times). Each engine is said ONCE: the engine
 *  most AI steps used opens the line, and every OTHER engine is named on the same visible line with its steps (a step on the computer's
 *  own model is never silent). The fold lists every step name, grouped under its engine, and the steps done by code. */
type EngineGroup = { words: string; steps: string[] };
export function writtenBySummary(w: WrittenByAnswer): { line: string; groups: EngineGroup[]; codeSteps: string[] } | null {
  if (!w?.sentence) return null;
  const steps = w.steps ?? [];
  const codeSteps = steps.filter((s) => s.words === "code").map((s) => s.step);
  const groups: EngineGroup[] = [];
  for (const s of steps.filter((x) => x.words && x.words !== "code")) {
    const g = groups.find((x) => x.words === s.words);
    if (g) g.steps.push(s.step); else groups.push({ words: s.words, steps: [s.step] });
  }
  if (groups.length === 0) {
    const short = writtenByShort(w);
    return short ? { line: `${engineWords(short)} Numbers and quotes checked by code.`, groups, codeSteps } : null;
  }
  groups.sort((a, b) => b.steps.length - a.steps.length); // stable: equal counts keep the server's order
  const [main, ...others] = groups;
  const rest = others.map((g) => {
    const named = g.steps.join(", ");
    return ` ${named.charAt(0).toUpperCase()}${named.slice(1)}: ${engineWords(g.words)}.`;
  }).join("");
  return { line: `Written by ${engineWords(main.words)}.${rest} Numbers and quotes checked by code.`, groups, codeSteps };
}

function WrittenBy({ engine }: { engine: GeneralReview["engine"] }) {
  const sum = writtenBySummary(engine?.written_by);
  if (!sum) return null;
  return <span data-testid="general-written-by"><span data-testid="general-written-by-short">{sum.line}</span></span>;
}

/** A line that opens with a capital letter ("the AI on this computer" -> "The AI on this computer"). */
const capital = (x: string) => `${x.charAt(0).toUpperCase()}${x.slice(1)}`;

/** On the "How it was made" tab, under "Which AI did each step": every step by name, grouped under the engine that did it (each engine said once). */
function WrittenBySteps({ engine }: { engine: GeneralReview["engine"] }) {
  const w: WrittenByAnswer = engine?.written_by;
  const sum = writtenBySummary(w);
  if (!w?.sentence || !sum) return null;
  if (sum.groups.length === 0) return <p data-testid="general-written-by-sentence">{w.sentence}</p>;
  return (
    <ul data-testid="general-written-by-steps" className="list-disc space-y-1 pl-5">
      {sum.groups.map((g) => <li key={g.words}>{capital(engineWords(g.words))} ({g.steps.length} step{g.steps.length === 1 ? "" : "s"}): {g.steps.join(", ")}.</li>)}
      {sum.codeSteps.length > 0 && <li>Code: {sum.codeSteps.join(", ")}.</li>}
      <li>Numbers and quotes: checked by code.</li>
    </ul>
  );
}

/** The verdict line at the top (E5): how many comments still need the engineer's decision, or that they are all decided, or the
 *  sign-off. With no sign-off state (an older review): the comment count, still marked as the AI's opinion. */
/** A stop reason the server sends as a code, in words (H's review of the owner's file, R3: "aim_identify: local_too_long (...)" was
 *  shown raw). A code not known here points to where the details are. */
export function stopSentence(reason: string): string {
  if (/too_long|window/i.test(reason)) return "An earlier version of the AI on this computer could not read this long document in one go. Run the review again with Claude, or split the file.";
  // a reason already in words ("the spend limit was reached") is said as it is; only a code ("run_cap: ...") points to the details
  if (/\b[a-z]+_[a-z_]+\b/.test(reason)) return "The reason is under \u201cHow it was made\u201d.";
  const words = reason.trim().replace(/\.$/, "");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}.`;
}

/** The undecided count with its split kept (rule 4): "10 comments and 2 items to confirm", correct plurals; null when the server's
 *  list does not add up to its count (then the caller says "N items"). Shared by the verdict and the phone's sign-off bar. */
export function undecidedSplit(signoff: NonNullable<GeneralReview["signoff"]>): string | null {
  const todo = signoff.undecided_count;
  const confirm = (signoff.undecided ?? []).filter((u) => u.part === "confirmation").length;
  const comments = (signoff.undecided ?? []).filter((u) => u.part === "comment").length;
  if (comments + confirm !== todo) return null;
  return [comments ? `${comments} comment${comments === 1 ? "" : "s"}` : "", confirm ? `${confirm} item${confirm === 1 ? "" : "s"} to confirm` : ""]
    .filter(Boolean).join(" and ");
}

export function verdict(review: GeneralReview, signoff: GeneralReview["signoff"] | null): string {
  const n = review.counts.comments;
  if (signoff?.state === "signed") return `${n} comment${n === 1 ? "" : "s"} decided.`; // "Signed off" is the box's own label just above
  // R1 (H's one-real-file pass, 27 Nov 2026): a review that stopped early, or that has no points, is never "ready to sign off"
  // (the server refuses its sign-off too: `aim_review_signoff.sign`)
  if (review.status === "stopped") return "This review stopped early. There is nothing to sign off.";
  if (review.counts.points === 0) return "No points were reviewed. There is nothing to sign off.";
  if (signoff?.state === "changed") return signoff.no_contractor_copy ? "Changed after sign-off. Sign it again." : "Changed after sign-off. Sign it again to get the contractor copy.";
  if (signoff) {
    const todo = signoff.undecided_count;
    // EVERY COUNT SAYS WHAT IT COUNTS (rule 4; found on a practice copy, 30 Nov 2026: the line counted points to confirm as
    // comments, above a Comments tab with a smaller number). Same split as the sign-off box, from the server's own list.
    const confirm = (signoff.undecided ?? []).filter((u) => u.part === "confirmation").length;
    const comments = (signoff.undecided ?? []).filter((u) => u.part === "comment").length;
    if (todo > 0 && confirm > 0 && comments + confirm === todo) {
      const c = comments ? `${comments} comment${comments === 1 ? "" : "s"} and ` : "";
      return `${c}${confirm} item${confirm === 1 ? "" : "s"} to confirm need${todo === 1 ? "s" : ""} your decision.`; // items: one can cover several points
    }
    if (todo > 0) return `${todo} comment${todo === 1 ? "" : "s"} need${todo === 1 ? "s" : ""} your decision.`;
    return "All comments are decided. Ready to sign off.";
  }
  return `${n} comment${n === 1 ? "" : "s"} to check. ${review.counts.points} points reviewed.`;
}

/** True when this review can never be signed off as it is: it stopped early, or it has no points (R1). A review already signed keeps
 *  its sign-off bar (its state and the contractor copy). */
export function cannotSignOff(review: GeneralReview, signoff: GeneralReview["signoff"] | null): boolean {
  if (signoff?.state === "signed") return false;
  return review.status === "stopped" || review.counts.points === 0;
}

/** R2 (H's one-real-file pass, 27 Nov 2026): when the review on screen stopped, point to the paper's last COMPLETE review (newest
 *  first in the history), so an engineer is not left on an empty run while the real review sits as a History line. */
function LastCompleteReview({ review, onOpenRun }: { review: GeneralReview; onOpenRun?: (runId: string) => void }) {
  const [last, setLast] = useState<{ run_id: string; finished_at: string | null; points: number | null } | null>(null);
  useEffect(() => {
    let live = true;
    if (review.status !== "stopped") { setLast(null); return; }
    void generalReview.history(review.paper_document_id).then((r) => {
      if (!live || !r.ok) return;
      const done = r.data.runs.find((x) => x.run_id !== review.run_id && x.version === "general" && (x.status === "done" || x.status === "completed") && (x.points ?? 0) > 0);
      setLast(done ?? null);
    });
    return () => { live = false; };
  }, [review.paper_document_id, review.run_id, review.status]);
  if (review.status !== "stopped" || !last) return null;
  const day = formatDay(last.finished_at) || null; // the app's own "18 Nov 2026", never the browser's locale (H on #1981)
  return (
    <p data-testid="general-last-complete" className="text-sm text-slateish-100">
      The last complete review of this paper{day ? ` is from ${day}` : ""}{last.points != null ? ` (${last.points} points)` : ""}:{" "}
      {onOpenRun ? <LinkButton tone="action" onClick={() => onOpenRun(last.run_id)}>open it</LinkButton> : "it is listed under History"}.
    </p>
  );
}

export function GeneralResults({ review, howTab, onViewPage, onDownloaded, onReload, onOpenRun, isAdmin = false }: {
  /** Quality scores (how well this kind of paper scored on practice copies) are for administrators; they live on the Administration
   *  page's Quality section and are not drawn for anyone else (owner, 7 Dec 2026). */
  isAdmin?: boolean;
  review: GeneralReview; howTab: ReactNode; onViewPage: (page: number) => void; onDownloaded?: () => void;
  /** Read the whole review again (after "accept the rest": the cards then show the accepted comments). */
  onReload?: () => void | Promise<void>;
  /** Open another review of the same paper (the last complete one, when this one stopped). */
  onOpenRun?: (runId: string) => void;
}) {
  const mark = review.mark || MARK_FALLBACK;
  const [openTab, setTab] = useState<Tab>("comments");
  // a review with no count of points to confirm has no such tab: an open "To confirm" falls back to the comments, never a blank page
  const tab: Tab = openTab === "confirm" && review.counts.confirmations == null ? "comments" : openTab;
  const [pointsShown, setPointsShown] = useState(POINTS_PAGE);
  const [problem, setProblem] = useState<string | null>(null);
  // which file waits for the rough draft's OK: the team file or the client's comment sheet; null when none waits
  const [askRough, setAskRough] = useState<"team" | "crs" | null>(null);
  // the phone's sign-off bar hides while the sign-off box itself is on screen (round 3); a browser without the observer keeps the bar
  const [signBoxSeen, setSignBoxSeen] = useState(false);
  useEffect(() => {
    const box = document.getElementById("general-sign-off");
    if (!box || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver(([e]) => setSignBoxSeen(e.isIntersecting));
    io.observe(box);
    return () => io.disconnect();
  }, [openTab, review.run_id]);
  const [signoff, setSignoff] = useState(review.signoff ?? null);
  // a rough draft from the local model that no engineer has signed: its file is given only after an explicit OK (lead-5, 27 Nov 2026)
  const roughUnsigned = review.engine?.local === true && signoff?.state !== "signed";
  useEffect(() => { setSignoff(review.signoff ?? null); }, [review.signoff]);
  const c = review.completeness;
  /** Read the sign-off state again (a decision or "accept the rest" changed what is undecided, or the sign-off itself went stale). */
  async function refreshSignoff() {
    const r = await generalReview.get(review.paper_document_id, review.run_id);
    if (r.ok && r.data.signoff) setSignoff(r.data.signoff);
  }
  const signed = signoff?.state === "signed";
  // a paper the COMPANY issued: no contractor copy, so no sentence here speaks of one (the server's own sentence is in the sign-off box)
  const internal = !!signoff?.no_contractor_copy;
  const stepsOff = (review.steps_not_applied ?? []).length;
  const partsOff = (review.pages_not_read ?? []).length;
  // the tab numbers come from the SAME function as every list card of this review (`reviewChips`): the card and the page say one number
  const chips = reviewChips(review.counts);
  const tabs: { key: Tab; label: string }[] = [
    { key: "comments", label: `Comments (${chips.comments})` },
    ...(review.counts.confirmations != null && chips.toConfirm != null ? [{ key: "confirm" as const, label: `To confirm (${chips.toConfirm})` }] : []),
    { key: "all", label: `All points (${review.counts.points})` },
    { key: "how", label: "How it was made" },
  ];
  const plainRow = (l: GeneralLine) => <Row key={`p-${l.n}-${l.item_id}`} line={l} mark={mark} onViewPage={onViewPage} />;

  async function download(copy: "team" | "crs" = "team", roughOk = false) {
    setProblem(null);
    if (roughUnsigned && !roughOk) {
      setAskRough(copy);
      return;
    }
    setAskRough(null);
    const bad = await downloadGeneralSheet(review.paper_document_id, review.run_id, copy, roughOk);
    if (bad) setProblem(bad);
    else onDownloaded?.();
  }

  return (
    <div data-testid="general-results" className="space-y-4">
      {review.other_reviews_not_shown && (
        <p role="note" data-testid="other-reviews-not-shown" className="text-sm text-slateish-300">{review.other_reviews_not_shown}</p>
      )}
      {review.stop_words && (
        <div role="alert" data-testid="general-account-stop" className="rounded-[var(--radius-md)] border border-danger-500 p-3 text-sm text-danger-500">
          <strong>This review did not finish.</strong> {review.stop_words}
        </div>
      )}
      {/* SAID ONCE, at the top (owner, 28 Nov 2026): on a signed review a click on a decision button changes a signed sheet. Each
          button then carries only the short mark (*). */}
      {signed && (
        <div data-testid="general-signed-warning">
          <Notice tone="warn" title="This review is signed off. Changing a decision undoes the sign-off.">
            {internal ? "You then sign again. The buttons marked * do this."
              : "The contractor copy is held back and you sign again. The buttons marked * do this."}
            <span data-testid="general-decision-words" className="mt-1 block">{internal
              ? "Accept: the comment stands as written. Edit: it stands with your wording. Reject: it is left out, and you give a one-line reason."
              : "Accept: the comment goes to the contractor as written. Edit: it goes with your wording. Reject: it is left out, and you give a one-line reason."}</span>
          </Notice>
        </div>
      )}
      {/* ANSWER FIRST (owner's picture, 28 Nov 2026): ONE status box and ONE sign-off box, on the Comments tab only. The other tabs
          carry one short line, so their own content starts at the top. */}
      {tab === "comments" ? (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          {/* READABILITY round 3 (owner, 22 Dec 2026): the card is the verdict, ONE status line and ONE Download menu. What did not run
              or was not read is ONE warning row (one click to the details). Which AI did each step and the contractor counts in full
              are on the "How it was made" tab; the engines are still named on the status line (a local step is never silent). */}
          <div role="note" data-testid="general-mark" className="kit-card space-y-3">
            <StatusChip word={signed ? "Signed off" : mark} />
            <p data-testid="general-verdict" className="text-2xl font-semibold leading-snug text-slateish-100">{verdict(review, signoff)}</p>
            <p data-testid="general-status-line" className="kit-meta max-w-[70ch]">
              <span data-testid="general-draft-line" className="text-slateish-200">
                {internal ? (signed ? "Your team's full list. This paper has no contractor copy."
                  : "AI draft, to be checked by an engineer. Nothing is signed yet.")
                  : signed ? "Your team's full list. The contractor copy is in the sign-off box."
                  : "AI draft, to be checked by an engineer. Nothing is signed or sent yet."}
              </span>{" "}
              <WrittenBy engine={review.engine} />
            </p>
            {/* the server's run sentence (e.g. checklist items not judged) joins the ONE warning row, never a second status line */}
            {(stepsOff > 0 || partsOff > 0 || review.pages_without_points || review.status_line) && (
              <p data-testid="general-warning-row" className="kit-meta max-w-[70ch] !text-pill-review-fg">
                {review.status_line && <span data-testid="general-run-words">{review.status_line.charAt(0).toUpperCase() + review.status_line.slice(1)}. </span>}
                {stepsOff > 0 && <span data-testid="general-steps-pointer">{stepsOff} step{stepsOff === 1 ? "" : "s"} of the review did not run. </span>}
                {partsOff > 0 && <span data-testid="general-pages-pointer">{partsOff} part{partsOff === 1 ? "" : "s"} of this paper {partsOff === 1 ? "was" : "were"} not read. </span>}
                {review.pages_without_points && <span data-testid="general-pages-without-points">{review.pages_without_points.sentence} </span>}
                <LinkButton tone="inherit" onClick={() => setTab("how")}>{stepsOff > 0 ? "See why" : "See which"}</LinkButton>
              </p>
            )}
            {!internal && review.counts.issued && (
              <p data-testid="general-issued" className="kit-meta max-w-[70ch]">
                {review.counts.issued.rows} row{review.counts.issued.rows === 1 ? "" : "s"} for the contractor copy, after sign-off.{" "}
                <LinkButton tone="inherit" onClick={() => setTab("how")}>See the counts</LinkButton>
              </p>
            )}
            {/* three counts of 0: there is no file to give out, so no button that can only be refused (H on #1981) */}
            {!review.completeness?.nothing_to_compare && (
              <MoreMenu label="Download" testId="general-download-menu">
                <div className="flex flex-col items-stretch gap-2">
                  <Button variant="secondary" size="sm" onClick={() => void download()} data-testid="general-download">
                    Download team copy
                  </Button>
                  {/* "Open": the same file, shown in the app (owner, 17 Dec 2026) */}
                  <OpenSheet documentId={review.paper_document_id} runId={review.run_id} copy="team" title="CRS for your team" label="Open the team copy" testId="general-open" />
                  {/* the client's seven-column comment sheet; a paper the company issued has the team file only */}
                  {!internal && (
                    <Button variant="secondary" size="sm" onClick={() => void download("crs")} data-testid="general-crs">
                      {/* "team draft" until the server says the review is signed (its sign-off state), never by this page alone */}
                      {signed ? "Download client format" : "Download client format (team draft)"}
                    </Button>
                  )}
                  {!internal && (
                    <OpenSheet documentId={review.paper_document_id} runId={review.run_id} copy="crs" title="Client comment sheet" label="Open the client sheet" testId="general-crs-open" />
                  )}
                </div>
              </MoreMenu>
            )}
            {askRough && (
              <div data-testid="general-rough-confirm">
                <Notice tone="warn">
                  This is a rough draft written by the AI on this computer (earlier version). It is not scored as reliable. Check every comment before you use the file.
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button variant="secondary" size="sm" onClick={() => void download(askRough, true)} data-testid="general-rough-ok">I will check every comment. Download</Button>
                    <LinkButton tone="action" onClick={() => setAskRough(null)}>Cancel</LinkButton>
                  </div>
                </Notice>
              </div>
            )}
            {problem && <p role="alert" data-testid="general-download-problem" className="text-sm text-danger-500">{problem}</p>}
          </div>
          {signoff && !cannotSignOff(review, signoff) && <div id="general-sign-off"><SignBar countShownAbove review={review} signoff={signoff} onStatus={setSignoff} onChanged={() => { if (onReload) void onReload(); else void refreshSignoff(); }} /></div>}
        </div>
      ) : (
        <p data-testid="general-mark-short" className="flex flex-wrap items-center gap-2 text-sm text-slateish-200">
          <StatusChip word={signed ? "Signed off" : mark} />
          <span>{verdict(review, signoff)}</span>
        </p>
      )}
      {/* C's notes on #1981: the way to the last complete review comes FIRST, straight under the verdict */}
      <LastCompleteReview review={review} onOpenRun={onOpenRun} />
      {tab === "comments" && isAdmin && <MeasuredBadge measured={review.measured} />}{/* quality scores: administrators only (owner, 7 Dec 2026); everyone else sees none */}
      {review.status === "stopped" && (
        <p role="alert" data-testid="general-stopped" className="text-sm text-danger-500">
          This review stopped early.{review.stop_reason && !review.stop_words ? ` ${stopSentence(review.stop_reason)}` : ""}
          {review.counts.points > 0 ? " The points below are the ones it reached." : ""}
        </p>
      )}
      {!c.ok && (c.nothing_to_compare ? (
        // one fact, one red: the stop line above is the alarm; three counts of 0 are a quiet note, not a second red box
        <div data-testid="general-incomplete"><Notice tone="quiet">{c.sentence}</Notice></div>
      ) : (
        <div role="alert" data-testid="general-incomplete" className="rounded-[var(--radius-md)] border border-danger-500 p-3 text-sm text-danger-500">
          <p>{c.sentence ?? `The file is not complete: the page has ${c.page} points, the database ${c.database}, the file ${c.file_rows}.`}</p>
        </div>
      ))}

      {/* ONE row of tabs (readability pass, 17 Dec 2026): on a narrow screen the row scrolls sideways, every tab reachable, never cut off and never two rows */}
      <div className="relative">
      <div role="tablist" aria-label="Review" className="-mx-1 flex flex-nowrap gap-1 overflow-x-auto border-b border-ink-600 px-1 pr-8 sm:pr-1">
        {tabs.map(({ key, label }) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={`shrink-0 whitespace-nowrap px-3 py-2 text-sm sm:px-4 ${tab === key ? "border-b-2 border-signal-400 text-slateish-100" : "text-slateish-300 hover:text-slateish-100"}`}>
            {label}
          </button>
        ))}
      </div>
      <span aria-hidden="true" data-testid="tabs-fade" className="pointer-events-none absolute inset-y-0 right-0 w-10 sm:hidden"
        style={{ background: "linear-gradient(to left, var(--color-ink-900), transparent)" }} />
      </div>

      {/* the comments and the points to confirm stay in the page while another tab is open, so a decision just made is still shown */}
      <div className="space-y-3" hidden={tab !== "comments"}>
        <CommentCards review={review} mark={mark} signed={signed} onDecided={() => void refreshSignoff()} onViewPage={onViewPage} renderPlain={plainRow} />
        {(review.rejected_before ?? []).length > 0 && (
          <section data-testid="general-rejected-before" aria-label="Rejected before" className="space-y-1 rounded-[var(--radius-sm)] border border-ink-600 p-3">
            <h3 className="text-sm font-semibold text-slateish-200">Rejected before ({review.rejected_before!.length}), team only: not raised again, never sent</h3>
            <ul className="space-y-1 text-sm text-slateish-300">
              {review.rejected_before!.map((c) => (
                <li key={`rb-${c.n}`}><span className="text-slateish-100">{c.title ?? c.field}</span>: {c.rejected_before.note}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {review.counts.confirmations != null && (
        <div hidden={tab !== "confirm"}>
          <CommentCards part="confirmations" review={review} mark={mark} signed={signed} onDecided={() => void refreshSignoff()} onViewPage={onViewPage} renderPlain={plainRow} />
        </div>
      )}

      {tab === "all" && (
        <div className="space-y-3" data-testid="general-all">
          {review.points.length === 0 && <p className="text-sm text-slateish-300">This review has no points.</p>}
          <ul className="space-y-2">{review.points.slice(0, pointsShown).map((l) => <Row key={`${l.n}-${l.item_id}`} line={l} mark={mark} onViewPage={onViewPage} />)}</ul>
          <ShowMore testId="points-more" shown={Math.min(pointsShown, review.points.length)} total={review.points.length} step={POINTS_PAGE} onMore={() => setPointsShown((n) => n + POINTS_PAGE)} />
        </div>
      )}

      {tab === "how" && (
        <div data-testid="general-how" className="space-y-3 text-sm text-slateish-200">
          {review.engine?.written_by?.sentence && (
            <section data-testid="general-how-made" aria-label="Which AI did each step" className="kit-card space-y-2">
              <h3 className="font-semibold text-slateish-100">Which AI did each step</h3>
              <WrittenBySteps engine={review.engine} />
            </section>
          )}
          {((!internal && review.counts.issued) || (review.issue_joins && review.issue_joins.lines > 0)) && (
            <section data-testid="general-contractor-counts" aria-label="What goes to the contractor" className="kit-card space-y-2">
              <h3 className="font-semibold text-slateish-100">What goes to the contractor</h3>
              {!internal && review.counts.issued && <p data-testid="general-issued-sentence">{review.counts.issued.sentence}</p>}
              {review.issue_joins && review.issue_joins.lines > 0 && <p data-testid="general-joins" className="kit-meta">{joinsSentence(review.issue_joins)}</p>}
            </section>
          )}
          {/* S3: "See which" from the card's warning row must land on the pages themselves */}
          {review.pages_without_points && review.pages_without_points.pages.length > 0 && (
            <section data-testid="general-pages-without-points-list" aria-label="Pages with no points" className="kit-card space-y-1">
              <h3 className="font-semibold text-slateish-100">Pages with no points</h3>
              <p>{review.pages_without_points.sentence}</p>
              <p className="kit-meta">Page{review.pages_without_points.pages.length === 1 ? "" : "s"} {review.pages_without_points.pages.join(", ")}.</p>
            </section>
          )}
          <HowReviewMade review={review} onOpenTab={(t) => setTab(t)} />
          {howTab}
        </div>
      )}
      {/* SIGN OFF WITHIN REACH ON A PHONE (readability round 3): the sign-off box sits above a long list; a bar at the foot of the screen
          takes the engineer back to it. Wide screens show the box beside the summary, so no bar. */}
      {tab === "comments" && signoff && !signed && !signBoxSeen && !cannotSignOff(review, signoff) && (
        <div data-testid="sign-sticky" className="sticky bottom-0 z-10 -mx-1 flex flex-nowrap items-center justify-between gap-3 border-t border-ink-600 bg-ink-800 px-3 py-2 lg:hidden">
          <span data-testid="sign-sticky-count" className="kit-meta">
            {signoff.undecided_count > 0
              ? `${undecidedSplit(signoff) ?? `${signoff.undecided_count} item${signoff.undecided_count === 1 ? "" : "s"}`} still to decide`
              : "Ready to sign off"}
          </span>
          <Button variant="primary" size="sm" onClick={() => document.getElementById("general-sign-off")?.scrollIntoView({ behavior: "smooth", block: "start" })}>
            Go to sign off
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * v2.1 L2 / L3 / L9: one contractor document on the first page.
 *
 * File name, a plain status chip with counts, the newest activity date, and
 * two actions: "Open" (the latest review) and "New review" (a fresh one,
 * asking first when the latest is signed, coded, or nothing changed). A
 * failed review says why; a running one says its step and offers Cancel
 * (the existing `ReviewJobControl`). "All reviews of this file (N)" folds out
 * below.
 * An administrator-only action is not drawn for a non-administrator.
 */
import type { ReviewRunSummary } from "../../../../types/api";
import type { ReadyCounts } from "../../inbox/inboxState";
import { ReviewJobControl } from "../../panels/ReviewJobControl";
import { AiMark } from "../../agent/AiMark";
import { PastReviewsButton } from "../PastReviewsButton";
import { ReviewAgainButton } from "../ReviewAgainButton";
import { useStartFailure } from "../startFailures";
import { dayTimeWords, dayWords } from "./dateWords";
import { type ChipTone, type LandingRow, NO_ROLE_LINE, countsLine, hasFinishedReview, rowChip } from "./landingRows";
import { NEW_LOOK } from "../../../../look";
import { Button } from "../../../kit/Kit";
import { OpenSheet } from "../../../viewer/SheetViewer";
import { ReviewCountChips } from "../../../look/LookParts";

/** The row's chip in the shared kit's one shape and tone colours (F's gate, 27 Nov 2026: two chip shapes on one page). */
const TONE: Record<ChipTone, string> = {
  attention: "kit-chip kit-chip--check",
  ready: "kit-chip kit-chip--info",
  done: "kit-chip kit-chip--done",
  moving: "kit-chip kit-chip--info",
  failed: "kit-chip kit-chip--late",
  quiet: "kit-chip kit-chip--plain",
};

const isGeneral = (run: ReviewRunSummary | null) => (run as { method?: string } | null)?.method === "general";

export function StatusChip({ tone, text }: { tone: ChipTone; text: string }) {
  return (
    <span data-testid="status-chip" data-tone={tone} className={TONE[tone]}>
      {text}
    </span>
  );
}

export function LandingDocumentRow({ row, counts, allRuns, mayStart, onOpenRun, onOpenCrs, simple = false, onChanged, aiMark = false }: {
  row: LandingRow;
  /** The AI reviewer is on: mark the newest review when it has an AI review. */
  aiMark?: boolean;
  counts: ReadyCounts | null;
  /** The page's whole runs list (All reviews of this file and the "asks first" check
   *  read it; no extra request). */
  allRuns: ReviewRunSummary[];
  /** False for a non-administrator: no New review, no Cancel. */
  mayStart: boolean;
  onOpenRun: (runId: string) => void;
  /** v2.2: open the latest review straight on its CRS tab. Left out, no
   *  "Open CRS" button (the CRS tab). Offered only once the latest review has
   *  finished. Not "Preview CRS": that name belongs to the bar's read-only
   *  look at the contractor's copy (#1171 review, item 5). */
  onOpenCrs?: (runId: string) => void;
  /** v2.2 Simple view: the long "Found by the review" line is folded away. */
  simple?: boolean;
  /** Something changed (a review was cancelled): re-read the list. */
  onChanged: () => void;
}) {
  // G3: a paper never reviewed whose start failed says so, with the reason (kept even when the screen that pressed Start is gone).
  const failedStart = useStartFailure(row.documentId);
  const chip = row.state.kind === "not_reviewed" && failedStart
    ? { text: `Not reviewed: the start failed (${failedStart})`, tone: "failed" as const }
    : rowChip(row.state, row.latest, counts);
  const detail = simple || counts?.general ? "" : countsLine(row.state, counts);
  // The Simple view folds the long counts line away; a general review still says what it found, as a chip (like the AI review's), so a
  // reader of the default view can tell the new method's reviews from the earlier ones.
  const moving = row.state.kind === "queued" || row.state.kind === "running";

  // A reviewed file shows when its latest review STARTED (the run's own start, as the history says it); a file never reviewed
  // shows when it was added. The list is still ordered by the newest activity.
  const startedAt = dayTimeWords(row.latest?.created_at);
  const shownWhen = startedAt ? `Started ${startedAt}` : dayTimeWords(row.activityAt);
  return (
    <li className={NEW_LOOK ? "rounded-[var(--radius-md)] bg-ink-800 p-4 shadow-[var(--shadow-resting)]" : "rounded-[var(--radius-md)] border border-ink-700 bg-ink-850 p-4"} data-testid="landing-row">
      <div className="flex flex-wrap items-center gap-3">
        {/* the text keeps at least 20rem: on a narrow window the buttons drop under it instead of squeezing it (H's gate, 27 Nov 2026) */}
        <div className="min-w-0 flex-[1_1_20rem]">
          <p className="truncate font-semibold text-slateish-100">{row.filename}</p>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slateish-400">
            <StatusChip tone={chip.tone} text={chip.text} />
            {aiMark && !counts?.general && !counts?.aiLines && row.latest && row.latest.status === "completed" && <AiMark runId={row.latest.review_run_id}
              earlierRunIds={row.runs.filter((r) => r.review_run_id !== row.latest!.review_run_id && r.status === "completed").map((r) => r.review_run_id)} />}
            {row.state.kind === "ready" && counts?.general && <span data-testid="row-general-chip"><ReviewCountChips counts={counts.general} /></span>}
            {row.latest?.engine_words && <span data-testid="row-engine" className="kit-chip kit-chip--plain kit-chip--note">{row.latest.engine_words}</span>}
            {row.latest?.newer_note && <span data-testid="row-newer" className="kit-chip kit-chip--check kit-chip--note">{row.latest.newer_note}</span>}
            {row.latest?.last_signed_at && dayWords(row.latest.last_signed_at) && <span data-testid="row-last-signed">Last signed: {dayWords(row.latest.last_signed_at)}</span>}
            {detail && <span data-testid="row-counts">{detail}</span>}
            {row.alike && <span data-testid="row-alike">One of {row.alike} papers with this title{dayWords(row.addedAt) ? `, added ${dayWords(row.addedAt)}` : ""}</span>}
            {row.noRole && <span data-testid="row-no-role">{NO_ROLE_LINE}</span>}
            {shownWhen && <span data-testid="row-date">{shownWhen}</span>}
          </p>
        </div>
        {/* the row's buttons move as one group: all beside the text or all under it, never 2 + 1 (H's gate, 27 Nov 2026) */}
        <div className="flex flex-wrap items-center gap-2">
        {row.latest && (
          <Button variant="primary"
           
            onClick={() => onOpenRun(row.latest!.review_run_id)}
            aria-label={`Open the latest review of ${row.filename}`}
          >
            Open
          </Button>
        )}
        {/* a general review's comment sheet opens as the sheet itself; the older engine's lives on its own tab */}
        {onOpenCrs && hasFinishedReview(row) && isGeneral(row.latest) && (
          <OpenSheet documentId={row.documentId} runId={row.latest!.review_run_id} copy="team" title={`Comment sheet: ${row.filename}`} label="Open CRS" ariaLabel={`Open the CRS of ${row.filename}`} />
        )}
        {onOpenCrs && hasFinishedReview(row) && !isGeneral(row.latest) && (
          <Button variant="secondary"
           
            onClick={() => onOpenCrs(row.latest!.review_run_id)}
            aria-label={`Open the CRS of ${row.filename}`}
          >
            Open CRS
          </Button>
        )}
        {mayStart && !moving && (
          <ReviewAgainButton
            documentId={row.documentId}
            filename={row.filename}
            runs={allRuns}
            label="New review"
            ariaLabel={`New review of ${row.filename}`}
            primary={!row.latest}
            onStarted={onOpenRun}
          />
        )}
        </div>
      </div>
      {mayStart && moving && row.latest && <ReviewJobControl run={row.latest} onChanged={onChanged} />}
      {row.runs.length > 0 && (
        <div className="mt-2">
          <PastReviewsButton documentId={row.documentId} runs={allRuns} onOpenRun={onOpenRun} />
        </div>
      )}
    </li>
  );
}

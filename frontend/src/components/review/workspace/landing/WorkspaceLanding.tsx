/**
 * v2.1: the Submittals first page with the "Try new design" switch ON.
 * (Switch off, SubmittalsLandingView renders exactly as before and never
 * mounts this.)
 *
 *   +- New review ------------------------------------------------------+
 *   | Choose a document [find...] [grouped list] [Start review]      (L1)  |
 *   | or drop a contractor's file here                       (drop zone) |
 *   +--------------------------------------------------------------------+
 *   [Review all not reviewed (N of the contractor documents listed here)]
 *     (+ the cut-short note when the documents list is cut short)   (L7)
 *   [Search by file name]      [All reviews you may open (N)]  (L4, L5)
 *   "Found by the review" counts comment and Needs-you findings only ...
 *   - Pump datasheet rev B.pdf  [Review ready]
 *       Found by the review: 12 findings, 3 needing your judgement  date
 *                                            [Open] [New review]  (L2, L3)
 *     All reviews of this file (2)                                (W5)
 *
 * v2.2: a "Simple | Detailed" switch at the top right (shared with the
 * review page). Simple folds away the engineer extras (the long "Found by
 * the review" line; the flat "All reviews" list starts folded); Detailed
 * shows everything. A one-line help sits on top (Hide is remembered). A
 * finished review offers "Open CRS", which opens it on the CRS tab. The
 * chip never says how many are left to decide: no server sends that number.
 *
 * Every start from this page is watched (`watchRun`), so the "ready" notice
 * appears wherever the reader goes (L6). A non-administrator sees a plain
 * message in place of the New review card and no start or cancel buttons;
 * nothing is uploaded or started for them.
 */
import { useEffect, useMemo, useRef, useState } from "react";

import type { DocumentRecord, ReviewRunSummary } from "../../../../types/api";
import type { ReadyCounts } from "../../inbox/inboxState";
import type { WorkspaceTab } from "../contract";
import type { ReviewKind } from "../workspaceRoute";
import { NewReviewDropZone } from "../NewReviewDropZone";
import { useViewMode } from "../useViewMode";
import { ViewModeSwitch } from "../ViewModeSwitch";
import { AllReviewsList } from "./AllReviewsList";
import { LandingDocumentRow } from "./LandingDocumentRow";
import { useAgentSwitch } from "../../agent/useAgentSwitch";
import { StartReviewBar } from "./StartReviewBar";
import { startFailureOf } from "../startFailures";
import { allRunsOf, groupsOf, landingRowsOf, matchesName, rowsOf, type LandingGroupId, type LandingRow } from "./landingRows";
import { loadReadyCounts as defaultLoadReadyCounts } from "./readyCounts";
import { NEW_LOOK } from "../../../../look";
import { InfoTip } from "../../../look/LookParts";
import { Button, Fold, LinkButton, ShowMore } from "../../../kit/Kit";

/** Rows drawn at first, and added per press of "Show more" (H's audit #10). */
export const LANDING_PAGE = 20;

export const LANDING_HELP_TEXT =
  "To check a new file, pick it and press Start review. To finish one, press Open, decide each comment, then sign.";
export const LANDING_HELP_HIDDEN_KEY = "rag.workspace.landingHelpHidden";

function readHelpHidden(): boolean {
  try {
    return localStorage.getItem(LANDING_HELP_HIDDEN_KEY) === "1";
  } catch {
    return false;
  }
}

function writeHelpHidden(): void {
  try {
    localStorage.setItem(LANDING_HELP_HIDDEN_KEY, "1");
  } catch {
    /* storage unavailable: hidden for this page only */
  }
}
/** Rule 4: what the "Found by the review" line on the rows counts. Shown
 *  once near the list (not per row), only while a count line is on screen:
 *  Simple view folds the rows' count line, so the note folds with it; the
 *  "All reviews" list shows its counts in either view, so it keeps the note. */
export const LANDING_COUNTS_NOTE =
  "The counts show what each review still holds: its comments, and the points waiting for your decision. "
  + "Comments an engineer removed are not counted. The comment sheet groups some comments into one line.";
/** The one short line near the list; the full note is behind its info icon (owner, 7 Dec 2026: no count removed, only moved). */
export const LANDING_COUNTS_SHORT = "Counts show what each review still holds.";

/** The general review reviews one paper at a time; there is no review-everything button. */
export const REVIEW_EACH_LINE = "Each document is reviewed on its own with the Review button.";

export const NOT_ADMIN_LANDING_MESSAGE =
  "Only an administrator can start a review. You can open any review listed below.";

export function WorkspaceLanding({
  documents, runs, isAdmin, onOpenRun, onOpenRunTab, onReload,
  loadReadyCounts = defaultLoadReadyCounts, generalReviewOn = false, toSign, only: onlyAsked = null, documentsFailed = false, loading = false, documentsLoading = false,
}: {
  /** The reviews list has not arrived yet: the page frame is drawn at once and the list says it is loading. */
  loading?: boolean;
  /** Open on these papers: their newest review waits for a signature, by the server's own count. One press shows every paper again.
   *  undefined: not asked for; null: asked for and not known (still being read, or it failed): then every paper is listed. */
  toSign?: readonly string[] | null;
  /** Only what a contractor sent, or only the other papers with a review: the row of the Dashboard's board that was pressed. */
  only?: ReviewKind | null;
  /** The papers never reviewed are still being read: they join the list when they come. */
  documentsLoading?: boolean;
  documents: DocumentRecord[];
  runs: ReviewRunSummary[];
  submittalsTotal: number | null;
  /** The list of papers could not be read: which reviews are submittals is then not known, and every review is listed. */
  documentsFailed?: boolean;
  /** False: a non-administrator (no start, no upload, no cancel). Left out:
   *  not known yet; the server decides and refuses in plain words. */
  isAdmin?: boolean;
  onOpenRun: (runId: string) => void;
  /** v2.2: open a review straight on one tab (same navigation as Open).
   *  Left out, no "Open CRS" button is drawn. */
  onOpenRunTab?: (runId: string, tab: WorkspaceTab) => void;
  onReload: () => Promise<void> | void;
  /** Order 14 (G3): the general review is on. "Review all" runs Local only, which the general review refuses, so it is not drawn;
   *  one plain line says how papers are reviewed instead. Left out: the button, as before (the earlier engine). */
  generalReviewOn?: boolean;
  loadReadyCounts?: (runIds: string[]) => Promise<Record<string, ReadyCounts | null>>;
}) {
  const mayStart = isAdmin !== false;
  const { mode, setMode } = useViewMode();
  const simple = mode === "simple";
  const [helpHidden, setHelpHidden] = useState(readHelpHidden);
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [everyPaper, setEveryPaper] = useState(false);
  const unsigned = !!toSign && !everyPaper;
  const askedToSign = toSign !== undefined;
  const only = everyPaper || documentsFailed ? null : onlyAsked;
  /** Somebody came for a list: it stands first, the New review card after it (walk of 24 Dec 2026: the upload card hid the five asked for). */
  const listFirst = askedToSign || onlyAsked !== null;
  useEffect(() => setEveryPaper(false), [askedToSign, onlyAsked]); // Back to the address that asks for them shows them again
  const [limit, setLimit] = useState(LANDING_PAGE);
  const [limits, setLimits] = useState<Partial<Record<LandingGroupId, number>>>({});
  // a new search or the other list starts again from the first page
  useEffect(() => setLimit(LANDING_PAGE), [query, showAll, unsigned, only]);
  const [counts, setCounts] = useState<Record<string, ReadyCounts | null>>({});
  const asked = useRef(new Set<string>());
  // Simple view folds the flat "All reviews" list away (one press opens it).
  useEffect(() => {
    if (simple) setShowAll(false);
  }, [simple]);
  const onOpenCrs = onOpenRunTab ? (runId: string) => onOpenRunTab(runId, "crs") : undefined;

  const agentOn = useAgentSwitch() !== null;
  const rows = useMemo(() => landingRowsOf(documents, runs), [documents, runs]);
  const allItems = useMemo(() => allRunsOf(documents, runs), [documents, runs]);
  const ofKind = rowsOf(rows, only);
  const signRows = unsigned ? ofKind.filter((row) => toSign!.includes(row.documentId)) : ofKind;
  const listLoading = loading || ((rows.length === 0 || only !== null) && documentsLoading);
  const shownRows = signRows.filter((row) => matchesName(row.filename, query));
  const shownItems = allItems.filter((item) => matchesName(item.filename, query));
  // the page's own order: what the contractor sent, the other reviewed papers, the rest folded; a search looks through all of them at once
  const groups = NEW_LOOK && !query.trim() && only === null ? groupsOf(signRows, (id) => startFailureOf(id) !== null) : null;
  const limitOf = (id: LandingGroupId) => limits[id] ?? LANDING_PAGE;
  const pageRows = groups ? groups.flatMap((g) => g.rows.slice(0, limitOf(g.id))) : shownRows.slice(0, limit);
  const pageItems = shownItems.slice(0, limit);
  const notReviewed = rows.filter((row) => row.state.kind === "not_reviewed");
  const anyCountKnown = Object.values(counts).some((c) => c !== null);
  // The same rule as the count lines themselves: the rows show theirs only in
  // Detailed view (LandingDocumentRow `simple`); the flat list always does.
  const anyCountShown = anyCountKnown && (showAll || !simple);

  // Only the finished, unsigned runs on screen need counts; each id is asked once.
  const wanted = (showAll
    ? pageItems.map((i) => i.run).filter((r) => r.status === "completed" && !r.crs_issued_at)
    : pageRows.filter((r) => r.state.kind === "ready" && r.latest).map((r) => r.latest!)
  ).map((r) => r.review_run_id);
  const wantedKey = wanted.join(",");
  useEffect(() => {
    if (!wantedKey) return;
    const ids = wantedKey.split(",").filter((id) => !asked.current.has(id));
    if (ids.length === 0) return;
    for (const id of ids) asked.current.add(id);
    const nulls = () => Object.fromEntries(ids.map((id) => [id, null]));
    void loadReadyCounts(ids).then(
      (got) => setCounts((prev) => ({ ...prev, ...nulls(), ...pickOnly(got, ids) })),
      () => setCounts((prev) => ({ ...prev, ...nulls() })),
    );
  }, [loadReadyCounts, wantedKey]);

  const listOf = (some: readonly LandingRow[]) => (
    <ul className="space-y-2">
      {some.map((row) => (
        <LandingDocumentRow
          key={row.documentId}
          row={row}
          counts={row.latest ? counts[row.latest.review_run_id] ?? null : null}
          allRuns={runs}
          mayStart={mayStart}
          onOpenRun={onOpenRun}
          onOpenCrs={onOpenCrs}
          simple={simple}
          aiMark={agentOn}
          onChanged={() => void onReload()}
        />
      ))}
    </ul>
  );
  const groupBody = (id: LandingGroupId, all: LandingRow[]) => <>
    {listOf(all.slice(0, limitOf(id)))}
    <ShowMore testId={`landing-more-${id}`} shown={Math.min(limitOf(id), all.length)} total={all.length} step={LANDING_PAGE} onMore={() => setLimits((was) => ({ ...was, [id]: limitOf(id) + LANDING_PAGE }))} />
  </>;

  const newReview = (
    <section
      aria-labelledby="new-review-card-title"
      className="space-y-4 rounded-[var(--radius-md)] border border-ink-700 bg-ink-850 p-4"
      data-testid="new-review-card"
    >
      <h2 id="new-review-card-title" className="text-lg font-semibold text-slateish-100">New review</h2>
      {!mayStart ? (
        <p className="text-sm text-slateish-300" data-testid="not-admin-message">{NOT_ADMIN_LANDING_MESSAGE}</p>
      ) : (
        <>
          {/* the picker loads its own list and says so itself when that fails; this card says nothing about the older list below */}
          <StartReviewBar runs={runs} onStarted={onOpenRun} />
          <p className="text-xs font-semibold uppercase tracking-wide text-slateish-400">or</p>
          <NewReviewDropZone onStarted={onOpenRun} isAdmin={isAdmin} heading={null} />
        </>
      )}
    </section>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-end gap-3">
        {!helpHidden && (
          <p className="mr-auto flex flex-wrap items-center gap-2 text-sm text-slateish-300" data-testid="landing-help">
            <span>{LANDING_HELP_TEXT}</span>
            <Button variant="secondary" size="sm"
             
              onClick={() => { writeHelpHidden(); setHelpHidden(true); }}
              aria-label="Hide this help"
            >
              Hide
            </Button>
          </p>
        )}
        <ViewModeSwitch mode={mode} onMode={setMode} />
      </div>
      {listFirst ? null : newReview}

      {mayStart && notReviewed.length > 0 && generalReviewOn && !NEW_LOOK && (
        <p className="text-sm text-slateish-300" data-testid="review-each-line">{REVIEW_EACH_LINE}</p>
      )}

      <section aria-labelledby="landing-list-title" className="space-y-3 pb-20" data-testid="landing-list">
        <h2 id="landing-list-title" className="text-lg font-semibold text-slateish-100">
          {showAll ? "All reviews" : (unsigned || only) && !listLoading ? listTitle(only, unsigned, signRows.length) : NEW_LOOK && groups ? "Reviews" : "Your submittals"}
        </h2>
        {(unsigned || only) && !showAll && !listLoading && (
          <p className="text-sm text-slateish-300" data-testid="landing-unsigned">
            {unsigned && signRows.length > 0 ? "The newest review of each of these papers is finished and waits for an engineer's signature. " : null}<LinkButton tone="action" onClick={() => setEveryPaper(true)}>Show every paper</LinkButton>
          </p>
        )}
        {rows.length > 0 && !showAll && !unsigned && !only && (
          <p className="text-sm text-slateish-300" data-testid="landing-first-line">
            Open the newest review of a file, or start a new one. Older reviews stay folded under each file.
          </p>
        )}
        {listLoading ? (
          <div role="status" aria-busy="true" className="space-y-2" data-testid="landing-loading">
            <p className="text-sm text-slateish-300">Loading your reviews…</p>
            {[0, 1, 2].map((n) => <div key={n} className="h-16 animate-pulse rounded-[var(--radius-md)] bg-ink-800" aria-hidden="true" />)}
          </div>
        ) : rows.length === 0 ? (
          <div className="rounded-[var(--radius-md)] border border-dashed border-ink-600 bg-ink-850 p-6" data-testid="landing-empty">
            <p className="font-semibold text-slateish-100">No documents from contractors yet</p>
            <p className="mt-2 max-w-2xl text-sm text-slateish-300">
              {mayStart
                ? "Drop a contractor's PDF or Word file on the New review card above. The review starts by itself."
                : "Nothing has been reviewed yet. Ask an administrator to start a review."}
            </p>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search by file name"
                aria-label="Search by file name"
                className="min-w-[12rem] flex-1 rounded-[var(--radius-sm)] border border-ink-600 bg-ink-900 px-3 py-1.5 text-sm text-slateish-100"
              />
              <Button size="sm" aria-pressed={showAll} onClick={() => setShowAll((was) => !was)}>
                All reviews you may open ({allItems.length.toLocaleString("en-US")})
              </Button>
            </div>
            {anyCountShown && (
              <p className="text-xs text-slateish-400" data-testid="landing-counts-note">{LANDING_COUNTS_SHORT}<InfoTip label="What the counts show">{LANDING_COUNTS_NOTE}</InfoTip></p>
            )}
            {showAll ? (
              <><AllReviewsList items={pageItems} counts={counts} onOpenRun={onOpenRun} /><ShowMore testId="landing-more" shown={pageItems.length} total={shownItems.length} step={LANDING_PAGE} onMore={() => setLimit((n) => n + LANDING_PAGE)} /></>
            ) : shownRows.length === 0 ? (
              <p className="text-sm text-slateish-300" data-testid="landing-no-match">{!query.trim() ? (unsigned ? `No ${only === "submittal" ? "submittal review" : only === "review" ? "review of another paper" : "review"} waits for a signature.` : "None yet.") : "No file name matches what you typed."}</p>
            ) : groups ? (
              <div className="space-y-8">
                {groups.map((g) => {
                  const count = g.rows.length.toLocaleString("en-US");
                  if (g.id === "library") return g.rows.length === 0 ? null : (
                    <Fold key={g.id} testId="landing-library" title={`Papers in the library that nobody asked to review (the newest ${count})`}>{groupBody(g.id, g.rows)}</Fold>
                  );
                  if ((g.id === "reviewed" || unsigned) && g.rows.length === 0) return null;
                  if (g.id === "reviewed" && !unsigned) return ( // contract papers and trials are not what a contractor sent: folded, nothing removed
                    <Fold key={g.id} testId="landing-reviewed" title={`Reviews of other papers, not sent by a contractor for review (${count})`}>{groupBody(g.id, g.rows)}</Fold>
                  );
                  return (
                    <section key={g.id} aria-labelledby={`landing-${g.id}`} className="space-y-3" data-testid={`landing-${g.id}`}>
                      <h3 id={`landing-${g.id}`} className="font-semibold text-slateish-100">{g.id === "submittals" ? "Submittals from contractors" : "Other papers with a review"} ({count})</h3>
                      {g.rows.length > 0 ? groupBody(g.id, g.rows) : <p className="text-sm text-slateish-300">No contractor has sent a paper for review yet.</p>}
                    </section>
                  );
                })}
              </div>
            ) : listOf(pageRows)}
            {!showAll && !groups && <ShowMore testId="landing-more" shown={pageRows.length} total={shownRows.length} step={LANDING_PAGE} onMore={() => setLimit((n) => n + LANDING_PAGE)} />}
          </>
        )}
      </section>
      {listFirst ? newReview : null}
    </div>
  );
}

/** What the list holds, with its number: the same number as on the Dashboard. */
function listTitle(only: ReviewKind | null, unsigned: boolean, count: number): string {
  const what = only === "submittal" ? (unsigned ? "Submittal reviews" : "Submittals from contractors") : only === "review" ? (unsigned ? "Reviews of other papers" : "Other papers with a review") : "Reviews";
  return `${what}${unsigned ? " not signed off" : ""} (${count.toLocaleString("en-US")})`;
}

/** Only the asked ids, each a count or null (never undefined). */
function pickOnly(got: Record<string, ReadyCounts | null>, ids: string[]): Record<string, ReadyCounts | null> {
  return Object.fromEntries(ids.map((id) => [id, Object.prototype.hasOwnProperty.call(got, id) ? got[id] : null]));
}

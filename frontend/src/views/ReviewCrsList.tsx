/**
 * C.11 (owner correction, 6 Dec 2026): the "CRS & Reports" page opens with a REGISTER OF REVIEWS: one row per review run of a document
 * the reader may open, with the document, the date, the status (running, finished, failed, signed), the comment count, the point
 * count and a button for each CRS file that exists for that run (team copy, client sheet, contractor copy). A refused download shows the
 * server's own plain sentence on its row (the completeness refusal, "no client sheet: the COMPANY issued this paper"); a file that
 * cannot exist yet is not drawn as a button. The runs and their counts come from the one runs list (`GET /api/reviews/runs`), which
 * already holds only the runs of documents the reader may read; every count says whose documents it counts.
 *
 * Follow-up (reviewers' should-fixes): a find box (document name, file name or number, asked of the server), a refresh every 30 seconds
 * while a review is still going, "Show more" that copes with reviews started while the page is open, a rough draft's files ask for the
 * reader's word first, and the contractor copy is not drawn for a reader who may not download it.
 */
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import { reviews as reviewsApi } from "../api/client";
import { downloadGeneralSheetWithCode, type SheetCopy } from "../api/generalReview";
import { oldCrsDownloadOffered } from "../api/reviewPoints";
import { formatWhen } from "../format/when";
import { OpenSheet } from "../components/viewer/SheetViewer";
import { runStatusLabel } from "../components/review/reviewFormat";
import type { ReviewRunSummary } from "../types/api";
import { Button, Fold, MoreMenu, Notice, Row, SectionTitle, ShowMore, Small, Stack, StatusChip, Table, TextField } from "../components/kit/Kit";
import { Waiting } from "../components/kit/KitWaiting";

/** Runs fetched per page (#1131). */
export const RUNS_PAGE = 50;
/** The most one request may ask for (the server's own limit). */
const RUNS_MAX = 200;
/** Seconds between refreshes while a review on the page is still going. */
export const REFRESH_SECONDS = 30;

/** Owner order, 16 Nov 2026: what this list says while the older per-review files (no count line) are switched off. */
export const RUN_CRS_OFF_LINE =
  "Reviews made with the earlier method have no file here, because the server no longer offers it. The CRS of each document is on its review page.";

/** The one line that opens the list (owner, 17 Dec 2026). */
export const INTRO_LINE =
  "Each paper once, with its newest review that has a comment sheet (CRS). Open the team copy any time. The contractor copy appears once an engineer signs.";

/** Under this panel width the list is drawn as cards, so the download buttons stay in view without a sideways scroll. */
export const NARROW_PX = 900;

/** The server's own sentence for a rough draft (`ROUGH_DRAFT_CONFIRM`), shown before the file of an unsigned rough draft is given. */
export const ROUGH_DRAFT_WORDS =
  "This review is a rough draft by the AI on this computer (earlier version), not scored as reliable. Confirm that you will check every comment, then download it.";

/** A sentence without its closing full stop, so it can sit inside another sentence without a double stop. */
export const noStop = (text: string) => text.trim().replace(/[.\s]+$/, "");

type Counts = { comments?: number; points?: number; stopped?: boolean } | null;
const countsOf = (run: ReviewRunSummary): Counts => ((run as { general_counts?: unknown }).general_counts ?? null) as Counts;
const isGeneral = (run: ReviewRunSummary) => (run as { method?: string }).method === "general";
const signoffOf = (run: ReviewRunSummary) => (run as { general_signoff?: string }).general_signoff;

/** A general review made on the local model and not yet signed: its files are a rough draft, so they ask first (the server asks too). */
export const isRoughDraft = (run: ReviewRunSummary) =>
  isGeneral(run) && (run as { engine?: string | null }).engine === "local" && signoffOf(run) !== "signed";

/** The words under a review that stopped early: the stored reason, never an invented one. */
export function stoppedWords(run: ReviewRunSummary): string | null {
  const counts = countsOf(run) as { stopped?: boolean; comments?: number; stop_reason?: string | null } | null;
  if (!isGeneral(run) || !counts?.stopped) return null;
  const why = typeof counts.stop_reason === "string" ? noStop(counts.stop_reason) : "";
  if (!why) return "Stopped early, reason not recorded.";
  return `${counts.comments === 0 ? "Stopped before any comment was written" : "Stopped early"}: ${why}.`;
}

/** Group runs by document, keeping the order they came in (newest first): the first run of a document is its latest. */
export function groupByDocument(runs: ReviewRunSummary[]): Array<{ latest: ReviewRunSummary; earlier: ReviewRunSummary[] }> {
  const groups = new Map<string, ReviewRunSummary[]>();
  for (const run of runs) {
    const key = run.submittal_document_id ?? run.review_run_id;
    groups.set(key, [...(groups.get(key) ?? []), run]);
  }
  return [...groups.values()].map(([latest, ...earlier]) => ({ latest, earlier }));
}

const isGoing = (run: ReviewRunSummary) => run.status === "queued" || run.status === "running";

/** The review a paper's row shows: the newest that is still going or has a file, else simply the newest. A cancelled or failed try never
 *  hides the finished review under it (walk of 24 Dec 2026); `newer` are the tries after the one shown. */
export function shownOf(group: { latest: ReviewRunSummary; earlier: ReviewRunSummary[] }, olderOffered: boolean) {
  const all = [group.latest, ...group.earlier];
  const at = all.findIndex((run) => isGoing(run) || filesOf(run, olderOffered).length > 0);
  const place = Math.max(0, at);
  return { shown: all[place]!, newer: all.slice(0, place), others: all.filter((_, i) => i !== place), empty: at < 0 };
}

/** What became of the tries after the review shown, in one line. */
export function newerWords(newer: ReviewRunSummary[]): string | null {
  const last = newer[0];
  if (!last) return null;
  const what = last.status === "failed" ? "failed" : last.status === "cancelled" ? "was cancelled" : "has no file";
  const when = last.created_at ? ` of ${formatWhen(last.created_at)}` : "";
  return newer.length === 1 ? `A newer review${when} ${what}.` : `${newer.length} newer reviews have no file. The last one${when} ${what}.`;
}

/** True while the element is narrower than `limit` px. A browser without ResizeObserver is taken as wide. */
function useNarrow(ref: RefObject<HTMLElement | null>, limit: number): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const measure = () => setNarrow(el.getBoundingClientRect().width < limit);
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    measure();
    return () => watch.disconnect();
  }, [ref, limit]);
  return narrow;
}

/** The status word of a row, the same words as on the Dashboard and in the review ("Finished" read as done on 171 of 180 reviews nobody
 *  had signed: walk of 24 Dec 2026), in the four everyday states (plus the ones a run can also be in, said as they are). */
export function registerStatus(run: ReviewRunSummary): string {
  if (run.status === "failed") return "Failed";
  if (run.status === "queued") return runStatusLabel("queued");
  if (run.status === "running") return "Running";
  if (run.status !== "completed") return runStatusLabel(run.status);
  if (isGeneral(run)) {
    const state = signoffOf(run);
    const word = state === "signed" ? "Signed off" : state === "changed" ? "Changed since sign-off" : "Not signed off yet";
    return countsOf(run)?.stopped ? `${word} (stopped early)` : word;
  }
  if (run.crs_issued_at) return "Signed off";
  return run.engineer_final_code ? "Final code recorded, not signed" : "Not signed off yet"; // the review page's own words
}

const CLIENT_LABEL = "Client format (team draft)";

/** Which files a run has, by the facts the list carries: a finished general review has its team copy and client sheet, and its
 *  contractor copy only once signed; a finished earlier review has its one internal copy (while the server offers it). */
export function filesOf(run: ReviewRunSummary, olderOffered: boolean): Array<{ copy: SheetCopy | "older"; label: string }> {
  if (run.status !== "completed" && !(isGeneral(run) && countsOf(run) !== null)) return [];
  if (isGeneral(run)) {
    const files: Array<{ copy: SheetCopy; label: string }> = [{ copy: "team", label: "Team copy" }, { copy: "crs", label: CLIENT_LABEL }];
    if (signoffOf(run) === "signed") files.push({ copy: "contractor", label: "Contractor copy" });
    return files;
  }
  return olderOffered ? [{ copy: "older", label: "Team copy" }] : [];
}

/** The server's sentence when a paper has no client comment sheet (its own words, said on the button instead of in a dead-end viewer). */
const NO_CLIENT_SHEET = /^No client comment sheet/i;
/** Each "Open" says which file it opens (two buttons named just "Open" in one row told a manager nothing). */
const OPEN_WORDS: Record<string, string> = { team: "Open team copy", crs: "Open client format", contractor: "Open contractor copy" };

const SAVE_WORDS: Record<SheetCopy | "older", string> = { team: "Save team copy", crs: "Save client format", contractor: "Save contractor copy", older: "Save team copy" };

function noFileWords(run: ReviewRunSummary, olderOffered: boolean): string {
  if (run.status === "failed") return "No file: this review failed.";
  if (run.status === "queued" || run.status === "running") return "No file yet: the review is still going.";
  if (run.status === "cancelled") return "No file: this review was cancelled.";
  return olderOffered || isGeneral(run) ? "No file." : "No file offered for this older review.";
}

/** While older reviews are still to be loaded, nobody knows yet whether one of them has a file: the title says what it is counted over. */
const emptyTitle = (n: number, moreToLoad: boolean) =>
  `${n === 1 ? "1 paper has" : `${n} papers have`} no review with a file${moreToLoad ? " among the reviews loaded so far" : ""}`;

export function ReviewCrsList({ isAdmin }: {
  /** False: the reader may not download a contractor copy (the server's rule is the administrator capability), so no such button is
   *  drawn. Left out: not known, so the button is drawn and the server decides. */
  isAdmin?: boolean;
}) {
  const [runs, setRuns] = useState<ReviewRunSummary[] | null>(null);
  // The server's count of every run the caller may read: the list says how many it shows of how many, never a page passed off as the whole.
  const [total, setTotal] = useState<number | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [olderOffered, setOlderOffered] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  // a refused or failed download is said on its own row
  const [refused, setRefused] = useState<Record<string, string>>({});
  // a review whose paper the COMPANY issued has no client sheet: the server says so on the first try, and the button then says it
  const [noClient, setNoClient] = useState<Record<string, string>>({});
  // a rough draft asks for the reader's word before its file is given: the row that is asking, and for which file
  const [asking, setAsking] = useState<{ id: string; copy: SheetCopy } | null>(null);
  const [query, setQuery] = useState("");
  const box = useRef<HTMLElement | null>(null);
  const narrow = useNarrow(box, NARROW_PX);
  const asked = useRef(query);
  asked.current = query;
  // counts the lists a refresh or a new search has put on the page, so a slower "Show more" can tell a newer list landed meanwhile
  const landed = useRef(0);

  const load = useCallback(async (words: string, keep = 0) => {
    setError(null);
    // as many rows as were on screen (at least a page), so a refresh never drops rows the reader had opened
    const want = Math.max(keep, RUNS_PAGE);
    const [offered, first] = await Promise.all([
      oldCrsDownloadOffered(),
      reviewsApi.reviewRunsPage(0, Math.min(want, RUNS_MAX), words),
    ]);
    let res = first;
    // The server answers at most RUNS_MAX rows a request, so a longer list is read in pages: the refresh never drops rows the reader opened.
    if (res.ok) {
      let rows = res.data.runs;
      let total = res.data.total;
      while (want > RUNS_MAX && rows.length < want && rows.length < total) {
        const next = await reviewsApi.reviewRunsPage(rows.length, Math.min(want - rows.length, RUNS_MAX), words);
        if (!next.ok) { res = next; break; }
        if (next.data.runs.length === 0) break;
        const seen = new Set(rows.map((r) => r.review_run_id));
        rows = [...rows, ...next.data.runs.filter((r) => !seen.has(r.review_run_id))];
        total = next.data.total;
      }
      if (res.ok) res = { ...res, data: { ...res.data, runs: rows, total } };
    }
    if (asked.current !== words) return; // the reader typed something else meanwhile
    landed.current += 1;
    setOlderOffered(offered);
    if (res.ok) {
      setRuns(res.data.runs);
      setTotal(res.data.total);
    } else setError(res.error.message);
  }, []);
  // on arrival, and once the reader has stopped typing
  useEffect(() => {
    const timer = window.setTimeout(() => void load(query), query === "" ? 0 : 300);
    return () => window.clearTimeout(timer);
  }, [load, query]);

  // reviews still going refresh themselves, and a review started while the page is open appears at the top
  const going = (runs ?? []).some((r) => r.status === "queued" || r.status === "running");
  const shownCount = runs?.length ?? 0;
  const countRef = useRef(shownCount);
  countRef.current = shownCount;
  useEffect(() => {
    if (!going) return undefined;
    const timer = window.setInterval(() => void load(asked.current, countRef.current), REFRESH_SECONDS * 1000);
    return () => window.clearInterval(timer);
  }, [going, load]);

  async function showMore() {
    if (runs === null) return;
    const words = query;
    // one request never asks for more than the server allows (a long change in the list is read from the overlap, never skipped)
    const clamp = (n: number) => Math.min(Math.max(n, 1), RUNS_MAX);
    const landedAtStart = landed.current;
    setMore(true);
    let res = await reviewsApi.reviewRunsPage(runs.length, RUNS_PAGE, words);
    // The list moved while it was open. Runs deleted move the rest up, so reading on from runs.length would skip as many rows: start
    // that many rows earlier. Runs started since move the rest down, so the page would repeat rows already shown: read that many more.
    // The overlap is dropped below.
    if (res.ok && total !== null && res.data.total !== total) {
      const changed = res.data.total - total;
      res = changed < 0
        ? await reviewsApi.reviewRunsPage(Math.max(0, runs.length + changed), clamp(RUNS_PAGE - changed), words)
        : await reviewsApi.reviewRunsPage(runs.length, clamp(RUNS_PAGE + changed), words);
    }
    setMore(false);
    // The reader typed something else while this page loaded: its rows belong to the old search and must not replace the new one.
    if (asked.current !== words) return;
    if (!res.ok) {
      setError(res.error.message);
      return;
    }
    // appended to the list as it stands NOW: a refresh that landed while this page loaded is not overwritten
    const added = res.data.runs;
    setRuns((now) => {
      const base = now ?? runs;
      const seen = new Set(base.map((r) => r.review_run_id));
      return [...base, ...added.filter((r) => !seen.has(r.review_run_id))];
    });
    // the count is kept from the newer list when a refresh landed while this page loaded (as the rows are: it is not overwritten)
    if (landed.current === landedAtStart) setTotal(res.data.total);
  }

  async function download(run: ReviewRunSummary, copy: SheetCopy | "older", roughDraftOk = false) {
    setBusy(`${run.review_run_id}:${copy}`);
    setAsking(null);
    setRefused((r) => ({ ...r, [run.review_run_id]: "" }));
    let message: string | null;
    let code: string | null = null;
    if (copy === "older") {
      const result = await reviewsApi.exportCrs(run.review_run_id, "internal");
      if (result.ok) {
        const url = URL.createObjectURL(result.data.blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = result.data.filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 0);
        message = null;
      } else message = result.error.message;
    } else {
      ({ message, code } = await downloadGeneralSheetWithCode(run.submittal_document_id, run.review_run_id, copy, roughDraftOk));
    }
    setBusy(null);
    // The server asks for the reader's word (409 confirm_required) although this page did not ask first (the run's engine was not known
    // here): show the confirm step, never a dead-end refusal.
    if (message && !roughDraftOk && copy !== "older" && code === "confirm_required") {
      setAsking({ id: run.review_run_id, copy });
      return;
    }
    if (message && copy === "crs" && NO_CLIENT_SHEET.test(message)) setNoClient((r) => ({ ...r, [run.review_run_id]: message }));
    else if (message) setRefused((r) => ({ ...r, [run.review_run_id]: `${noStop(message)}. Nothing has been saved.` }));
  }

  /** A button press: the file of an unsigned rough draft asks for the reader's word first; every other file is asked for at once. */
  function press(run: ReviewRunSummary, copy: SheetCopy | "older") {
    if (copy !== "older" && copy !== "contractor" && isRoughDraft(run)) {
      setAsking({ id: run.review_run_id, copy });
      return;
    }
    void download(run, copy);
  }

  const nameOf = (run: ReviewRunSummary) => run.submittal_filename ?? run.submittal_document_id;
  const pointsOf = (run: ReviewRunSummary) => (isGeneral(run) ? countsOf(run)?.points : run.findings_total);
  const commentsOf = (run: ReviewRunSummary) => countsOf(run)?.comments;
  const num = (n: unknown) => (typeof n === "number" ? n.toLocaleString("en-US") : "");
  const countsLine = (run: ReviewRunSummary) => {
    const c = commentsOf(run);
    const p = pointsOf(run);
    return [
      typeof c === "number" ? `${num(c)} comment${c === 1 ? "" : "s"}` : "",
      typeof p === "number" ? `${num(p)} point${p === 1 ? "" : "s"}` : "",
    ].filter(Boolean).join(" · ");
  };

  const saver = (run: ReviewRunSummary, copy: SheetCopy | "older") => (
    <Button size="sm" disabled={busy !== null} aria-label={`${SAVE_WORDS[copy]} of ${nameOf(run)}`} onClick={() => press(run, copy)}>{SAVE_WORDS[copy]}</Button>
  );
  /** "Open": the same file, shown in the app (owner, 17 Dec 2026); the older engine's file has no viewer. */
  const opener = (run: ReviewRunSummary, copy: SheetCopy, label: string) => (
    <OpenSheet documentId={run.submittal_document_id} runId={run.review_run_id} copy={copy} title={`${label}: ${nameOf(run)}`}
      label={OPEN_WORDS[copy] ?? "Open"} ariaLabel={`Open ${label} of ${nameOf(run)}`} disabled={busy !== null}
      onRefused={copy === "crs" ? (m) => { if (NO_CLIENT_SHEET.test(m)) setNoClient((r) => ({ ...r, [run.review_run_id]: m })); } : undefined} />
  );

  /** The buttons of one review: open the team copy; the rest under one menu; with the rough-draft question, the refusal sentence and the stopped-early words. */
  const files = (run: ReviewRunSummary) => {
    const list = filesOf(run, olderOffered).filter((f) => f.copy !== "contractor" || isAdmin !== false);
    const name = nameOf(run);
    const stopped = stoppedWords(run);
    return (
      <Stack gap={2}>
        {list.length > 0 ? (
          <Row gap={2}>
            {list.some((f) => f.copy === "team") ? opener(run, "team", "Team copy") : null}
            {list.some((f) => f.copy === "contractor") ? opener(run, "contractor", "Contractor copy") : null}
            {list.some((f) => f.copy === "older") ? saver(run, "older") : null}
            {list.some((f) => f.copy === "crs") ? (
              <MoreMenu label="More copies">
                {list.some((f) => f.copy === "contractor") ? saver(run, "contractor") : null}
                {saver(run, "team")}
                {noClient[run.review_run_id] ? (
                  <>
                    <Button size="sm" disabled aria-label={`Client format of ${name}: not issued`} title={noClient[run.review_run_id]}>Client format: not issued</Button>
                    <Small>{noClient[run.review_run_id].replace(/^No client comment sheet:\s*/, "").replace(/\s*Download the team file\.?$/, "")}</Small>
                  </>
                ) : <>{opener(run, "crs", CLIENT_LABEL)}{saver(run, "crs")}</>}
              </MoreMenu>
            ) : null}
          </Row>
        ) : <Small>{noFileWords(run, olderOffered)}</Small>}
        {stopped ? <span data-testid="crs-stopped" className="kit-small">{stopped}</span> : null}
        {asking?.id === run.review_run_id && (
          <Stack gap={2}>
            <Small>{ROUGH_DRAFT_WORDS}</Small>
            <Row gap={2}>
              <Button size="sm" variant="primary" onClick={() => void download(run, asking.copy, true)}>Confirm and download</Button>
              <Button size="sm" onClick={() => setAsking(null)}>Cancel</Button>
            </Row>
          </Stack>
        )}
        {refused[run.review_run_id] ? <p role="alert" className="kit-small">{refused[run.review_run_id]}</p> : null}
      </Stack>
    );
  };

  /** The other reviews of the same document, folded under the one shown. */
  const earlierFold = (earlier: ReviewRunSummary[]) => earlier.length === 0 ? null : (
    <details className="kit-fold" data-testid="crs-earlier">
      <summary className="kit-fold__title">Other reviews of this paper ({earlier.length})</summary>
      <ul className="crs-earlier">
        {earlier.map((run) => (
          <li key={run.review_run_id} data-testid="crs-earlier-run">
            <Row gap={2}>
              <span className="kit-small">{run.created_at ? formatWhen(run.created_at) : ""}</span>
              <StatusChip word={registerStatus(run)} />
              <span className="kit-small">{countsLine(run)}</span>
            </Row>
            {files(run)}
          </li>
        ))}
      </ul>
    </details>
  );

  const papers = groupByDocument(runs ?? []).map((g) => shownOf(g, olderOffered));
  const groups = papers.filter((g) => !g.empty), empty = papers.filter((g) => g.empty);
  const searching = query.trim() !== "";
  return (
    <section aria-label="Register of reviews" ref={box}>
      <Stack gap={3}>
        <SectionTitle>Reviews and their CRS files</SectionTitle>
        <Small>{INTRO_LINE}</Small>
        {!olderOffered && <Small>{RUN_CRS_OFF_LINE}</Small>}
        <TextField id="register-find" label="Find a review" hint="Type part of a document's name, file name or number" type="search"
          value={query} onChange={(e) => setQuery(e.target.value)} />
        {error !== null && <p role="alert" className="kit-small">{noStop(error)}. <Button size="sm" onClick={() => void load(query, shownCount)}>Try again</Button></p>}
        {runs === null && error === null && <Waiting label="Loading your reviews" />}
        {runs !== null && runs.length === 0 && <Notice tone="quiet">{searching ? "No review matches those words." : "No reviews on documents you can read yet."}</Notice>}
        {groups.length > 0 && narrow && (
          <ul className="crs-cards" aria-label="Reviews, newest first, with their CRS files">
            {groups.map(({ shown: latest, newer, others }) => (
              <li key={latest.review_run_id} className="kit-card crs-card" data-testid="crs-card">
                <span className="crs-name" title={nameOf(latest)}>{nameOf(latest)}</span>
                <Row gap={2}>
                  <span className="kit-small">{latest.created_at ? formatWhen(latest.created_at) : ""}</span>
                  <StatusChip word={registerStatus(latest)} />
                </Row>
                {countsLine(latest) ? <span className="kit-small">{countsLine(latest)}</span> : null}
                {files(latest)}
                {newer.length > 0 ? <Small>{newerWords(newer)}</Small> : null}
                {earlierFold(others)}
              </li>
            ))}
          </ul>
        )}
        {groups.length > 0 && !narrow && (
          <Table caption="Reviews, newest first, with their CRS files" scroll
            columns={["Document", "CRS files", "Date", "Status", "Comments", "Points"]} numeric={["Comments", "Points"]}
            rows={groups.map(({ shown: latest, newer, others }) => ({
              key: latest.review_run_id,
              cells: [
                <span key="n" className="crs-name" title={nameOf(latest)}>{nameOf(latest)}</span>,
                <Stack key="f" gap={2}>{files(latest)}{newer.length > 0 ? <Small>{newerWords(newer)}</Small> : null}{earlierFold(others)}</Stack>,
                latest.created_at ? <span key="d" className="crs-date" title={formatWhen(latest.created_at)}>{formatWhen(latest.created_at).split(",")[0]}</span> : "",
                <StatusChip key="s" word={registerStatus(latest)} />,
                num(commentsOf(latest)),
                num(pointsOf(latest)),
              ],
            }))} />
        )}
        {empty.length > 0 ? (
          <Fold testId="crs-empty" title={emptyTitle(empty.length, total !== null && (runs?.length ?? 0) < total)}>
            <Stack gap={3}>
              {empty.map(({ shown, others }) => (
                <Stack key={shown.review_run_id} gap={2}>
                  <span className="crs-name" title={nameOf(shown)}>{nameOf(shown)}</span>
                  <Small>{[shown.created_at ? formatWhen(shown.created_at) : "", noFileWords(shown, olderOffered)].filter(Boolean).join(". ")}</Small>
                  {earlierFold(others)}
                </Stack>
              ))}
            </Stack>
          </Fold>
        ) : null}
        {runs !== null && runs.length > 0 && total !== null && (
          <Stack gap={2}>
            <span data-testid="crs-runs-count" className="kit-small">
              {total.toLocaleString("en-US")} review{total === 1 ? "" : "s"} {searching ? "match, among those " : ""}on documents you may open
            </span>
            {more ? <Small>Loading…</Small> : <ShowMore shown={runs.length} total={total} step={RUNS_PAGE} onMore={() => void showMore()} />}
          </Stack>
        )}
      </Stack>
    </section>
  );
}

/**
 * C.11 (owner correction, 6 Dec 2026): the "CRS & Reports" page opens with a REGISTER OF REVIEWS: one row per review run of a document
 * the reader may open, with the document, the date, the status (running, finished, failed, signed), the comment count, the point
 * count and a button for each CRS file that exists for that run (team copy, client sheet, contractor copy). A refused download shows the
 * server's own plain sentence on its row (the completeness refusal, "no client sheet: the COMPANY issued this paper"); a file that
 * cannot exist yet is not drawn as a button. The runs and their counts come from the one runs list (`GET /api/reviews/runs`), which
 * already holds only the runs of documents the reader may read; every count says whose documents it counts.
 */
import { useCallback, useEffect, useState } from "react";

import { reviews as reviewsApi } from "../api/client";
import { downloadGeneralSheet, type SheetCopy } from "../api/generalReview";
import { oldCrsDownloadOffered } from "../api/reviewPoints";
import { formatWhen } from "../format/when";
import { runStatusLabel } from "../components/review/reviewFormat";
import type { ReviewRunSummary } from "../types/api";
import { Button, Notice, Row, SectionTitle, ShowMore, Small, Stack, StatusChip, Table } from "../components/kit/Kit";

/** Runs fetched per page (#1131). */
export const RUNS_PAGE = 50;

/** Owner order, 16 Nov 2026: what this list says while the older per-review files (no count line) are switched off. */
export const RUN_CRS_OFF_LINE =
  "Each document's comment sheet (CRS) is one file on its review page (\"CRS for your team\"). It says how many points it holds. The older file of each review can no longer be downloaded.";

type Counts = { comments?: number; points?: number; stopped?: boolean } | null;
const countsOf = (run: ReviewRunSummary): Counts => ((run as { general_counts?: unknown }).general_counts ?? null) as Counts;
const isGeneral = (run: ReviewRunSummary) => (run as { method?: string }).method === "general";
const signoffOf = (run: ReviewRunSummary) => (run as { general_signoff?: string }).general_signoff;

/** The status word of a row, in the four everyday states (plus the ones a run can also be in, said as they are). */
export function registerStatus(run: ReviewRunSummary): string {
  if (run.status === "failed") return "Failed";
  if (run.status === "queued") return runStatusLabel("queued");
  if (run.status === "running") return "Running";
  if (run.status !== "completed") return runStatusLabel(run.status);
  if (isGeneral(run)) {
    const state = signoffOf(run);
    const word = state === "signed" ? "Signed" : state === "changed" ? "Changed since signing" : "Finished";
    return countsOf(run)?.stopped ? `${word} (stopped early)` : word;
  }
  return run.crs_issued_at ? "Signed" : "Finished";
}

/** Which files a run has, by the facts the list carries: a finished general review has its team copy and client sheet, and its
 *  contractor copy only once signed; a finished earlier review has its one internal copy (while the server offers it). */
export function filesOf(run: ReviewRunSummary, olderOffered: boolean): Array<{ copy: SheetCopy | "older"; label: string }> {
  if (run.status !== "completed" && !(isGeneral(run) && countsOf(run) !== null)) return [];
  if (isGeneral(run)) {
    const files: Array<{ copy: SheetCopy; label: string }> = [{ copy: "team", label: "Team copy" }, { copy: "crs", label: "Client sheet" }];
    if (signoffOf(run) === "signed") files.push({ copy: "contractor", label: "Contractor copy" });
    return files;
  }
  return olderOffered ? [{ copy: "older", label: "Team copy" }] : [];
}

function noFileWords(run: ReviewRunSummary, olderOffered: boolean): string {
  if (run.status === "failed") return "No file: this review failed.";
  if (run.status === "queued" || run.status === "running") return "No file yet: the review is still going.";
  if (run.status === "cancelled") return "No file: this review was cancelled.";
  return olderOffered || isGeneral(run) ? "No file." : "No file offered for this older review.";
}

export function ReviewCrsList() {
  const [runs, setRuns] = useState<ReviewRunSummary[] | null>(null);
  // The server's count of every run the caller may read: the list says how many it shows of how many, never a page passed off as the whole.
  const [total, setTotal] = useState<number | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [olderOffered, setOlderOffered] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  // a refused or failed download is said on its own row
  const [refused, setRefused] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setError(null);
    const [offered, res] = await Promise.all([oldCrsDownloadOffered(), reviewsApi.reviewRunsPage(0, RUNS_PAGE)]);
    setOlderOffered(offered);
    if (res.ok) {
      setRuns(res.data.runs);
      setTotal(res.data.total);
    } else setError(res.error.message);
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function showMore() {
    if (runs === null) return;
    setMore(true);
    let res = await reviewsApi.reviewRunsPage(runs.length, RUNS_PAGE);
    // Runs deleted since the last page move the rest up, so reading on from runs.length would silently skip as many rows. Read again
    // starting that many rows earlier; the overlap is dropped below.
    if (res.ok && total !== null && res.data.total < total) {
      const removed = total - res.data.total;
      res = await reviewsApi.reviewRunsPage(Math.max(0, runs.length - removed), RUNS_PAGE + removed);
    }
    setMore(false);
    if (!res.ok) {
      setError(res.error.message);
      return;
    }
    const seen = new Set(runs.map((r) => r.review_run_id));
    setRuns([...runs, ...res.data.runs.filter((r) => !seen.has(r.review_run_id))]);
    setTotal(res.data.total);
  }

  async function download(run: ReviewRunSummary, copy: SheetCopy | "older") {
    const key = `${run.review_run_id}:${copy}`;
    setBusy(key);
    setRefused((r) => ({ ...r, [run.review_run_id]: "" }));
    let message: string | null;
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
      message = await downloadGeneralSheet(run.submittal_document_id, run.review_run_id, copy);
    }
    setBusy(null);
    if (message) setRefused((r) => ({ ...r, [run.review_run_id]: `${message} Nothing has been saved.` }));
  }

  const rows = (runs ?? []).map((run) => {
    const counts = countsOf(run);
    const files = filesOf(run, olderOffered);
    const name = run.submittal_filename ?? run.submittal_document_id;
    const points = isGeneral(run) ? counts?.points : run.findings_total;
    return {
      key: run.review_run_id,
      cells: [
        name,
        run.created_at ? formatWhen(run.created_at) : "",
        <StatusChip key="s" word={registerStatus(run)} />,
        typeof counts?.comments === "number" ? counts.comments.toLocaleString("en-US") : "",
        typeof points === "number" ? points.toLocaleString("en-US") : "",
        <Stack key="f" gap={2}>
          {files.length > 0 ? (
            <Row gap={2}>
              {files.map((f) => (
                <Button key={f.copy} size="sm" disabled={busy !== null} aria-label={`${f.label} of ${name}`} onClick={() => void download(run, f.copy)}>
                  {f.label}
                </Button>
              ))}
            </Row>
          ) : <Small>{noFileWords(run, olderOffered)}</Small>}
          {refused[run.review_run_id] ? <p role="alert" className="kit-small">{refused[run.review_run_id]}</p> : null}
        </Stack>,
      ],
    };
  });

  return (
    <section aria-label="Register of reviews">
      <Stack gap={3}>
        <SectionTitle>Reviews and their CRS files</SectionTitle>
        {!olderOffered && <Small>{RUN_CRS_OFF_LINE}</Small>}
        {error !== null && <p role="alert" className="kit-small">{error}. <Button size="sm" onClick={() => void load()}>Try again</Button></p>}
        {runs === null && error === null && <Small>Loading your reviews…</Small>}
        {runs !== null && runs.length === 0 && <Notice tone="quiet">No reviews on documents you can read yet.</Notice>}
        {runs !== null && runs.length > 0 && <Small>A row offers its contractor copy once an engineer has signed that review.</Small>}
        {runs !== null && runs.length > 0 && (
          <Table caption="Reviews, newest first, with their CRS files"
            columns={["Document", "Date", "Status", "Comments", "Points", "CRS files"]} rows={rows} />
        )}
        {runs !== null && runs.length > 0 && total !== null && (
          <Stack gap={2}>
            <span data-testid="crs-runs-count" className="kit-small">
              {total.toLocaleString("en-US")} review{total === 1 ? "" : "s"} on documents you may open
            </span>
            {more ? <Small>Loading…</Small> : <ShowMore shown={runs.length} total={total} step={RUNS_PAGE} onMore={() => void showMore()} />}
          </Stack>
        )}
      </Stack>
    </section>
  );
}

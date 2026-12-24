/**
 * C.11 (owner correction, 6 Dec 2026): the CRS & Reports page opens with a register of reviews: document, date, status, comments,
 * points and one button per CRS file that exists. Invented papers only. Also the CRS preview's transmittal numbers (#725 F7).
 *
 * MUTATION PROOF: draw the contractor button for an unsigned review and "offers the contractor copy only once signed" fails; show a
 * refusal as a plain no-op and "shows a refused download's sentence on its row" fails.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const reviewRunsPage = vi.fn();
const exportCrs = vi.fn();
const setCrsTransmittals = vi.fn();
const downloadSheet = vi.fn();

vi.mock("../api/client", () => ({
  api: {},
  reviews: {
    reviewRunsPage: (...args: unknown[]) => reviewRunsPage(...args),
    exportCrs: (...args: unknown[]) => exportCrs(...args),
    setCrsTransmittals: (...args: unknown[]) => setCrsTransmittals(...args),
  },
}));
// a test answers with the server's sentence (a refusal), null (handed over), or { message, code } when the code matters
vi.mock("../api/generalReview", () => ({
  downloadGeneralSheetWithCode: async (...a: unknown[]) => {
    const got = await downloadSheet(...a);
    return got !== null && typeof got === "object" ? got : { message: got, code: null };
  },
}));

import { INTRO_LINE, REFRESH_SECONDS, ROUGH_DRAFT_WORDS, RUNS_PAGE, ReviewCrsList, filesOf, groupByDocument, newerWords, noStop, registerStatus, shownOf, stoppedWords } from "./ReviewCrsList";
import { CrsTransmittalsForm } from "../components/review/CrsPreviewSheet";
import type { ReviewRunSummary } from "../types/api";

type Row = Record<string, unknown>;
const general = (id: string, over: Row = {}): ReviewRunSummary => ({
  review_run_id: id, submittal_document_id: `d-${id}`, submittal_filename: `${id}.pdf`, status: "completed", created_at: "2026-10-02T10:00:00Z",
  method: "general", general_counts: { points: 40, comments: 7 }, general_signoff: "not_signed", findings_total: 0, ...over,
}) as unknown as ReviewRunSummary;
const earlier = (id: string, over: Row = {}): ReviewRunSummary => ({
  review_run_id: id, submittal_document_id: `d-${id}`, submittal_filename: `${id}.pdf`, status: "completed", created_at: "2026-09-02T10:00:00Z",
  findings_total: 12, ...over,
}) as unknown as ReviewRunSummary;
const page = (runs: ReviewRunSummary[], total = runs.length) => ({ ok: true, data: { runs, total, limit: RUNS_PAGE, offset: 0 } });
const rowOf = (name: string) => screen.getByText(name).closest("tr") as HTMLElement;

beforeEach(() => {
  reviewRunsPage.mockReset();
  exportCrs.mockReset();
  setCrsTransmittals.mockReset();
  downloadSheet.mockReset().mockResolvedValue(null);
});

describe("the register of reviews", () => {
  it("lists one row per review with document, date, status, comments and points, and says whose documents it counts", async () => {
    reviewRunsPage.mockResolvedValue(page([
      general("alpha"), general("beta", { status: "running", general_counts: null }), general("gamma", { status: "failed", general_counts: null }),
      general("delta", { general_signoff: "signed" }),
    ]));
    render(<ReviewCrsList />);
    await screen.findByText("alpha.pdf");
    expect(screen.getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Document", "CRS files", "Date", "Status", "Comments", "Points"]);
    const cells = (n: string) => within(rowOf(n)).getAllByRole("cell").map((c) => c.textContent);
    const lead = (n: string) => { const c = cells(n); return [c[0], c[2], c[3], c[4], c[5]]; };
    expect(lead("alpha.pdf")).toEqual(["alpha.pdf", expect.stringMatching(/2026|Oct/), "Not signed off yet", "7", "40"]);
    expect(cells("beta.pdf")[3]).toBe("Running");
    // a paper with nothing to open does not stand among those with a file: it is under one fold, with the reason
    expect(within(screen.getByTestId("crs-empty")).getByText("gamma.pdf").parentElement).toHaveTextContent("No file: this review failed.");
    expect(screen.getByTestId("crs-empty")).toHaveTextContent("1 paper has no review with a file");
    expect(cells("delta.pdf")[3]).toBe("Signed off");
    // a running review has no counts: nothing is drawn, never 0
    expect(cells("beta.pdf").slice(4, 6)).toEqual(["", ""]);
    expect(screen.getByTestId("crs-runs-count")).toHaveTextContent("4 reviews on documents you may open");
  });

  it("offers each file that exists: team copy and client sheet when finished, the contractor copy only once signed", async () => {
    reviewRunsPage.mockResolvedValue(page([general("alpha"), general("delta", { general_signoff: "signed" }), general("beta", { status: "running", general_counts: null })]));
    render(<ReviewCrsList />);
    await screen.findByText("alpha.pdf");
    const buttons = (n: string) => within(rowOf(n)).queryAllByRole("button").map((b) => b.textContent);
    // each file has its "Open" beside it: the same file, shown in the app (owner, 17 Dec 2026)
    expect(buttons("alpha.pdf")).toEqual(["Open team copy", "Save team copy", "Open client format", "Save client format"]);
    expect(screen.getByText(INTRO_LINE)).toBeInTheDocument();
    expect(buttons("delta.pdf")).toEqual(["Open team copy", "Open contractor copy", "Save contractor copy", "Save team copy", "Open client format", "Save client format"]);
    expect(buttons("beta.pdf")).toEqual([]);
    expect(within(rowOf("beta.pdf")).getByText(/No file yet/)).toBeInTheDocument();
  });

  it("downloads the file asked for, from the paper and the run it belongs to", async () => {
    reviewRunsPage.mockResolvedValue(page([general("delta", { general_signoff: "signed" })]));
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save client format of delta.pdf" }));
    expect(downloadSheet).toHaveBeenCalledWith("d-delta", "delta", "crs", false);
    await userEvent.click(screen.getByRole("button", { name: "Save contractor copy of delta.pdf" }));
    expect(downloadSheet).toHaveBeenLastCalledWith("d-delta", "delta", "contractor", false);
  });

  it("shows a refused download's sentence on its row, and the other rows say nothing", async () => {
    reviewRunsPage.mockResolvedValue(page([general("alpha"), general("beta")]));
    downloadSheet.mockResolvedValue("There is no client sheet: the COMPANY issued this paper.");
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save client format of alpha.pdf" }));
    expect(await within(rowOf("alpha.pdf")).findByRole("alert")).toHaveTextContent("There is no client sheet: the COMPANY issued this paper. Nothing has been saved.");
    expect(within(rowOf("beta.pdf")).queryByRole("alert")).toBeNull();
  });

  it("a paper with no client sheet says so on the button, not in a dead-end viewer", async () => {
    reviewRunsPage.mockResolvedValue(page([general("alpha"), general("beta")]));
    downloadSheet.mockResolvedValue("No client comment sheet: the COMPANY issued this paper, so its comments are internal. Download the team file.");
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save client format of alpha.pdf" }));
    const gone = await within(rowOf("alpha.pdf")).findByRole("button", { name: /not issued/ });
    expect(gone).toBeDisabled();
    expect(gone).toHaveTextContent("Client format: not issued");
    expect(within(rowOf("alpha.pdf")).getByText(/issued this paper, so its comments are internal/)).toBeInTheDocument();
    expect(within(rowOf("alpha.pdf")).queryByRole("button", { name: /^Open Client format/ })).toBeNull();
    // the other review still offers it
    expect(within(rowOf("beta.pdf")).getByRole("button", { name: /^Open Client format/ })).toBeInTheDocument();
  });

  it("lists an earlier-method review with its one team copy and its point count", async () => {
    reviewRunsPage.mockResolvedValue(page([earlier("old1", { crs_issued_at: "2026-09-03T10:00:00Z" }), earlier("old2")]));
    exportCrs.mockResolvedValue({ ok: false, error: { message: "offline" } });
    render(<ReviewCrsList />);
    await screen.findByText("old1.pdf");
    expect(within(rowOf("old1.pdf")).getAllByRole("cell")[3]).toHaveTextContent("Signed");
    expect(within(rowOf("old2.pdf")).getAllByRole("cell")[3]).toHaveTextContent("Not signed off yet");
    expect(within(rowOf("old2.pdf")).getAllByRole("cell")[5]).toHaveTextContent("12");
    await userEvent.click(screen.getByRole("button", { name: "Save team copy of old2.pdf" }));
    expect(exportCrs).toHaveBeenCalledWith("old2", "internal");
    expect(await within(rowOf("old2.pdf")).findByRole("alert")).toHaveTextContent("offline");
  });

  it("says when there are no reviews, and a failed load is not an empty list", async () => {
    reviewRunsPage.mockResolvedValueOnce(page([]));
    const first = render(<ReviewCrsList />);
    expect(await screen.findByText("No reviews on documents you can read yet.")).toBeInTheDocument();
    first.unmount();
    reviewRunsPage.mockResolvedValueOnce({ ok: false, error: { code: "internal", message: "The server did not answer" } });
    render(<ReviewCrsList />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The server did not answer");
    expect(screen.queryByText("No reviews on documents you can read yet.")).toBeNull();
  });

  it("tells the status words by the facts: a signed review changed after signing says so", () => {
    expect(registerStatus(earlier("e", { engineer_final_code: "B" }))).toBe("Final code recorded, not signed"); // not counted as unsigned on the Dashboard
    expect(registerStatus(general("a", { general_signoff: "changed" }))).toBe("Changed since sign-off");
    expect(registerStatus(general("a", { general_counts: { points: 3, comments: 1, stopped: true } }))).toBe("Not signed off yet (stopped early)");
    expect(filesOf(general("a", { status: "stopped" }), true).map((f) => f.copy)).toEqual(["team", "crs"]);
    expect(filesOf(earlier("o"), false)).toEqual([]);
  });
});

describe("the register's pages (#1131)", () => {
  const run = (i: number) => earlier(`sheet-${i}`);

  it("asks for one page, says how many of how many, and adds the next page on Show more", async () => {
    reviewRunsPage.mockImplementation(async (offset: number, limit: number) => ({ ok: true, data: {
      total: 3, limit, offset, runs: [run(1), run(2), run(3)].slice(offset, offset + 2) } }));
    render(<ReviewCrsList />);
    expect(await screen.findByTestId("crs-runs-count")).toHaveTextContent("3 reviews on documents you may open");
    expect(screen.getByText("Showing 2 of 3.")).toBeInTheDocument();
    expect(reviewRunsPage).toHaveBeenCalledWith(0, RUNS_PAGE, "");
    await userEvent.click(screen.getByRole("button", { name: /Show 1 more/ }));
    expect(await screen.findByText("sheet-3.pdf")).toBeTruthy();
    expect(reviewRunsPage).toHaveBeenLastCalledWith(2, RUNS_PAGE, "");
    expect(screen.queryByRole("button", { name: /Show .* more/ })).toBeNull();
  });

  it("never lists a run twice when the list moved between pages", async () => {
    reviewRunsPage
      .mockResolvedValueOnce({ ok: true, data: { total: 3, limit: 2, offset: 0, runs: [run(1), run(2)] } })
      .mockResolvedValueOnce({ ok: true, data: { total: 3, limit: 2, offset: 2, runs: [run(2), run(3)] } });
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: /Show 1 more/ }));
    expect(await screen.findByText("sheet-3.pdf")).toBeTruthy();
    expect(screen.getAllByText("sheet-2.pdf")).toHaveLength(1);
  });

  it("does not skip a run when runs were deleted between pages", async () => {
    // Page 1 showed run-1, run-2 of 4; run-1 is then deleted, so run-3 moves to offset 1 and reading on from offset 2 would skip it.
    reviewRunsPage
      .mockResolvedValueOnce({ ok: true, data: { total: 4, limit: 2, offset: 0, runs: [run(1), run(2)] } })
      .mockResolvedValueOnce({ ok: true, data: { total: 3, limit: 2, offset: 2, runs: [run(4)] } })
      .mockResolvedValueOnce({ ok: true, data: { total: 3, limit: 3, offset: 1, runs: [run(3), run(4)] } });
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: /Show 2 more/ }));
    expect(await screen.findByText("sheet-3.pdf")).toBeTruthy();
    expect(reviewRunsPage).toHaveBeenLastCalledWith(1, RUNS_PAGE + 1, "");
    expect(screen.getAllByText("sheet-4.pdf")).toHaveLength(1);
  });
});

describe("the register, follow-up", () => {
  afterEach(() => vi.useRealTimers());

  it("has a find box that asks the server for the typed words and says the count is of matches", async () => {
    reviewRunsPage.mockImplementation(async (_o: number, _l: number, q: string) => page(q ? [general("alpha")] : [general("alpha"), general("beta")], q ? 1 : 2));
    render(<ReviewCrsList />);
    await screen.findByText("beta.pdf");
    await userEvent.type(screen.getByLabelText("Find a review"), "xx-77");
    await waitFor(() => expect(screen.getByTestId("crs-runs-count")).toHaveTextContent("1 review match, among those on documents you may open"));
    expect(reviewRunsPage).toHaveBeenLastCalledWith(0, RUNS_PAGE, "xx-77");
    expect(screen.queryByText("beta.pdf")).toBeNull();
  });

  it("says when nothing matches the words", async () => {
    reviewRunsPage.mockImplementation(async (_o: number, _l: number, q: string) => page(q ? [] : [general("alpha")]));
    render(<ReviewCrsList />);
    await screen.findByText("alpha.pdf");
    await userEvent.type(screen.getByLabelText("Find a review"), "zzz");
    expect(await screen.findByText("No review matches those words.")).toBeInTheDocument();
  });

  it("refreshes every 30 seconds while a review is running, and stops when none is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    reviewRunsPage
      .mockResolvedValueOnce(page([general("alpha", { status: "running", general_counts: null })]))
      .mockResolvedValue(page([general("alpha"), general("fresh")]));
    render(<ReviewCrsList />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(reviewRunsPage).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_SECONDS * 1000 + 100); });
    expect(await screen.findByText("fresh.pdf")).toBeInTheDocument(); // a review started meanwhile appears, and the run finished
    expect(within(rowOf("alpha.pdf")).getAllByRole("cell")[3]).toHaveTextContent("Not signed off yet");
    const calls = reviewRunsPage.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_SECONDS * 3000); });
    expect(reviewRunsPage.mock.calls.length).toBe(calls); // nothing is running now: no more refreshes
  });

  it("does not repeat or skip a run when reviews were started between pages", async () => {
    const run = (i: number) => earlier(`sheet-${i}`);
    // 2 of 3 shown; a new review arrives first, so the rest move down by one
    reviewRunsPage
      .mockResolvedValueOnce({ ok: true, data: { total: 3, limit: 2, offset: 0, runs: [run(1), run(2)] } })
      .mockResolvedValueOnce({ ok: true, data: { total: 4, limit: 50, offset: 2, runs: [run(2), run(3)] } })
      .mockResolvedValueOnce({ ok: true, data: { total: 4, limit: 51, offset: 2, runs: [run(2), run(3)] } });
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: /Show 1 more/ }));
    expect(await screen.findByText("sheet-3.pdf")).toBeTruthy();
    expect(reviewRunsPage).toHaveBeenLastCalledWith(2, RUNS_PAGE + 1, "");
    expect(screen.getAllByText("sheet-2.pdf")).toHaveLength(1);
  });

  it("asks a rough draft's reader to confirm before the file, then downloads with the confirmation; the signed review does not ask", async () => {
    reviewRunsPage.mockResolvedValue(page([general("draft", { engine: "local" }), general("signed", { engine: "local", general_signoff: "signed" })]));
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save team copy of draft.pdf" }));
    expect(downloadSheet).not.toHaveBeenCalled();
    expect(within(rowOf("draft.pdf")).getByText(ROUGH_DRAFT_WORDS)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm and download" }));
    expect(downloadSheet).toHaveBeenCalledWith("d-draft", "draft", "team", true);
    await userEvent.click(screen.getByRole("button", { name: "Save team copy of signed.pdf" }));
    expect(downloadSheet).toHaveBeenLastCalledWith("d-signed", "signed", "team", false);
  });

  it("does not draw the contractor copy for a reader who may not download it", async () => {
    reviewRunsPage.mockResolvedValue(page([general("delta", { general_signoff: "signed" })]));
    const view = render(<ReviewCrsList isAdmin={false} />);
    await screen.findByText("delta.pdf");
    expect(screen.queryByRole("button", { name: /^Save contractor copy/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Open Contractor copy/ })).toBeNull();
    expect(screen.getByRole("button", { name: /^Save client format/ })).toBeInTheDocument();
    view.unmount();
    render(<ReviewCrsList isAdmin />);
    expect(await screen.findByRole("button", { name: /^Save contractor copy/ })).toBeInTheDocument();
  });

  it("does not let the rows of an old search replace a newer one when Show more finishes late", async () => {
    let release: (v: unknown) => void = () => {};
    const late = new Promise((resolve) => { release = resolve; });
    reviewRunsPage.mockImplementation(async (offset: number, _l: number, q: string) => {
      if (q === "" && offset === 0) return { ok: true, data: { total: 60, limit: RUNS_PAGE, offset: 0, runs: [general("first")] } };
      if (q === "" && offset > 0) return late; // the next page of the old search, still on its way
      return page([general("answer")], 1); // the new search
    });
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: /Show \d+ more/ }));
    await userEvent.type(screen.getByLabelText("Find a review"), "zz");
    expect(await screen.findByText("answer.pdf")).toBeInTheDocument();
    await act(async () => { release({ ok: true, data: { total: 60, limit: RUNS_PAGE, offset: 1, runs: [general("stale-one"), general("stale-two")] } }); });
    expect(screen.queryByText("stale-one.pdf")).toBeNull();
    expect(screen.getByText("answer.pdf")).toBeInTheDocument();
    expect(screen.getByTestId("crs-runs-count")).toHaveTextContent("1 review match");
  });

  it("keeps every opened row on a refresh past 200 rows, and never asks for more than the server allows", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const all = Array.from({ length: 260 }, (_, i) => general(`row-${i}`, i === 0 ? { status: "running", general_counts: null } : {}));
    reviewRunsPage.mockImplementation(async (offset: number, limit: number) => {
      if (limit > 200) return { ok: false, error: { code: "validation", message: "limit must be at most 200" } };
      return { ok: true, data: { total: 260, limit, offset, runs: all.slice(offset, offset + limit) } };
    });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<ReviewCrsList />);
    for (let shown = 50; shown < 250; shown += 50) {
      await user.click(await screen.findByRole("button", { name: /Show \d+ more/ }));
      await screen.findByText(`Showing ${shown + 50} of 260.`);
    }
    await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_SECONDS * 1000 + 100); });
    expect(screen.getByText("Showing 250 of 260.")).toBeInTheDocument(); // the refresh dropped nothing
    expect(screen.getByText("row-249.pdf")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    for (const call of reviewRunsPage.mock.calls) expect(call[1]).toBeLessThanOrEqual(200);
  }, 15_000); // renders 250 rows over four clicks: on a busy CI runner it passed the 5 s default by 0.17 s (main, 7 Dec)

  it("shows the confirm step, not a dead-end refusal, when the server asks for confirmation the page did not ask for", async () => {
    // the run's engine is not in the list, so the page did not ask first; the server answers with its confirm sentence
    reviewRunsPage.mockResolvedValue(page([general("quiet")]));
    downloadSheet.mockResolvedValueOnce({ message: "Any sentence the server chooses.", code: "confirm_required" }).mockResolvedValue(null);
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save team copy of quiet.pdf" }));
    expect(downloadSheet).toHaveBeenLastCalledWith("d-quiet", "quiet", "team", false);
    expect(await screen.findByRole("button", { name: "Confirm and download" })).toBeInTheDocument();
    expect(within(rowOf("quiet.pdf")).queryByRole("alert")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Confirm and download" }));
    expect(downloadSheet).toHaveBeenLastCalledWith("d-quiet", "quiet", "team", true);
  });

  it("treats the same sentence under another code as a refusal, not a confirm step", async () => {
    reviewRunsPage.mockResolvedValue(page([general("quiet")]));
    downloadSheet.mockResolvedValueOnce({ message: ROUGH_DRAFT_WORDS, code: "conflict" });
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save team copy of quiet.pdf" }));
    expect(await within(rowOf("quiet.pdf")).findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm and download" })).toBeNull();
  });

  it("appends Show more to the list as it is now, so a refresh that landed meanwhile is kept", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let release: (v: unknown) => void = () => {};
    const late = new Promise((resolve) => { release = resolve; });
    let calls = 0;
    reviewRunsPage.mockImplementation(async (offset: number) => {
      calls += 1;
      if (calls === 1) return { ok: true, data: { total: 60, limit: RUNS_PAGE, offset: 0, runs: [general("a", { status: "running", general_counts: null })] } };
      if (offset > 0) return late; // Show more, still on its way
      return { ok: true, data: { total: 61, limit: RUNS_PAGE, offset: 0, runs: [general("a"), general("fresh")] } }; // the refresh: 61 now
    });
    render(<ReviewCrsList />);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole("button", { name: /Show \d+ more/ }));
    await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_SECONDS * 1000 + 100); });
    expect(await screen.findByText("fresh.pdf")).toBeInTheDocument();
    await act(async () => { release({ ok: true, data: { total: 60, limit: RUNS_PAGE, offset: 1, runs: [general("later")] } }); });
    expect(screen.getByText("fresh.pdf")).toBeInTheDocument(); // not overwritten by the older list
    expect(screen.getByTestId("crs-runs-count")).toHaveTextContent("61 reviews"); // nor is the newer count (the late page said 60)
    expect(screen.getByText("later.pdf")).toBeInTheDocument();
  });

  it("never ends a refusal with two full stops", async () => {
    expect(noStop("It is refused.")).toBe("It is refused");
    reviewRunsPage.mockResolvedValue(page([general("alpha")]));
    downloadSheet.mockResolvedValue("There is no client format.");
    render(<ReviewCrsList />);
    await userEvent.click(await screen.findByRole("button", { name: "Save client format of alpha.pdf" }));
    const alert = await within(rowOf("alpha.pdf")).findByRole("alert");
    expect(alert.textContent).toBe("There is no client format. Nothing has been saved.");
  });
});

describe("the register, readable (17 Dec 2026)", () => {
  const again = (id: string, doc: string, over: Row = {}) => general(id, { submittal_document_id: doc, submittal_filename: "same.pdf", ...over });

  it("shows one row per document, the latest review with its buttons, and the earlier ones folded under it", async () => {
    reviewRunsPage.mockResolvedValue(page([again("new", "d-same"), again("mid", "d-same", { created_at: "2026-09-02T10:00:00Z" }), again("old", "d-same")]));
    render(<ReviewCrsList />);
    await screen.findByText("same.pdf");
    expect(screen.getAllByText("same.pdf")).toHaveLength(1);
    expect(screen.getByText("Other reviews of this paper (2)")).toBeInTheDocument();
    expect(screen.getAllByTestId("crs-earlier-run")).toHaveLength(2);
    expect(screen.getByTestId("crs-runs-count")).toHaveTextContent("3 reviews on documents you may open");
    expect(groupByDocument([again("a", "x"), again("b", "y"), again("c", "x")]).map((g) => [g.latest.review_run_id, g.earlier.length])).toEqual([["a", 1], ["b", 0]]);
  });

  it("a cancelled or failed try never hides the finished review under it, and is said", async () => {
    reviewRunsPage.mockResolvedValue(page([
      again("try", "d-same", { status: "cancelled", general_counts: null }), again("done", "d-same", { created_at: "2026-09-02T10:00:00Z" }), again("old", "d-same", { status: "failed", general_counts: null }),
    ]));
    render(<ReviewCrsList />);
    const row = (await screen.findByText("same.pdf")).closest("tr") as HTMLElement;
    expect(within(row).getAllByRole("cell")[3]).toHaveTextContent("Not signed off yet");
    expect(row).toHaveTextContent(/A newer review of .*2026.* was cancelled\./);
    expect(within(row).getAllByTestId("crs-earlier-run")).toHaveLength(2);
    expect(screen.queryByTestId("crs-empty")).toBeNull();
    const [a, b, c] = [general("a", { status: "running", general_counts: null }), general("b"), general("c")];
    expect(shownOf({ latest: a, earlier: [b, c] }, true)).toMatchObject({ shown: a, newer: [], others: [b, c], empty: false }); // one still going is the news
    expect(newerWords([general("x", { status: "failed", created_at: null }), general("y", { status: "failed" })])).toBe("2 newer reviews have no file. The last one failed.");
  });

  it("says in plain words why a review stopped, from the stored reason, and never invents one", () => {
    const stopped = (extra: Row) => general("s", { general_counts: { points: 0, comments: 0, stopped: true, ...extra } });
    expect(stoppedWords(stopped({ stop_reason: "the Claude account has no credit." }))).toBe("Stopped before any comment was written: the Claude account has no credit.");
    expect(stoppedWords(stopped({}))).toBe("Stopped early, reason not recorded.");
    expect(stoppedWords(stopped({ comments: 4, stop_reason: "time limit" }))).toBe("Stopped early: time limit.");
    expect(stoppedWords(general("ok"))).toBeNull();
  });

  it("draws a stopped review's words on its row", async () => {
    reviewRunsPage.mockResolvedValue(page([general("halt", { general_counts: { points: 0, comments: 0, stopped: true, stop_reason: "time limit" } })]));
    render(<ReviewCrsList />);
    expect(await screen.findByTestId("crs-stopped")).toHaveTextContent("Stopped before any comment was written: time limit.");
  });

  it("draws cards, with the buttons in view, when the panel is narrow", async () => {
    const original = window.ResizeObserver;
    window.ResizeObserver = class { cb: () => void; constructor(cb: () => void) { this.cb = cb; } observe() { this.cb(); } disconnect() {} unobserve() {} } as unknown as typeof ResizeObserver;
    const spy = vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ width: 527 } as DOMRect);
    try {
      reviewRunsPage.mockResolvedValue(page([general("alpha")]));
      render(<ReviewCrsList />);
      const card = await screen.findByTestId("crs-card");
      expect(screen.queryByRole("table")).toBeNull();
      expect(within(card).getByTitle("alpha.pdf")).toBeInTheDocument();
      expect(within(card).getByText("7 comments · 40 points")).toBeInTheDocument();
      expect(within(card).getAllByRole("button").map((b) => b.textContent)).toEqual(["Open team copy", "Save team copy", "Open client format", "Save client format"]);
    } finally {
      spy.mockRestore();
      window.ResizeObserver = original;
    }
  });
});

describe("CrsTransmittalsForm", () => {
  it("saves what was typed and refreshes the sheet", async () => {
    setCrsTransmittals.mockResolvedValue({ ok: true, data: { company_transmittal: "CT-1", contractor_transmittal: "" } });
    const onChanged = vi.fn();
    render(<CrsTransmittalsForm runId="run-1" onChanged={onChanged}
      header={[{ label: "COMPANY Transmittal No.:", value: "" }, { label: "CONTRACTOR  Transmittal No.:", value: "XT-9" }]} />);
    const company = screen.getByLabelText(/company transmittal number/i);
    expect((screen.getByLabelText(/contractor transmittal number/i) as HTMLInputElement).value).toBe("XT-9");
    await userEvent.type(company, "CT-1");
    await userEvent.click(screen.getByRole("button", { name: /save transmittal numbers/i }));
    expect(setCrsTransmittals).toHaveBeenCalledWith("run-1", { company_transmittal: "CT-1", contractor_transmittal: "XT-9" });
    expect(onChanged).toHaveBeenCalled();
    expect(await screen.findByRole("status")).toBeTruthy();
  });
});

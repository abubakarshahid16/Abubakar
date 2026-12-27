/**
 * v2.1: the Submittals first page with the switch on (L1-L9, W5).
 * Made-up sample data only.
 *
 * MUTATION PROOF (checked by hand once): take <StartReviewBar> out of the
 * New review card, or make "Start review" open the latest run instead of
 * starting, and "L1: Start review ALWAYS starts a fresh review" fails; drop
 * the `watchRun` call in `reviewAll` and "L7" fails.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DocumentRecord, ReviewRunSummary } from "../../../../types/api";

const startReviewRun = vi.fn();
const readiness = vi.fn();
const cancelJob = vi.fn();
const reviewRunCounts = vi.fn();
const watchRun = vi.fn();

vi.mock("../../../../api/client", () => ({
  api: {},
  auth: { me: async () => ({ ok: true, data: { required: true, user: { id: "u-1", roles: ["admin"] } } }) },
  classification: {},
  reviews: {
    readiness: (...a: unknown[]) => readiness(...a),
    cancelJob: (...a: unknown[]) => cancelJob(...a),
    reviewRunCounts: (...a: unknown[]) => reviewRunCounts(...a),
    reviewRuns: async () => ({ ok: true, data: { runs: [] } }),
  },
}));
/** THE ONE START: a review starts through `reviewPlan.start` from the pre-start step; "Review all" runs Local only. */
const planFor = vi.fn();
vi.mock("../../../../api/reviewPlan", () => ({
  reviewPlan: { plan: (...a: unknown[]) => planFor(...a), start: (...a: unknown[]) => startReviewRun(...a) },
}));
vi.mock("../reviewWatch", () => ({ watchRun: (...a: unknown[]) => watchRun(...a) }));
/** The picker's own list: the same four invented papers, in the Submittals group. */
vi.mock("../../../../api/paperPicker", () => {
  const names: [string, string][] = [["doc-1", "Pump datasheet rev B.pdf"], ["doc-2", "Valve list.pdf"], ["doc-3", "Motor sheet.pdf"], ["doc-4", "Heat exchanger sheet.pdf"]];
  const items = names.map(([id, name]) => ({ id, name, number: null, title: null, role: "CONTRACTOR_SUBMITTAL" }));
  const empty = (name: string) => ({ name, count: 0, items: [] });
  return { paperPicker: { find: async () => ({ ok: true, data: { ids: [], partial: false } }), load: async () => ({ ok: true, data: { total: 4, boundary: "4 documents you may open",
    groups: [{ name: "Submittals", count: 4, items }, empty("Contracts and Specifications"), empty("Drawings"), empty("Letters and messages"), empty("Other")] } }) } };
});
vi.mock("../NewReviewDropZone", () => ({
  NewReviewDropZone: ({ isAdmin }: { isAdmin?: boolean }) => <p data-testid="drop-zone">{`admin: ${String(isAdmin)}`}</p>,
}));

import { LANDING_COUNTS_NOTE, LANDING_COUNTS_SHORT, LANDING_HELP_HIDDEN_KEY, LANDING_HELP_TEXT, NOT_ADMIN_LANDING_MESSAGE, WorkspaceLanding } from "./WorkspaceLanding";
import { VIEW_MODE_KEY } from "../useViewMode";

function run(over: Partial<ReviewRunSummary>): ReviewRunSummary {
  return {
    review_run_id: "run-1", submittal_document_id: "doc-1", submittal_filename: "Pump datasheet rev B.pdf",
    equipment_tags: [], status: "completed", created_at: "2026-10-01T08:00:00Z", completed_at: null,
    standards_in_scope: 1, findings_total: 0, by_status: {}, recommended_code: null, recommended_reason: null, completeness: null,
    ...over,
  } as ReviewRunSummary;
}
const doc = (id: string, filename: string, uploaded_at = "2026-09-01T08:00:00Z") =>
  ({ id, filename, uploaded_at, indexed_at: null, document_role: "CONTRACTOR_SUBMITTAL" }) as DocumentRecord;

const DOCS = [
  doc("doc-1", "Pump datasheet rev B.pdf"),
  doc("doc-2", "Valve list.pdf"),
  doc("doc-3", "Motor sheet.pdf"),
  doc("doc-4", "Heat exchanger sheet.pdf"),
];
const RUNS = [
  run({ review_run_id: "run-1", submittal_document_id: "doc-1", created_at: "2026-10-01T08:00:00Z" }),
  run({ review_run_id: "run-0", submittal_document_id: "doc-1", created_at: "2026-09-20T08:00:00Z", crs_issued_at: "2026-09-21T08:00:00Z" }),
  run({ review_run_id: "run-2", submittal_document_id: "doc-2", created_at: "2026-10-05T08:00:00Z", status: "failed", failure_reason: "The file could not be opened." }),
  run({
    review_run_id: "run-3", submittal_document_id: "doc-3", created_at: "2026-10-07T08:00:00Z", status: "running",
    job: { id: "job-3", state: "running", progress_done: 2, progress_total: 5, progress_label: "Comparing with the standards", cancel_requested: false },
  }),
];

const loadCounts = vi.fn();

beforeEach(() => {
  for (const m of [startReviewRun, readiness, cancelJob, reviewRunCounts, watchRun, loadCounts, planFor]) m.mockReset();
  planFor.mockResolvedValue({ ok: true, data: { choice: "automatic", parts: [], text_leaves: false, refused: null,
    documents: { leaving: [], not_sent: [], not_readable: 0 } } });
  startReviewRun.mockResolvedValue({ ok: true, data: { review_run_id: "run-new", submittal_filename: "Pump datasheet rev B.pdf" } });
  readiness.mockResolvedValue({ ok: true, data: { nothing_changed: false } });
  cancelJob.mockResolvedValue({ ok: true, data: {} });
  loadCounts.mockResolvedValue({ "run-1": { findings: 12, needs_you: 3 } });
  localStorage.clear();
  // The older tests below read the full page; the v2.2 tests set Simple themselves.
  localStorage.setItem(VIEW_MODE_KEY, "detailed");
});

function renderLanding(over: Partial<Parameters<typeof WorkspaceLanding>[0]> = {}) {
  const onOpenRun = vi.fn();
  const onOpenRunTab = vi.fn();
  const onReload = vi.fn();
  render(
    <WorkspaceLanding
      documents={DOCS} runs={RUNS} submittalsTotal={4} onOpenRun={onOpenRun} onOpenRunTab={onOpenRunTab} onReload={onReload}
      loadReadyCounts={loadCounts} isAdmin {...over}
    />,
  );
  return { onOpenRun, onOpenRunTab, onReload };
}

const rowOf = (name: string) => screen.getAllByTestId("landing-row").find((r) => r.textContent?.includes(name))!;

describe("WorkspaceLanding: the New review card (L1)", () => {
  it("holds the searchable, grouped list of every paper and the drop zone", async () => {
    renderLanding();
    const card = screen.getByTestId("new-review-card");
    expect(within(card).getByTestId("drop-zone")).toHaveTextContent("admin: true");
    const group = await within(card).findByTestId("picker-group-Submittals");
    expect(within(group).getAllByRole("button").slice(1).map((b) => b.textContent)).toEqual([
      "Pump datasheet rev B.pdf", "Valve list.pdf", "Motor sheet.pdf", "Heat exchanger sheet.pdf",
    ]);
    await userEvent.type(within(card).getByLabelText("Find a document"), "valve");
    expect(within(group).getAllByRole("button").slice(1).map((b) => b.textContent)).toEqual(["Valve list.pdf"]);
    expect(within(card).getByRole("button", { name: "Start review" })).toBeDisabled();
  });

  it("does not say nothing can be chosen while the picker shows documents, even when the older list failed to load", async () => {
    renderLanding({ documentsFailed: true });
    const card = screen.getByTestId("new-review-card");
    expect(await within(card).findByTestId("picker-group-Submittals")).toBeInTheDocument();
    expect(within(card).queryByText(/nothing to choose from/)).toBeNull();
  });

  it("L1: Start review ALWAYS starts a fresh review (even of a reviewed document), watches it and opens it", async () => {
    const { onOpenRun } = renderLanding();
    const card = screen.getByTestId("new-review-card");
    await userEvent.click(await within(card).findByRole("button", { name: /Pump datasheet rev B/ }));
    await userEvent.click(within(card).getByRole("button", { name: "Start review" }));
    // THE ONE START: the pre-start step opens first (engine, what will leave this Mac, the list); nothing has started yet
    expect(await within(card).findByTestId("start-review-step")).toBeInTheDocument();
    expect(startReviewRun).not.toHaveBeenCalled();
    await userEvent.click(await within(card).findByRole("button", { name: "Start review" }));
    await waitFor(() => expect(onOpenRun).toHaveBeenCalledWith("run-new"));
    expect(startReviewRun).toHaveBeenCalledWith("doc-1", "automatic", []);
    expect(onOpenRun).not.toHaveBeenCalledWith("run-1");
    expect(watchRun).toHaveBeenCalledWith("run-new", "Pump datasheet rev B.pdf"); // L6
  });

  it("asks first when nothing changed since the latest review; Cancel starts nothing", async () => {
    readiness.mockResolvedValue({ ok: true, data: { nothing_changed: true } });
    renderLanding();
    const card = screen.getByTestId("new-review-card");
    await userEvent.click(await within(card).findByRole("button", { name: /Pump datasheet rev B/ }));
    await userEvent.click(within(card).getByRole("button", { name: "Start review" }));
    expect(await within(card).findByText(/Nothing has changed since the latest review/)).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Cancel" }));
    expect(startReviewRun).not.toHaveBeenCalled();
  });
});

describe("WorkspaceLanding: the rows (L2, L3, L4, L9)", () => {
  it("L4: rows are newest activity first, and the search filters by file name", async () => {
    renderLanding();
    expect(screen.getAllByTestId("landing-row").map((r) => r.querySelector("p")?.textContent)).toEqual([
      "Motor sheet.pdf", "Valve list.pdf", "Pump datasheet rev B.pdf", "Heat exchanger sheet.pdf",
    ]);
    await userEvent.type(screen.getByLabelText("Search by file name"), "PUMP");
    expect(screen.getAllByTestId("landing-row")).toHaveLength(1);
    await userEvent.clear(screen.getByLabelText("Search by file name"));
    await userEvent.type(screen.getByLabelText("Search by file name"), "nothing like this");
    expect(screen.getByTestId("landing-no-match")).toBeInTheDocument();
  });

  it("L3: the chip never claims what is left to decide; the counts are said as what the review found", async () => {
    renderLanding();
    await waitFor(() => expect(within(rowOf("Pump")).getByTestId("row-counts"))
      .toHaveTextContent("Found by the review: 12 findings, 3 needing your judgement"));
    expect(loadCounts).toHaveBeenCalledTimes(1);
    expect(loadCounts).toHaveBeenCalledWith(["run-1"]);
    // 3 need the engineer and the number left is not known: honest "Waiting for you", attention tone.
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Waiting for you$/);
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveAttribute("data-tone", "attention");
    expect(screen.queryByText(/Ready to sign|to decide|need you\b/)).toBeNull();
    expect(within(rowOf("Heat exchanger")).getByTestId("status-chip")).toHaveTextContent("Not reviewed");
  });

  it("L3: counts of zero needing judgement never turn into 'Ready to sign'", async () => {
    loadCounts.mockResolvedValue({ "run-1": { findings: 4, needs_you: 0 } });
    renderLanding();
    await waitFor(() => expect(within(rowOf("Pump")).getByTestId("row-counts")).toHaveTextContent("4 findings, 0 needing your judgement"));
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Review ready$/);
    expect(screen.queryByText(/Ready to sign/)).toBeNull();
  });

  it("L3: a final code recorded but not signed says so", async () => {
    renderLanding({ runs: [run({ review_run_id: "run-1", submittal_document_id: "doc-1", engineer_final_code: "Approved with Comments" })] });
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent("Final code recorded, not signed");
  });

  it("L3: a finished row whose counts failed shows no number, never 0", async () => {
    loadCounts.mockResolvedValue({ "run-1": null });
    renderLanding();
    await waitFor(() => expect(loadCounts).toHaveBeenCalled());
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Review ready$/);
    expect(within(rowOf("Pump")).queryByTestId("row-counts")).toBeNull();
  });

  it("L2: Open opens the latest review; New review starts a fresh one", async () => {
    const { onOpenRun } = renderLanding();
    await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "Open the latest review of Pump datasheet rev B.pdf" }));
    expect(onOpenRun).toHaveBeenCalledWith("run-1");
    expect(startReviewRun).not.toHaveBeenCalled();
    await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "New review of Pump datasheet rev B.pdf" }));
    expect(await within(rowOf("Pump")).findByTestId("start-review-step")).toBeInTheDocument(); // the step first
    expect(startReviewRun).not.toHaveBeenCalled();
    await userEvent.click(await within(rowOf("Pump")).findByRole("button", { name: "Start review" }));
    await waitFor(() => expect(onOpenRun).toHaveBeenCalledWith("run-new"));
    expect(watchRun).toHaveBeenCalledWith("run-new", "Pump datasheet rev B.pdf");
  });

  it("L2: New review asks first when the latest review carries a final code", async () => {
    const coded = [run({ review_run_id: "run-1", submittal_document_id: "doc-1", engineer_final_code: "Approved with Comments" })];
    renderLanding({ runs: coded });
    await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "New review of Pump datasheet rev B.pdf" }));
    expect(await within(rowOf("Pump")).findByText(/final code "Approved with Comments"/)).toBeInTheDocument();
    expect(startReviewRun).not.toHaveBeenCalled();
  });

  it("L9: a failed row says why; a running row says its step and offers Cancel", async () => {
    const { onReload } = renderLanding();
    expect(within(rowOf("Valve")).getByTestId("status-chip")).toHaveTextContent("Failed: The file could not be opened.");
    const running = rowOf("Motor");
    expect(within(running).getByTestId("status-chip")).toHaveTextContent("Running: Step 3 of 5: Comparing with the standards");
    expect(within(running).queryByRole("button", { name: /New review/ })).toBeNull();
    await userEvent.click(within(running).getByRole("button", { name: "Cancel this review" }));
    expect(cancelJob).toHaveBeenCalledWith("job-3");
    await waitFor(() => expect(onReload).toHaveBeenCalled());
  });

  it("H8: the row shows the run's own start time, not the moment it finished", async () => {
    // the latest run of Pump started 08:00 and finished 09:30 (UTC); the row says the start, in the reader's own zone
    const start = new Date("2026-11-18T12:44:01Z");
    const fmt = (d: Date) => `${d.getDate()} Nov 2026, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
      ;
    renderLanding({ runs: [run({ created_at: "2026-11-18T12:44:01Z", completed_at: "2026-11-18T12:53:29Z" })] });
    const text = within(rowOf("Pump")).getByTestId("row-date").textContent;
    expect(text).toBe(`Started ${fmt(start)}`);
    expect(text).not.toBe(`Started ${fmt(new Date("2026-11-18T12:53:29Z"))}`);
  });

  it("H11: a general review's counts are chips (comments · to confirm), in the Simple and the Detailed view", async () => {
    loadCounts.mockResolvedValue({ "run-1": { findings: null, needs_you: null, general: { points: 193, comments: 73, confirmations: 5 } } });
    localStorage.setItem(VIEW_MODE_KEY, "simple");
    renderLanding();
    const chip = await waitFor(() => within(rowOf("Pump")).getByTestId("row-general-chip"));
    expect(chip).toHaveTextContent("73 comments · 5 to confirm");
    expect(within(rowOf("Pump")).queryByTestId("row-counts")).toBeNull(); // no long line for a general review: the chip says it
  });

  it("H7: a general review's line is its own numbers, labelled, not '0 findings'", async () => {
    loadCounts.mockResolvedValue({ "run-1": { findings: null, needs_you: null, general: { points: 129, comments: 66, confirmations: 20 } } });
    renderLanding();
    const chips = await waitFor(() => within(rowOf("Pump")).getByTestId("row-general-chip"));
    expect(chips).toHaveTextContent("66 comments · 20 to confirm");
    expect(chips).not.toHaveTextContent(/0 findings|needing your judgement|contractor/);
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Review ready$/); // no tiers: nothing "waiting for you"
  });

  it("W5: All reviews of this file (N), the latest included, folds out under a reviewed row", async () => {
    reviewRunCounts.mockResolvedValue({ ok: true, data: { boundary: "", counts: { "run-1": { comment: 4, needs_you: 2 } } } });
    renderLanding();
    await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "All reviews of this file (2)" }));
    const list = within(rowOf("Pump")).getByRole("list", { name: "All reviews of this file" });
    expect(within(list).getAllByRole("button")).toHaveLength(2);
    expect(await within(list).findByText("Found by the review: 6 findings, 2 needing your judgement")).toBeInTheDocument();
    expect(within(list).getByText("Signed")).toBeInTheDocument();
  });
});

describe("WorkspaceLanding: All reviews and Review all (L5, L7)", () => {
  it("L5: All reviews you may open (N) shows every review, newest first, each with Open", async () => {
    const { onOpenRun } = renderLanding();
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    const list = screen.getByRole("list", { name: "All reviews" });
    const rows = within(list).getAllByTestId("all-reviews-row");
    expect(rows.map((r) => r.querySelector("p")?.textContent)).toEqual([
      "Motor sheet.pdf", "Valve list.pdf", "Pump datasheet rev B.pdf", "Pump datasheet rev B.pdf",
    ]);
    expect(within(rows[3]).getByTestId("status-chip")).toHaveTextContent("Signed");
    await userEvent.click(within(rows[3]).getByRole("button", { name: /^Open the review of Pump datasheet rev B.pdf/ }));
    expect(onOpenRun).toHaveBeenCalledWith("run-0");
  });

});

describe("WorkspaceLanding: every count states its boundary (rule 4)", () => {
  it("All reviews says it counts the reviews you may open", () => {
    renderLanding();
    expect(screen.getByRole("button", { name: "All reviews you may open (4)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "All reviews (4)" })).toBeNull();
  });

  it("one note near the list says what the Found by the review counts hold, and that removed findings are left out", async () => {
    renderLanding();
    await waitFor(() => expect(within(rowOf("Pump")).getByTestId("row-counts")).toBeInTheDocument());
    const notes = screen.getAllByTestId("landing-counts-note");
    expect(notes).toHaveLength(1);
    expect(notes[0]).toHaveTextContent(LANDING_COUNTS_SHORT);  // one short line; the full note is behind its info icon
    await userEvent.click(within(notes[0]).getByRole("button", { name: "What the counts show" }));
    expect(notes[0]).toHaveTextContent(LANDING_COUNTS_NOTE);
    expect(LANDING_COUNTS_NOTE).toContain("still holds: its comments, and the points waiting for your decision");
    expect(LANDING_COUNTS_NOTE).toContain("Comments an engineer removed are not counted");
    expect(within(rowOf("Pump")).queryByTestId("landing-counts-note")).toBeNull();
  });

  it("no counts note while no row shows a count", async () => {
    loadCounts.mockResolvedValue({ "run-1": null });
    renderLanding();
    await waitFor(() => expect(loadCounts).toHaveBeenCalled());
    expect(screen.queryByTestId("landing-counts-note")).toBeNull();
  });

  /** #1168 follow-up (test only). MUTATION PROOF: make the counts effect's
   *  rejection handler set `{ findings: 0, needs_you: 0 }` for each id and
   *  this fails: a failed counts read must never show 0. */
  it("when the counts loader rejects, every row shows no count, never 0", async () => {
    loadCounts.mockRejectedValue(new Error("counts down"));
    renderLanding();
    await waitFor(() => expect(loadCounts).toHaveBeenCalledWith(["run-1"]));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryAllByTestId("row-counts")).toHaveLength(0);
    expect(screen.queryByText(/Found by the review/)).toBeNull();
    expect(screen.queryByText(/\b0 findings?\b|0 needing/)).toBeNull();
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Review ready$/);
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    expect(screen.getAllByTestId("all-reviews-row")).toHaveLength(4);
    expect(screen.queryByText(/Found by the review/)).toBeNull();
    expect(screen.queryByText(/\b0 findings?\b|0 needing/)).toBeNull();
  });
});

describe("WorkspaceLanding: who may start (admin only) and the empty page (L8)", () => {
  it("a non-administrator sees a plain message and no start, upload or cancel; Open still works", () => {
    const { onOpenRun } = renderLanding({ isAdmin: false });
    expect(screen.getByTestId("not-admin-message")).toHaveTextContent(NOT_ADMIN_LANDING_MESSAGE);
    expect(screen.queryByTestId("drop-zone")).toBeNull();
    expect(screen.queryByTestId("start-review-bar")).toBeNull();
    expect(screen.queryByRole("button", { name: /New review of/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Review all not reviewed/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel this review" })).toBeNull();
    within(rowOf("Pump")).getByRole("button", { name: "Open the latest review of Pump datasheet rev B.pdf" }).click();
    expect(onOpenRun).toHaveBeenCalledWith("run-1");
  });

  it("L8: with nothing yet, the page points to the New review card, not the Documents page", () => {
    renderLanding({ documents: [], runs: [] });
    expect(screen.getByTestId("landing-empty")).toHaveTextContent("on the New review card above");
    expect(screen.getByTestId("landing-empty")).not.toHaveTextContent("Documents page");
  });
});

describe("WorkspaceLanding v2.2: Simple | Detailed, Open CRS, counts, help", () => {
  it("Simple (the default) folds the long counts line and the flat list; Detailed shows them", async () => {
    localStorage.removeItem(VIEW_MODE_KEY);
    renderLanding();
    const simpleBtn = screen.getByRole("button", { name: "Simple" });
    const detailedBtn = screen.getByRole("button", { name: "Detailed" });
    expect(simpleBtn).toHaveAttribute("aria-pressed", "true");
    expect(detailedBtn).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(loadCounts).toHaveBeenCalled());
    expect(within(rowOf("Pump")).queryByTestId("row-counts")).toBeNull();
    // The flat list is still one press away (folded, not removed).
    expect(screen.getByRole("button", { name: "All reviews you may open (4)" })).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(detailedBtn);
    expect(detailedBtn).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem(VIEW_MODE_KEY)).toBe("detailed");
    expect(await within(rowOf("Pump")).findByTestId("row-counts")).toHaveTextContent("Found by the review: 12 findings");
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    expect(screen.getByRole("list", { name: "All reviews" })).toBeInTheDocument();
    // Back to Simple: the flat list folds again.
    await userEvent.click(screen.getByRole("button", { name: "Simple" }));
    expect(screen.queryByRole("list", { name: "All reviews" })).toBeNull();
  });

  /** Rule 4 note follows its count line. MUTATION PROOF: show the note on
   *  `anyCountKnown` alone and the Simple check fails; hide it in Simple
   *  outright and the "All reviews" check fails. */
  it("the counts note shows only where a count line shows: not with Simple's folded rows, yes in Detailed and in All reviews", async () => {
    localStorage.removeItem(VIEW_MODE_KEY);
    renderLanding();
    await waitFor(() => expect(loadCounts).toHaveBeenCalled());
    // Simple: the rows hide their count line, so no note about it.
    await waitFor(() => expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Waiting for you$/));
    expect(within(rowOf("Pump")).queryByTestId("row-counts")).toBeNull();
    expect(screen.queryByTestId("landing-counts-note")).toBeNull();
    // Simple, but the All reviews list is open: it shows counts, so the note shows.
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    expect(await screen.findByTestId("landing-counts-note")).toHaveTextContent("Counts show what each review still holds.");
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    expect(screen.queryByTestId("landing-counts-note")).toBeNull();
    // Detailed: the rows show their count line and the note with it.
    await userEvent.click(screen.getByRole("button", { name: "Detailed" }));
    expect(await within(rowOf("Pump")).findByTestId("row-counts")).toBeInTheDocument();
    expect(screen.getByTestId("landing-counts-note")).toBeInTheDocument();
  });

  it("Open CRS opens a finished review on the CRS tab; not drawn for waiting, running, failed or unreviewed rows", async () => {
    const { onOpenRunTab, onOpenRun } = renderLanding();
    await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "Open the CRS of Pump datasheet rev B.pdf" }));
    expect(onOpenRunTab).toHaveBeenCalledWith("run-1", "crs");
    expect(onOpenRun).not.toHaveBeenCalled();
    for (const name of ["Valve", "Motor", "Heat exchanger"]) {
      expect(within(rowOf(name)).queryByRole("button", { name: /Open the CRS/ })).toBeNull();
    }
  });

  /** #1171 review, item 5: "Preview CRS" is the bar's read-only look at the
   *  contractor's copy; this button opens the CRS tab, so it has its own name. */
  it("the landing button is called Open CRS, never Preview CRS", () => {
    renderLanding();
    expect(within(rowOf("Pump")).getByRole("button", { name: "Open the CRS of Pump datasheet rev B.pdf" })).toHaveTextContent(/^Open CRS$/);
    expect(screen.queryByText(/Preview CRS/)).toBeNull();
  });

  it("Open CRS is offered on a signed review too", () => {
    renderLanding({ runs: [run({ review_run_id: "run-0", submittal_document_id: "doc-1", crs_issued_at: "2026-09-21T08:00:00Z" })] });
    expect(within(rowOf("Pump")).getByRole("button", { name: /Open the CRS/ })).toBeInTheDocument();
  });

  it("no onOpenRunTab: no Open CRS button", () => {
    renderLanding({ onOpenRunTab: undefined });
    expect(screen.queryByRole("button", { name: /Open the CRS/ })).toBeNull();
  });

  it("the chip never says how many are left to decide, even if a server sent a number (#1171 review, item 1)", async () => {
    loadCounts.mockResolvedValue({ "run-1": { findings: 12, needs_you: 0, undecided: 5 } });
    renderLanding();
    await waitFor(() => expect(within(rowOf("Pump")).getByTestId("row-counts")).toBeInTheDocument());
    expect(within(rowOf("Pump")).getByTestId("status-chip")).toHaveTextContent(/^Review ready$/);
    expect(screen.queryByText(/left to decide|All comments decided/)).toBeNull();
  });

  it("the help line shows on top, and Hide is remembered", async () => {
    const { unmount } = render(
      <WorkspaceLanding documents={DOCS} runs={RUNS} submittalsTotal={4} onOpenRun={vi.fn()} onReload={vi.fn()} loadReadyCounts={loadCounts} isAdmin />,
    );
    expect(screen.getByTestId("landing-help")).toHaveTextContent(LANDING_HELP_TEXT);
    // Review 2: rows are not green (only the small label is), and a green
    // "Review ready" label can still have comments to decide.
    expect(LANDING_HELP_TEXT).not.toMatch(/green/i);
    expect(LANDING_HELP_TEXT).not.toMatch(/\u2014/);
    await userEvent.click(screen.getByRole("button", { name: "Hide this help" }));
    expect(screen.queryByTestId("landing-help")).toBeNull();
    expect(localStorage.getItem(LANDING_HELP_HIDDEN_KEY)).toBe("1");
    unmount();
    renderLanding();
    expect(screen.queryByTestId("landing-help")).toBeNull();
  });

  it("the help still hides when storage throws", async () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    renderLanding();
    await userEvent.click(screen.getByRole("button", { name: "Hide this help" }));
    expect(screen.queryByTestId("landing-help")).toBeNull();
    spy.mockRestore();
  });

  it("v2.2 round 2: the list title is not the page title again, and the list leaves room for the floating search button", () => {
    renderLanding();
    expect(screen.getByRole("heading", { name: "Reviews" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Documents from contractors" })).toBeNull();
    expect(screen.getByTestId("landing-list").className).toMatch(/\bpb-20\b/);
  });

  it("v2.2 round 2: rows and All reviews say dates one way: day month year, time", async () => {
    renderLanding();
    // H8: a reviewed file's date is the latest review's own start, said "Started ..."
    const style = /^Started \d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2}$/; // one local format, no zone (owner, 7 Dec 2026)
    expect(within(rowOf("Pump")).getByTestId("row-date").textContent).toMatch(style);
    await userEvent.click(screen.getByRole("button", { name: "All reviews you may open (4)" }));
    expect(screen.getAllByText(/^Started \d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2}$/)).toHaveLength(4);
  });
});

describe("Claude only: no batch start on the local model", () => {
  it("draws no Review all button, with or without the general review", () => {
    renderLanding();
    expect(screen.queryByRole("button", { name: /Review all/i })).toBeNull();
    expect(document.body.textContent).not.toMatch(/on this computer only/i);
  });
});

it("opened from the Dashboard it lists the papers the server counts as not signed off, whatever a row says of itself, and one press shows every paper", async () => {
  const runs = [
    run({ review_run_id: "r1", submittal_document_id: "doc-1" }),
    run({ review_run_id: "r2", submittal_document_id: "doc-2" }), // signed, but a sealed row does not say so
  ];
  render(<WorkspaceLanding documents={DOCS} runs={runs} submittalsTotal={4} toSign={["doc-1"]} onOpenRun={vi.fn()} onReload={vi.fn()} loadReadyCounts={async () => ({})} />);
  const list = screen.getByTestId("landing-list");
  expect(within(list).getByRole("heading", { level: 2 })).toHaveTextContent("Reviews not signed off (1)");
  expect(list).toHaveTextContent("Pump datasheet rev B.pdf");
  expect(list).not.toHaveTextContent("Valve list.pdf");
  await userEvent.click(within(list).getByRole("button", { name: "Show every paper" }));
  expect(within(list).getByRole("heading", { level: 2 })).toHaveTextContent(/^Reviews$/);
  expect(list).toHaveTextContent("Valve list.pdf");
});

it("while it is not known which reviews wait, every paper is listed under its usual name", () => {
  render(<WorkspaceLanding documents={DOCS} runs={RUNS} submittalsTotal={4} toSign={null} onOpenRun={vi.fn()} onReload={vi.fn()} loadReadyCounts={async () => ({})} />);
  expect(within(screen.getByTestId("landing-list")).getByRole("heading", { level: 2 })).toHaveTextContent(/^Reviews$/);
});

it("the contractor's submittals stand first, then the other reviewed papers, and the papers nobody asked to review are folded (owner, 24 Dec 2026)", async () => {
  const paper = (id: string, filename: string) => ({ ...doc(id, filename, "2026-12-01T08:00:00Z"), document_role: null }) as DocumentRecord;
  const runs = [run({ review_run_id: "run-1", submittal_document_id: "doc-1" }), run({ review_run_id: "run-9", submittal_document_id: "doc-9", submittal_filename: "Invented contract part.pdf" })];
  render(<WorkspaceLanding documents={[...DOCS, paper("lib-1", "Library paper.pdf")]} runs={runs} submittalsTotal={5} onOpenRun={vi.fn()} onReload={vi.fn()} loadReadyCounts={async () => ({})} />);
  const names = (testId: string) => within(screen.getByTestId(testId)).getAllByTestId("landing-row").map((r) => r.querySelector("p")?.textContent);
  expect(within(screen.getByTestId("landing-list")).getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Submittals from contractors (4)", "Reviews of other papers, not marked as a contractor's submittal (1)"]);
  expect(names("landing-submittals")).toHaveLength(4);
  expect(names("landing-reviewed")).toEqual(["Invented contract part.pdf"]);
  const fold = screen.getByTestId("landing-library");
  expect(fold).not.toHaveAttribute("open");
  expect(names("landing-library")).toEqual(["Library paper.pdf"]);
  await userEvent.type(screen.getByLabelText("Search by file name"), "library"); // a search looks through all of them
  expect(screen.getAllByTestId("landing-row")).toHaveLength(1);
});

it.each([{ documentsLoading: true }, { documentsFailed: true }])("says of no review that a contractor did not send it while the papers are not known: %o", (state) => {
  render(<WorkspaceLanding documents={[]} runs={[run({ review_run_id: "run-1", submittal_document_id: "doc-1" })]} submittalsTotal={null} onOpenRun={vi.fn()} onReload={vi.fn()} loadReadyCounts={async () => ({})} {...state} />);
  expect(screen.getAllByTestId("landing-row")).toHaveLength(1);
  expect(screen.queryByText(/No contractor has sent|not marked as a contractor/)).toBeNull();
});

describe("opened from one row of the Dashboard's board (walk of 24 Dec 2026)", () => {
  const other = { ...doc("lib-1", "Invented contract part.pdf"), document_role: null } as DocumentRecord;
  const runs = [...RUNS, run({ review_run_id: "run-9", submittal_document_id: "lib-1" }), run({ review_run_id: "run-8", submittal_document_id: "lib-2", submittal_filename: "Failed paper.pdf", status: "failed" })];
  const title = () => within(screen.getByTestId("landing-list")).getByRole("heading", { level: 2 });
  const names = () => screen.getAllByTestId("landing-row").map((r) => r.querySelector("p")?.textContent);

  it("lists exactly the reviews counted there, above the New review card", () => {
    renderLanding({ documents: [...DOCS, other], runs, toSign: ["doc-1", "lib-1"], only: "submittal" });
    expect(title()).toHaveTextContent("Submittal reviews not signed off (1)");
    expect(names()).toEqual(["Pump datasheet rev B.pdf"]);
    expect(screen.getByTestId("landing-list").compareDocumentPosition(screen.getByTestId("new-review-card"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("tells the submittals and the other papers apart, and one press shows every paper", async () => {
    renderLanding({ documents: [...DOCS, other], runs, only: "review" });
    expect(title()).toHaveTextContent("Other papers with a review (1)"); // a failed try is not counted on the board either
    expect(names()).toEqual(["Invented contract part.pdf"]);
    await userEvent.click(screen.getByRole("button", { name: "Show every paper" }));
    expect(title()).toHaveTextContent(/^Reviews$/);
  });

  it("waits for the list of papers before it says which are submittals", () => {
    renderLanding({ documents: [], runs, only: "submittal", documentsLoading: true });
    expect(screen.getByTestId("landing-loading")).toBeInTheDocument();
  });

  it("lists every review when the list of papers could not be read: which are submittals is then not known", () => {
    renderLanding({ documents: [], runs, only: "submittal", documentsFailed: true });
    expect(title()).toHaveTextContent(/^Reviews$/);
    expect(names()).toContain("Pump datasheet rev B.pdf");
  });

  it("the New review card stands first when nobody asked for a list", () => {
    renderLanding();
    expect(screen.getByTestId("new-review-card").compareDocumentPosition(screen.getByTestId("landing-list"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });
});

it("Open CRS of a general review opens the sheet itself, not the review page", async () => {
  const { onOpenRunTab } = renderLanding({ runs: [{ ...RUNS[0]!, method: "general" } as ReviewRunSummary] });
  await userEvent.click(within(rowOf("Pump")).getByRole("button", { name: "Open the CRS of Pump datasheet rev B.pdf" }));
  expect(await screen.findByRole("dialog")).toHaveTextContent("Comment sheet: Pump datasheet rev B.pdf");
  expect(onOpenRunTab).not.toHaveBeenCalled();
});

/**
 * W17 acceptance: the live review centre shows only stored records. Invented data only.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveCentre } from "../../../api/documents";
import type { ReviewRunSummary } from "../../../types/api";

const liveOf = vi.fn();
const cancelJob = vi.fn();
const documentReading = vi.fn();

vi.mock("../../../api/documents", async (orig) => ({
  ...(await orig<typeof import("../../../api/documents")>()),
  liveOf: (...a: unknown[]) => liveOf(...a),
  documentReading: (...a: unknown[]) => documentReading(...a),
}));
vi.mock("../../../api/client", async (orig) => {
  const real = await orig<typeof import("../../../api/client")>();
  return {
    ...real,
    liveOf: (...a: unknown[]) => liveOf(...a),
    documentReading: (...a: unknown[]) => documentReading(...a),
    reviews: { ...real.reviews, cancelJob: (...a: unknown[]) => cancelJob(...a) },
  };
});
vi.mock("../../useAuthedImage", () => ({
  useAuthedImage: (url: string | null) => ({ src: url ? "blob:img" : null, loading: false, failed: false, answerLocated: null, marksLocated: null, marksTotal: null }),
}));

import { LiveReviewCentre } from "./LiveReviewCentre";
import { LIVE_POLL_MS } from "./useLiveCentre";
import { visibleRange } from "./PageViewer";

function run(over: Partial<ReviewRunSummary> = {}): ReviewRunSummary {
  return {
    review_run_id: "run-1", submittal_document_id: "doc-1", submittal_filename: "Pump datasheet rev B.pdf", status: "running",
    job: { id: "job-1", state: "running", progress_done: 3, progress_total: 5, progress_label: "judge", cancel_requested: false },
    ...over,
  } as unknown as ReviewRunSummary;
}

function live(over: Partial<LiveCentre> = {}): LiveCentre {
  return {
    run_id: "run-1", status: "running", finished: false, boundary: "this paper, this review",
    paper: { document_id: "doc-1", title: "Pump datasheet rev B.pdf", page_count: 4, kind: "datasheet", equipment_type: "pump", revision: null },
    job: { id: "job-1", state: "running", label: "judge", done: 3, total: 5, cancel_requested: false, started_at: null, updated_at: null },
    steps: [
      { id: "read the paper", words: "Reading the paper's pages", state: "completed" },
      { id: "name the paper", words: "Naming the kind of paper and its subject", state: "completed" },
      { id: "checklist", words: "Building the checklist", state: "completed" },
      { id: "judge", words: "Judging each item", state: "active" },
      { id: "counts", words: "Counting", state: "pending" },
    ],
    activity: [{ words: "Judging each item", source: "job progress" }],
    pages: [
      { page: 1, state: "text_read", text_by: "text layer", picture_read: false, why: null, findings: 0, tags: 0 },
      { page: 2, state: "text_and_picture_read", text_by: "text layer", picture_read: true, why: null, findings: 0, tags: 0 },
      { page: 3, state: "pending", text_by: null, picture_read: false, why: null, findings: 0, tags: 0 },
      { page: 4, state: "failed", text_by: null, picture_read: false, why: "no reading came back", findings: 0, tags: 0 },
    ],
    counts: { pages: 4, text_read: 2, picture_read: 1, failed: 1, pending: 1, partly: 0, requires_confirmation: 0 },
    capabilities: [{ id: "text", words: "Text reading", state: "active", basis: "text held for 2 of 4 pages" }],
    sources: { shown: { recorded: true, documents: [{ id: "book-1", title: "Invented book A" }], not_readable: 2 } },
    findings: [], findings_total: null, findings_note: "Findings are stored when the review ends; none exist yet.",
    elapsed: { started_at: null, seconds: null }, remaining: null,
    ...over,
  };
}

const ok = (data: LiveCentre) => ({ ok: true, data });

beforeEach(() => {
  liveOf.mockReset(); cancelJob.mockReset(); documentReading.mockReset();
  documentReading.mockResolvedValue({ ok: true, data: { document_id: "doc-1", boundary: "", total_pages: 4, limit: 1, offset: 0, pages: [{ page: 1, method: "text layer", characters: 30, text: "Invented stored text", tables: 0, mostly_equations: false, parts: [{ kind: "picture", number: 1, page: 1, state: "read", method: "claude_mcp", reason: "", text: "An invented sketch reading" }] }], parts_with_no_page: [], part_counts: {} } });
});
afterEach(() => vi.useRealTimers());

describe("what the centre shows while a review works", () => {
  it("draws each page's state and the counters from the stored answer", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    await screen.findByTestId("live-viewer");
    const thumbs = screen.getAllByTestId("live-thumb");
    expect(thumbs.map((t) => t.getAttribute("data-state"))).toEqual(["text_read", "text_and_picture_read", "pending", "failed"]);
    expect(screen.getByRole("button", { name: "Page 4: Failed to read" })).toBeInTheDocument();
    const counters = screen.getAllByTestId("live-counter").map((c) => c.textContent);
    expect(counters).toContain("Pages with text2 of 4");
    expect(counters).toContain("Pages pending1 of 4");
    expect(counters).toContain("Steps finished3 of 5");
  });

  it("says Not yet available for what is not stored, and never invents a time left or findings", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    await screen.findByTestId("live-viewer");
    expect(within(screen.getByTestId("live-paper")).getByText("Revision:").nextSibling).toHaveTextContent("Not yet available");
    expect(screen.getByTestId("live-remaining")).toHaveTextContent("Time left: Not yet available");
    expect(screen.getByTestId("live-findings-none")).toHaveTextContent("none exist yet");
    expect(screen.getAllByTestId("live-counter").map((c) => c.textContent)).toContain("Findings storedNot yet available");
  });

  it("lists only the activity the records show, with its source, and the steps by their stored state", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    const doing = await screen.findByTestId("live-doing");
    expect(doing).toHaveTextContent("Judging each item (from the job progress)");
    const steps = within(screen.getByTestId("live-steps")).getAllByRole("listitem");
    expect(steps.map((s) => s.getAttribute("data-state"))).toEqual(["completed", "completed", "completed", "active", "pending"]);
  });

  it("clicking a page opens the original and the stored reading, text apart from picture reading", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Page 1: Text read" }));
    expect(screen.getByRole("img", { name: "Page 1 as uploaded" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Page 1: Text read" })).toHaveAttribute("aria-current", "page");
    const reading = await screen.findByTestId("live-reading");
    expect(within(reading).getByRole("region", { name: "Text extraction" })).toHaveTextContent("Invented stored text");
    expect(within(reading).getByRole("region", { name: "Picture reading" })).toHaveTextContent("AI reading, to be checked");
    expect(screen.getByTestId("live-page-state")).toHaveAttribute("data-word", "Text read");
  });

  it("a failed page says why it is failed", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Page 4: Failed to read" }));
    expect(screen.getByTestId("live-page-why")).toHaveTextContent("no reading came back");
  });

  it("zoom, fit and full screen are offered on the page", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Page 1: Text read" }));
    expect(screen.getByTestId("live-zoom")).toHaveTextContent("Fit to width");
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(screen.getByTestId("live-zoom")).toHaveTextContent("150%");
    fireEvent.click(screen.getByRole("button", { name: "Fit" }));
    expect(screen.getByTestId("live-zoom")).toHaveTextContent("Fit to width");
    expect(screen.getByRole("button", { name: "Full screen" })).toBeInTheDocument();
  });

  it("the page list resizes by keyboard", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    const handle = await screen.findByTestId("live-resize");
    const before = Number(handle.getAttribute("aria-valuenow"));
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(Number(handle.getAttribute("aria-valuenow"))).toBe(before + 16);
  });

  it("draws only the rows in view of a long page list", () => {
    expect(visibleRange(0, 2000)).toEqual([0, 12]);
    const [from, to] = visibleRange(64 * 900, 2000);
    expect(to - from).toBeLessThan(15);
    expect(visibleRange(64 * 5000, 20)[1]).toBe(20);
  });
});

describe("the contract and standards panel", () => {
  it("names what the reader may open, counts the rest and never names it", async () => {
    liveOf.mockResolvedValue(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    const panel = await screen.findByTestId("live-sources");
    expect(within(panel).getByText("Invented book A")).toBeInTheDocument();
    expect(screen.getByTestId("live-shown-hidden")).toHaveTextContent("2 more documents on the list you may not open.");
    expect(screen.getByTestId("live-sources-later")).toHaveTextContent("Not yet available");
  });

  it("a finished run shows the books used with the stored reason, books not held, and books needing a yes", async () => {
    liveOf.mockResolvedValue(ok(live({
      status: "done", finished: true,
      sources: {
        shown: { recorded: true, documents: [], not_readable: 0 },
        used: [{ id: "book-1", title: "Invented book A", why: "named by the paper" }], used_not_readable: 1,
        not_held: [{ name: "Invented code X", why: "not in the library" }],
        needs_confirmation: { count: 1, sentence: "1 more rule book applies; it was not on the list you saw." },
        references: [{ part: "Invented schedule", title: null, status: "checked", reason: "" }],
      },
    })));
    render(<LiveReviewCentre run={run({ status: "completed" })} active={false} onChanged={() => {}} />);
    expect(await screen.findByTestId("live-book")).toHaveTextContent("Invented book A · named by the paper");
    expect(screen.getByTestId("live-books-hidden")).toHaveTextContent("1 more rule book used that you may not open.");
    expect(screen.getByTestId("live-not-held")).toHaveTextContent("Invented code X");
    expect(screen.getByTestId("live-needs-confirmation")).toHaveTextContent("1 more rule book applies");
    expect(screen.getByTestId("live-reference")).toHaveTextContent("Invented schedule: checked");
  });
});

describe("findings", () => {
  const finished = () => live({
    status: "done", finished: true, findings_total: 2, findings_note: null,
    findings: [
      { n: 1, title: "Invented design pressure", pages: [2], classification: "AI opinion: not met", standard: "STD-X", clause: "4.1", source: "held standard", quote_found: true, compared_by_code: "", independent_check: "agree", stage: "draft_sheet" },
      { n: 2, title: "Invented material note", pages: [], classification: "Question", standard: "", clause: "", source: "", quote_found: null, compared_by_code: "", independent_check: null, stage: "preliminary" },
    ],
  });

  it("keeps preliminary apart from the draft sheet, says whether a second reader is stored, and never says approved", async () => {
    liveOf.mockResolvedValue(ok(finished()));
    render(<LiveReviewCentre run={run({ status: "completed" })} active={false} onChanged={() => {}} />);
    const items = await screen.findAllByTestId("live-finding");
    expect(items.map((i) => i.getAttribute("data-stage"))).toEqual(["draft_sheet", "preliminary"]);
    expect(items[0]).toHaveTextContent("Draft comment sheet (AI, to be checked) · Second reader agreed");
    expect(items[1]).toHaveTextContent("Preliminary (kept off the sheet) · No second reader recorded");
    expect(screen.getByTestId("live-findings-counts")).toHaveTextContent("none is approved");
    expect(screen.getByTestId("live-findings").textContent?.toLowerCase()).not.toContain("approved by");
  });

  it("clicking a finding's page opens that page", async () => {
    liveOf.mockResolvedValue(ok(finished()));
    render(<LiveReviewCentre run={run({ status: "completed" })} active={false} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Page 2" }));
    expect(screen.getByRole("button", { name: "Page 2: Text and picture read" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("live-page-findings")).toHaveTextContent("Invented design pressure");
  });
});

describe("controls", () => {
  it("Stop uses the cancel route and, until the server reports cancelled, says cancellation was requested (never a made-up success)", async () => {
    liveOf.mockResolvedValue(ok(live()));
    cancelJob.mockResolvedValue({ ok: true, data: {} });
    const changed = vi.fn();
    const { rerender } = render(<LiveReviewCentre run={run()} active onChanged={changed} />);
    await screen.findByTestId("live-viewer");
    fireEvent.click(screen.getByRole("button", { name: "Cancel this review" }));
    expect(cancelJob).toHaveBeenCalledWith("job-1");
    await waitFor(() => expect(changed).toHaveBeenCalled());
    // the server has not reported anything yet: the screen shows no "cancelled"
    expect(screen.queryByTestId("live-cancelling")).toBeNull();
    expect(screen.getByTestId("live-status")).toHaveAttribute("data-word", "Running");
    // the server's own record now says it was requested
    rerender(<LiveReviewCentre run={run({ job: { id: "job-1", state: "running", progress_done: 3, progress_total: 5, progress_label: "judge", cancel_requested: true } as ReviewRunSummary["job"] })} active onChanged={changed} />);
    expect(screen.getByTestId("live-cancelling")).toHaveTextContent("Cancellation requested, stopping");
    expect(screen.queryByRole("button", { name: "Cancel this review" })).toBeNull();
    expect(screen.getByTestId("live-status")).toHaveAttribute("data-word", "Running");
    // and only the server's status makes it cancelled
    rerender(<LiveReviewCentre run={run({ status: "cancelled" })} active={false} onChanged={changed} />);
    expect(screen.getByTestId("live-status")).toHaveAttribute("data-word", "Cancelled");
    expect(screen.queryByTestId("live-cancelling")).toBeNull();
  });

  it("a failed cancel shows the server's words", async () => {
    liveOf.mockResolvedValue(ok(live()));
    cancelJob.mockResolvedValue({ ok: false, error: { code: "conflict", message: "That review cannot be stopped now." } });
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    await screen.findByTestId("live-viewer");
    fireEvent.click(screen.getByRole("button", { name: "Cancel this review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That review cannot be stopped now.");
  });

  it("a lost connection keeps the last answer, says so and offers Reconnect", async () => {
    vi.useFakeTimers();
    liveOf.mockResolvedValueOnce(ok(live()));
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    expect(screen.getByTestId("live-viewer")).toBeInTheDocument();
    liveOf.mockResolvedValue({ ok: false, disconnected: true, error: { code: "network", message: "offline" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_POLL_MS + 10); });
    expect(screen.getByTestId("live-lost")).toBeInTheDocument();
    expect(screen.getByTestId("live-viewer")).toBeInTheDocument(); // still the last good answer
    liveOf.mockResolvedValue(ok(live()));
    fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    expect(screen.queryByTestId("live-lost")).toBeNull();
  });

  it("polls only while the review works, and an unchanged answer is not redrawn", async () => {
    vi.useFakeTimers();
    liveOf.mockResolvedValue(ok(live()));
    const { rerender } = render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    const rail = screen.getByTestId("live-rail");
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 2 + 10); });
    expect(liveOf.mock.calls.length).toBeGreaterThanOrEqual(3);
    expect(screen.getByTestId("live-rail")).toBe(rail); // the same element: nothing remounted
    rerender(<LiveReviewCentre run={run({ status: "completed" })} active={false} onChanged={() => {}} />);
    const calls = liveOf.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 3); });
    expect(liveOf.mock.calls.length).toBe(calls);
  });

  it("a run with no live record (an older kind of review) says so instead of drawing pages", async () => {
    liveOf.mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "none" } });
    render(<LiveReviewCentre run={run()} active onChanged={() => {}} />);
    expect(await screen.findByTestId("live-none")).toHaveTextContent("Not yet available");
    expect(screen.getByTestId("review-progress")).toBeInTheDocument(); // the job's own progress is still shown
  });

  it("a review that is queued says why it waits", async () => {
    liveOf.mockResolvedValue(ok(live({ status: "queued", job: null })));
    render(<LiveReviewCentre run={run({ status: "queued", job: null, waiting_reason: "waiting: its paper is still being read" })} active onChanged={() => {}} />);
    expect(await screen.findByTestId("review-progress")).toHaveTextContent("waiting: its paper is still being read");
  });
});

describe("nothing is simulated", () => {
  it("the live files hold no random numbers, no timers that move a bar, and no invented percentages", () => {
    const dir = __dirname;
    for (const f of readdirSync(dir).filter((n) => /\.tsx?$/.test(n) && !/\.test\./.test(n))) {
      const source = readFileSync(join(dir, f), "utf8");
      expect(source, f).not.toMatch(/Math\.random/);
      expect(source, f).not.toMatch(/setTimeout/);
      expect(source, f).not.toMatch(/localStorage|sessionStorage/); // the state is the server's
    }
  });
});

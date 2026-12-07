/**
 * Owner, 7 Dec 2026: the Review page showed "Loading documents" for 5 to 8 seconds before anything. Now the page frame and the
 * reviews list come first; the long document list (the papers never reviewed) is read after and joins the list.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SubmittalsLandingView } from "./SubmittalsLandingView";

const documents = vi.fn();
const reviewRuns = vi.fn();
vi.mock("../api/client", () => ({
  api: { documents: (...a: unknown[]) => documents(...a) },
  reviews: { reviewRuns: (...a: unknown[]) => reviewRuns(...a), reviewRunSummary: vi.fn(), reviewRunCounts: vi.fn().mockResolvedValue({ ok: true, data: { boundary: "", counts: {} } }) },
}));
vi.mock("../api/reviewPlan", () => ({ reviewPlan: { plan: vi.fn(), start: vi.fn() } }));
vi.mock("../components/review/workspace/NewReviewDropZone", () => ({ NewReviewDropZone: () => <p>drop zone</p> }));
vi.mock("../components/review/workspace/landing/StartReviewBar", () => ({ StartReviewBar: () => <p data-testid="start-bar">picker</p> }));

const run = (id: string, doc: string, name: string) => ({
  review_run_id: id, submittal_document_id: doc, submittal_filename: name, status: "completed", created_at: "2026-12-06T10:00:00Z",
  completed_at: "2026-12-06T10:30:00Z", method: "general", face: true,
});
const doc = (id: string, name: string) => ({ id, filename: name, uploaded_at: "2026-12-01T00:00:00Z", indexed_at: null, document_role: "CONTRACTOR_SUBMITTAL" });
const later = <T,>(value: T) => { let go!: (v: T) => void; const p = new Promise<T>((r) => { go = r; }); return { p, go: () => go(value) }; };

beforeEach(() => { documents.mockReset(); reviewRuns.mockReset(); });

describe("the Review page draws before the document list arrives", () => {
  it("shows its title, the New review card and the reviews list while the documents are still loading", async () => {
    const docs = later({ ok: true, data: [doc("d1", "invented-one.pdf"), doc("d2", "invented-never-reviewed.pdf")], response: { headers: new Headers() } });
    documents.mockReturnValue(docs.p);
    reviewRuns.mockResolvedValue({ ok: true, data: { runs: [run("r1", "d1", "invented-one.pdf")] } });
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    // the frame is there at once
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByText(/Loading documents/)).toBeNull();
    // the reviews list is there although the documents have not come
    const list = await screen.findByTestId("landing-list");
    expect(await within(list).findByText("invented-one.pdf")).toBeInTheDocument();
    expect(within(list).queryByText("invented-never-reviewed.pdf")).toBeNull();
    // then the documents join it
    docs.go();
    await waitFor(() => expect(within(list).getByText("invented-never-reviewed.pdf")).toBeInTheDocument());
  });

  it("says it is loading (with the frame in place) while the reviews list is on its way, never an empty-list message", async () => {
    const runs = later({ ok: true, data: { runs: [] } });
    reviewRuns.mockReturnValue(runs.p);
    documents.mockResolvedValue({ ok: true, data: [], response: { headers: new Headers() } });
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    expect(await screen.findByTestId("landing-loading")).toHaveTextContent("Loading your reviews");
    expect(screen.queryByTestId("landing-empty")).toBeNull();
    expect(screen.getByTestId("new-review-card")).toBeInTheDocument();
    runs.go();
    expect(await screen.findByTestId("landing-empty")).toBeInTheDocument();
  });
});

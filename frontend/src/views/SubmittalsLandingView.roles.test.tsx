/** Order 14 lane E: the review page lists contractor submittals; with the suggested-role switch on, contract documents too.
 *  Switch off: the list request is the one it always was (CONTRACTOR_SUBMITTAL only). */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const documents = vi.fn();
const reviewRuns = vi.fn();
let sw = { enabled: false, review_roles: ["CONTRACTOR_SUBMITTAL"] };
vi.mock("../api/client", () => ({
  api: { documents: (...args: unknown[]) => documents(...args) },
  reviews: {
    reviewRuns: (...args: unknown[]) => reviewRuns(...args),
    reviewRunSummary: vi.fn(),
    reviewRunCounts: vi.fn().mockResolvedValue({ ok: true, data: { boundary: "", counts: {} } }),
  },
}));
vi.mock("../api/reviewPlan", () => ({ reviewPlan: { plan: vi.fn(), start: vi.fn() } }));
vi.mock("../components/review/workspace/NewReviewDropZone", () => ({ NewReviewDropZone: () => <p data-testid="drop-zone" /> }));
vi.mock("../api/roleSuggestion", () => ({ roleSuggestionSwitch: () => Promise.resolve(sw) }));

import { SubmittalsLandingView } from "./SubmittalsLandingView";
import { NEW_LOOK } from "../look";

beforeEach(() => {
  documents.mockReset().mockResolvedValue({ ok: true, data: [] });
  reviewRuns.mockReset().mockResolvedValue({ ok: true, data: { runs: [] } });
});

describe("the roles the review page lists", () => {
  it("switch off: exactly the request it always made", async () => {
    sw = { enabled: false, review_roles: ["CONTRACTOR_SUBMITTAL"] };
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    await waitFor(() => expect(documents).toHaveBeenCalled());
    expect(documents.mock.calls[0]).toEqual([{ document_role: ["CONTRACTOR_SUBMITTAL"], limit: expect.any(Number) }]);
  });
  it("switch on: contract documents too", async () => {
    sw = { enabled: true, review_roles: ["CONTRACTOR_SUBMITTAL", "CONTRACT_DOCUMENT"] };
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    await waitFor(() => expect(documents).toHaveBeenCalled());
    expect(documents.mock.calls[0][0].document_role).toEqual(["CONTRACTOR_SUBMITTAL", "CONTRACT_DOCUMENT"]);
  });
});

describe("G2: the general review lists every paper that is not a rule book", () => {
  it("asks for every paper except the excluded roles, not only the listed roles", async () => {
    sw = { enabled: true, review_roles: ["CONTRACTOR_SUBMITTAL", "CONTRACT_DOCUMENT"], exclude_roles: ["COMPANY_STANDARD", "CRS_TEMPLATE"] } as typeof sw;
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    await waitFor(() => expect(documents).toHaveBeenCalled());
    const asked = documents.mock.calls[0][0];
    expect(asked.exclude_role).toEqual(["COMPANY_STANDARD", "CRS_TEMPLATE"]);
    expect(asked.document_role).toBeUndefined();
    // and his submittals by themselves: a large library pushes them out of the newest 200
    expect(documents.mock.calls[1][0]).toEqual({ document_role: ["CONTRACTOR_SUBMITTAL"], limit: expect.any(Number) });
  });
});

describe("the Dashboard's number is the list it opens", () => {
  it("reads every page of the contractor's submittals, not the newest 200 only", async () => {
    sw = { enabled: true, review_roles: ["CONTRACTOR_SUBMITTAL"], exclude_roles: ["COMPANY_STANDARD"] } as typeof sw;
    const all = Array.from({ length: 450 }, (_, i) => ({ id: `s${i}`, filename: `Invented ${i}.pdf`, document_role: "CONTRACTOR_SUBMITTAL", uploaded_at: "2026-11-18T08:00:00Z", indexed_at: null }));
    documents.mockImplementation((o: { document_role?: string[]; limit: number; offset?: number }) => Promise.resolve({
      ok: true, data: o.document_role ? all.slice(o.offset ?? 0, (o.offset ?? 0) + o.limit) : [], response: { headers: { get: () => (o.document_role ? "450" : "0") } } }));
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin only="submittal" />);
    expect(await screen.findByText("Submittals from contractors (450)")).toBeInTheDocument();
  });
});

describe("G3: Review all is not offered while the general review is on", () => {
  const paper = { id: "d1", filename: "Invented paper.pdf", document_role: null, uploaded_at: "2026-11-18T08:00:00Z", indexed_at: null };
  it("general review on: one plain line, no Review all button", async () => {
    sw = { enabled: true, review_roles: ["CONTRACTOR_SUBMITTAL"], exclude_roles: ["COMPANY_STANDARD", "CRS_TEMPLATE"] } as typeof sw;
    documents.mockResolvedValue({ ok: true, data: [paper] });
    render(<SubmittalsLandingView onOpenRun={vi.fn()} workspace isAdmin />);
    // classic: a line under the list; the new look: the same sentence in the page's "What a review does" fold
    if (NEW_LOOK) expect(await screen.findByText("Each document is reviewed on its own with the Review button.")).toBeInTheDocument();
    else expect(await screen.findByTestId("review-each-line")).toHaveTextContent("Each document is reviewed on its own with the Review button.");
    expect(screen.queryByRole("button", { name: /Review all not reviewed/ })).toBeNull();
  });
});

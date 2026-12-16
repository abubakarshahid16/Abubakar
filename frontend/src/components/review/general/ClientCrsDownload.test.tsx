/** The client's seven-column comment sheet is its own download beside the team file (master plan, 6 Dec 2026, priority 1 item 3);
 *  a paper the company issued has the team file only. Invented values. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type GeneralReview, generalReview } from "../../../api/generalReview";
import { GeneralResults } from "./GeneralResults";

function review(over: Partial<GeneralReview> = {}): GeneralReview {
  return {
    paper_document_id: "doc_inv", run_id: "run_inv", method: "aim-1", mark: "AI, to be checked", status: "completed",
    identity: { kind: "datasheet", equipment_type: null, subject: null },
    counts: { points: 3, comments: 2, by_label: {}, boundary: "this paper, this review" },
    comments: [], points: [], books: [], not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: null, items: null, reused: null, built_from: null },
    cost: { usd: null }, completeness: { ok: true, page: 3, database: 3, file_rows: 3, sentence: null },
    ...over,
  } as GeneralReview;
}
const notSigned = (over: Record<string, unknown> = {}) => ({
  state: "not_signed", undecided: [], undecided_count: 0, codes: ["Approved"], can_sign: false, may_sign: false,
  may_sign_words: null, signed: null, ...over,
}) as unknown as GeneralReview["signoff"];

let sheet: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  sheet = vi.spyOn(generalReview, "sheet").mockResolvedValue({ ok: true, data: { blob: new Blob(["x"]), filename: "f.xlsx" } } as never);
  vi.spyOn(generalReview, "history").mockResolvedValue({ ok: true, data: { paper_document_id: "doc_inv", boundary: "x", runs: [] } } as never);
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
});
afterEach(() => vi.restoreAllMocks());

describe("the client's comment sheet", () => {
  it("is its own download, beside the team file", async () => {
    render(<GeneralResults review={review({ signoff: notSigned() })} howTab={null} onViewPage={() => undefined} />);
    expect(screen.getByTestId("general-download")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("general-crs"));
    await waitFor(() => expect(sheet).toHaveBeenCalledWith("doc_inv", "run_inv", "crs", false));
  });

  it("says team draft until the server says the review is signed (review of #2309)", () => {
    const { unmount } = render(<GeneralResults review={review({ signoff: notSigned() })} howTab={null} onViewPage={() => undefined} />);
    expect(screen.getByTestId("general-crs").textContent).toBe("Download client format (team draft)");
    unmount();
    const signed = { by: "Invented Engineer", at: "2026-12-01T10:00:00+00:00", code: "Approved", statement: null, copy_statement: "x" };
    render(<GeneralResults review={review({ signoff: notSigned({ state: "signed", signed }) })} howTab={null} onViewPage={() => undefined} />);
    expect(screen.getByTestId("general-crs").textContent).toBe("Download client format");
  });

  it("of a rough draft asks first, then downloads the comment sheet (not the team file)", async () => {
    render(<GeneralResults review={review({ engine: { local: true }, signoff: notSigned() })} howTab={null} onViewPage={() => undefined} />);
    fireEvent.click(screen.getByTestId("general-crs"));
    expect(screen.getByTestId("general-rough-confirm")).toBeInTheDocument();
    expect(sheet).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("general-rough-ok"));
    await waitFor(() => expect(sheet).toHaveBeenCalledWith("doc_inv", "run_inv", "crs", true));
  });

  it("is not offered for a paper the company issued: the team file only", () => {
    const words = "No contractor copy: COMPANY issued this paper, so its comments are internal (a contract gap); there is no contractor.";
    render(<GeneralResults review={review({ signoff: notSigned({ no_contractor_copy: words }) })} howTab={null} onViewPage={() => undefined} />);
    expect(screen.getByTestId("general-download")).toBeInTheDocument();
    expect(screen.queryByTestId("general-crs")).toBeNull();
  });

  it("shows the server's sentence when the sheet is refused", async () => {
    sheet.mockResolvedValue({ ok: false, error: { code: "crs_not_finished", message: "The client comment sheet was not given out: x." } } as never);
    render(<GeneralResults review={review({ signoff: notSigned() })} howTab={null} onViewPage={() => undefined} />);
    fireEvent.click(screen.getByTestId("general-crs"));
    expect(await screen.findByTestId("general-download-problem")).toHaveTextContent("was not given out");
  });
});

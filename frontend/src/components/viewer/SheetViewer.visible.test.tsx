// What must stay visible above the table (review of #2333). Invented data only.
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const sheetView = vi.fn();
vi.mock("../../api/generalReview", () => ({
  sheetView: (...a: unknown[]) => sheetView(...a),
  downloadGeneralSheetWithCode: vi.fn(),
}));
vi.mock("../../api/review", () => ({ reports: { view: vi.fn() } }));

import { SheetViewer, isProcessLine } from "./SheetViewer";

describe("what must stay visible", () => {
  it("keeps 'Steps that did not run' and a local rough-draft model line out of the fold; folds a plain model line", () => {
    expect(isProcessLine(["Steps that did not run", "The standards check did not run: the Claude app was not connected, so 4 clauses were not checked."])).toBe(false);
    expect(isProcessLine(["Model by step", "Rough draft by a local model on this computer (earlier version)."])).toBe(false);
    expect(isProcessLine(["Model by step", "invented-model-1"])).toBe(true);
  });

  it("shows the failed step in the open, not in the fold", async () => {
    sheetView.mockResolvedValue({ ok: true, data: { filename: "i.xlsx", copy: "team", statement: null, sheets: [{
      name: "Summary", headers: [], rows: [], hidden: [],
      lines: [["Method:", "aim-1"], ["Steps that did not run", "The standards check did not run: the Claude app was not connected, so 4 clauses were not checked."]],
    }] } });
    render(<SheetViewer documentId="d" runId="r" copy="team" title="CRS" onClose={() => {}} />);
    const line = await screen.findByText(/standards check did not run/);
    expect(line.closest("details")).toBeNull();
  });

  it("never hides the Rule: standard, clause line when the rule text is only a clause number", async () => {
    sheetView.mockResolvedValue({ ok: true, data: { filename: "i.xlsx", copy: "team", statement: null, sheets: [{
      name: "Comments", lines: [], hidden: [],
      headers: ["No.", "Severity", "Title", "Paper says", "Rule says", "We ask", "Page", "Standard", "Clause"],
      rows: [[1, "Major", "Invented", "v", "5.2", "c", 2, "INV-STD-9", "5.2"]],
    }] } });
    render(<SheetViewer documentId="d" runId="r" copy="team" title="CRS" onClose={() => {}} />);
    fireEventTab();
    expect(await screen.findByText(/^Rule: INV-STD-9, clause 5.2/)).toBeInTheDocument();
  });
});

function fireEventTab() { /* a single sheet opens on its first tab */ }

// "Open" beside each CRS download and each saved report (owner, 17 Dec 2026). Invented data only.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const sheetView = vi.fn();
const downloadGeneralSheetWithCode = vi.fn();
vi.mock("../../api/generalReview", () => ({
  sheetView: (...a: unknown[]) => sheetView(...a),
  downloadGeneralSheetWithCode: (...a: unknown[]) => downloadGeneralSheetWithCode(...a),
}));
const reportView = vi.fn();
vi.mock("../../api/review", () => ({ reports: { view: (...a: unknown[]) => reportView(...a) } }));

import { OpenSheet, SheetViewer } from "./SheetViewer";
import { OpenReport, reportPage } from "./ReportViewer";

const VIEW = {
  filename: "general-review-invented.xlsx",
  copy: "team",
  statement: "3 points reviewed, 3 in this file",
  sheets: [
    { name: "Summary", lines: [["Invented summary title"], ["Points", "3 points reviewed, 3 in this file"]], headers: [], rows: [], hidden: [] },
    {
      name: "Comments",
      lines: [["Comments: 2 of 3 points"]],
      // the team file's own comment headers (aim_review_sheet.COMMENT_HEADERS, a subset)
      headers: ["No.", "Severity", "Title", "Paper says", "Rule says", "We ask", "Page", "Status", "Lines", "Standard", "Clause"],
      rows: [
        [1, "Major", "Invented field", "Invented value 10 bar", "INV-STD-1 4.2: at least 12 bar", "Invented comment one", 2, "Open", "1", "INV-STD-1", "4.2"],
        [2, "Minor", null, null, null, "Invented comment two", null, null, "2", null, null],
      ],
      hidden: [8, 9, 10],
    },
    { name: "All points", lines: [], headers: ["No.", "Field"], rows: [[1, "Invented field A"], [2, "Invented field B"], [3, null]], hidden: [] },
  ],
};

beforeEach(() => {
  sheetView.mockReset();
  downloadGeneralSheetWithCode.mockReset();
  reportView.mockReset();
});

describe("SheetViewer", () => {
  it("shows the first-sheet statement, one tab per sheet, and rows as cards", async () => {
    sheetView.mockResolvedValue({ ok: true, data: VIEW });
    render(<SheetViewer documentId="doc_inv" runId="run_inv" copy="team" title="CRS for your team" onClose={() => {}} />);
    // the count is said once, in the box on top: the Summary's line repeating it is not drawn again
    expect(await screen.findAllByText(/3 points reviewed, 3 in this file/)).toHaveLength(1);
    expect(sheetView).toHaveBeenCalledWith("doc_inv", "run_inv", "team", false);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Summary", "Comments (2)", "All points (3)"]);
    expect(screen.getByText("Invented summary title")).toBeInTheDocument();
    fireEvent.click(tabs[1]);
    const rows = screen.getAllByTestId("sheet-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Invented comment one")).toBeInTheDocument();
    // a compact card: head line, comment, basis, what the paper says, the rest under More; each value the cell unchanged
    expect(within(rows[0]).getByText("Point 1 · Major · page 2 · Invented field")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Rule says: INV-STD-1 4.2: at least 12 bar")).toBeInTheDocument();
    // the standard and clause come from the file's hidden cells, exact; a row whose two cells are empty has no Rule line
    expect(within(rows[0]).getByText("Rule: INV-STD-1, clause 4.2")).toBeInTheDocument();
    expect(within(rows[1]).queryByText(/^Rule:/)).toBeNull();
    expect(within(rows[0]).getByText("Paper says: Invented value 10 bar")).toBeInTheDocument();
    expect(within(rows[0]).getByText("More (1)")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Open")).toBeInTheDocument(); // Status: not a slot, so under More with its header
    expect(within(rows[1]).getByText("Point 2 · Minor")).toBeInTheDocument();
    expect(within(rows[1]).queryByText(/Rule says|Paper says|More/)).toBeNull();
    // the file's hidden technical column stays hidden until asked for
    expect(within(rows[0]).queryByText("Lines")).toBeNull();
    fireEvent.click(screen.getByTestId("sheet-technical"));
    expect(within(screen.getAllByTestId("sheet-row")[0]).getByText("Lines")).toBeInTheDocument();
    // the raw hidden columns are still there, under their own headers, once asked for
    expect(within(screen.getAllByTestId("sheet-row")[0]).getByText("Standard")).toBeInTheDocument();
    expect(within(screen.getAllByTestId("sheet-row")[0]).getByText("Clause")).toBeInTheDocument();
  });

  it("a sheet of an unknown layout gets no slots: every column is listed in the open, under its own header", async () => {
    const odd = { ...VIEW, statement: null, sheets: [{ name: "Odd", lines: [], headers: ["Reference", "Code"], rows: [["Invented ref", "Invented code"]], hidden: [] }] };
    sheetView.mockResolvedValue({ ok: true, data: odd });
    render(<SheetViewer documentId="doc_inv" copy="team" title="Odd" onClose={() => {}} />);
    const row = (await screen.findAllByTestId("sheet-row"))[0];
    expect(within(row).getByText("Reference")).toBeInTheDocument();
    expect(within(row).getByText("Code")).toBeInTheDocument();
    expect(within(row).queryByText(/Basis|More/)).toBeNull();
  });

  it("downloads the same file from inside the viewer", async () => {
    sheetView.mockResolvedValue({ ok: true, data: VIEW });
    downloadGeneralSheetWithCode.mockResolvedValue({ message: null, code: null });
    render(<SheetViewer documentId="doc_inv" runId="run_inv" copy="crs" title="Client comment sheet" onClose={() => {}} />);
    fireEvent.click(await screen.findByTestId("sheet-download"));
    await waitFor(() => expect(downloadGeneralSheetWithCode).toHaveBeenCalledWith("doc_inv", "run_inv", "crs", false));
  });

  it("shows the completeness refusal in the server's own words", async () => {
    const sentence = "The counts differ: 6 points on the page, 5 rows in the file. Missing: point 4.";
    sheetView.mockResolvedValue({ ok: false, error: { code: "crs_not_finished", message: sentence } });
    render(<SheetViewer documentId="doc_inv" copy="team" title="CRS for your team" onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("asks the reader's word for a rough draft, then opens it", async () => {
    sheetView.mockResolvedValueOnce({ ok: false, error: { code: "confirm_required", message: "rough draft" } });
    sheetView.mockResolvedValueOnce({ ok: true, data: VIEW });
    render(<SheetViewer documentId="doc_inv" copy="team" title="CRS for your team" onClose={() => {}} />);
    fireEvent.click(await screen.findByTestId("sheet-rough-ok"));
    expect(await screen.findAllByRole("tab")).toHaveLength(3);
    expect(sheetView).toHaveBeenLastCalledWith("doc_inv", undefined, "team", true);
  });

  it("OpenSheet opens the viewer and closes it", async () => {
    sheetView.mockResolvedValue({ ok: true, data: VIEW });
    render(<OpenSheet documentId="doc_inv" copy="team" title="CRS for your team" ariaLabel="Open Team copy of invented.pdf" />);
    fireEvent.click(screen.getByRole("button", { name: "Open Team copy of invented.pdf" }));
    expect(await screen.findByTestId("sheet-viewer")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close (Esc)" }));
    expect(screen.queryByTestId("sheet-viewer")).toBeNull();
  });
});

describe("ReportViewer", () => {
  it("shows the report's HTML in a sandboxed frame", async () => {
    const view = { report_id: "rep_inv", html: "<h1>Evidence report</h1>", css: "h1{color:#123}", recreated: false };
    reportView.mockResolvedValue({ ok: true, data: view });
    const onDownload = vi.fn();
    render(<OpenReport reportId="rep_inv" title="Invented question" onDownload={onDownload} />);
    fireEvent.click(screen.getByTestId("report-open"));
    const frame = await screen.findByTestId("report-frame");
    expect(frame.getAttribute("sandbox")).toBe("");
    expect(frame.getAttribute("srcdoc")).toBe(reportPage(view));
    expect(reportPage(view)).toContain("<h1>Evidence report</h1>");
    fireEvent.click(screen.getByTestId("report-download"));
    expect(onDownload).toHaveBeenCalled();
  });

  it("says a refusal in the server's words", async () => {
    reportView.mockResolvedValue({ ok: false, error: { code: "not_found", message: "no report with that id" } });
    render(<OpenReport reportId="rep_gone" title="Invented question" />);
    fireEvent.click(screen.getByTestId("report-open"));
    expect(await screen.findByTestId("report-refused")).toHaveTextContent("no report with that id");
  });
});

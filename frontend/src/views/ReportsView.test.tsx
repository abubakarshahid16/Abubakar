/**
 * ReportsView: hidden reports are counted, never described; documents are named
 * by filename and sha256 prefix, never by id; drift is never hidden.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ReportsView, displayQuestion } from "./ReportsView";
import type { ReportRecord, ReportVerification } from "../types/api";
import { NEW_LOOK } from "../look";

const DOC_ID = "doc_7c1f9e2a4b3d";

function makeReport(over: Partial<ReportRecord> = {}): ReportRecord {
  return {
    id: "rep_01",
    question: "What dry film thickness does coating system 1 require?",
    resolved_question: null,
    created_at: "2026-09-04T09:12:33.120Z",
    page_count: 3,
    size_bytes: 184_320,
    report_sha256: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    owner_username: "ali",
    documents: [
      {
        document_id: DOC_ID,
        filename: "NORSOK-M-501-Rev5.pdf",
        sha256_prefix: "b02fb622b193",
        revision: null,
        approval_status: null,
        passages_cited: 2,
        text_source: "extracted",
      },
    ],
    not_implemented_sections: [],
    ...over,
  };
}

const intact: ReportVerification = {
  report_id: "rep_01",
  snapshot_intact: true,
  file_intact: true,
  evidence_drift: [],
};

function renderView(reports: ReportRecord[] | null, over: { suppressedCount?: number; onVerify?: () => Promise<ReportVerification> } = {}) {
  return render(
    <ReportsView
      reports={reports}
      onDownload={vi.fn()}
      onVerify={over.onVerify ?? vi.fn(async () => intact)}
      suppressedCount={over.suppressedCount ?? 0}
    />,
  );
}

describe("ReportsView: list states", () => {
  it("reports: null is a loading state", () => {
    renderView(null);
    expect(screen.getByRole("status")).toHaveTextContent(/Loading reports/);
    expect(screen.queryByText(/No reports yet/)).toBeNull();
  });

  it("reports: [] is the empty state, not a spinner", () => {
    const reports: ReportRecord[] = [];
    expect(reports).toHaveLength(0);
    renderView(reports);
    expect(screen.getByText("No reports yet")).toBeInTheDocument();
    expect(screen.queryByText(/Loading reports/)).toBeNull();
  });
});

describe("ReportsView: attribution and suppression", () => {
  it("never shows who made a report, by name or address, on its card (H's audit, 27 Nov 2026)", () => {
    renderView([makeReport({ owner_username: "someone@example.com" })]);
    expect(screen.queryByText(/someone@example\.com/)).toBeNull();
    expect(screen.queryByText(/authentication disabled/)).toBeNull();
  });


  it("suppressedCount: 2 renders a count line and names nothing", () => {
    renderView([makeReport()], { suppressedCount: 2 });
    const line = screen.getByRole("status");
    expect(line).toHaveTextContent(/2 reports are not shown/);
    expect(line).toHaveTextContent(/no longer open to you/);
  });

  it("suppressedCount: 0 renders no suppression line", () => {
    renderView([makeReport()], { suppressedCount: 0 });
    expect(screen.queryByText(/not shown because/)).toBeNull();
  });
});

describe("ReportsView: verification", () => {
  it("evidence_drift renders the changed-since-generated warning", async () => {
    const drifted: ReportVerification = { ...intact, evidence_drift: ["doc_x"] };
    expect(drifted.evidence_drift).toHaveLength(1);
    const user = userEvent.setup();
    renderView([makeReport()], { onVerify: vi.fn(async () => drifted) });
    await user.click(screen.getByRole("button", { name: /^Verify/ }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/1 cited document has changed since this report was made/);
    expect(screen.queryByText(/All cited documents are unchanged/)).toBeNull();
  });

  it("a PDF that is only missing from this computer is said so, never called changed, and raises no alert (H's read of #1979)", async () => {
    const user = userEvent.setup();
    renderView([makeReport({ file_available: false, recreation_available: true })], { onVerify: vi.fn(async () => ({ ...intact, file_intact: false })) });
    await user.click(screen.getByRole("button", { name: /^Verify/ }));
    expect(await screen.findByTestId("verify-file-missing")).toHaveTextContent("The original PDF is not on this computer, so it cannot be checked.");
    expect(screen.queryByText(/PDF changed since it was made/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a PDF that is here but changed is said, as a problem", async () => {
    const user = userEvent.setup();
    renderView([makeReport()], { onVerify: vi.fn(async () => ({ ...intact, file_intact: false })) });
    await user.click(screen.getByRole("button", { name: /^Verify/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("PDF changed since it was saved. Do not rely on it.");
  });

  it("an intact report with no drift is a status, not an alert", async () => {
    const user = userEvent.setup();
    renderView([makeReport()]);
    await user.click(screen.getByRole("button", { name: /^Verify/ }));
    expect(await screen.findByText(/All cited documents are unchanged/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("ReportsView: document naming", () => {
  it("renders the sha256 prefix and never the document_id", () => {
    const r = makeReport();
    expect(r.documents[0].document_id).toBe(DOC_ID);
    expect(r.documents[0].sha256_prefix).toBe("b02fb622b193");
    const { container } = renderView([r]);
    const li = screen.getByText("NORSOK-M-501-Rev5.pdf").closest("li")!;
    expect(within(li).getByText("b02fb622b193")).toBeInTheDocument();
    expect(container.textContent).not.toContain(DOC_ID);
  });

  it("lists not_implemented_sections by name", () => {
    const r = makeReport({ not_implemented_sections: ["gap_analysis", "market_summary"] });
    expect(r.not_implemented_sections.length).toBeGreaterThan(0);
    renderView([r]);
    expect(screen.getByText(/Outside this report/)).toBeInTheDocument();
    expect(screen.getByText(/This single-answer PDF does not include:/)).toBeInTheDocument();
    expect(screen.getByText(/gap_analysis, market_summary/)).toBeInTheDocument();
  });
});

describe("a report's title (order 88c, #1097)", () => {
  it("is shown without the stray backslash typed before Enter", () => {
    renderView([makeReport({ question: "Which coating does this require?\\ " })]);
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Which coating does this require?");
  });

  it("keeps a backslash inside the text, and adds no 'Read as' line for the same question", () => {
    expect(displayQuestion("C:\\data path?\\\\")).toBe("C:\\data path?");
    renderView([makeReport({ question: "Same?\\", resolved_question: "Same?" })]);
    expect(screen.queryByText(/Read as/)).toBeNull();
  });
});

describe("V1: one date format and a plain word for a document with no passage", () => {
  it("shows the time as '4 Sep 2026, HH:MM', not a raw UTC string", () => {
    renderView([makeReport()]);
    expect(screen.queryByText(/2026-09-04/)).toBeNull();
    expect(screen.getByText(/4 Sep 2026, \d{2}:\d{2}/)).toBeInTheDocument();
  });

  it("does not print '0 passages' for a cited document; it says no passage is quoted", () => {
    const doc = makeReport().documents[0];
    renderView([makeReport({ documents: [{ ...doc, passages_cited: 0 }] })]);
    expect(screen.queryByText(/\b0 quoted parts?\b/)).toBeNull();
    expect(screen.getByText(/listed, but not quoted here/)).toBeInTheDocument();
  });

  it("still counts passages when there are some", () => {
    renderView([makeReport()]);
    expect(screen.getByText(/· 2 quoted parts/)).toBeInTheDocument();
  });
});


describe("V2: a report whose file is missing", () => {
  it("says File missing and offers no Download; one with its file keeps Download", () => {
    renderView([makeReport({ file_available: false })]);
    expect(screen.getByText(/File missing/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });
  it("keeps Download when the file is there or the server did not say", () => {
    renderView([makeReport({ file_available: true }), makeReport({ id: "rep_02" })]);
    expect(screen.getAllByRole("button", { name: "Download" })).toHaveLength(2);
  });
});

describe.runIf(NEW_LOOK)("a recreated copy is said once, not on every row (H's audit 42, new look)", () => {
  const ROW_LINE = "Original PDF missing. This copy uses the saved sources.";
  it("says it once above the list when every report is a recreated copy, and no row repeats it", () => {
    renderView([makeReport({ id: "r1", recreation_available: true }), makeReport({ id: "r2", recreation_available: true })]);
    expect(screen.getAllByText(/The original PDFs of these reports are not on this computer/)).toHaveLength(1);
    expect(screen.queryByText(ROW_LINE)).toBeNull();
  });
  it("says it on each such row, in plain grey, when only some are", () => {
    renderView([makeReport({ id: "r1", recreation_available: true }), makeReport({ id: "r2", recreation_available: false })]);
    expect(screen.queryByText(/The original PDFs of these reports are not on this computer/)).toBeNull();
    expect(screen.getAllByText(ROW_LINE)).toHaveLength(1);
    expect(screen.getByText(ROW_LINE).className).not.toContain("text-warn-500");
  });
});


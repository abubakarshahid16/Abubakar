/** The Hub's short answer when Claude opened the papers itself: shown whole, with its sources, and no empty card beside it. Invented papers only. */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { AnalysisModeScreen } from "../AnalysisModeScreen";
import { resetAnalysisScreen } from "./analysisStore";

const read = {
  headline: "Spare parts for two years of operation.",
  cards: [{ title: "Two years", text: "The contractor delivers them before handover.", tag: "", tone: "info", questions: [], proven: true, on_record: 0 }],
  why: "", decide: { what: "", who: "" }, against: "A later letter may change it.", limits: "", chart: null,
  evidence: [{ n: 1, name: "INV-SCOPE-1, clause 4.2, page 9", document_id: "d1", page: 9, clause: "4.2", quote: "spare parts for two years of operation", found: true }],
  unchecked: [], seconds: 40, papers: 1, pages: 1, questions: 0, closed: 0,
};

afterEach(() => { cleanup(); resetAnalysisScreen(); vi.unstubAllGlobals(); });

it("shows the answer once, its proof, and that an engineer checks it", async () => {
  const body = {
    question: "q", analysis: read, evidence_ledger: [], papers_not_given: [], named_documents_not_read: [], summary: null, summary_truncated: false, summary_cited_evidence_ids: [],
    documented_findings: [], rejected_citations: [], evidence_removed: [], refusal: null, removed: [], not_implemented_sections: [], applied_scope: null,
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(String(url).includes("/analysis/summary") ? body : { items: [], documents: [], total: 0 }), { status: 200, headers: { "Content-Type": "application/json" } })));
  render(<AnalysisModeScreen />);
  await userEvent.type(screen.getByRole("textbox", { name: /question/i }), "Which spare parts?");
  await userEvent.click(screen.getByRole("button", { name: /get the answer/i }));
  expect(await screen.findByRole("heading", { name: read.headline })).toBeInTheDocument();
  expect(screen.getByText(/spare parts for two years of operation/)).toBeInTheDocument();
  expect(screen.getByText(/An engineer checks it/)).toBeInTheDocument();
  expect(screen.queryByText(/No answer could be written/)).toBeNull();
});

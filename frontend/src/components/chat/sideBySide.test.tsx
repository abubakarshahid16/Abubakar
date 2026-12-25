/**
 * 5. Chat citations open the R21 side-by-side view (owner, 2 Dec 2026): the cited page of the source's own document, the words
 * the answer stood on boxed, and the right pane saying why no rule book clause is beside it. Invented values only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AnswerPassage } from "../../types/api";
import { EvidencePanel } from "./EvidencePanel";
import { SourcePreview } from "./SourcePreview";

const evidencePage = vi.fn();
vi.mock("../../api/evidencePage", () => ({ fetchEvidencePage: (...a: unknown[]) => evidencePage(...a) }));
vi.mock("../useAuthedImage", () => ({
  useAuthedImage: () => ({ src: "blob:plain", loading: false, failed: false, answerLocated: null, marksLocated: null, marksTotal: null }),
}));

const passage = {
  chunk_id: "c1", document_id: "doc_inv", filename: "INVENTED-STD-001.pdf",
  page_start: 7, page_end: 7, section: null, text: "Before. The invented limit shall be 42 units. After.",
  highlight: [8, 45], match_span: null, chunks_joined: 1, text_source: "extracted",
  ocr_min_conf: null, ocr_alphabet_violations: 0, ocr_alphabet_sample: null,
  kind: "prose", score: 1, identifier_hits: [],
} as unknown as AnswerPassage;

beforeEach(() => {
  evidencePage.mockReset();
  evidencePage.mockResolvedValue({ url: "blob:p7", located: true, box: "quote", page: 7, scanned: false, refused: null });
});

describe("5. chat citations", () => {
  it("the sources panel opens the cited page, the answering words boxed, and says why no rule book page is beside it", async () => {
    render(<EvidencePanel passages={[passage]} selected={0} onSelect={() => {}} onClose={() => {}} question="invented question" />);
    fireEvent.click(screen.getByRole("button", { name: "Side by side" }));
    const view = await screen.findByTestId("side-by-side");
    expect(view.closest(".app-page")).not.toBeNull(); // outside `main` its two columns (`lg:`) need a measure of their own
    await waitFor(() => expect(evidencePage).toHaveBeenCalledTimes(1));
    expect(evidencePage).toHaveBeenCalledWith({ documentId: "doc_inv", page: 7, quote: "The invented limit shall be 42 units.", clause: null });
    const source = within(within(view).getByRole("group", { name: "The source" }));
    expect(source.getByText("INVENTED-STD-001.pdf, page 7")).toBeInTheDocument();
    expect(await source.findByText("The cited text is boxed on the page.")).toBeInTheDocument();
    expect(within(view).getByTestId("side-missing")).toHaveTextContent("no rule book clause is paired with it, so only this page is shown");
  });

  it("a source preview has a Side by side button on a page it can show, and none on a Word passage", () => {
    const go = vi.fn();
    const { rerender } = render(<SourcePreview source={{ n: 1, meta: null, passage }} onOpenPage={() => {}} onSideBySide={go} onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Side by side" }));
    expect(go).toHaveBeenCalledTimes(1);
    rerender(<SourcePreview source={{ n: 1, meta: null, passage: { ...passage, locator: "4.2 > para 3" } }} onOpenPage={() => {}} onSideBySide={go} onClose={() => {}} />);
    expect(screen.queryByRole("button", { name: "Side by side" })).toBeNull();
  });
});

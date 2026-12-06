/** Walk finding W18: a document card offers "Review" when the page can start a review, and hands over its own document. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DocumentCard, type DocumentActions } from "./DocumentCard";
import type { DocumentRecord } from "../types/api";

function makeDoc(): DocumentRecord {
  return {
    id: "doc_3333", filename: "invented.pdf", sha256: "c".repeat(64), size_bytes: 1024, page_count: 4,
    pages_done: 4, chunk_count: 3, chunk_count_total: 3, disciplines: ["Civil"], embedded_count: 3,
    status: "ready", needs_ocr_pages: 0, recognised_pages: 0, equation_pages: 0, error: null,
    pages_excluded: 0, pages_excluded_characters: 0, pages_excluded_with_clause_headings: 0,
    uploaded_at: "2026-12-02T00:00:00Z", indexed_at: "2026-12-02T01:00:00Z",
  };
}

function actions(): DocumentActions {
  return {
    onInspect: vi.fn(), onExcluded: vi.fn(), onPages: vi.fn(), onPreview: vi.fn(), onDetails: vi.fn(),
    onExtract: vi.fn(), onChunk: vi.fn(), onEmbed: vi.fn(), onDelete: vi.fn(), busy: null,
  };
}

describe("Review on a card", () => {
  it("offers Review when the page can review, and hands over this document", () => {
    const a = { ...actions(), onReview: vi.fn() };
    render(<DocumentCard doc={makeDoc()} actions={a} />);
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(a.onReview).toHaveBeenCalledWith(expect.objectContaining({ id: "doc_3333" }));
  });

  it("draws no Review button when the page gave no way to review", () => {
    render(<DocumentCard doc={makeDoc()} actions={actions()} />);
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });
});

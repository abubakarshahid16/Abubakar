/** "Stop reading this document" while it is being read, and "Read this document again" once stopped
 *  (owner order of 2 Dec 2026). Shown on the row in both looks; nothing else changes on the card. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DocumentCard, type DocumentActions } from "./DocumentCard";
import { plainProgressLine, presentStatus } from "./documentStatus";
import type { DocumentRecord } from "../types/api";

function makeDoc(over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id: "doc_2222", filename: "invented.pdf", sha256: "b".repeat(64), size_bytes: 1024, page_count: 400,
    pages_done: 64, chunk_count: 0, chunk_count_total: 0, disciplines: ["Civil"], embedded_count: 0,
    status: "extracting", needs_ocr_pages: 0, recognised_pages: 0, equation_pages: 0, error: null,
    pages_excluded: 0, pages_excluded_characters: 0, pages_excluded_with_clause_headings: 0,
    uploaded_at: "2026-12-02T00:00:00Z", indexed_at: null, ...over,
  };
}

function actions(): DocumentActions {
  return {
    onInspect: vi.fn(), onExcluded: vi.fn(), onPages: vi.fn(), onPreview: vi.fn(), onDetails: vi.fn(),
    onExtract: vi.fn(), onChunk: vi.fn(), onEmbed: vi.fn(), onDelete: vi.fn(),
    onStopReading: vi.fn(), onReadAgain: vi.fn(), busy: null,
  };
}

describe("stopping and restarting a document's reading", () => {
  it("offers Stop while it is being read, and calls it for this document", () => {
    const a = actions();
    render(<DocumentCard doc={makeDoc()} actions={a} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop reading this document" }));
    expect(a.onStopReading).toHaveBeenCalledWith(expect.objectContaining({ id: "doc_2222" }));
    expect(screen.queryByRole("button", { name: "Read this document again" })).toBeNull();
  });

  it("offers Read again once stopped, and says it stopped", () => {
    const a = actions();
    const doc = makeDoc({ status: "stopped" });
    render(<DocumentCard doc={doc} actions={a} />);
    fireEvent.click(screen.getByRole("button", { name: "Read this document again" }));
    expect(a.onReadAgain).toHaveBeenCalledTimes(1);
    expect(presentStatus(doc)).toEqual({ label: "reading stopped", tone: "warning", answerable: false });
    expect(plainProgressLine(doc)).toBe("400 pages · reading stopped");
  });

  it("offers neither on a finished document", () => {
    render(<DocumentCard doc={makeDoc({ status: "ready", indexed_at: "2026-12-02T01:00:00Z" })} actions={actions()} />);
    expect(screen.queryByRole("button", { name: "Stop reading this document" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Read this document again" })).toBeNull();
  });
});

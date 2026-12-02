import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { api } from "../api/client";
import type { DocumentRecord } from "../types/api";
import { isWorkbook } from "./DocumentPreview";
import { RenameDocument } from "./RenameDocument";

const doc = {
  id: "doc_1", filename: "auto-made-name.pdf", sha256: "a".repeat(64),
  size_bytes: 10, page_count: 4, pages_done: 4, chunk_count: 3,
  chunk_count_total: 5, disciplines: [], embedded_count: 3,
  status: "ready", needs_ocr_pages: 0, recognised_pages: 0, equation_pages: 0,
  error: null, uploaded_at: "2026-09-18T00:00:00Z", indexed_at: null,
} as DocumentRecord;

const history = { document_id: "doc_1", shown_name: "auto-made-name.pdf", history: [
  { old_name: "auto-made-name.pdf", new_name: "Pump datasheet", renamed_by: "u1", renamed_by_name: "Sana", renamed_at: "2026-12-02T10:00:00Z" }] };

describe("RenameDocument", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows the history and sends the new name", async () => {
    vi.spyOn(api, "documentNameHistory").mockResolvedValue({ ok: true, data: history });
    const rename = vi.spyOn(api, "renameDocument").mockResolvedValue({ ok: true, data: { document_id: "doc_1", name: "Pump datasheet B", changed: true } });
    const done = vi.fn();
    render(<RenameDocument doc={doc} onRenamed={done} />);
    expect(await screen.findByText(/Renamed by Sana on .*; was: auto-made-name\.pdf/)).toBeTruthy();
    const button = screen.getByRole("button", { name: "Rename" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Pump datasheet B" } });
    fireEvent.click(button);
    await waitFor(() => expect(rename).toHaveBeenCalledWith("doc_1", "Pump datasheet B"));
    await waitFor(() => expect(done).toHaveBeenCalledWith("Pump datasheet B"));
    expect(await screen.findByText(/The name is changed/)).toBeTruthy();
  });

  it("says in words when the server refuses", async () => {
    vi.spyOn(api, "documentNameHistory").mockResolvedValue({ ok: true, data: { ...history, history: [] } });
    vi.spyOn(api, "renameDocument").mockResolvedValue({ ok: false, disconnected: false, error: { code: "editor_only", message: "renaming a document needs the library editor permission" } as never });
    render(<RenameDocument doc={doc} />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Other" } });
    fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    expect(await screen.findByText(/needs the library editor permission/)).toBeTruthy();
  });
});

describe("the kind of a renamed document follows its automatic name", () => {
  it("a workbook renamed without .xlsx is still a workbook; a PDF renamed x.xlsx is not", () => {
    expect(isWorkbook({ filename: "Pump list", automatic_name: "list.xlsx" })).toBe(true);
    expect(isWorkbook({ filename: "Pump list.xlsx", automatic_name: "list.pdf" })).toBe(false);
    expect(isWorkbook({ filename: "old.xlsx" })).toBe(true);
  });
});

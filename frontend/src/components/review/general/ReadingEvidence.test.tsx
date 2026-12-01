/** The evidence of the reading: what the server stored, shown as it is; a failed or odd answer is said, never a crash. Invented values. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ReadingEvidence } from "./ReadingEvidence";

const reading = vi.fn();
vi.mock("../../../api/documents", async (original) => ({ ...(await original<object>()), documentReading: (id: string, page: number) => reading(id, page) }));
vi.mock("../../useAuthedImage", () => ({ useAuthedImage: () => ({ src: null, loading: false, failed: true }) }));

const part = (over: object) => ({ kind: "picture", number: 1, page: 1, state: "read", method: "read from its picture by Claude (through MCP), AI, to be checked", reason: "", text: "what it is: table\nA | B", ...over });
const answer = (page: number, parts: object[] = []) => ({ ok: true, data: {
  document_id: "doc_x", boundary: "this document", total_pages: 2, limit: 1, offset: page - 1,
  pages: [{ page, method: "text in the file", characters: 1234, text: `invented words of page ${page}`, tables: 1, mostly_equations: false, parts }],
  parts_with_no_page: [part({ kind: "footnote", method: "read from the file by code", text: "an invented note" })],
  part_counts: { picture: { read: 1, not_readable: 1 }, footnote: { read: 1 } },
} });

afterEach(() => { cleanup(); reading.mockReset(); });

describe("ReadingEvidence", () => {
  it("shows a page's text, how it was read, and each part with its reading or why it was not read", async () => {
    reading.mockResolvedValue(answer(1, [part({}), part({ number: 2, state: "not_readable", text: "", reason: "its format cannot be opened here" })]));
    render(<ReadingEvidence documentId="doc_x" />);
    await waitFor(() => expect(screen.getByTestId("reading-evidence")).toBeTruthy());
    expect(screen.getByTestId("reading-method").textContent).toContain("How: text in the file. 1,234 characters; 1 table found");
    expect(screen.getByTestId("reading-text").textContent).toBe("invented words of page 1");
    const parts = screen.getAllByTestId("reading-part").map((x) => x.textContent ?? "");
    expect(parts[0]).toContain("Picture 1: read from its picture by Claude");
    expect(parts[0]).toContain("A | B");
    expect(parts[1]).toContain("Picture 2: not read");
    expect(parts[1]).toContain("its format cannot be opened here");
    expect(screen.getByTestId("reading-no-page").textContent).toContain("Footnote 1: read from the file by code");
    expect(screen.getByTestId("reading-evidence").textContent).toContain("pictures: 1 of 2 read; footnotes: 1 of 1 read");
    expect(screen.getByTestId("reading-no-image")).toBeTruthy();
  });

  it("moves page by page and asks the server for that page only", async () => {
    reading.mockImplementation((_id: string, page: number) => Promise.resolve(answer(page)));
    render(<ReadingEvidence documentId="doc_x" />);
    await waitFor(() => expect(screen.getByTestId("reading-page").textContent).toBe("Page 1 of 2"));
    fireEvent.click(screen.getByText("Next page"));
    await waitFor(() => expect(screen.getByTestId("reading-text").textContent).toBe("invented words of page 2"));
    expect(reading).toHaveBeenLastCalledWith("doc_x", 2);
  });

  it("says so when a page cannot be loaded or has another shape, and the reader can still move on", async () => {
    reading.mockImplementation((_id: string, page: number) => Promise.resolve(page === 1 ? { ok: true, data: { pages: "no" } } : answer(page)));
    render(<ReadingEvidence documentId="doc_x" />);
    await waitFor(() => expect(screen.getByTestId("reading-failed")).toBeTruthy());
    fireEvent.click(screen.getByText("Next page"));
    await waitFor(() => expect(screen.getByTestId("reading-text").textContent).toBe("invented words of page 2"));
  });

  it("never shows one page's text under another page's number while the next page is loading", async () => {
    let release: (v: unknown) => void = () => {};
    reading.mockImplementation((_id: string, page: number) => (page === 1 ? Promise.resolve(answer(1)) : new Promise((r) => { release = r; })));
    render(<ReadingEvidence documentId="doc_x" />);
    await waitFor(() => expect(screen.getByTestId("reading-text").textContent).toBe("invented words of page 1"));
    fireEvent.click(screen.getByText("Next page"));
    await waitFor(() => expect(screen.getByTestId("reading-loading")).toBeTruthy());
    expect(screen.queryByTestId("reading-text")).toBeNull();
    release(answer(2));
    await waitFor(() => expect(screen.getByTestId("reading-text").textContent).toBe("invented words of page 2"));
  });
});

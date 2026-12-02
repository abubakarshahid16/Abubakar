/** Page by page: the server's own sentences, the totals, and a failed or odd answer said plainly. Invented values. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PagesUnderstoodPanel } from "./PagesUnderstood";

const pages = vi.fn();
vi.mock("../../../api/documents", async (original) => ({ ...(await original<object>()), pagesOf: (id: string) => pages(id) }));


const row = (page: number, how: string, sentence: string, over: object = {}) => ({ page, how, why: null, part_not_read: null, comments: 0, tags: 0, not_recorded_by_run: false, sentence, ...over });
const answer = (n = 3, extra: object = {}) => ({ ok: true, data: {
  run_id: "r1", record: "listed", record_words: null,
  pages: [
    row(1, "text layer", "Page 1: read from its text; 2 comments come from it"),
    row(2, "not read", "Page 2: not read: its picture reading failed", { why: "its picture reading failed" }),
    ...Array.from({ length: n - 2 }, (_, i) => row(i + 3, "text layer", `Page ${i + 3}: read from its text; no comment comes from it`)),
  ],
  other_parts_not_read: [{ where: "picture 1", why: "picture_format", sentence: "Picture 1 was not read: its format cannot be opened on this computer." }],
  totals: { pages: n, read: n - 1, not_read: 1, picture_part_not_read: 0, comments_on_pages: 2, comments_sent: 2, comments_without_page: 0 },
  ...extra,
} });

afterEach(() => { cleanup(); pages.mockReset(); });

describe("PagesUnderstoodPanel", () => {
  it("shows the totals, each page's sentence and the parts not read", async () => {
    pages.mockResolvedValue(answer());
    render(<PagesUnderstoodPanel runId="r1" />);
    await waitFor(() => expect(screen.getByTestId("pages-understood")).toBeTruthy());
    expect(pages).toHaveBeenCalledWith("r1");
    expect(screen.getByTestId("pages-understood-totals").textContent).toContain("2 of 3 pages read; 1 not read.");
    const rows = screen.getAllByTestId("pages-understood-row").map((x) => x.textContent);
    expect(rows[0]).toBe("Page 1: read from its text; 2 comments come from it.");
    expect(rows[1]).toBe("Page 2: not read: its picture reading failed.");
    expect(screen.getByTestId("pages-understood-other").textContent).toContain("Picture 1 was not read");
  });

  it("says when the review did not record its unread pages, and pages long lists", async () => {
    pages.mockResolvedValue(answer(60, { record: "not_recorded", record_words: "This review did not record which pages it could not read." }));
    render(<PagesUnderstoodPanel runId="r1" />);
    await waitFor(() => expect(screen.getByTestId("pages-understood-record").textContent).toContain("did not record"));
    const first = screen.getByTestId("pages-understood-totals").textContent ?? "";
    expect(first).toContain("This review did not record which pages it read. The library holds text for 59 of 60 pages.");
    expect(first).not.toContain("pages read;");
    expect(screen.getAllByTestId("pages-understood-row")).toHaveLength(25);
    fireEvent.click(screen.getByText(/Show 25 more/));
    expect(screen.getAllByTestId("pages-understood-row")).toHaveLength(50);
  });

  it("says plainly when the list cannot be loaded", async () => {
    pages.mockResolvedValue({ ok: false, error: { code: "not_found", message: "x" } });
    render(<PagesUnderstoodPanel runId="r1" />);
    await waitFor(() => expect(screen.getByTestId("pages-understood-failed").textContent).toContain("could not be loaded"));
  });
});

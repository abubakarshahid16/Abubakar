/** Documents held twice on the Administration page (corrective action 3, owner 2 Dec 2026). Invented documents only. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DuplicatesSection } from "./DuplicatesSection";

const req = vi.hoisted(() => vi.fn());
vi.mock("../../api/core", async (importOriginal) => ({ ...(await importOriginal<object>()), request: (...a: unknown[]) => req(...a) }));

const ok = (data: unknown) => ({ ok: true, data });
const zero = { linked: 0, suggested: 0, confirmed: 0, undone: 0, withdrawn: 0 };
const side = (id: string, name: string, pages: number) => ({ id, name, held: true, pages, number: "INV-0001", revision: "A" });

function serve() {
  let state = "linked";
  req.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/admin/duplicates/count") {
      return ok({
        links: { same_content: { ...zero, linked: state === "linked" ? 1 : 0 }, near_same_content: zero, part_of: zero, revision_of: zero },
        progress: { documents: 12, to_fingerprint: 0, to_check: 3, paused: false, switched_on: true },
      });
    }
    if (path.startsWith("/admin/duplicates?") || path === "/admin/duplicates") {
      return ok({ links: [{
        id: 7, relation: "same_content", state, document: side("d2", "copy-of-sheet.pdf", 5), other: side("d1", "sheet.pdf", 5),
        pages_matched: 5, pages_close: 0, numbers_differ: false, words: "Same content as sheet.pdf (5 of 5 pages match)",
        found_at: "2026-12-02T10:00:00+00:00", decided_by: null,
      }], total: 1 });
    }
    if (path === "/admin/duplicates/7/undo" && init?.method === "POST") { state = "undone"; return ok({ id: 7, state, changed: true }); }
    return { ok: false, disconnected: false, error: { code: "not_found", message: "no" } };
  });
}

describe("Documents held twice", () => {
  beforeEach(() => { req.mockReset(); });

  it("lists a link with its evidence, says how far the check is, and undoes a link through the route", async () => {
    serve();
    render(<DuplicatesSection />);
    expect(await screen.findByTestId("admin-duplicates-progress")).toHaveTextContent("3 of 12 documents still to compare (when the app is idle).");
    expect(screen.getByTestId("admin-duplicates-progress")).toHaveTextContent("Same content: 1.");
    const row = (await screen.findByText("Same content as sheet.pdf (5 of 5 pages match).")).closest("tr")!;
    expect(row).toHaveTextContent("copy-of-sheet.pdf (INV-0001, revision A, 5 pages)");
    await userEvent.click(within(row).getByRole("button", { name: "Undo the link" }));
    expect(req).toHaveBeenCalledWith("/admin/duplicates/7/undo", { method: "POST" });
    expect(await screen.findByText("Undone")).toBeInTheDocument();
    expect(screen.getByText(/Nothing is deleted or merged/)).toBeInTheDocument();
  });

  it("shows nothing when the server has no such list (switched off, or an older app)", async () => {
    req.mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "no" } });
    const { container } = render(<DuplicatesSection />);
    await vi.waitFor(() => expect(req).toHaveBeenCalled());
    await vi.waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});

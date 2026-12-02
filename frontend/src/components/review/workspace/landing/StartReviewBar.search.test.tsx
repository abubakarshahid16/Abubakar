/** The picker's find box asks the server, so a paper outside the newest ones the page loaded can still be chosen. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../../../../api/client";
import type { DocumentRecord } from "../../../../types/api";
import { StartReviewBar } from "./StartReviewBar";

vi.mock("../ReviewAgainButton", () => ({ ReviewAgainButton: () => <button type="button">Start review</button> }));
vi.mock("../../../../api/roleSuggestion", () => ({
  roleSuggestionSwitch: () => Promise.resolve({ enabled: true, review_roles: ["CONTRACTOR_SUBMITTAL"], exclude_roles: ["COMPANY_STANDARD"] }),
}));

const doc = (id: string, name: string, auto?: string): DocumentRecord =>
  ({ id, filename: name, automatic_name: auto ?? name, document_role: null, uploaded_at: "2026-11-18T08:00:00Z", indexed_at: null }) as unknown as DocumentRecord;

describe("StartReviewBar find box", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("finds an older paper the page did not load, by its shown name or its automatic name", async () => {
    const server = vi.spyOn(api, "documents").mockImplementation(async (opts) => ({
      ok: true,
      data: (opts?.q ?? "").toLowerCase().includes("valve") ? [doc("old", "Valve datasheet", "auto-v1.pdf")] : [],
    }) as never);
    render(<StartReviewBar documents={[doc("new1", "recent-a.pdf")]} submittalsTotal={293} runs={[]} onStarted={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Find a document by file name"), "valve");
    const select = screen.getByLabelText("Choose a paper");
    await waitFor(() => expect(within(select).getAllByRole("option").map((o) => o.textContent)).toContain("Valve datasheet"));
    expect(server).toHaveBeenCalledWith(expect.objectContaining({ q: "valve", exclude_role: ["COMPANY_STANDARD"] }));
  });

  it("offers only what the server returns: a paper the caller may not read never appears", async () => {
    vi.spyOn(api, "documents").mockResolvedValue({ ok: true, data: [] } as never);
    render(<StartReviewBar documents={[doc("new1", "recent-a.pdf")]} submittalsTotal={2} runs={[]} onStarted={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Find a document by file name"), "secret");
    await waitFor(() => expect(api.documents).toHaveBeenCalled());
    expect(within(screen.getByLabelText("Choose a paper")).getAllByRole("option").map((o) => o.textContent)).toEqual(["No file name matches"]);
  });
});

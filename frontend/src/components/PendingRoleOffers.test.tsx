/** The Documents page offer for papers with no role: shown only when there is one; never a role until the button is pressed. */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

let offers: unknown = null;
const setRoleBulk = vi.fn();
vi.mock("../api/roleSuggestion", async (orig) => ({
  ...(await orig<typeof import("../api/roleSuggestion")>()),
  pendingRoleSuggestions: () => Promise.resolve(offers),
}));
vi.mock("../api/documents", () => ({ classification: { setRoleBulk: (...a: unknown[]) => setRoleBulk(...a) } }));

import { PendingRoleOffers } from "./PendingRoleOffers";

const group = { scope: "package", role: "CONTRACT_DOCUMENT", kind: "contract", count: 3, sent: 3, guesses: 1, parent_id: "p", document_ids: ["a", "b", "c"] };

beforeEach(() => {
  offers = null;
  setRoleBulk.mockReset();
  setRoleBulk.mockResolvedValue({ ok: true, data: { failed: [] } });
});

describe("PendingRoleOffers", () => {
  it("shows nothing when there is no offer", async () => {
    offers = { can_confirm: true, total: 0, groups: [] };
    const { container } = render(<PendingRoleOffers />);
    await new Promise((r) => setTimeout(r, 0));
    expect(container.innerHTML).toBe("");
  });

  it("offers one role for the whole split file and writes nothing until the button is pressed", async () => {
    offers = { can_confirm: true, total: 3, groups: [group] };
    const done = vi.fn();
    render(<PendingRoleOffers onDone={done} />);
    expect(await screen.findByTestId("pending-role-offer")).toHaveTextContent(
      "3 parts of one split file (read as contract documents); 1 is a guess from the opening words. Suggested use: contract document.",
    );
    expect(setRoleBulk).not.toHaveBeenCalled();
    offers = { can_confirm: true, total: 0, groups: [] };
    await userEvent.click(screen.getByRole("button", { name: "Save this for these 3" }));
    await waitFor(() => expect(setRoleBulk).toHaveBeenCalledWith({ document_ids: ["a", "b", "c"], document_role: "CONTRACT_DOCUMENT" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
  });

  it("never claims two roles for the same look: each group names its own description and its one role", async () => {
    const loose = { ...group, scope: "package" as const, role: "CONTRACTOR_SUBMITTAL", kind: "procedure", count: 4, guesses: 0 };
    const parts = { ...group, scope: "loose" as const, role: "CONTRACT_DOCUMENT", kind: "procedure", count: 4, guesses: 0, parent_id: null, contract_part: true };
    offers = { can_confirm: true, total: 8, groups: [parts, loose] };
    render(<PendingRoleOffers />);
    const rows = await screen.findAllByTestId("pending-role-offer");
    expect(rows[0]).toHaveTextContent("4 papers with no use chosen (read as procedures that are parts of a contract). Suggested use: contract document.");
    expect(rows[1]).toHaveTextContent("4 parts of one split file (read as procedures). Suggested use: contractor submittal.");
    expect(rows[1]).not.toHaveTextContent("Set the role");
  });

  it("says the real number sent when a group is past the cap", async () => {
    offers = { can_confirm: true, total: 900, groups: [{ ...group, count: 900, sent: 500 }] };
    render(<PendingRoleOffers />);
    expect(await screen.findByRole("button", { name: "Save this for the first 500 of 900" })).toBeInTheDocument();
  });

  it("gives a person who is not an administrator the words and no button", async () => {
    offers = { can_confirm: false, total: 3, groups: [group] };
    render(<PendingRoleOffers />);
    expect(await screen.findByText(/An administrator can set it/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says when some papers did not get the role", async () => {
    offers = { can_confirm: true, total: 3, groups: [group] };
    setRoleBulk.mockResolvedValue({ ok: true, data: { failed: [{ document_id: "a", reason: "not_found" }] } });
    render(<PendingRoleOffers />);
    await userEvent.click(await screen.findByRole("button", { name: "Save this for these 3" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not saved for every paper");
  });
});

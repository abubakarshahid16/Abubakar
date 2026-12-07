import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DELIVERABLE_GROUPS, DeliverablesView } from "./DeliverablesView";

const item = (id: string, status: string, over: object = {}) => ({
  id, wbs_code: `1.${id}`, parent_id: null, title: `Invented item ${id}`, deliverable_type: "report", revision: "A", status,
  document_id: null, owner_user_id: null, planned_date: null, due_date: null, submitted_at: null, approved_at: null, created_by: null,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", ...over,
});

const api = vi.hoisted(() => ({
  list: vi.fn(), alerts: vi.fn(), expected: vi.fn(), decide: vi.fn(), update: vi.fn(), create: vi.fn(), stakeholders: vi.fn(), workspace: vi.fn(), replaceStakeholders: vi.fn(),
}));
vi.mock("../api/client", async (orig) => ({
  ...(await orig<object>()),
  deliverables: api,
  management: { escalationRules: async () => ({ ok: true, data: { rules: [] } }) },
  risks: { list: async () => ({ ok: true, data: { risks: [], total: 0 } }), create: vi.fn() },
}));

const ok = (data: unknown) => Promise.resolve({ ok: true, data });

beforeEach(() => {
  vi.clearAllMocks();
  api.list.mockReturnValue(ok({ deliverables: [item("1", "submitted"), item("2", "planned"), item("3", "approved", { decision: "accepted", decided_at: "2026-12-05T10:00:00Z", decided_by_name: "Invented Engineer" }), item("4", "rejected"), item("5", "under_review")] }));
  api.alerts.mockReturnValue(ok({ alerts: [] }));
  api.expected.mockReturnValue(ok({ deliverables: [] }));
});

describe("Deliverables: a grouped list with Accept and Reject on each item (owner, 7 Dec 2026)", () => {
  it("groups every item once, by where it stands, with a count; the counts add up to the list", async () => {
    render(<DeliverablesView />);
    const waiting = await screen.findByTestId("deliverable-group-waiting");
    expect(within(waiting).getAllByTestId("deliverable-row")).toHaveLength(2);
    expect(within(screen.getByTestId("deliverable-group-open")).getAllByTestId("deliverable-row")).toHaveLength(1);
    expect(within(screen.getByTestId("deliverable-group-accepted")).getAllByTestId("deliverable-row")).toHaveLength(1);
    expect(within(screen.getByTestId("deliverable-group-rejected")).getAllByTestId("deliverable-row")).toHaveLength(1);
    expect(screen.queryByTestId("deliverable-group-replaced")).toBeNull(); // an empty group is not drawn
    expect(screen.getAllByTestId("deliverable-row")).toHaveLength(5);
    expect(DELIVERABLE_GROUPS.flatMap((g) => g.statuses).sort()).toEqual(["approved", "in_progress", "planned", "rejected", "submitted", "superseded", "under_review"]);
  });

  it("shows who accepted an item and when", async () => {
    render(<DeliverablesView />);
    const accepted = await screen.findByTestId("deliverable-group-accepted");
    expect(within(accepted).getByTestId("deliverable-decision")).toHaveTextContent(/Accepted by Invented Engineer/);
  });

  it("Accept records the decision at once, and the row moves to its new group", async () => {
    api.decide.mockReturnValue(ok(item("1", "approved", { decision: "accepted", decided_at: "2026-12-07T08:00:00Z", decided_by_name: "Invented Engineer" })));
    render(<DeliverablesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept Invented item 1" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("1", "accepted", undefined));
    await waitFor(() => expect(within(screen.getByTestId("deliverable-group-accepted")).getAllByTestId("deliverable-row")).toHaveLength(2));
  });

  it("Reject asks for a short reason first and sends nothing without one", async () => {
    api.decide.mockReturnValue(ok(item("1", "rejected", { decision: "rejected", decision_reason: "Wrong revision" })));
    render(<DeliverablesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Reject Invented item 1" }));
    const send = screen.getByRole("button", { name: "Reject this deliverable" });
    expect(send).toBeDisabled();
    expect(api.decide).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Why is it rejected/), { target: { value: "Wrong revision" } });
    fireEvent.click(send);
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("1", "rejected", "Wrong revision"));
    await waitFor(() => expect(within(screen.getByTestId("deliverable-group-rejected")).getAllByTestId("deliverable-row")).toHaveLength(2));
  });

  it("a refused decision is said and the item stays where it was", async () => {
    api.decide.mockReturnValue(Promise.resolve({ ok: false, error: { message: "an accept or reject decision must name the person who did it" } }));
    render(<DeliverablesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept Invented item 1" }));
    expect(await screen.findByText(/must name the person/)).toBeInTheDocument();
    expect(within(screen.getByTestId("deliverable-group-waiting")).getAllByTestId("deliverable-row")).toHaveLength(2);
  });
});

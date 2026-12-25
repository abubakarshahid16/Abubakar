/**
 * The Deliverables screen: a list whose request failed is not an empty list
 * (audit 2026-09-30). The error box and "No deliverables have been registered
 * yet." once showed together, which states both "it failed" and "there are
 * none".
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NEW_LOOK } from "../look";
import { DeliverablesView } from "./DeliverablesView";

const list = vi.fn();
const expected = vi.fn();
const create = vi.fn();
const update = vi.fn();
const ok = (data: unknown) => Promise.resolve({ ok: true, data });
vi.mock("../api/client", () => ({
  deliverables: {
    list: () => list(),
    alerts: () => ok({ alerts: [] }),
    expected: () => expected(),
    create: (body: unknown) => create(body),
    update: (id: string, body: unknown) => update(id, body),
  },
  management: { escalationRules: () => ok({ rules: [] }) },
  risks: { list: () => ok({ risks: [] }) },
}));

beforeEach(() => { list.mockReset(); create.mockReset(); update.mockReset(); expected.mockReset(); expected.mockResolvedValue({ ok: true, data: { deliverables: [] } }); });

describe("the WBS register", () => {
  it("says the register could not be loaded, and never that nothing is registered", async () => {
    list.mockResolvedValue({
      ok: false, disconnected: false,
      error: { code: "internal_error", message: "the register broke" },
    });
    render(<DeliverablesView />);
    expect(await screen.findByText("the register broke")).toBeInTheDocument();
    expect(screen.getAllByText(/The list did not load/)).toHaveLength(NEW_LOOK ? 2 : 1); // the new look also says it in its summary line
    // everyday words (was 'WBS register')
    expect(screen.queryByText("No deliverables have been registered yet.")).toBeNull();
  });

  it("does not say the list is empty while it is still loading", async () => {
    list.mockReturnValue(new Promise(() => {})); // never answers
    render(<DeliverablesView />);
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.queryByText(/No deliverable is listed yet/)).toBeNull();
    expect(screen.queryByText("No deliverables have been registered yet.")).toBeNull();
  });

  it("says nothing is registered when the register loaded empty", async () => {
    list.mockResolvedValue({ ok: true, data: { deliverables: [] } });
    render(<DeliverablesView />);
    expect(await screen.findByText("No deliverables have been registered yet.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});


describe("what the contract asks for", () => {
  const row = (over: object) => ({
    id: "e1", wbs_code: "1.2", deliverable_type: "report", title: "Weld report", required: true, deliverable_id: null, status: null, state: "missing",
    origin: "inferred", source_document_id: "d-1", source_name: "scan-7.pdf", source_title: "Fence contract", source_page: 7,
    asks: "Contractor shall submit the weld report monthly.", by_when: "monthly", ...over,
  });
  it("names the paper owed, by when, the sentence, and the page it stands on; never the word null", async () => {
    list.mockResolvedValue({ ok: true, data: { deliverables: [] } });
    expected.mockResolvedValue({ ok: true, data: { deliverables: [row({}), row({ id: "e2", title: "Paint log", source_title: null, source_page: null, by_when: null })] } });
    render(<DeliverablesView />);
    const part = await screen.findByRole("region", { name: "What the contract asks for" });
    expect(await within(part).findByText("Contractor shall submit the weld report monthly.", { selector: "[data-testid=asked-row]:first-child p" })).toBeInTheDocument();
    expect(within(part).getByRole("button", { name: "Fence contract, page 7" })).toBeInTheDocument();
    expect(within(part).getByRole("button", { name: "scan-7.pdf" })).toBeInTheDocument();
    expect(part).not.toHaveTextContent(/\bnull\b/);
  });
  it("one press puts it on the list with its contract paper, and it is no longer asked for", async () => {
    list.mockResolvedValue({ ok: true, data: { deliverables: [] } });
    expected.mockResolvedValue({ ok: true, data: { deliverables: [row({})] } });
    create.mockResolvedValue({ ok: true, data: { id: "n1", wbs_code: "1.2", title: "Weld report", deliverable_type: "report", revision: "0", status: "planned", due_date: null, document_id: "d-1" } });
    render(<DeliverablesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Add Weld report to my list" }));
    expect(await screen.findByTestId("deliverable-row")).toHaveTextContent("Weld report");
    expect(create).toHaveBeenCalledWith({ wbs_code: "1.2", title: "Weld report", deliverable_type: "report", document_id: "d-1" });
    expect(screen.queryByTestId("asked-row")).toBeNull();
    expect(screen.getByTestId("asked-count")).toHaveTextContent("The one we found is on your list.");
  });
  it("a due date is saved when it is given on the item itself", async () => {
    list.mockResolvedValue({ ok: true, data: { deliverables: [{ id: "n1", wbs_code: "1.2", title: "Weld report", deliverable_type: "report", revision: "0", status: "planned", due_date: null }] } });
    update.mockResolvedValue({ ok: true, data: { id: "n1", wbs_code: "1.2", title: "Weld report", deliverable_type: "report", revision: "0", status: "planned", due_date: "2031-03-04" } });
    render(<DeliverablesView />);
    const due = await screen.findByLabelText("Due date for Weld report");
    fireEvent.blur(due);
    expect(update).not.toHaveBeenCalled();
    fireEvent.change(due, { target: { value: "2031-03-04" } });
    fireEvent.blur(due);
    await waitFor(() => expect(screen.getByLabelText("Due date for Weld report")).toHaveValue("2031-03-04"));
    expect(update).toHaveBeenCalledWith("n1", { due_date: "2031-03-04" });
  });
});

describe("everyday words and the late count (lead-4, 26 Nov 2026)", () => {
  const item = (status: string, due_date: string | null) => ({ status, due_date }) as never;
  it("late is past the due date, over the open items with a due date; with none it is not counted", async () => {
    const { deliverablesSummary } = await import("./DeliverablesView");
    expect(deliverablesSummary([], [])).toBe("No deliverable is listed yet. Below stands what the contract asks for.");
    expect(deliverablesSummary([item("submitted", null)], [])).toBe("1 deliverable listed; late: not counted, none open has a due date.");
    // due today (days_overdue 0) is not late; an approved item is not in the boundary
    expect(deliverablesSummary([item("submitted", "2026-11-20"), item("planned", "2026-11-26"), item("approved", "2026-01-01")],
      [{ days_overdue: 6 }, { days_overdue: 0 }])).toBe("3 deliverables listed; 1 late, of 2 open with a due date.");
  });
  it("a replaced deliverable reads in everyday words; the stored value is unchanged", async () => {
    const { statusWords } = await import("./DeliverablesView");
    expect(statusWords("superseded")).toBe("replaced by a later revision");
    expect(statusWords("under_review")).toBe("under review");
  });
});

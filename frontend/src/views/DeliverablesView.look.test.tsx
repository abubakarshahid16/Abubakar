/** H's audit of the Deliverables page (27 Nov 2026): #28 a one-off green eyebrow over the title; #44 two chips on every expected row;
 *  #45 41 expected rows made a 7,330 px page. Invented values. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DeliverablesView } from "./DeliverablesView";
import { ASKED_SHOWN } from "../components/deliverables/AskedByContract";
import { NEW_LOOK } from "../look";

const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const expectedItem = (i: number) => ({
  id: `e${i}`, wbs_code: `9.${i}`, title: `Invented plan ${i}`, deliverable_type: "plan", required: true, deliverable_id: null, status: null,
  origin: "inferred", source_document_id: i % 2 ? "p-1" : "p-2", source_name: "x.pdf", source_title: i % 2 ? "Fence contract" : "Paint contract", source_page: 3, state: "missing",
  asks: `Contractor shall submit the invented plan ${i}.`, by_when: i === 15 ? "within ten days" : null,
});
const rows = vi.hoisted(() => ({ list: null as unknown[] | null }));
vi.mock("../api/client", () => ({
  deliverables: {
    list: () => ok({ deliverables: [] }),
    alerts: () => ok({ alerts: [] }),
    expected: () => ok({ deliverables: rows.list ?? Array.from({ length: 20 }, (_, i) => expectedItem(i)) }),
  },
  management: { escalationRules: () => ok({ rules: [] }) },
  risks: { list: () => ok({ risks: [], total: 0, limit: 50, offset: 0 }) },
}));

describe("the Deliverables page in one kit", () => {
  it("shows the kit's page header with no eyebrow line above the title (#28)", async () => {
    render(<DeliverablesView />);
    const title = await screen.findByRole("heading", { level: 1, name: "Deliverables" });
    expect(title.className).toContain("kit-band__title");
    expect(screen.queryByText("Project documents to deliver")).toBeNull();
  });

  it("shows first what has a date, then folds the rest a paper at a time with its number, and drops none", async () => {
    render(<DeliverablesView />);
    const shown = await screen.findAllByTestId("asked-row");
    expect(shown).toHaveLength(20);
    expect(shown[0]).toHaveTextContent("Invented plan 15within ten days");
    const folds = screen.getAllByTestId("asked-more");
    expect(folds.map((f) => f.querySelector("summary")?.textContent).sort()).toEqual(["Fence contract: 6 more", "Paint contract: 6 more"]);
    expect(folds.every((f) => f.tagName === "DETAILS" && !f.hasAttribute("open"))).toBe(true);
    expect(shown.filter((r) => !r.closest("details"))).toHaveLength(ASKED_SHOWN);
    expect(screen.getByTestId("asked-count")).toHaveTextContent("20 are not on your list yet. Found by the app in the contract papers you may open");
  });

  it("says how many of them are on the list already, and shows only the others", async () => {
    rows.list = [expectedItem(1), { ...expectedItem(2), state: "registered" }];
    try {
      render(<DeliverablesView />);
      expect(await screen.findAllByTestId("asked-row")).toHaveLength(1);
      expect(screen.getByTestId("asked-count")).toHaveTextContent("1 is not on your list yet, 1 is.");
    } finally {
      rows.list = null;
    }
  });
  it.runIf(NEW_LOOK)("each 'Add deliverable' field says what it is above it (C's walk, 27 Nov 2026)", async () => {
    render(<DeliverablesView />);
    for (const label of ["Item number in the project list", "Deliverable title", "Deliverable type", "Due date"]) {
      const field = await screen.findByLabelText(label);
      expect(field.className).toBe("kit-input");
      expect(document.querySelector(`label[for="${field.id}"]`)?.textContent).toBe(label);
    }
  });
});


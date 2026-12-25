/** G2: a paper with no role recorded is listed, with one plain line; a paper with a role carries no such line; nothing sets a role. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DocumentRecord } from "../../../../types/api";
import { NO_ROLE_LINE, landingRowsOf } from "./landingRows";
import { LandingDocumentRow } from "./LandingDocumentRow";
import { StartReviewBar } from "./StartReviewBar";

vi.mock("../ReviewAgainButton", () => ({ ReviewAgainButton: () => <button type="button">Start review</button> }));
vi.mock("../../../../api/paperPicker", () => ({
  paperPicker: {
    load: async () => ({
      ok: true,
      data: {
        total: 2, boundary: "2 documents you may open",
        groups: [
          { name: "Submittals", count: 1, items: [{ id: "b", name: "b.pdf", number: null, title: null, role: "CONTRACTOR_SUBMITTAL" }] },
          { name: "Contracts and Specifications", count: 0, items: [] },
          { name: "Drawings", count: 0, items: [] },
          { name: "Letters and messages", count: 0, items: [] },
          { name: "Other", count: 1, items: [{ id: "a", name: "a.pdf", number: null, title: null, role: null }] },
        ],
      },
    }),
  },
}));

const doc = (id: string, role: string | null): DocumentRecord =>
  ({ id, filename: `${id}.pdf`, document_role: role, uploaded_at: "2026-11-18T08:00:00Z", indexed_at: null }) as unknown as DocumentRecord;

describe("a paper with no role recorded", () => {
  it("is offered in the list and says how it will be reviewed once chosen", async () => {
    render(<StartReviewBar runs={[]} onStarted={vi.fn()} />);
    expect(screen.queryByTestId("start-no-role")).toBeNull();
    // the bar lists every paper that is not a rule book (G2), so it says "paper", never "submittal" outside a group's own name
    await userEvent.click(await screen.findByRole("button", { name: "Other (1)" }));
    await userEvent.click(screen.getByRole("button", { name: /a\.pdf/ }));
    expect(screen.getByTestId("start-no-role")).toHaveTextContent(NO_ROLE_LINE);
    await userEvent.click(screen.getByRole("button", { name: /b\.pdf/ }));
    expect(screen.queryByTestId("start-no-role")).toBeNull();
  });

  it("carries the line on its row only when no role is recorded", () => {
    const rows = landingRowsOf([doc("a", null), doc("b", "SPECIFICATION")], []);
    const draw = (id: string) => {
      const row = rows.find((r) => r.documentId === id)!;
      return render(<LandingDocumentRow row={row} counts={null} allRuns={[]} mayStart onOpenRun={vi.fn()} onChanged={vi.fn()} />);
    };
    const first = draw("a");
    expect(screen.getByTestId("row-no-role")).toHaveTextContent(NO_ROLE_LINE);
    first.unmount();
    draw("b");
    expect(screen.queryByTestId("row-no-role")).toBeNull();
  });
});

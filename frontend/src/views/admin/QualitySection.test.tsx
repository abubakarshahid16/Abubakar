import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { QualitySection, type QualityRow } from "./QualitySection";

const ROWS: QualityRow[] = [
  { kind: "datasheet", equipment_type: "pump", kind_label: "pump datasheet", found: 6, target: 9, verdict: "below target", sentence: "x", false_alarm: { wrong: 3, of: 54, percent: 6, target_percent: 10, within_target: true } },
  { kind: "contract", equipment_type: null, kind_label: "contract", found: null, target: 9, verdict: "not measured", sentence: "y" },
];

describe("the Administration page's Quality section (owner, 7 Dec 2026)", () => {
  it("lists every kind with its score out of 10, a word and an icon chip, and nothing made up for a kind with no score", async () => {
    render(<QualitySection api={{ load: async () => ({ ok: true, data: { rows: ROWS } }) as never }} />);
    expect(await screen.findByText(/Quality of the AI reviews \(2 kinds, 1 below target\)/)).toBeInTheDocument();
    const table = screen.getByTestId("admin-quality").querySelector("table")!;
    expect(table).toHaveTextContent("pump datasheet");
    expect(table).toHaveTextContent("6.0");
    expect(table).toHaveTextContent("3 of 54");
    expect(table).toHaveTextContent("Below target");
    expect(table).toHaveTextContent("Not measured yet");
    const cells = [...table.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(cells[1][1]).toBe(""); // null renders as nothing
    expect(table.querySelectorAll("td.kit-num").length).toBeGreaterThan(0); // numbers are right-aligned
  });

  it("never reads a verdict it does not know as a pass", async () => {
    const odd = [{ ...ROWS[0], verdict: "something new" as never }];
    render(<QualitySection api={{ load: async () => ({ ok: true, data: { rows: odd } }) as never }} />);
    const table = (await screen.findByTestId("admin-quality")).querySelector("table")!;
    expect(table).toHaveTextContent("Not recorded");
    expect(table).not.toHaveTextContent("On target");
  });

  it("says when the scores could not be loaded", async () => {
    render(<QualitySection api={{ load: async () => ({ ok: false, error: { message: "not available" } }) as never }} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The scores could not be loaded: not available");
  });
});

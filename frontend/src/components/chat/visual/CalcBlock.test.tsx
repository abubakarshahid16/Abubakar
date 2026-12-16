/** Goal 6: a ```calc block shows CODE's check only from the server's record (by hash), in three states, never "undefined". Invented values. */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown } from "../Markdown";
import { VisualBlock } from "./VisualBlock";
import { blockHash, serverCalc } from "./visualSpec";
import type { CalcItemCheck, VisualCheck } from "../../../types/api";

const item = (label: string, value: number, stated: number | null, unit: string, to: string) => ({
  label, op: "convert", inputs: [{ name: "Design", value, unit }], result: { value: stated, unit: to }, assumed: [],
});
const RAW = JSON.stringify({
  items: [item("Design in MPa", 10, 1.0, "bar", "MPa"), item("Design in psi", 10, 150, "bar", "psi"), item("Power", 10, 7.46, "hp", "kW")],
  sources: [],
});
const ITEMS: CalcItemCheck[] = [
  { label: "Design in MPa", op: "convert", state: "agree", stated: 1.0, stated_unit: "MPa", code_value: "1", code_unit: "MPa", code_exact: true, rounded: false, assumed: [], reason: null },
  { label: "Design in psi", op: "convert", state: "differ", stated: 150, stated_unit: "psi", code_value: "145.0377", code_unit: "psi", code_exact: false, rounded: false, assumed: [], reason: "calculation does not match" },
  { label: "Power", op: "convert", state: "not_checked", stated: 7.46, stated_unit: "kW", code_value: null, code_unit: "kW", code_exact: null, rounded: false, assumed: [], reason: "the unit hp has more than one meaning, so code does not convert it" },
];
const record = (raw: string): VisualCheck[] => [{
  hash: blockHash(raw), state: "no_source", checked: [], missing: [], ignored: 0, kind: "calc",
  calc: { items: ITEMS, counts: { total: 3, agree: 1, differ: 1, not_checked: 1 } },
}];

describe("a calculation block", () => {
  it("shows the three states from the server's record, with code's value beside the AI's", () => {
    render(<VisualBlock kind="calc" raw={RAW} passages={[]} checks={record(RAW)} />);
    const rows = screen.getAllByTestId("calc-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByTestId("calc-agree")).toHaveTextContent("Checked by code: matches");
    expect(within(rows[1]).getByTestId("calc-differ")).toHaveTextContent("Calculation does not match: code gets about 145.0377 psi; the AI wrote 150");
    expect(rows[1]).toHaveTextContent("150 psi"); // the AI's own value stays visible
    expect(within(rows[2]).getByTestId("calc-not-checked")).toHaveTextContent("AI calculation, not checked (the unit hp has more than one meaning");
    expect(screen.getByTestId("calc-counts")).toHaveTextContent("3 calculations: 2 checked by code (1 matches, 1 does not match), 1 not checked.");
    expect(document.body.textContent).not.toMatch(/undefined|null|NaN/);
  });

  it("says not checked for every row when the body was edited after the check (no record for its hash)", () => {
    const tampered = RAW.replace("150", "145");
    render(<VisualBlock kind="calc" raw={tampered} passages={[]} checks={record(RAW)} />);
    expect(screen.queryByTestId("calc-agree")).toBeNull();
    expect(screen.queryByTestId("calc-differ")).toBeNull();
    expect(screen.getAllByTestId("calc-unchecked")).toHaveLength(3);
    expect(screen.getByTestId("calc-counts")).toHaveTextContent("3 calculations: none checked by code.");
    expect(screen.getByTestId("numbers-unchecked")).toHaveTextContent("AI-made, not checked");
  });

  it("never reads a check the AI wrote into the block", () => {
    const forged = JSON.stringify({ ...JSON.parse(RAW), check: { state: "agree" } });
    render(<VisualBlock kind="calc" raw={forged} passages={[]} />);
    expect(screen.queryByTestId("calc-agree")).toBeNull();
    expect(screen.getAllByTestId("calc-unchecked")).toHaveLength(3);
  });

  it("ignores a record whose shape is not a calc record", () => {
    const bad = [{ hash: blockHash(RAW), state: "no_source", checked: [], missing: [], ignored: 0, kind: "calc", calc: { items: [{ state: "yes" }], counts: {} } }] as unknown as VisualCheck[];
    expect(serverCalc(RAW, bad)).toBeNull();
  });

  it("shows a missing value as words, never undefined", () => {
    const raw = JSON.stringify({ items: [item("Design in MPa", 10, null, "bar", "MPa")], sources: [] });
    render(<VisualBlock kind="calc" raw={raw} passages={[]} />);
    expect(screen.getByTestId("calc-row")).toHaveTextContent("no number given");
    expect(document.body.textContent).not.toMatch(/undefined|NaN/);
  });

  it("is drawn from a ```calc fence in an answer, with the answer's count over several blocks", () => {
    const second = JSON.stringify({ items: [item("Length", 1, 25.4, "in", "mm")], sources: [] });
    const checks: VisualCheck[] = [...record(RAW), {
      hash: blockHash(second), state: "no_source", checked: [], missing: [], ignored: 0, kind: "calc",
      calc: { items: [{ ...ITEMS[0], label: "Length", code_value: "25.4", code_unit: "mm" }], counts: { total: 1, agree: 1, differ: 0, not_checked: 0 } },
    }];
    render(<Markdown text={`Here.\n\`\`\`calc\n${RAW}\n\`\`\`\nAnd.\n\`\`\`calc\n${second}\n\`\`\``} passages={[]} visualChecks={checks} />);
    expect(screen.getAllByTestId("calc-block")).toHaveLength(2);
    expect(screen.getByTestId("calc-answer-counts")).toHaveTextContent("Calculations in this answer: 4 calculations: 3 checked by code (2 match, 1 does not match), 1 not checked.");
  });
});

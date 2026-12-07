import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Markdown, blocksOf } from "./Markdown";
import { UnverifiedPoints } from "./UsedLine";
import { VisualBlock } from "./visual/VisualBlock";
import { axisTitle, blockHash, parseTable, wrapLabel } from "./visual/visualSpec";

const chart = (o: object) => JSON.stringify({ type: "bar", title: "Design pressure", x_label: "Vessel", y_label: "Pressure", unit: "bar", labels: ["V-1", "V-2"], series: [{ name: "Design", values: [12, 15] }], sources: [1], ...o });
const rec = (raw: string, extra: object) => [{ hash: blockHash(raw), state: "no_numbers" as const, checked: [], missing: [], ignored: 0, ...extra }];

describe("raw Markdown separators are never shown as text", () => {
  it("turns a line of dashes into a rule and drops a stray table separator", () => {
    const blocks = blocksOf("First part\n\n---\n\nSecond part\n\n|---|---|\n\nThird");
    expect(blocks.map((b) => b.kind)).toEqual(["paragraph", "rule", "paragraph", "paragraph"]);
    const { container } = render(<Markdown text={"Alpha\n\n---\n\n|---|---|\n\nOmega"} />);
    expect(container.textContent).not.toMatch(/---/);
    expect(container.querySelector("hr")).not.toBeNull();
  });
  it("keeps a table whole across a blank line and drops separator lines inside it", () => {
    const text = "| Tag | Pressure |\n|---|---|\n| V-1 | 12 bar |\n|---|---|\n\n| V-2 | 15 bar |";
    const blocks = blocksOf(text);
    expect(blocks).toHaveLength(1);
    const table = parseTable((blocks[0] as { raw: string }).raw.split("\n"))!;
    expect(table.rows.map((r) => r[0])).toEqual(["V-1", "V-2"]);
  });
  it("keeps extra cells in the last cell and shows the row count", () => {
    const table = parseTable(["| A | B |", "|---|---|", "| x | 1 | 2 |", "| y | 3 |"])!;
    expect(table.rows).toEqual([["x", "1 | 2"], ["y", "3"]]);
    render(<VisualBlock kind="table" raw={"| A | B |\n|---|---|\n| x | 1 |\n| y | 3 |\n| z | 4 |"} passages={[]} />);
    expect(screen.getByTestId("table-row-count")).toHaveTextContent("3 rows");
    expect(document.querySelectorAll("tbody tr")).toHaveLength(3);
  });
});

describe("chart and table of the same data", () => {
  it("says they agree, from the server's record only", () => {
    const raw = chart({});
    render(<VisualBlock kind="chart" raw={raw} passages={[]} checks={rec(raw, { agreement: { state: "agree", differences: [], chart_rows: 2, table_rows: 2, compared: 2 } })} />);
    expect(screen.getByTestId("figures-agree")).toHaveTextContent("2 numbers compared by code");
  });
  it("labels a difference on the chart and on the table, and hides neither", () => {
    const raw = chart({});
    const agreement = { state: "differ" as const, differences: ["V-2: the chart says 15, the table 16"], chart_rows: 2, table_rows: 2, compared: 2 };
    const { unmount } = render(<VisualBlock kind="chart" raw={raw} passages={[]} checks={rec(raw, { agreement })} />);
    expect(screen.getByTestId("figures-differ")).toHaveTextContent("Figures do not agree: V-2: the chart says 15, the table 16");
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();
    unmount();
    const table = "| Vessel | Design |\n|---|---|\n| V-1 | 12 bar |\n| V-2 | 16 bar |";
    render(<VisualBlock kind="table" raw={table} passages={[]} checks={rec(table, { agreement, table: true })} />);
    expect(screen.getByTestId("figures-differ")).toHaveTextContent("Figures do not agree");
    expect(document.querySelectorAll("tbody tr")).toHaveLength(2);
  });
  it("shows no agreement line when the server recorded none (the AI's own text never makes one)", () => {
    const raw = chart({ agreement: { state: "agree", differences: [], chart_rows: 2, table_rows: 2, compared: 2 } });
    render(<VisualBlock kind="chart" raw={raw} passages={[]} />);
    expect(screen.queryByTestId("figures-agree")).toBeNull();
  });
});

describe("chart labels and titles", () => {
  it("wraps a long label and marks a cut one, never cutting silently", () => {
    expect(wrapLabel("Shell side design pressure", 16)).toEqual({ lines: ["Shell side", "design pressure"], cut: false });
    const w = wrapLabel("Heat exchanger shell side design pressure maximum", 14);
    expect(w.cut).toBe(true);
    expect(w.lines.at(-1)).toMatch(/…$/);
    expect(wrapLabel("V-1", 14)).toEqual({ lines: ["V-1"], cut: false });
  });
  it("draws every label with its full words as a tooltip", () => {
    const labels = ["Shell side design", "Tube side design", "Test pressure one", "Test pressure two", "Operating", "Relief set"];
    render(<VisualBlock kind="chart" raw={chart({ labels, series: [{ name: "Design", values: [1, 2, 3, 4, 5, 6] }] })} passages={[]} />);
    const titles = Array.from(document.querySelectorAll("svg text > title")).map((t) => t.textContent);
    for (const l of labels) expect(titles).toContain(l);
  });
  it("writes the unit once and draws one title when both axes are named alike", () => {
    expect(axisTitle("Pressure (bar)", "bar")).toBe("Pressure (bar)");
    expect(axisTitle("Pressure", "bar")).toBe("Pressure (bar)");
    render(<VisualBlock kind="chart" raw={chart({ x_label: "Pressure", y_label: "Pressure" })} passages={[]} />);
    expect(screen.getByTestId("same-axis-title")).toBeInTheDocument();
    expect(Array.from(document.querySelectorAll("svg text")).filter((t) => t.textContent === "Pressure (bar)")).toHaveLength(1);
  });
});

describe("review round 1 of the chart/table agreement", () => {
  const agreement = { state: "differ" as const, differences: ["V-2: the chart says 15, the table 16"], chart_rows: 2, table_rows: 2, compared: 2 };
  it("shows an agreement only from the record whose hash is this block's (another block's record is never read)", () => {
    const raw = chart({});
    const other = chart({ title: "Another" });
    render(<VisualBlock kind="chart" raw={raw} passages={[]} checks={[...rec(other, { agreement }), ...rec("x".repeat(64), { agreement })]} />);
    expect(screen.queryByTestId("figures-differ")).toBeNull();
    expect(screen.queryByTestId("figures-agree")).toBeNull();
  });
  it("does not match a record on a short prefix of the hash", () => {
    const raw = chart({});
    const wrong = [{ hash: blockHash(raw).slice(0, 2) + "0".repeat(62), state: "no_numbers" as const, checked: [], missing: [], ignored: 0, agreement }];
    render(<VisualBlock kind="chart" raw={raw} passages={[]} checks={wrong} />);
    expect(screen.queryByTestId("figures-differ")).toBeNull();
  });
  it("says 'not compared by code' when the server could not pair the numbers", () => {
    const raw = chart({});
    render(<VisualBlock kind="chart" raw={raw} passages={[]} checks={rec(raw, { agreement: { state: "not_compared", differences: [], chart_rows: 2, table_rows: 2, compared: 0 } })} />);
    expect(screen.getByTestId("figures-not-compared")).toHaveTextContent("not compared by code");
    expect(screen.queryByTestId("figures-agree")).toBeNull();
  });
  it("hashes a table with trailing spaces the way the server does", () => {
    const blocks = blocksOf("| A | B |  \n|---|---|\t\n| x | 1 | ");
    const raw = (blocks[0] as { raw: string }).raw;
    expect(raw).toBe("| A | B |\n|---|---|\n| x | 1 |");
    expect(blockHash(raw)).toBe("476f832b9b4964e2b2c6953f5d0f5b47c1d4b9606a0601b45c7b03516a7d44d9"); // the same constant in the backend test
  });
});

describe("statements the evidence check did not show", () => {
  it("says how many more are not listed and marks a cut statement", async () => {
    render(<UnverifiedPoints points={[{ text: "A long one", reason: "r", cut: true }]} more={5} />);
    expect(screen.getByTestId("unverified-points")).toHaveTextContent("6 statements");
    await userEvent.click(screen.getByRole("button", { name: /Show it/ }));
    expect(screen.getByText(/cut here/)).toBeInTheDocument();
    expect(screen.getByTestId("unverified-more")).toHaveTextContent("and 5 more");
  });
  it("explains in plain words and lets the person open them, labelled not verified", async () => {
    render(<UnverifiedPoints points={[{ text: "The shell is 12 mm thick.", reason: "The words it quoted were not found on the page it pointed to." }]} />);
    expect(screen.getByTestId("unverified-points")).toHaveTextContent("could not be checked against your documents");
    expect(screen.queryByText("The shell is 12 mm thick.")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Show it/ }));
    expect(screen.getByText(/The shell is 12 mm thick\./)).toBeInTheDocument();
    expect(screen.getByText("Not verified")).toBeInTheDocument();
    expect(screen.getByText(/Why: The words it quoted were not found/)).toBeInTheDocument();
  });
  it("renders nothing when every point was verified", () => {
    const { container } = render(<UnverifiedPoints points={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

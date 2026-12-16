import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Markdown } from "../Markdown";
import { layout, ranks } from "./DiagramBlock";
import { niceTicks } from "./ChartBlock";
import { VisualBlock } from "./VisualBlock";
import { blockHash } from "./visualSpec";
import CASES from "./fenceCases.json";
import { blocksOf } from "../Markdown";

const PASSAGES = ["The design pressure of V-1 is 12 bar. The design pressure of V-2 is 15 bar.", "Wall thickness 6.5 mm."];
type State = "found" | "missing" | "no_source" | "small_only" | "no_numbers" | "counted";
/** the server's record for this exact block body (its hash), as the message carries it in `visual_checks` */
const server = (raw: string, state: State, checked: number[] = [], missing: number[] = [], ignored = 0) =>
  [{ hash: blockHash(raw), state, checked, missing, ignored }];
const chart = (o: object) => JSON.stringify({ type: "bar", title: "Design pressure", x_label: "Vessel", y_label: "Pressure", unit: "bar", labels: ["V-1", "V-2"], series: [{ name: "Design", values: [12, 15] }], sources: [1], ...o });

describe("a table", () => {
  const raw = ["| Tag | Pressure |", "|---|---|", '| V-2 | 15 bar [S1] |', "| V-1 | 12 bar [S1] |", "| V-3 | n/a |"].join("\n");
  it("is a real table that sorts by number, then back", async () => {
    render(<VisualBlock kind="table" raw={raw} passages={PASSAGES} onCite={() => {}} />);
    const order = () => within(screen.getByTestId("sortable-table")).getAllByRole("row").slice(1).map((r) => r.querySelector("td")?.textContent);
    expect(order()).toEqual(["V-2", "V-1", "V-3"]);
    const header = screen.getByRole("button", { name: /Pressure/ });
    await userEvent.click(header);
    expect(order()).toEqual(["V-1", "V-2", "V-3"]);
    expect(screen.getByRole("columnheader", { name: /Pressure/ })).toHaveAttribute("aria-sort", "ascending");
    await userEvent.click(header);
    expect(order()).toEqual(["V-3", "V-2", "V-1"]);
  });
  it("says every number was found, or names the one that was not", () => {
    const { unmount } = render(<VisualBlock kind="table" raw={raw} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-found")).toBeInTheDocument();
    unmount();
    render(<VisualBlock kind="table" raw={raw.replace("12 bar", "13 bar")} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-missing")).toHaveTextContent("13");
    expect(screen.getByTestId("numbers-missing")).toHaveTextContent("AI-made, to be checked");
  });
  it("falls back to the AI's own text when it is not a table", () => {
    render(<VisualBlock kind="table" raw="| only one |" passages={[]} />);
    expect(screen.getByTestId("visual-fallback")).toHaveTextContent("only one");
  });
});

describe("a chart", () => {
  it.each(["bar", "line", "scatter"] as const)("draws a %s chart with labelled axes, the unit and the numbers", (type) => {
    const spec = type === "scatter" ? chart({ type, labels: undefined, series: [{ name: "run", points: [[1, 12], [2, 15]] }] }) : chart({ type });
    render(<VisualBlock kind="chart" raw={spec} passages={PASSAGES} />);
    const svg = screen.getByTestId(`chart-${type}`);
    expect(svg).toHaveAccessibleName(/chart: Design pressure/);
    expect(svg).toHaveTextContent("Vessel");
    expect(svg).toHaveTextContent("Pressure (bar)");
    expect(screen.getByText("Show the numbers")).toBeInTheDocument();
  });
  it("draws a pie with a percentage that names its whole", () => {
    render(<VisualBlock kind="chart" raw={chart({ type: "pie", series: [{ name: "s", values: [12, 15] }] })} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-pie")).toHaveTextContent("44.4% of the total 27 bar");
  });
  it("draws a null as a gap: no bar, no zero", () => {
    render(<VisualBlock kind="chart" raw={chart({ series: [{ name: "Design", values: [12, null] }] })} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-bar").querySelectorAll("rect")).toHaveLength(1);
  });
  it("breaks a line at a null: no segment across the gap, no point at zero", () => {
    const raw = chart({ type: "line", labels: ["V-1", "V-2", "V-3", "V-4", "V-5"], series: [{ name: "Design", values: [12, 13, null, 15, null] }] });
    render(<VisualBlock kind="chart" raw={raw} passages={PASSAGES} />);
    const svg = screen.getByTestId("chart-line");
    const lines = svg.querySelectorAll("polyline");
    expect(lines).toHaveLength(1); // V-1 to V-2 only: V-4 stands alone, nothing joins across V-3
    expect(lines[0].getAttribute("points")!.split(" ")).toHaveLength(2);
    const dots = Array.from(svg.querySelectorAll("circle"));
    expect(dots).toHaveLength(3);
    expect(dots.map((c) => c.textContent)).toEqual(["V-1: 12 bar", "V-2: 13 bar", "V-4: 15 bar"]);
    const zeroY = new Set(dots.map((c) => c.getAttribute("cy")));
    expect(zeroY.size).toBe(3); // three different heights: no value was drawn as the same (zero) point
  });
  it("says a pie's share is of the values shown only when a slice is missing", () => {
    render(<VisualBlock kind="chart" raw={chart({ type: "pie", labels: ["V-1", "V-2"], series: [{ name: "s", values: [12, 15] }] })} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-pie")).not.toHaveTextContent("of the values shown");
  });
  it("shows the server's stored check: what was found", () => {
    const r = chart({});
    render(<VisualBlock kind="chart" raw={r} checks={server(r, "found", [12, 15], [], 1)} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-found")).toHaveTextContent("Checked by code: 2 numbers (12, 15) found in the named sources. 1 small number");
  });
  it("says counted by code only from the server's record of this block, with the boundary it states", () => {
    const r = chart({ sources: [], labels: ["Contract", "Standard"], series: [{ name: "Documents", values: [12, 23] }] });
    const rec = [{ hash: blockHash(r), state: "counted" as const, checked: [12, 23], missing: [], ignored: 0, boundary: "documents you can open: 35" }];
    const { unmount } = render(<VisualBlock kind="chart" raw={r} checks={rec} passages={[]} />);
    expect(screen.getByTestId("numbers-counted")).toHaveTextContent("Counted by code: every value (12, 23) equals the app's own count of the library (documents you can open: 35).");
    expect(screen.queryByText("No source named.")).not.toBeInTheDocument();
    expect(screen.getByText("Chart, counted by code")).toBeInTheDocument();
    expect(screen.queryByText(/made by the AI/)).not.toBeInTheDocument();
    unmount();
    // another block's record (a hash that does not match) never marks this one
    render(<VisualBlock kind="chart" raw={r} checks={[{ ...rec[0], hash: blockHash(r + " ") }]} passages={[]} />);
    expect(screen.queryByTestId("numbers-counted")).not.toBeInTheDocument();
    expect(screen.getByTestId("numbers-unchecked")).toBeInTheDocument();
    expect(screen.getByText("Chart, made by the AI")).toBeInTheDocument();
  });
  it("labels a number the server did not find, and still draws", () => {
    const r = chart({ series: [{ name: "Design", values: [12, 99] }]});
    render(<VisualBlock kind="chart" raw={r} checks={server(r, "missing", [12], [99])} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();
    expect(screen.getByTestId("numbers-missing")).toHaveTextContent("Numbers not found in the sources: 99");
  });
  it("shows the stored result, not one worked out in the browser", () => {
    // the passages hold 12 and 15, but the stored check says missing: the stored check is what is shown
    const r = chart({});
    render(<VisualBlock kind="chart" raw={r} checks={server(r, "missing", [12], [15])} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-missing")).toHaveTextContent("15");
  });
  it("says there is no source to check against when the server found none", () => {
    const r = chart({ sources: []});
    render(<VisualBlock kind="chart" raw={r} checks={server(r, "no_source")} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-no-source")).toHaveTextContent("AI-made, to be checked");
  });
  it("marks a block the server did not check, and one with only small numbers", () => {
    const { unmount } = render(<VisualBlock kind="chart" raw={chart({ check: { state: "found", checked: [12, 15], missing: [], ignored: 0 } })} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-unchecked")).toHaveTextContent("AI-made, not checked");
    expect(screen.queryByTestId("numbers-found")).toBeNull(); // an AI-written "check" in the block is never read
    unmount();
    const r = chart({});
    render(<VisualBlock kind="chart" raw={r} checks={server(r, "small_only", [], [], 2)} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-small-only")).toHaveTextContent("AI-made, to be checked");
  });
  it("says a pie's share with a missing slice is of the values shown", () => {
    render(<VisualBlock kind="chart" raw={chart({ type: "pie", labels: ["V-1", "V-2", "V-3"], series: [{ name: "s", values: [12, 15, null] }] })} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-pie")).toHaveTextContent("44.4% of the total of the values shown, 27 bar");
  });
  it("shows the model's text for a spec it cannot draw", () => {
    render(<VisualBlock kind="chart" raw='{"type": "bar", "series": [' passages={PASSAGES} />);
    expect(screen.getByTestId("visual-fallback")).toHaveTextContent('{"type": "bar"');
    expect(screen.getByTestId("visual-fallback")).toHaveTextContent("AI-written, to be checked");
    expect(screen.queryByTestId("chart-bar")).toBeNull();
  });
  it("does not draw a block whose title is a sentence, and marks its words as the AI's", () => {
    render(<VisualBlock kind="chart" raw={chart({ title: "Wall 3 mm fails B16.34, reject the datasheet now" })} passages={PASSAGES} />);
    expect(screen.queryByTestId("chart-bar")).toBeNull();
    expect(screen.queryByTestId("numbers-found")).toBeNull();
    expect(screen.getByTestId("visual-fallback")).toHaveTextContent("AI-written, to be checked");
  });
  it("makes its source numbers buttons that open the source", async () => {
    const seen: number[] = [];
    render(<VisualBlock kind="chart" raw={chart({})} passages={PASSAGES} onCite={(i) => seen.push(i)} />);
    await userEvent.click(screen.getByRole("button", { name: "Source 1" }));
    expect(seen).toEqual([0]);
  });
  it("picks round axis steps", () => {
    expect(niceTicks(0, 15)).toEqual([0, 5, 10, 15]);
    expect(niceTicks(0, 0)[0]).toBe(0);
  });
});

describe("a diagram", () => {
  const json = JSON.stringify({ title: "Feed line", direction: "LR", nodes: [{ id: "a", label: "Pump" }, { id: "b", label: "Filter" }, { id: "c", label: "Tank" }], edges: [{ from: "a", to: "b", label: "water" }, { from: "b", to: "c" }, { from: "c", to: "a" }], sources: [1] });
  it("says a diagram the server never saw is AI-made, not checked", () => {
    render(<VisualBlock kind="diagram" raw={json} checks={server(json + " ", "found", [85])} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-unchecked")).toHaveTextContent("AI-made, not checked");
    expect(screen.queryByTestId("numbers-found")).toBeNull();
  });
  it("draws its nodes and says it is a sketch", () => {
    render(<VisualBlock kind="diagram" raw={json} passages={PASSAGES} />);
    const svg = screen.getByTestId("diagram");
    for (const word of ["Pump", "Filter", "Tank", "water"]) expect(svg).toHaveTextContent(word);
    expect(screen.getByText(/not a drawing/)).toBeInTheDocument();
  });
  it("shows the server's number check for a diagram too", () => {
    render(<VisualBlock kind="diagram" raw={json} checks={server(json, "missing", [], [450])} passages={PASSAGES} />);
    expect(screen.getByTestId("numbers-missing")).toHaveTextContent("450");
  });
  it("ranks by the longest path and survives a loop", () => {
    const d = { title: "", direction: "LR" as const, sources: [], check: null, nodes: ["a", "b", "c"].map((id) => ({ id, label: id })), edges: [{ from: "a", to: "b", label: null }, { from: "b", to: "c", label: null }, { from: "a", to: "c", label: null }, { from: "c", to: "a", label: null }] };
    expect([...ranks(d)]).toEqual([["a", 0], ["b", 1], ["c", 2]]);
    expect(layout(d).placed.map((p) => p.x)).toEqual([...layout(d).placed.map((p) => p.x)].sort((x, y) => x - y));
  });
  it("falls back for text that is not a diagram", () => {
    render(<VisualBlock kind="diagram" raw="The pump feeds the tank." passages={[]} />);
    expect(screen.getByTestId("visual-fallback")).toBeInTheDocument();
  });
});

describe("in an answer", () => {
  const text = ["**Partly.** The two vessels differ.", "", "```chart", chart({}), "```", "", "| Tag | Pressure |", "|---|---|", "| V-1 | 12 bar [S1] |", "", "```python", "x = <b>1</b>", "```"].join("\n");
  it("draws a fenced chart and a table, and shows any other fence as plain characters", () => {
    render(<Markdown text={text} onCite={() => {}} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();
    expect(screen.getAllByTestId("sortable-table")).toHaveLength(2); // the chart's numbers, and the table
    expect(screen.getByText("x = <b>1</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });
  it("draws two visuals written in one answer, each in its own block", () => {
    const two = ["First.", "", "```chart", chart({ title: "ZQ pressure" }), "```", "", "Then.", "", "```chart", chart({ title: "ZQ 2031 totals", type: "line" }), "```"].join("\n");
    render(<Markdown text={two} onCite={() => {}} passages={PASSAGES} />);
    expect(screen.getAllByTestId("visual-block")).toHaveLength(2);
    expect(screen.queryByTestId("visual-fallback")).toBeNull();
  });
  it("does not draw a block that is still being written", () => {
    render(<Markdown text={'Intro.\n```chart\n{"type": "bar", "ser'} passages={PASSAGES} />);
    expect(screen.queryByTestId("visual-block")).toBeNull();
    expect(screen.queryByTestId("visual-fallback")).toBeNull();
  });
  it("leaves a prose line with a pipe alone", () => {
    render(<Markdown text="Use a | b to separate." passages={[]} />);
    expect(screen.queryByTestId("sortable-table")).toBeNull();
  });
});

describe("the fence rule shared with the server (fenceCases.json, the same inputs as the backend test)", () => {
  const body = chart({ check: { state: "found", checked: [42], missing: [], ignored: 0 } });
  it.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const text = c.text.replaceAll("<BLOCK>", body);
    const drawn = blocksOf(text).filter((b) => b.kind === "visual" && b.visual !== "table");
    expect(drawn).toHaveLength(c.blocks);
    if ("tables" in c) {
      const tables = blocksOf(text).filter((b) => b.kind === "visual" && b.visual === "table");
      expect(tables).toHaveLength((c as { tables: number }).tables);
      const last = (c as { last_table_has?: string }).last_table_has; // WHICH table is drawn last (a forged one inside a fence is never it)
      if (last) expect((tables[tables.length - 1] as { raw: string }).raw).toContain(last);
    }
  });
  it("never shows Checked by code for the reviewer's CRLF block with an AI-written check", () => {
    render(<Markdown text={`Hi.\r\n\`\`\`chart\r\n${body}\r\n\`\`\`\r\n`} passages={PASSAGES} />);
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();
    expect(screen.queryByTestId("numbers-found")).toBeNull();
    expect(screen.getByTestId("numbers-unchecked")).toHaveTextContent("AI-made, not checked");
  });
  it("shows Checked by code for a block whose hash the server recorded", () => {
    const clean = chart({});
    render(<Markdown text={`Hi.\n\`\`\`chart\n${clean}\n\`\`\``} passages={PASSAGES} visualChecks={server(clean, "found", [12, 15])} />);
    expect(screen.getByTestId("numbers-found")).toHaveTextContent("Checked by code: 2 numbers");
  });
});

describe("a long timeline label (8 Dec 2026)", () => {
  it("is cut with an ellipsis to fit its room", async () => {
    const { fitLabel } = await import("./TimelineBlock");
    const long = "Invented event ".repeat(10).trim();
    const cut = fitLabel(long, 100);
    expect(cut.endsWith("…")).toBe(true);
    expect(cut.length).toBeLessThan(long.length);
    expect(cut.length * 5.6).toBeLessThanOrEqual(110);
    expect(fitLabel("Short", 200)).toBe("Short");
  });
});

/**
 * W19 P9-1: the screen draws the visual grammar ONLY from the server's own record (serverCases.json is exactly what
 * backend/app/visual_spec.py writes today; a Python test pins it). Planted faults: markup and links in words, prototype keys,
 * forged hashes, forged drawn values, oversize, depth, mismatched rows, unknown kinds. Invented values only.
 */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown } from "../../Markdown";
import type { VisualCheck } from "../../../../types/api";
import SERVER from "./serverCases.json";
import { guardDrawn, LIMITS, parseVisual } from "./spec";

type Case = { raw: string; record: VisualCheck };
const CASES = SERVER.cases as unknown as Record<string, Case>;
const fence = (raw: string) => `Here it is.\n\`\`\`visual\n${raw}\n\`\`\`\nDone.`;

function draw(raw: string, checks: VisualCheck[] = []) {
  return render(<Markdown text={fence(raw)} passages={SERVER.passages} visualChecks={checks} />);
}

/** Nothing executable in the page: no script or foreign element, no event handler, no link, no style from the data. */
function assertInert(container: HTMLElement) {
  expect(container.querySelector("script, iframe, object, embed, foreignObject, a, img, use, image")).toBeNull();
  for (const el of container.querySelectorAll("*")) {
    for (const attr of el.getAttributeNames()) {
      expect(attr.startsWith("on"), `${el.tagName} ${attr}`).toBe(false);
      expect(["href", "xlink:href", "src", "srcdoc", "formaction"]).not.toContain(attr);
    }
    const style = el.getAttribute("style");
    if (style) expect(style).not.toMatch(/url\(|expression|javascript|@import|alert/i); // styles are the drawing's own, never the data's
  }
  // only the elements the drawing itself uses: any other tag would have come from the data
  const tags = new Set([...container.querySelectorAll("*")].map((el) => el.tagName.toLowerCase()));
  for (const t of tags) expect(ALLOWED, t).toContain(t);
}

const ALLOWED = ["div", "p", "span", "figure", "figcaption", "svg", "g", "rect", "line", "text", "tspan", "title", "circle", "polyline", "polygon",
  "path", "defs", "marker", "details", "summary", "label", "input", "table", "caption", "thead", "tbody", "tr", "th", "td", "button", "ul", "li", "pre", "strong", "em"];

describe("every server case draws from its record, inert", () => {
  for (const [name, c] of Object.entries(CASES)) {
    it(name, () => {
      const { container } = draw(c.raw, [c.record]);
      const block = screen.getByTestId("visual-block");
      assertInert(container);
      expect(screen.queryByTestId("visual-fallback")).toBeNull();
      expect(within(block).queryByTestId("numbers-unchecked")).toBeNull(); // the record matched by hash
      const kind = (c.record.v1 as { kind: string }).kind;
      if (kind === "chart") expect(within(block).getByTestId("v1-chart")).toBeInTheDocument();
      if (kind === "graph") expect(within(block).getByTestId("v1-graph")).toBeInTheDocument();
      if (kind === "table") expect(within(block).getByTestId("sortable-table")).toBeInTheDocument();
      if (kind === "gantt") expect(within(block).getByTestId("gantt")).toBeInTheDocument();
    });
  }
});

describe("what the drawing shows comes from code", () => {
  it("a stacked bar with a line on a second axis", () => {
    const c = CASES["stacked + line dual axis"];
    draw(c.raw, [c.record]);
    expect(screen.getAllByTestId("v1-bar")).toHaveLength(4);
    expect(screen.getAllByTestId("v1-line")).toHaveLength(1);
    expect(screen.getByTestId("v1-right-axis")).toHaveTextContent("Mean of Head (m)");
    expect(screen.getByTestId("v1-label-stacked")).toBeInTheDocument();
  });
  it("a histogram's empty bins and a heatmap's cells", () => {
    const { unmount } = draw(CASES.histogram.raw, [CASES.histogram.record]);
    expect(screen.getAllByTestId("v1-bar")).toHaveLength(5); // five bins, one of them a real count of 0 (a hairline in its place)
    unmount();
    draw(CASES.heatmap.raw, [CASES.heatmap.record]);
    expect(screen.getAllByTestId("v1-cell")).toHaveLength(4);
  });
  it("a donut's shares name their total", () => {
    draw(CASES.donut.raw, [CASES.donut.record]);
    expect(screen.getByTestId("v1-chart")).toHaveAttribute("data-frame", "donut");
    expect(screen.getByTestId("v1-chart")).toHaveTextContent("55.8% of 215 m3/h");
  });
  it("a graph with groups and a loop", () => {
    const c = CASES["graph layered with groups and a cycle"];
    draw(c.raw, [c.record]);
    expect(screen.getAllByTestId("v1-node")).toHaveLength(3);
    expect(screen.getAllByTestId("v1-group")).toHaveLength(2);
    expect(screen.getAllByTestId("v1-edge")).toHaveLength(3);
  });
  it("a table's total that does not add up is labelled by the server", () => {
    const c = CASES["table with total"];
    draw(c.raw, [c.record]);
    expect(screen.getByTestId("sortable-table")).toHaveTextContent("Motor B");
  });
  it("a block that could not be drawn is a table of ALL its data, with the reason", () => {
    const c = CASES["fallback: rows of different lengths"];
    draw(c.raw, [c.record]);
    expect(screen.getByTestId("v1-label-fallback")).toHaveTextContent("Drawn as a table: its rows do not all have one value per field");
    expect(screen.getByTestId("sortable-table")).toHaveTextContent("extra");
    expect(screen.getByTestId("table-row-count")).toHaveTextContent("2 rows");
  });
  it("a verdict word is labelled, the chart still drawn", () => {
    const c = CASES["verdict word"];
    draw(c.raw, [c.record]);
    expect(screen.getByTestId("v1-chart")).toBeInTheDocument();
    expect(screen.getByTestId("v1-label-verdict")).toHaveTextContent("AI opinion, to be checked");
  });
  it("markup in titles, labels and notes is plain text", () => {
    const c = CASES["markup in words"];
    const { container } = draw(c.raw, [c.record]);
    assertInert(container);
    expect(screen.getByTestId("visual-block")).toHaveTextContent("<script>alert(1)</script>");
    expect(screen.getByTestId("v1-notes")).toHaveTextContent("{{constructor.constructor('x')()}}");
  });
});

describe("planted faults on the screen side", () => {
  const grouped = CASES["grouped bars"];
  it("no record, or a forged hash: nothing says checked and the chart is not drawn", () => {
    const { unmount } = draw(grouped.raw);
    expect(screen.getByTestId("numbers-unchecked")).toBeInTheDocument();
    expect(screen.getByTestId("v1-not-drawn")).toBeInTheDocument();
    expect(screen.queryByTestId("numbers-found")).toBeNull();
    unmount();
    draw(grouped.raw.replace("120", "121"), [grouped.record]);
    expect(screen.getByTestId("numbers-unchecked")).toBeInTheDocument();
    expect(screen.queryByTestId("v1-chart")).toBeNull();
  });
  it("a record whose drawn values are not numbers is not drawn", () => {
    const bad = JSON.parse(JSON.stringify(grouped.record));
    bad.v1.drawn.layers[0].series[0].points[0].y = "<b>12</b>";
    draw(grouped.raw, [bad]);
    expect(screen.queryByTestId("v1-chart")).toBeNull();
    expect(screen.getByTestId("v1-not-drawn")).toBeInTheDocument();
    expect(guardDrawn({ frame: "cartesian", x: { scale: "band", domain: ["a"] }, y: { left: { domain: [0, Infinity] }, right: null }, layers: [] })).toBeNull();
    expect(guardDrawn({ frame: "sankey" })).toBeNull();
  });
  const spec = JSON.parse(grouped.raw);
  const variants: [string, unknown][] = [
    ["__proto__ key", { ...spec, ["__proto__"]: { polluted: true } }],
    ["constructor key in a layer", { ...spec, layers: [{ ...spec.layers[0], constructor: "x" }] }],
    ["href key", { ...spec, href: "javascript:alert(1)" }],
    ["style key on a field", { ...spec, data: { ...spec.data, fields: [{ ...spec.data.fields[0], style: "color:red" }, ...spec.data.fields.slice(1)] } }],
    ["unknown kind", { ...spec, kind: "sankey" }],
    ["unknown mark", { ...spec, layers: [{ mark: "sankey", encode: {} }] }],
    ["row too short", { ...spec, data: { ...spec.data, rows: [["P-901"]] } }],
    ["rows over the cap", { ...spec, data: { ...spec.data, rows: Array.from({ length: LIMITS.rows + 1 }, () => spec.data.rows[0]) } }],
    ["a cell that is an object", { ...spec, data: { ...spec.data, rows: [[{ a: 1 }, "x", 1, 2]] } }],
    ["version 2", { ...spec, v: 2 }],
  ];
  for (const [name, v] of variants) {
    it(`refuses ${name}`, () => {
      const raw = name === "__proto__ key" ? JSON.stringify(spec).replace(/^\{/, '{"__proto__":{"polluted":true},') : JSON.stringify(v);
      expect(parseVisual(raw)).toBeNull();
      const { container } = draw(raw);
      expect(screen.getByTestId("visual-fallback")).toBeInTheDocument();
      assertInert(container);
      expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    });
  }
  it("refuses oversize, deep nesting and text over the limit", () => {
    // each one caught only by its own guard: rows within the row cap but over the byte cap; nesting inside a schedule's data
    const wide = { ...spec, data: { ...spec.data, rows: Array.from({ length: 1500 }, (_, i) => [`P-${"9".repeat(40)}${i}`, "Rated", 120, 40]) } };
    expect(JSON.stringify(wide).length).toBeGreaterThan(LIMITS.bytes);
    expect(parseVisual(JSON.stringify(wide))).toBeNull();
    expect(parseVisual(JSON.stringify({ ...wide, data: { ...wide.data, rows: wide.data.rows.slice(0, 100) } }))).not.toBeNull();
    const gantt = JSON.parse(CASES.gantt.raw);
    expect(parseVisual(JSON.stringify(gantt))).not.toBeNull();
    expect(parseVisual(JSON.stringify({ ...gantt, data: { ...gantt.data, extra: [[[[[["deep"]]]]]] } }))).toBeNull();
    expect(parseVisual(JSON.stringify(gantt).replace('"tasks":[{', '"tasks":[{"__proto__":{"polluted":true},'))).toBeNull();
    expect(parseVisual(JSON.stringify({ ...gantt, data: { ...gantt.data, constructor: { prototype: 1 } } }))).toBeNull();
    expect(parseVisual(JSON.stringify({ ...spec, title: "x".repeat(LIMITS.text + 1) }))).toBeNull();
    expect(parseVisual("{")).toBeNull();
    expect(parseVisual(JSON.stringify(spec))).not.toBeNull();
  });
});

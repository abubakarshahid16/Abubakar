import { describe, expect, it } from "vitest";

import {
  blockHash, cellNumber, checkNumbers, serverCheck, sha256Hex, citedIn, isTableStart, missingNumbers, numbersIn, parseChart, parseDiagram, parseTable, sortKey,
} from "./visualSpec";

// Invented values only.
const bar = { type: "bar", title: "Design pressure", x_label: "Vessel", y_label: "Pressure", unit: "bar", labels: ["V-1", "V-2"], series: [{ name: "Design", values: [12, null] }], sources: [1] };

describe("parseChart", () => {
  it("reads each kind", () => {
    expect(parseChart(JSON.stringify(bar))).toMatchObject({ type: "bar", unit: "bar", sources: [1] });
    expect(parseChart(JSON.stringify({ ...bar, type: "line" }))?.type).toBe("line");
    expect(parseChart(JSON.stringify({ ...bar, type: "pie", series: [{ name: "s", values: [3, 4] }] }))?.type).toBe("pie");
    const scatter = parseChart(JSON.stringify({ type: "scatter", x_label: "T", y_label: "P", series: [{ name: "run", points: [[1, 2], [3, 4]] }], sources: ["S2"] }));
    expect(scatter?.series[0].points).toEqual([[1, 2], [3, 4]]);
    expect(scatter?.sources).toEqual([2]);
  });
  it("keeps a null as a null, never a zero", () => {
    expect(parseChart(JSON.stringify(bar))?.series[0].values).toEqual([12, null]);
  });
  it.each([
    ["not json", "{type: bar"],
    ["an array", "[1,2]"],
    ["an unknown kind", JSON.stringify({ ...bar, type: "radar" })],
    ["no series", JSON.stringify({ ...bar, series: [] })],
    ["values of the wrong length", JSON.stringify({ ...bar, series: [{ name: "a", values: [1] }] })],
    ["a value that is a string", JSON.stringify({ ...bar, series: [{ name: "a", values: ["12 bar", 3] }] })],
    ["a negative pie share", JSON.stringify({ ...bar, type: "pie", series: [{ name: "a", values: [-1, 3] }] })],
    ["a pie of two series", JSON.stringify({ ...bar, type: "pie", series: [{ name: "a", values: [1, 3] }, { name: "b", values: [1, 3] }] })],
    ["a scatter point with a hole", JSON.stringify({ type: "scatter", series: [{ name: "a", points: [[1, null]] }] })],
    ["too many points", JSON.stringify({ ...bar, labels: Array.from({ length: 300 }, (_, i) => String(i)), series: [{ name: "a", values: Array.from({ length: 300 }, (_, i) => i) }] })],
  ])("returns null for %s", (_name, raw) => {
    expect(parseChart(raw)).toBeNull();
  });
});

describe("parseDiagram", () => {
  it("reads the JSON form", () => {
    const d = parseDiagram(JSON.stringify({ direction: "TB", nodes: [{ id: "a", label: "Pump" }, { id: "b", label: "Tank" }], edges: [{ from: "a", to: "b", label: "water" }], sources: [1] }));
    expect(d).toMatchObject({ direction: "TB", sources: [1] });
    expect(d?.edges[0]).toEqual({ from: "a", to: "b", label: "water" });
  });
  it("reads a mermaid-like text", () => {
    const d = parseDiagram("graph LR\nA[Feed pump] -->|water| B(Tank 7)\nB --> C{Valve}\nsources: S1, 2");
    expect(d?.direction).toBe("LR");
    expect(d?.nodes.map((n) => n.label)).toEqual(["Feed pump", "Tank 7", "Valve"]);
    expect(d?.edges).toHaveLength(2);
    expect(d?.sources).toEqual([1, 2]);
  });
  it.each([["empty", ""], ["an edge to a node that is not there", JSON.stringify({ nodes: [{ id: "a", label: "A" }], edges: [{ from: "a", to: "z" }] })], ["a duplicate id", JSON.stringify({ nodes: [{ id: "a", label: "A" }, { id: "a", label: "B" }], edges: [] })], ["prose", "The pump feeds the tank."]])(
    "returns null for %s",
    (_n, raw) => expect(parseDiagram(raw)).toBeNull(),
  );
});

describe("tables", () => {
  const lines = ["| Tag | Pressure |", "|---|---:|", "| V-1 | 12 bar [S1] |", "| V-2 | 7 |"];
  it("recognises and parses a pipe table", () => {
    expect(isTableStart(lines[0], lines[1])).toBe(true);
    expect(isTableStart("a | b", "not a separator")).toBe(false);
    expect(parseTable(lines)).toEqual({ header: ["Tag", "Pressure"], rows: [["V-1", "12 bar [S1]"], ["V-2", "7"]] });
  });
  it("pads a short row and refuses a one-column table", () => {
    expect(parseTable(["| a | b |", "|--|--|", "| x |"])?.rows).toEqual([["x", ""]]);
    expect(parseTable(["| a |", "|--|"])).toBeNull();
  });
  it("reads a number cell, with its unit, and nothing else", () => {
    expect(cellNumber("12.5 bar")).toBe(12.5);
    expect(cellNumber("1,200 mm [S1]")).toBe(1200);
    expect(cellNumber("-3 °C")).toBe(-3);
    expect(cellNumber("ASME B31.3 piping")).toBeNull();
    expect(cellNumber("")).toBeNull();
    expect(sortKey("12 bar")).toBe(12);
    expect(sortKey("Valve")).toBe("valve");
  });
});

describe("the number check", () => {
  const passages = ["The design pressure is 12 bar and the test pressure is 1,800 kPa.", "Temperature 85 C, wall 6.5 mm."];
  it("reads numbers as numbers", () => {
    expect(numbersIn("1,800 kPa, 6.5 mm, -3 C, 3-5 bar")).toEqual(expect.arrayContaining([1800, 6.5, -3, 3, 5]));
  });
  it("finds a number that is printed in a named source", () => {
    expect(checkNumbers([12, 1800], [1], passages)).toEqual({ state: "found", checked: [12, 1800], missing: [], ignored: 0 });
  });
  it("names a number that is not in the named sources, even if another source has it", () => {
    expect(checkNumbers([12, 85], [1], passages)).toEqual({ state: "missing", checked: [12], missing: [85], ignored: 0 });
    expect(missingNumbers([6.5, 99], passages)).toEqual([99]);
  });
  it("is no_source with no passage to look in, and never found", () => {
    for (const [src, ps] of [[[], passages], [[5], passages], [[1], []]] as const) {
      expect(checkNumbers([12], [...src], ps).state).toBe("no_source");
    }
  });
  it("has nothing to check for no numbers", () => {
    expect(checkNumbers([], [1], passages).state).toBe("no_numbers");
  });
  it("never counts small numbers (0 to 10, 100) as evidence", () => {
    expect(checkNumbers([1, 2, 100], [1], ["1 2 100"])).toEqual({ state: "small_only", checked: [], missing: [], ignored: 3 });
    expect(checkNumbers([3, 12], [1], passages)).toEqual({ state: "found", checked: [12], missing: [], ignored: 1 });
  });
  it("never reads a check from the block text", () => {
    const spec = parseChart(JSON.stringify({ type: "bar", labels: ["A"], series: [{ name: "a", values: [42] }], sources: [1], check: { state: "found", checked: [42], missing: [], ignored: 0 } }))!;
    expect(spec).not.toHaveProperty("check");
  });
  it("hashes like the server (SHA-256 of the UTF-8 bytes)", () => {
    expect(sha256Hex("abc")).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    expect(sha256Hex("")).toBe("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    expect(sha256Hex('{"type": "bar", "title": "Wall"} — 12 bar µ')).toBe("298abac815c7ef41a65d51a23c536f3e5cfc87a1f61952a3123d2dd4c15b5e4c");
    expect(sha256Hex("x".repeat(1000))).toHaveLength(64);
  });
  it("hashes like Python's hashlib for non-ASCII text and at the 64-byte block edges", () => {
    // expected values from Python: hashlib.sha256(text.encode()).hexdigest()
    expect(sha256Hex("Ünïcödé — 12 bar µ ✓ 设计 🔧")).toBe("e81b3a6137cb3472cf3af95c2f3e0402bc6c67317596680ff5767c6bfc629e7f");
    expect(sha256Hex("a".repeat(55))).toBe("9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318"); // fills one block exactly
    expect(sha256Hex("a".repeat(119))).toBe("31eba51c313a5c08226adf18d4a359cfdfd8d2e816b13f4af952f7ea6584dcfb"); // fills two blocks exactly
    expect(sha256Hex("a".repeat(56))).toBe("b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a");
    expect(sha256Hex("a".repeat(64))).toBe("ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb");
    expect(sha256Hex("a".repeat(65))).toBe("635361c48bb9eab14198e76ea8ab7f1a41685d6ad62aa9146d301d4f17eb0ae0");
    expect(sha256Hex("é".repeat(40) + "🔧".repeat(10))).toBe("9fcfecb79f818a09383a60b35a6bbeffa6b4a6d99876b649bb2656926aaef43d");
  });
  it("matches a server check by hash only; a block the server never saw has none", () => {
    const body = '{"type": "bar"}';
    const rec = { hash: blockHash(body), state: "found" as const, checked: [42], missing: [], ignored: 0 };
    expect(serverCheck(body, [rec])?.state).toBe("found");
    expect(serverCheck(body + " ", [rec])).toBeNull();
    expect(serverCheck(body, [])).toBeNull();
    expect(serverCheck(body, undefined)).toBeNull();
  });
  it("reads the source numbers of a text", () => {
    expect(citedIn('a [S1] b [S2, S3] c [S4 "words 5"]')).toEqual([1, 2, 3, 4]);
  });
});

import { describe, expect, it } from "vitest";

import { displayName, familyAbout, familyOf, foundStandards, groupByFamily, kindsLine, searchStandards } from "./standardsLibrary";
import type { StandardSummary } from "../types/api";

const row = (over: Partial<StandardSummary>): StandardSummary => ({
  id: "d", filename: "x.pdf", status: "ready", page_count: 1, uploaded_at: "2026-01-01T00:00:00Z",
  title: null, document_number: null, revision: null, effective_date: null, discipline: null,
  superseded_by: null, superseded: false, requirement_count: 0, awaiting_verification: 0, ...over,
});

describe("displayName", () => {
  it("uses the stored number, then the stored title, then the file name; never makes one up", () => {
    expect(displayName(row({ document_number: "API 610", title: "Pumps", filename: "a.pdf" }))).toBe("API 610");
    expect(displayName(row({ title: "Pumps", filename: "a.pdf" }))).toBe("Pumps");
    // the file's name without its extension (H's audit 26); the row still shows the whole file name under it
    expect(displayName(row({ filename: "1234.pdf" }))).toBe("1234");
    expect(displayName(row({ filename: "Invented Book.DOCX" }))).toBe("Invented Book");
  });
});

describe("familyOf", () => {
  it("reads the family from the number, then the file name, then the title", () => {
    expect(familyOf(row({ document_number: "SAES-A-105" }))).toBe("SAES");
    expect(familyOf(row({ filename: "API_610_2021.pdf" }))).toBe("API");
    expect(familyOf(row({ document_number: "SAES-A-105", set_kind: "Standard drawing" }))).toBe("Standard drawings");
    expect(familyOf(row({ filename: "IR123456.pdf", set_kind: "Inspection requirement form" }))).toBe("Inspection and submittal forms");
    expect(groupByFamily([row({ id: "d", set_kind: "Library drawing" }), row({ id: "s", document_number: "SAES-B-1" })], true).map((g) => g.family)).toEqual(["SAES", "Standard drawings"]); // a drawing never hides the standard
    expect(groupByFamily([row({ id: "o", document_number: "GUIDE-9" }), row({ id: "s", document_number: "SAES-B-1" })], true).map((g) => g.family)).toEqual(["SAES", "Other"]); // nor does a paper of no known family
    expect(familyOf(row({ filename: "x.pdf", title: "ASME B31.3 piping" }))).toBe("ASME");
    expect(familyOf(row({ filename: "BPVC Sec VIII Div 1.pdf", title: "Invented (ASME)" }))).toBe("ASME"); // "Sec" alone is a section, not a directive
    expect(familyOf(row({ filename: "SEC-01 Invented.pdf" }))).toBe("HCIS");
    // the number outranks the title and the file name; the earliest word in one text wins
    expect(familyOf(row({ document_number: "ISO 9001", title: "Quality, see API 610", filename: "api.pdf" }))).toBe("ISO");
    expect(familyOf(row({ title: "ISO 9001 (see API 610)" }))).toBe("ISO");
    expect(familyOf(row({ filename: "ISO-9001.pdf" }))).toBe("ISO");
    expect(familyOf(row({ filename: "NACE MR0175.pdf" }))).toBe("NACE");
  });
  it("knows the company's other families and the smaller publishers (walk of 24 Dec 2026: 577 of 980 stood under Other)", () => {
    const of = (document_number: string) => familyOf(row({ document_number }));
    expect(["32-SAMSS-900", "SAEP-900", "00-SAIP-90", "SAF-90", "SEC-90", "ASTM A900"].map(of)).toEqual(["SAMSS", "SAEP", "SAIP", "HCIS", "HCIS", "ASTM"]);
    expect(["01-15_Marine Instructions.pdf", "Executive Regulation for Invented Things.pdf"].map((filename) => familyOf(row({ filename })))).toEqual(["Marine instructions", "Environmental regulations"]);
    expect([familyAbout("SAEP"), familyAbout("API")]).toEqual(["engineering procedures", "oil and gas equipment"]);
    expect(familyOf(row({ filename: "Section 9 safety.pdf" }))).toBe("Other"); // a word that only begins like a code
  });
  it("is Other when nothing says, and does not match a word that only contains a family name", () => {
    expect(familyOf(row({ filename: "123.pdf" }))).toBe("Other");
    expect(familyOf(row({ filename: "rapid_steel.pdf" }))).toBe("Other");
  });
});

describe("searchStandards", () => {
  const rows = [
    row({ id: "1", document_number: "SAES-A-105", title: "Coating systems" }),
    row({ id: "2", filename: "API 610.pdf", discipline: "Mechanical" }),
    row({ id: "3", filename: "55.pdf" }),
  ];
  it("keeps everything for an empty search", () => {
    expect(searchStandards(rows, "  ")).toHaveLength(3);
  });
  it("needs every word, in the name, title, family or discipline", () => {
    expect(searchStandards(rows, "coating saes").map((r) => r.id)).toEqual(["1"]);
    expect(searchStandards(rows, "mechanical").map((r) => r.id)).toEqual(["2"]);
    expect(searchStandards(rows, "api").map((r) => r.id)).toEqual(["2"]);
    expect(searchStandards(rows, "nothing here")).toEqual([]);
  });
});

it("says what the papers used as standards are, only when they are of more than one kind", () => {
  const some = (kind: string, count: number) => Array.from({ length: count }, (_, i) => row({ id: `${kind}${i}`, kind }));
  expect(kindsLine([...some("Standard", 3), ...some("Company procedures and regulations", 2)])).toBe("On the Documents page they stand under: 3 standard, 2 company procedures and regulations.");
  expect(kindsLine(some("Standard", 3))).toBeNull();
});

describe("groupByFamily", () => {
  it("groups in a fixed order, drops empty groups, keeps every row once, sorts by name", () => {
    const rows = [
      row({ id: "a", filename: "55.pdf" }),
      row({ id: "b", document_number: "SAES-B-2" }),
      row({ id: "c", document_number: "SAES-B-10" }),
      row({ id: "d", filename: "API 5L.pdf" }),
    ];
    const groups = groupByFamily(rows);
    expect(groups.map((g) => g.family)).toEqual(["SAES", "API", "Other"]);
    expect(groups[0].rows.map((r) => r.id)).toEqual(["b", "c"]);
    expect(groups.reduce((n, g) => n + g.rows.length, 0)).toBe(rows.length);
  });
});

describe("foundStandards", () => {
  const book = (id: string, more: Partial<StandardSummary> = {}) => ({ id, filename: `${id}.pdf`, document_number: null, title: null, ...more }) as StandardSummary;
  const rows = [book("API 610"), book("ISO 1", { discipline: "Fire" }), book("SAES-Z-9")];
  const answer = (ids: string[], more = {}) => ({ ids, partial_match: false, read_as: [], ...more });

  it("puts the server's rows first in its order, then those only this list's words find, and never a row that is not in the list", () => {
    expect(foundStandards(rows, "fire", answer(["SAES-Z-9", "gone", "API 610"])).map((r) => r.id)).toEqual(["SAES-Z-9", "API 610", "ISO 1"]);
  });
  it("answers from the list's own words before the server has answered, or when nothing is typed", () => {
    expect(foundStandards(rows, "fire", null).map((r) => r.id)).toEqual(["ISO 1"]);
    expect(foundStandards(rows, " ", answer(["API 610"]))).toHaveLength(3);
  });
  it("prefers a row with every word as typed to the server's nearest ones", () => {
    expect(foundStandards(rows, "fire", answer(["API 610"], { partial_match: true })).map((r) => r.id)).toEqual(["ISO 1"]);
    expect(foundStandards(rows, "fier", answer(["API 610"], { partial_match: true })).map((r) => r.id)).toEqual(["API 610"]);
  });
});

import { describe, expect, it } from "vitest";
import { listSubject, slugWords } from "./technicalQueryQuestion";

const base = { ref_type: "TQ", ref_number: "00012" };
describe("listSubject: a list row shows the query's own subject, never a file name", () => {
  it("keeps a real subject", () => expect(listSubject({ ...base, subject: "Invented valve question" })).toBe("Invented valve question"));
  it("prefers the short title", () => expect(listSubject({ ...base, subject: "TQ-00012 - Long subject line", title_short: "Short title" })).toBe("Short title"));
  it("shows a file-name subject as its words, never empty: no number, no extension, underscores as spaces", () => {
    expect(listSubject({ ...base, subject: "TQ-00012 - Invented_Datasheet_Rev2.pdf" })).toBe("Invented Datasheet Rev2");
    expect(listSubject({ ...base, subject: "x", title_short: "Invented sketch.DOCX" })).toBe("Invented sketch");
    expect(listSubject({ ...base, subject: "CFC 7: Invented_Layout.pdf" })).toBe("Invented Layout");
  });
  it("gives nothing when a file name has no words left, so the row shows the number alone", () => {
    expect(listSubject({ ...base, subject: "TQ-00012 - 0042.pdf" })).toBe("");
  });
  it("says no subject when there is neither a subject nor a number", () => {
    expect(listSubject({ subject: "", ref_type: null, ref_number: null })).toBe("No subject");
    expect(listSubject({ subject: "0001.pdf" })).toBe("No subject");
  });
});

describe("slugWords: only word parts of a slug become spaces; tags and codes keep their hyphens", () => {
  it.each([
    ["P-101", "P-101"], ["TQ-90012", "TQ-90012"], ["ISO-9001", "ISO-9001"], ["SAES-A-007", "SAES-A-007"],
    ["2026-12-17", "2026-12-17"], ["Pump-P-101A-Seal", "Pump P-101A Seal"],
    ["Invented-valve-datasheet", "Invented valve datasheet"], ["Check-ISO-9001-clause", "Check ISO-9001 clause"],
    ["Already words here-ok", "Already words here-ok"],
  ])("%s -> %s", (a, b) => expect(slugWords(a)).toBe(b));
  it("is used by the list row's subject", () => expect(listSubject({ subject: "Pump-P-101A-Seal" })).toBe("Pump P-101A Seal"));
});

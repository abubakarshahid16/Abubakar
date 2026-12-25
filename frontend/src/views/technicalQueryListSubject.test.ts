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

describe("a slug subject in a list row reads as words (walk W6; the rule is slugWords of the query page)", () => {
  it.each([["Pump-P-101A-Seal", "Pump P-101A seal"], ["Valve-Datasheet-Review", "Valve datasheet review"], ["TQ-90012", "TQ-90012"], ["ISO-9001", "ISO-9001"]])(
    "%s -> %s", (a, b) => expect(listSubject({ subject: a, ref_type: "TQ", ref_number: "1" })).toBe(b));
  it("keeps the helper in one place", () => expect(slugWords("SAES-A-007")).toBe("SAES-A-007"));
});

describe("a title that is only a number gives way to the e-mail's subject", () => {
  const row = { ref_type: "CFC", ref_number: "00001" };
  it("the subject says more", () => expect(listSubject({ ...row, title_short: "CFC-00007)", subject: "FW: Invented answer to the pump questions (CFC-00001 to CFC-00007)" })).toBe("Invented answer to the pump questions (CFC-00001 to CFC-00007)"));
  it("no forwarding mark", () => expect(listSubject({ subject: "Fw: Invented way forward" })).toBe("Invented way forward"));
});

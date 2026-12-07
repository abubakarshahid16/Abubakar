import { describe, expect, it } from "vitest";
import { listSubject } from "./technicalQueryQuestion";

const base = { ref_type: "TQ", ref_number: "00012" };
describe("listSubject: a list row shows the query's own subject, never a file name", () => {
  it("keeps a real subject", () => expect(listSubject({ ...base, subject: "Invented valve question" })).toBe("Invented valve question"));
  it("prefers the short title", () => expect(listSubject({ ...base, subject: "TQ-00012 - Long subject line", title_short: "Short title" })).toBe("Short title"));
  it("gives nothing for a subject that is only a file name, so the row shows the number alone", () => {
    expect(listSubject({ ...base, subject: "TQ-00012 - Invented_Datasheet_Rev2.pdf" })).toBe("");
    expect(listSubject({ ...base, subject: "x", title_short: "Invented sketch.DOCX" })).toBe("");
  });
  it("says no subject when there is neither a subject nor a number", () => {
    expect(listSubject({ subject: "", ref_type: null, ref_number: null })).toBe("No subject");
    expect(listSubject({ subject: "scan001.pdf" })).toBe("No subject");
  });
});

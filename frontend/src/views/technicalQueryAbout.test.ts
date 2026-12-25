import { describe, expect, it } from "vitest";
import { listSubject, queryHeadline, readableLines } from "./technicalQueryQuestion";

const q = { subject: "90000-ABC-TQ-22 - TQ-00022.pdf", ref_type: "TQ", ref_number: "22", about: "Clarify the invented rating" };
describe("a query whose subject is only a number says what it asks (owner, 22 Dec 2026)", () => {
  it("in the list", () => expect(listSubject(q)).toBe("Clarify the invented rating"));
  it("at the top of the query", () => {
    expect(queryHeadline(q, "What is the rating?")).toBe("The contractor asks one question. Subject: Clarify the invented rating");
    expect(queryHeadline(q, "Please:\n1. one\n2. two")).toBe("The contractor asks for 2 items. Subject: Clarify the invented rating");
    expect(queryHeadline(q, "")).toMatch(/^No question has been found/);
  });
  it("never leads the question with a file name", () =>
    expect(readableLines("About TQ-00022 - 90000-ABC-TQ-00022.pdf, the contractor asks for the following:\n1. One", [])[0].text).toBe("The contractor asks for the following:"));
});

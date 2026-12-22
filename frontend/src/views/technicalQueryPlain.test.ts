import { describe, expect, it } from "vitest";
import { cleanPageWords, cleanQuoteEnd, firstPageOf, plainMarkdown, usefulLocator } from "./technicalQueryPlain";

describe("technicalQueryPlain", () => {
  it("collapses a doubled page word", () => {
    expect(cleanPageWords("Invented plan, page page 29")).toBe("Invented plan, page 29");
    expect(cleanPageWords("page 4")).toBe("page 4");
    expect(cleanPageWords("pages 4-5")).toBe("pages 4-5");
  });
  it("reads the first page of a label", () => {
    expect(firstPageOf("page 5")).toBe(5);
    expect(firstPageOf("pages 12-13")).toBe(12);
    expect(firstPageOf("page unknown")).toBeNull();
  });
  it("drops a locator that only repeats a page", () => {
    expect(usefulLocator("page 29")).toBeNull();
    expect(usefulLocator("6.1 Painting")).toBe("6.1 Painting");
  });
  it("removes a stray full stop after a closing quote only", () => {
    expect(cleanQuoteEnd("the words”.")).toBe("the words”");
    expect(cleanQuoteEnd("the words.")).toBe("the words.");
  });
  it("strips raw markdown", () => {
    expect(plainMarkdown("**COMPANY reply**\n# Head\n*   Verify it\n  * inner")).toBe("COMPANY reply\nHead\n– Verify it\n  – inner");
  });
  it("is quick on 50,000 spaces", () => {
    const text = " ".repeat(50000) + "x";
    const t = Date.now();
    cleanPageWords(text);
    cleanQuoteEnd(text);
    plainMarkdown(text);
    expect(Date.now() - t).toBeLessThan(3000);
  });
});

import { describe, expect, it } from "vitest";
import { cleanPageWords, firstPageOf, plainMarkdown, usefulLocator } from "./technicalQueryPlain";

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
  it("strips raw markdown of an old reply", () => {
    expect(plainMarkdown("**COMPANY reply**\n# Head\n*   Verify it\n  * inner")).toBe("COMPANY reply\nHead\n• Verify it\n  • inner");
  });
  it("never changes a number or a sign: powers, plus, minus, hash before a digit", () => {
    const text = "flow 10**6 to 10**7 Pa\n+ 5 bar\n- 3 mm\n# 4 bolts\n* 5 items";
    expect(plainMarkdown(text)).toBe(text);
  });
  it("a bold mark with no partner goes, its words stay (owner, 23 Dec 2026: no ** in an answer)", () => {
    expect(plainMarkdown("**The lid is round.\nIt is green.**\n15 barg** max; 10**6; a ** b")).toBe("The lid is round.\nIt is green.\n15 barg max; 10**6; a ** b");
  });
  it("is quick on 50,000 spaces and 'x'", () => {
    const text = " ".repeat(50000) + "x";
    const t = Date.now();
    cleanPageWords(text);
    plainMarkdown(text);
    plainMarkdown("**" + " ".repeat(50000));
    expect(Date.now() - t).toBeLessThan(3000);
  });
});

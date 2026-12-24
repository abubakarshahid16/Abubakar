/** What the panel reads as a wish to go somewhere, and how it names the open query in a question. Invented queries only. */
import { describe, expect, it } from "vitest";

import { LONGEST, asksToOpen, cardAnswers, pageMeant, withQuery } from "./pages";

const query = { ref: "INV-CFC-00007", title: "Invented pipe class" };

describe("the panel's own reading", () => {
  it("opens a page only when a page is named", () => {
    expect(["open the dashboard", "Go to documents page", "take me to TQs and CFCs", "open reviews", "Open chat."].map(pageMeant)).toEqual(["dashboard", "documents", "technicalQueries", "review", "chat"]);
    expect(["open CFC-7", "open the overdue CFCs", "which documents are open", "how do I open a valve", "dashboard"].map(pageMeant)).toEqual([null, null, null, null, null]);
    expect(asksToOpen("open CFC-7") && !asksToOpen("is CFC-7 open")).toBe(true);
  });
  it("answers from the card only what the card holds", () => {
    expect(["Explain this query", "what is missing here?", "What's missing", "what is this about", "summarise this CFC"].every(cardAnswers)).toBe(true);
    expect(["what is missing in the contract", "explain this clause", "what does the contract say about this", "explain the pressure class"].some(cardAnswers)).toBe(false);
  });
  it("names the query in a question about it, and leaves other questions alone", () => {
    expect(withQuery("What does the contract say about this?", query)).toBe("About CFC-00007 (Invented pipe class): What does the contract say about this?");
    for (const other of ["How many TQs came in this month?", "Compare this with TQ-12"]) expect(withQuery(other, query)).toBe(other);
    expect(withQuery("Is this right?", null)).toBe("Is this right?");
  });
  it("never sends more than the server takes", () => {
    const long = `Is this right? ${"x".repeat(450)}`;
    expect(withQuery(long, query).length).toBeLessThanOrEqual(LONGEST);
    expect(withQuery(`this ${"x".repeat(495)}`, query)).toBe(`this ${"x".repeat(495)}`);
  });
});

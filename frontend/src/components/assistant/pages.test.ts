/** What the panel reads as a wish to go somewhere. Invented queries only. */
import { describe, expect, it } from "vitest";

import { asksToOpen, cardAnswers, pageMeant, paperMeant } from "./pages";

describe("the panel's own reading", () => {
  it("opens a page only when a page is named", () => {
    expect(["open the dashboard", "Go to documents page", "take me to TQs and CFCs", "open reviews", "Open chat."].map(pageMeant)).toEqual(["dashboard", "documents", "technicalQueries", "review", "chat"]);
    expect(["open CFC-7", "open the overdue CFCs", "which documents are open", "how do I open a valve", "dashboard", "open tqs"].map(pageMeant)).toEqual([null, null, null, null, null, null]);
    expect(asksToOpen("open CFC-7") && !asksToOpen("is CFC-7 open")).toBe(true);
  });
  it("looks a paper up by its name, and nothing else", () => {
    expect(["find the fire water pump datasheet", "Where is the hazop report?", "please show me the P&ID for tank 7", "can you find ABC-PR-0012 rev 2"].map(paperMeant)).toEqual(["fire water pump datasheet", "hazop report", "P&ID for tank 7", "ABC-PR-0012 rev 2"]);
    expect(["find the clause on pumps in the contract", "find which datasheet says 10 bar", "show me the late CFCs", "find TQ-7", "find documents", "where is the pump", "what does the datasheet say", "show me the missing standards", "find the design pressure in the pump datasheet", "find the contract requirements for pumps"].map(paperMeant)).toEqual(Array(10).fill(null));
  });
  it("answers from the card only what the card holds", () => {
    expect(["Explain this query", "what is missing here?", "What's missing", "what is this about", "summarise this CFC"].every(cardAnswers)).toBe(true);
    expect(["what is missing in the contract", "explain this clause", "what does the contract say about this", "explain the pressure class"].some(cardAnswers)).toBe(false);
  });
});

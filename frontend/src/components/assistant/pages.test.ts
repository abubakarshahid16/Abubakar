/** What the panel reads as a wish to go somewhere. Invented queries only. */
import { describe, expect, it } from "vitest";

import { asksToOpen, cardAnswers, paperMeant } from "./pages";
import { placesMeant, queryMeant } from "./places";

const pageMeant = (text: string) => placesMeant(text).map((p) => p.address.slice(1)).join(" or ") || null;

describe("the panel's own reading", () => {
  it("opens a page only when a page is named", () => {
    expect(["open the dashboard", "Go to documents page", "take me to TQs and CFCs", "open reviews", "Open chat."].map(pageMeant)).toEqual(["dashboard", "documents", "technicalQueries", "review", "chat"]);
    expect(["open CFC-7", "open the overdue CFCs", "which documents are open", "how do I open a valve", "dashboard", "open tqs"].map(pageMeant)).toEqual([null, null, null, null, null, null]);
    expect(asksToOpen("open CFC-7") && !asksToOpen("is CFC-7 open")).toBe(true);
  });
  it.each([
    ["open the application TQ and CFC feature", "technicalQueries"], ["OPEN TH APLCIATION TQ AND CFC FEARURE", "technicalQueries"], ["open the aplciation tq and cfc fearure", "technicalQueries"], ["oepn tq", "technicalQueries"],
    ["can you open T Q and C F C", "technicalQueries"], ["open technical queris", "technicalQueries"], ["open leters", "technicalQueries?kind=LETTER"], ["open the letters page", "technicalQueries?kind=LETTER"],
    ["opne the dashbord", "dashboard"], ["open dahsboard", "dashboard"], ["open administration", "admin"], ["open AI submittal review", "review"], ["open CRS & Reports", "reports"], ["open standards library", "standards"],
    ["open library", "documents or standards"], ["open letters and documents", "technicalQueries?kind=LETTER or documents"],
    ["open the preview", null], ["open chart", null], ["open contract", null], ["open the app", null], ["open the letter about pumps", null], ["open the documents on pumps", null], ["open points", null], ["show me the letters", null], ["does it open tq and cfc", null], ["often tq", null], ["open queries", null], ["open the tqs", null], ["open this document", null], ["open that report", null], ["open the pager report", null], ["open the latter", null], ["open the tq sytem", "technicalQueries"], ["open the letters pgae", "technicalQueries?kind=LETTER"], ["open letters scren", "technicalQueries?kind=LETTER"], ["kindly open letters", "technicalQueries?kind=LETTER"],
  ])("%s", (said, page) => expect(pageMeant(said)).toBe(page));
  it("reads one question by its number", () => {
    expect(["oepn tq 30", "show me CFC-7", "open TQ-0030", "go to cfc 12."].map(queryMeant)).toEqual(["TQ-30", "CFC-7", "TQ-30", "CFC-12"]);
    expect(["show me the late CFCs", "what is TQ-30 about", "open TQ-30 and TQ-31", "show me tq"].map(queryMeant)).toEqual([null, null, null, null]);
  });
  it("looks a paper up by its name, and nothing else", () => {
    expect(["find the fire water pump datasheet", "Where is the hazop report?", "please show me the P&ID for tank 7", "can you find ABC-PR-0012 rev 2", "find ABC-PR-0012"].map(paperMeant)).toEqual(["fire water pump datasheet", "hazop report", "P&ID for tank 7", "ABC-PR-0012 rev 2", "ABC-PR-0012"]);
    expect(["find the clause on pumps in the contract", "find which datasheet says 10 bar", "show me the late CFCs", "find TQ-7", "find documents", "where is the pump", "what does the datasheet say", "show me the missing standards", "find the design pressure in the pump datasheet", "find the contract requirements for pumps", "find the hydrotest duration in the piping specification", "find errors in the pump datasheet", "find any conflicts between the contract and the specification", "show me the number of drawings", "show me the status of the hazop report"].map(paperMeant)).toEqual(Array(15).fill(null));
  });
  it("answers from the card only what the card holds", () => {
    expect(["Explain this query", "what is missing here?", "What's missing", "what is this about", "summarise this CFC"].every(cardAnswers)).toBe(true);
    expect(["what is missing in the contract", "explain this clause", "what does the contract say about this", "explain the pressure class"].some(cardAnswers)).toBe(false);
  });
});

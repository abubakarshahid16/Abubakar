import { describe, expect, it } from "vitest";

import { GENERAL_STARTERS, buildSuggestions, sameTitle } from "./suggestions";

describe("suggested questions come from the reader's own work", () => {
  it("names the reader's recent review and document", () => {
    const got = buildSuggestions({
      reviews: [{ submittal_filename: "Invented-valve-datasheet.pdf", status: "completed" }],
      documents: [{ filename: "Invented_pump_procedure.docx", status: "ready" }],
    });
    expect(got.map((s) => s.ask)).toEqual([
      "What did the review find in Invented-valve-datasheet?",
      "Summarise Invented pump procedure in plain English",
    ]);
    expect(got.map((s) => s.kind)).toEqual(["Your recent review", "Your recent document"]);
  });
  it("uses the general examples only when the reader has nothing", () => {
    expect(buildSuggestions({})).toEqual([...GENERAL_STARTERS]);
    expect(buildSuggestions({ documents: [], reviews: [] })).toEqual([...GENERAL_STARTERS]);
  });
  it("skips unfinished reviews, documents not ready, test records and unreadable names", () => {
    const got = buildSuggestions({
      reviews: [{ submittal_filename: "Running.pdf", status: "running" }],
      documents: [
        { filename: "xqzt brpl wmnk vcsd gthr.pdf", status: "ready" },
        { filename: "Test user.pdf", status: "ready" },
        { filename: "demo.pdf", status: "ready" },
        { filename: "Still reading.pdf", status: "extracting" },
      ],
    });
    expect(got).toEqual([...GENERAL_STARTERS]);
  });
  it("never offers more than four, and one name once", () => {
    const docs = Array.from({ length: 9 }, (_, i) => ({ filename: `Invented document ${i}.pdf`, status: "ready" }));
    expect(buildSuggestions({ documents: [...docs, docs[0]] })).toHaveLength(4);
  });
});

describe("two titles that are the same after folding are offered once, the newer kept", () => {
  it("folds case, spacing and punctuation", () => {
    const got = buildSuggestions({ documents: [{ filename: "Invented Pump Procedure.pdf" }, { filename: "invented_pump  procedure.PDF" }, { filename: "Other plan.pdf" }] });
    expect(got.map((s) => s.ask)).toEqual(["Summarise Invented Pump Procedure in plain English", "Summarise Other plan in plain English"]);
  });
  it("treats one wrong letter as the same title", () => {
    const got = buildSuggestions({ documents: [{ filename: "Invented valve datasheet.pdf" }, { filename: "Invented valve datashet.pdf" }, { filename: "Invented valve datasheat.pdf" }] });
    expect(got).toHaveLength(1);
    expect(got[0].ask).toBe("Summarise Invented valve datasheet in plain English");
  });
  it("keeps apart papers that differ by a tag, letter, number or plural", () => {
    for (const [a, b] of [["Pump P-101A datasheet", "Pump P-101B datasheet"], ["Pump A datasheet", "Pump B datasheet"], ["Rev A pump", "Rev B pump"], ["Tank 1A spec", "Tank 1B spec"], ["Pump datasheet", "Pumps datasheet"], ["Valve datasheet", "Valves datasheet"]]) {
      expect(sameTitle(a, b)).toBe(false);
    }
    expect(sameTitle("Invented valve datasheet", "Invented valve datashet")).toBe(true);
    expect(sameTitle("Invented valve datasheet", "Invented valve datasheat")).toBe(true);
  });
  it("keeps titles that differ by more than a letter", () => {
    const got = buildSuggestions({ documents: [{ filename: "Invented valve datasheet A.pdf" }, { filename: "Invented valve datasheet B.pdf" }] });
    expect(got).toHaveLength(2);
  });
});

describe("real documents whose names start with a test word are offered", () => {
  it("keeps Test Procedure for valves, Testing of pumps, Demo plant layout and Dummy load calc", () => {
    const names = ["Test Procedure for valves", "Testing of pumps", "Demo plant layout", "Dummy load calc"];
    const got = buildSuggestions({ documents: names.map((n) => ({ filename: `${n}.pdf`, status: "ready" })) });
    expect(got.map((s) => s.ask)).toEqual(names.map((n) => `Summarise ${n} in plain English`));
  });

  it("offers no question about a name that is only a number", () => {
    const docs = [{ filename: "90000-ABC-DEF-TQ-00012.pdf", status: "ready" }, { filename: "Invented pump datasheet.pdf", status: "ready" }];
    expect(buildSuggestions({ documents: docs }).map((s) => s.ask)).toEqual(["Summarise Invented pump datasheet in plain English"]);
  });
});

describe("the number in front of a file's name", () => {
  it("is left off the card, but stays in the question, so that the one paper meant is found", () => {
    const [first] = buildSuggestions({ documents: [{ filename: "90000-ABC-DEF-00012 Fire water pump datasheet.pdf", status: "ready" }] });
    expect(first.show).toBe("Summarise Fire water pump datasheet in plain English");
    expect(first.ask).toBe("Summarise 90000-ABC-DEF-00012 Fire water pump datasheet in plain English");
    expect(buildSuggestions({ documents: [{ filename: "90000-ABC-DEF-00012.pdf", status: "ready" }] })).toEqual([...GENERAL_STARTERS]);
  });
  it("leaves a name alone that begins with words", () => {
    const [first] = buildSuggestions({ documents: [{ filename: "Fire-water pump P-101 datasheet.pdf", status: "ready" }] });
    expect(first).toEqual({ ask: "Summarise Fire-water pump P-101 datasheet in plain English", kind: "Your recent document" });
  });
});

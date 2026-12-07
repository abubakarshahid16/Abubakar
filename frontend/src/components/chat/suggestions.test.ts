import { describe, expect, it } from "vitest";

import { GENERAL_STARTERS, buildSuggestions } from "./suggestions";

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
        { filename: "Test user notes.pdf", status: "ready" },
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

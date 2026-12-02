import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown, quotedValue } from "./Markdown";

// Second reviewer's live test (2 Dec 2026, two datasheets): quoted values showed as citation numbers ("listed as 10").
// A cited value must read as text, with its chip beside it. Invented values only.

describe("a cited value stays text beside its chip", () => {
  it("shows every value of a table-style answer next to its chip", () => {
    const answer = [
      "| Tag | Set pressure | Flange |",
      "|---|---|---|",
      "| relief valve A | “Set pressure: 15.5 barg” [S1] | “Flange rating: Class 300 RF” [S2] |",
      "| relief valve B | “Set pressure: 18.0 barg” [S1] | “Flange rating: Class 600 RF” [S2] |",
    ].join("\n");
    render(<Markdown text={answer} onCite={() => {}} />);
    const page = document.body.textContent ?? "";
    for (const value of ["15.5 barg", "Class 300 RF", "18.0 barg", "Class 600 RF"]) expect(page).toContain(value);
    expect(page).toMatch(/Set pressure: 15\.5 barg”\s*1/); // the value, then its chip's number beside it
    expect(screen.getAllByRole("button", { name: "Source 1" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "Source 2" })).toHaveLength(2);
  });

  it("keeps a CHECKED value that is only inside a raw quoted citation, never only the chip's number", () => {
    const text = 'The flange is listed as [S3 "Flange rating: Class 300 RF"].';
    render(<Markdown text={text} onCite={() => {}} verified={[{ n: 3, quote: "Flange rating: Class 300 RF" }]} />);
    const page = document.body.textContent ?? "";
    expect(page).toContain("listed as \u201cFlange rating: Class 300 RF\u201d");
    expect(page).not.toMatch(/listed as\s*3/);
    expect(screen.getByRole("button", { name: "Source 3" })).toBeInTheDocument();
  });

  it("never shows an UNCHECKED quote as the document's words", () => {
    render(<Markdown text={'The flange is listed as [S3 "Flange rating: Class 900 RTJ"].'} onCite={() => {}} />);
    expect(document.body.textContent).not.toContain("Class 900 RTJ");
  });

  it("does not repeat a value the sentence already says", () => {
    const claim = [{ n: 1, quote: "Set pressure: 15.5 barg" }];
    expect(quotedValue('[S1 "Set pressure: 15.5 barg"]', "The set pressure is 15.5 barg ", claim)).toBeNull();
    expect(quotedValue('[S1 "Set pressure: 15.5 barg"]', "The set pressure is ", claim)).toBe("Set pressure: 15.5 barg");
    expect(quotedValue('[S1 "Set pressure: 15.5 barg"]', "The set pressure is ")).toBeNull();  // not a checked claim
    expect(quotedValue("[S1]", "anything", claim)).toBeNull();
  });
});

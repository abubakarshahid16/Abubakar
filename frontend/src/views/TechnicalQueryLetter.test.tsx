/** The reply in two layers (owner, 16 Dec 2026): the letter shows no labels, source numbers or process words; a sentence a check
 *  failed on is highlighted, never dropped; the evidence panel beside it is keyed by the sentence's number. Invented values only. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ReplyLetter } from "../api/technicalQueries";
import { EVIDENCE_TITLE, FLAGGED_WORDS, LetterWithEvidence } from "./TechnicalQueryLetter";

const LETTER: ReplyLetter = {
  header: "Draft by Claude (invented-app-model) — an engineer checks and signs before it is sent.",
  text: "1. COMPANY does not accept the reduced free height. The drawing shows 3,200 mm.",
  lines: [[{ t: "1. COMPANY does not accept the reduced free height.", n: 1, flag: false }, { t: "The drawing shows 3,200 mm.", n: 2, flag: true }], [], [{ t: "**Resolution**", n: null, flag: false }]],
  evidence: [
    { n: 1, sentence: "1. COMPANY does not accept the reduced free height.", class: "contract", class_words: "Verified contract fact", flag: false, in_letter: true, checks: [], sources: [{ label: "S1", document: "Invented Schedule Q", source_kind: "contract document", page: 4, quote: "invented clear height" }] },
    { n: 2, sentence: "The drawing shows 3,200 mm.", class: "unverified", class_words: "Unverified, needs confirmation", flag: true, in_letter: true, why: "A check failed on this sentence: see the checks.", checks: ["(no source given for this - to be checked)"], sources: [] },
    { n: 3, sentence: "Numbers compared: 3200 mm (a) against 3650 mm (b); difference 450 mm.", class: "code", class_words: "Calculated by code", flag: false, in_letter: false, checks: ["(difference checked by code)"], sources: [] },
  ],
  flagged: 1,
  checks: ["Clause check: the contractor cites clause 9.9; no clause 9.9 was found in any of the 1 contract document you may read."],
};

describe("LetterWithEvidence", () => {
  it("readability (22 Dec 2026): no box around the letter or around each evidence entry; the flagged count and the header stay in sight", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    const letterBox = screen.getByTestId("letter-text").parentElement!;
    expect(letterBox.className).not.toMatch(/\bborder\b|\brounded\b/);
    for (const entry of [...screen.getAllByTestId("evidence-entry"), ...screen.getAllByTestId("evidence-flagged")]) {
      expect(entry.className).not.toMatch(/\brounded border\b/);
    }
    expect(screen.getByTestId("evidence-panel").className).not.toMatch(/border-dashed/);
    expect(screen.getByTestId("letter-flagged-count").textContent).toBe(FLAGGED_WORDS(1));
    expect(screen.getByTestId("letter-header").textContent).toBe(LETTER.header);
  });

  it("folds the team-only evidence under the letter, closed, with its count; a sentence's number opens it; a failed sentence stays marked", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    const panel = screen.getByTestId("evidence-panel") as HTMLDetailsElement;
    expect(panel.tagName).toBe("DETAILS");
    expect(panel.open).toBe(false); // closed by default (owner, 22 Dec 2026)
    expect(panel.querySelector("summary")?.textContent).toBe(`${EVIDENCE_TITLE} (3)`);
    // the honest marks stay in sight outside the fold: the wavy line in the letter and the count above it
    expect(screen.getByTestId("letter-flagged").closest("details")).toBeNull();
    expect(screen.getByTestId("letter-flagged-count").closest("details")).toBeNull();
    fireEvent.click(screen.getAllByTestId("evidence-number")[1]);
    expect(panel.open).toBe(true);
  });

  it("shows the clean letter with its one header line and no process words", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    expect(screen.getByTestId("letter-header").textContent).toBe(LETTER.header);
    const text = screen.getByTestId("letter-text").textContent ?? "";
    for (const word of ["[S1", "to be checked", "AI recommendation", "Numbers compared", "**"]) expect(text).not.toContain(word);
    expect(text).toContain("COMPANY does not accept the reduced free height.");
    expect(text).toContain("Resolution");
  });

  it("shows who asks whom under the header when the draft says it, and nothing for an older draft", () => {
    const words = "Interface query from another project's contractor (read by the AI, to be checked)";
    const { unmount } = render(<LetterWithEvidence letter={{ ...LETTER, direction: words }} />);
    expect(screen.getByTestId("letter-direction").textContent).toBe(words);
    unmount();
    render(<LetterWithEvidence letter={LETTER} />);
    expect(screen.queryByTestId("letter-direction")).toBeNull();
  });

  it("highlights a failed sentence in the letter and marks it in the evidence panel; nothing is dropped", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    expect(screen.getByTestId("letter-flagged").textContent).toContain("The drawing shows 3,200 mm.");
    expect(screen.getByTestId("letter-flagged-count").textContent).toBe(FLAGGED_WORDS(1));
    const panel = screen.getByTestId("evidence-panel");
    expect(panel.getAttribute("aria-label")).toBe(EVIDENCE_TITLE);
    const flagged = within(panel).getByTestId("evidence-flagged");
    expect(flagged.textContent).toContain("Unverified, needs confirmation");
    expect(flagged.textContent).toContain("(no source given for this - to be checked)");
    expect(within(panel).getAllByTestId("evidence-entry")).toHaveLength(2);
    expect(panel.textContent).toContain("(not in the letter)");
    expect(panel.textContent).toContain("invented clear height");
    expect(within(panel).getByTestId("evidence-checks").textContent).toContain("Clause check:");
  });

  it("shows each item as its own block: a bold heading line, then its sentences; the number never changes line height", () => {
    const lines = [[{ t: "Invented pit depth – clarified.", n: 1, flag: false, head: true }],
      [{ t: "COMPANY confirms the depth.", n: 2, flag: false }, { t: "The contractor shall resubmit.", n: 3, flag: true }]];
    render(<LetterWithEvidence letter={{ ...LETTER, lines }} />);
    const heading = screen.getByTestId("letter-item-heading");
    expect(heading.textContent).toContain("Invented pit depth – clarified.");
    expect(heading.className).toContain("font-semibold");
    expect(heading.nextElementSibling?.textContent).toContain("COMPANY confirms the depth.");
    expect(screen.getByTestId("letter-text").className).toContain("leading-7"); // 16px text on a fixed line height (owner, 22 Dec 2026)
    for (const n of screen.getAllByTestId("evidence-number")) {
      expect(n.className).not.toContain("align-super");
      expect(n.className).toContain("leading-none");
      expect(n.className).toContain("inline-note-number"); // out of the 44px floor (index.css): a number inside a sentence
    }
    expect(screen.getByTestId("letter-flagged").textContent).toContain("The contractor shall resubmit.");
  });

  it("keys each sentence to its evidence by number", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    fireEvent.click(screen.getByRole("button", { name: "Evidence for sentence 2" }));
    expect(document.getElementById("letter-evidence-2")?.className).toContain("ring-1");
  });
});

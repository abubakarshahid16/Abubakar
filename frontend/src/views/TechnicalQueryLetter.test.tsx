/** The reply in two layers (owner, 16 Dec 2026): the letter shows no labels, source numbers or process words; a sentence a check
 *  failed on is highlighted, never dropped; the evidence panel beside it is keyed by the sentence's number. Invented values only. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ReplyLetter } from "../api/technicalQueries";
import { decideNotes, toDecide, EVIDENCE_TITLE, FLAGGED_WORDS, HIDE_CHECKS, LetterWithEvidence, NOTES_WORDS, SHOW_CHECKS } from "./TechnicalQueryLetter";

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

const showChecks = () => fireEvent.click(screen.getByRole("button", { name: SHOW_CHECKS }));

describe("LetterWithEvidence", () => {
  it("opens as the answer alone: no underline, no numbers, no evidence; how many sentences need a check is always in sight", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    expect(screen.getByTestId("letter-flagged-count").textContent).toBe(FLAGGED_WORDS(1));
    expect(screen.getByTestId("letter-notes-count").textContent).toBe(NOTES_WORDS(1));
    expect(screen.queryAllByTestId("evidence-number")).toHaveLength(0);
    expect(screen.queryByTestId("evidence-panel")).toBeNull();
    expect(screen.getByTestId("reply-letter").innerHTML).not.toMatch(/decoration-wavy|bg-warn/);
    showChecks();
    expect(screen.getByTestId("evidence-panel")).toBeInTheDocument();
    expect(screen.getByTestId("letter-flagged").querySelector("mark")).not.toBeNull();
    expect(screen.getByTestId("reply-letter").innerHTML).not.toContain("decoration-wavy");
    fireEvent.click(screen.getByRole("button", { name: HIDE_CHECKS }));
    expect(screen.queryByTestId("evidence-panel")).toBeNull();
  });

  it("notes for the engineer stand under the letter, folded, and never in it", () => {
    render(<LetterWithEvidence letter={{ ...LETTER, notes: [[{ t: "- Clause 9 agrees.", n: 3, flag: true }]] }} />);
    const notes = screen.getByTestId("engineer-notes");
    expect(notes).not.toHaveAttribute("open");
    expect(notes).toHaveTextContent("Notes for you, the engineer (not sent)Clause 9 agrees. (to be checked)");
    expect(screen.getByTestId("letter-text")).not.toHaveTextContent("Clause 9");
  });

  it("the wording from before the letter was shortened is folded on its own", () => {
    const notes = [[{ t: "- Clause 9 agrees.", n: 3, flag: false }], [{ t: "- Wording before the letter was shortened: The lid is round.", n: 4, flag: false }]];
    render(<LetterWithEvidence letter={{ ...LETTER, notes }} />);
    const before = screen.getByTestId("shortened-notes");
    expect(before).not.toHaveAttribute("open");
    expect(before).toHaveTextContent("What was shortened or worded differently (1)The lid is round.");
  });

  it("a section heading of the reply stands out; the basis under it reads as dark as the rest", () => {
    render(<LetterWithEvidence letter={{ ...LETTER, lines: [[{ t: "**Company evaluation**", n: null, flag: false }], [{ t: "Not accepted.", n: 1, flag: false }], [{ t: "**Basis**", n: null, flag: false }], [{ t: "- Invented Schedule Q, clause 4.", n: 2, flag: false }]] }} />);
    expect(screen.getByText("Company evaluation").closest("p")!.className).toContain("border-t");
    expect(screen.getByText(/Invented Schedule Q/).closest("p")!.className).not.toContain("text-slateish-400"); // no faint grey (owner, 23 Dec 2026)
    expect(screen.getByText("Not accepted.").closest("p")!.className).not.toContain("text-slateish-400");
  });

  it("readability (22 Dec 2026): no box around the letter or around each evidence entry; the flagged count and the header stay in sight", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    showChecks();
    const letterBox = screen.getByTestId("letter-text").parentElement!;
    expect(letterBox.className).not.toMatch(/\bborder\b|\brounded\b/);
    for (const entry of [...screen.getAllByTestId("evidence-entry"), ...screen.getAllByTestId("evidence-flagged")]) {
      expect(entry.className).not.toMatch(/\brounded border\b/);
    }
    expect(screen.getByTestId("evidence-panel").className).not.toMatch(/border-dashed/);
    expect(screen.getByTestId("letter-flagged-count").textContent).toBe(FLAGGED_WORDS(1));
    expect(screen.getByTestId("letter-header").textContent).toBe(LETTER.header);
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
    showChecks();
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
    showChecks();
    const heading = screen.getByTestId("letter-item-heading");
    expect(heading.textContent).toContain("Invented pit depth – clarified.");
    expect(heading.className).toContain("font-semibold");
    expect(heading.nextElementSibling?.textContent).toContain("COMPANY confirms the depth.");
    expect(screen.getByTestId("letter-text").className).toContain("leading-7");
    for (const n of screen.getAllByTestId("evidence-number")) {
      expect(n.className).not.toContain("align-super");
      expect(n.className).toContain("leading-none");
      expect(n.className).toContain("inline-note-number"); // out of the 44px floor (index.css): a number inside a sentence
    }
    expect(screen.getByTestId("letter-flagged").textContent).toContain("The contractor shall resubmit.");
  });

  it("keys each sentence to its evidence by number", () => {
    render(<LetterWithEvidence letter={LETTER} />);
    showChecks();
    fireEvent.click(screen.getByRole("button", { name: "Evidence for sentence 2" }));
    expect(document.getElementById("letter-evidence-2")?.className).toContain("ring-1");
  });

  it("shows a point the engineer settles first above the letter, not in the closed notes", () => {
    const notes = [[{ t: "- Decide this first, before the letter is approved: which invented edition governs.", n: null, flag: false }], [{ t: "- A plain note.", n: null, flag: false }]];
    render(<LetterWithEvidence letter={{ ...LETTER, notes }} />);
    expect(screen.getByTestId("decide-first")).toHaveTextContent("Which invented edition governs");
    expect(screen.getByTestId("engineer-notes")).not.toHaveTextContent("invented edition");
    expect(screen.getByTestId("engineer-notes")).toHaveTextContent("A plain note.");
  });

  it("says that the letter was written twice once, apart from the points to settle", () => {
    const twice = [{ t: "- Decide this first, before the letter is approved: the letter was written a second time and nobody has read it again. Compare every decision.", n: null, flag: false }];
    const real = [{ t: "- Decide this first, before the letter is approved: which invented edition governs.", n: null, flag: false }];
    expect(decideNotes([twice, real])).toEqual({ decide: [real], twice: true });
    expect(decideNotes([twice])).toEqual({ decide: [twice], twice: false }); // it holds the approval, so alone it stays a point
    render(<LetterWithEvidence letter={{ ...LETTER, notes: [real, twice] }} />);
    expect(screen.getByTestId("decide-first").querySelectorAll("li")).toHaveLength(1);
    expect(screen.getByTestId("written-twice")).toHaveTextContent("wrote this letter a second time");
    expect(screen.getByTestId("engineer-notes")).not.toHaveTextContent("second time");
  });

  it("shows each question to settle once, short, with every answer to compare one press away", () => {
    const say = (t: string) => [{ t: `- Decide this first, before the letter is approved: ${t}`, n: null, flag: false }];
    const notes = [
      say("a second AI reader says this decision may be unsafe. Question: Which invented pump stays?. The letter: Pump one. Better: Both pumps. Why: The clause names two. The letter was written again after this point was raised: see whether it now settles it."),
      say("3 held paper(s) could not be read."),
      say("the second letter answers this question otherwise. Question: Which invented pump stays?. Before: Pump one. Now: Both pumps. It is a matter of safety."),
    ];
    const made = toDecide(notes);
    expect(made.map((d) => [d.question, d.points.length])).toEqual([["Which invented pump stays?", 2], [null, 1]]);
    render(<LetterWithEvidence letter={{ ...LETTER, notes }} />);
    const box = screen.getByTestId("decide-first");
    expect(box.querySelectorAll("li")).toHaveLength(2);
    expect(box).toHaveTextContent("A second AI reader says this decision may be unsafe.");
    const more = within(box).getByTestId("decide-readings");
    expect(more).not.toHaveAttribute("open");
    for (const words of ["The letter: Pump one.", "Better: Both pumps.", "Why: The clause names two.", "Before: Pump one.", "Now: Both pumps."]) expect(more).toHaveTextContent(words);
    expect(made[0].points[1].what).toBe("The second letter answers this question otherwise. It is a matter of safety."); // never behind the press
    expect(made[0].points[0].what).toContain("see whether it now settles it.");
    const doubt = toDecide([say("a reader says so. Question: Which one?. The letter: One. Why: Two are named. The app did not find the words it rests on: read the page yourself.")])[0].points[0];
    expect(doubt).toEqual({ what: "A reader says so. The app did not find the words it rests on: read the page yourself.", parts: ["The letter: One.", "Why: Two are named."], flag: false });
    expect(toDecide([say("a. Question: Which?. Why: Nobody asked. It is about cost or time")])[0].points[0]).toEqual({ what: "A. It is about cost or time.", parts: ["Why: Nobody asked."], flag: false });
    expect(toDecide([say("a. Question: not named. Answer: One."), say("b. Question: not named. Answer: Two.")])).toHaveLength(2);
    expect(toDecide([say("a reader says so. Question: Which one?. The letter: One. Why: Two are named. THIS WAS NOT FOUND IN THE LETTER: 4.5 m, pump two. The letter was written again.")])[0].points[0].what)
      .toBe("A reader says so. THIS WAS NOT FOUND IN THE LETTER: 4.5 m, pump two.");
  });
});

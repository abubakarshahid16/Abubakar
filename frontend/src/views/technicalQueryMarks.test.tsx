/** What the engineer reads in an answer (owner, 23 Dec 2026): bold is bold, no typing marks, the highlight covers the labelled sentence and
 *  nothing else, a source without a page still opens. Invented words only. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ReplyLetter } from "../api/technicalQueries";
import { HeldSentences } from "./TechnicalQueryHeldSentences";
import { LetterWithEvidence, SHOW_CHECKS } from "./TechnicalQueryLetter";
import { PointsToCheck, ReplyText } from "./TechnicalQueryReadableParts";
import { pageNumber } from "./TechnicalQuerySourceLinks";
import { markedPieces } from "./technicalQueryQuestion";
import { boldRuns, plainWords, shortPoint } from "./technicalQueryReadable";

const strong = (box: HTMLElement) => [...box.querySelectorAll("strong")].map((s) => s.textContent);

describe("bold marks", () => {
  it.each([
    ["The **round lid** is green.", "The round lid is green."], ["The **round lid is green.", "The round lid is green."], ["The round lid** is green.", "The round lid is green."],
    ["**A** then **b", "A then b"], ["***Lid***", "Lid"], ["*Lid* and *lid", "Lid and lid"], ["__Lid__ and `lid`", "Lid and lid"], ["## Lid", "Lid"],
    ["10**6 Pa, 2 * 3, 2*3, part_no__1", "10**6 Pa, 2 * 3, 2*3, part_no__1"], ["", ""]])("%s", (text, shown) => expect(plainWords(text)).toBe(shown));

  it("a mark opened in one sentence and closed in the next makes both bold; no word is lost", () => {
    expect(boldRuns(["The **lid is round.", "It is green.** It stays."])).toEqual([
      [{ text: "The ", bold: false }, { text: "lid is round.", bold: true }], [{ text: "It is green.", bold: true }, { text: " It stays.", bold: false }]]);
    expect(boldRuns(["", "x"])).toEqual([[], [{ text: "x", bold: false }]]);
  });

  it("a reply shows real bold and no mark anywhere", () => {
    const { container } = render(<ReplyText answer={"**Lids\n\n1. **Round lid**\nThe lid is **green.\n* The **box** is dry.\n\nEnd**"} />);
    expect(container.textContent).not.toMatch(/\*/);
    expect(strong(container)).toEqual(["box"]);
    for (const word of ["Lids", "Round lid", "The lid is green.", "End"]) expect(container).toHaveTextContent(word);
  });

  it("nor in the points to check and the held sentences", () => {
    const { container } = render(<><PointsToCheck marks={["The **lid is not named."]} />
      <HeldSentences points={[{ n: 1, kinds: [], sentence: "**The lid** is round.", why: "No source.", sources: [], can_check: false }]} evidence={[]} busy={false} onCheck={() => undefined} /></>);
    expect(container.textContent).not.toMatch(/\*/);
  });
});

describe("a long point to check", () => {
  it("is cut after a sentence and keeps every word behind a fold; a short one stays whole", () => {
    const long = `Kept, to be checked: 3 sentences of the reply. ${"Each invented lid is looked at once more by the maker. ".repeat(12)}End of it.`;
    const [head, rest] = shortPoint(long);
    expect(`${head} ${rest}`).toBe(long);
    expect(head.length).toBeLessThanOrEqual(220);
    expect(head.endsWith(".")).toBe(true);
    expect(shortPoint("A short point.")).toEqual(["A short point.", ""]);
    const { container } = render(<PointsToCheck marks={[long]} />);
    expect(screen.getByText("Show the rest of this point")).toBeInTheDocument();
    expect(container).toHaveTextContent("End of it.");
  });
});

describe("the highlight in the letter", () => {
  const ev = (n: number, sentence: string, flag: boolean) => ({ n, sentence, class: "x", class_words: "x", flag, in_letter: true, checks: ["A **check."], sources: [], why: null });
  const letter = { header: "**Written** by the app", direction: null, text: "", flagged: 2, checks: ["One **note**."], notes: [],
    lines: [[{ t: "- The **lid is round.", n: 1, flag: false }, { t: "It is green.** ", n: 2, flag: true }, { t: "It is dry.", n: 3, flag: false }], [{ t: "- The box is **red**.", n: 4, flag: true }]],
    evidence: [ev(1, "The **lid is round.", false), ev(2, "It is green.**", true), ev(3, "It is dry.", false), ev(4, "The box is **red**.", true)] } as unknown as ReplyLetter;

  it("covers exactly the labelled sentences: no bullet, no space, no number, no neighbour", () => {
    const { container } = render(<LetterWithEvidence letter={letter} />);
    expect(container.querySelector("mark")).toBeNull(); // the answer alone first
    fireEvent.click(screen.getByRole("button", { name: SHOW_CHECKS }));
    expect([...container.querySelectorAll("mark")].map((m) => m.textContent)).toEqual(["It is green.", "The box is red."]);
    expect(container.textContent).not.toMatch(/\*/);
    expect(strong(screen.getByTestId("letter-text"))).toEqual(["lid is round.", "It is green.", "red"]);
    expect(screen.getByTestId("letter-text").textContent).toContain("• The box is red.");
  });
});

it("a passage marks whole words of the question only, the longest first", () => {
  expect(markedPieces("Pre-coating, coating-free, coating thickness and coating.", ["coating", "coating thickness"]).filter((p) => p.hit).map((p) => p.text)).toEqual(["coating thickness", "coating"]);
});

it("the page a source states, or none", () => {
  expect([4, "pages 12-13", "12-13", "p. 7", "Page 9", 0, "0", -1, "n/a", "", null].map((p) => pageNumber(p))).toEqual([4, 12, 12, 7, 9, null, null, null, null, null, null]);
});

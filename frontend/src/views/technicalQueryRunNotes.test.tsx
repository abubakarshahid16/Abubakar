/** What the app found about its own run (`technical_query_run_notes`): a number on no page stands beside its sentence and among the points;
 *  how the reply was made stays in its fold. Invented words. */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { ReplyLetter } from "../api/technicalQueries";
import { LetterWithEvidence, SHOW_CHECKS } from "./TechnicalQueryLetter";
import { PointsToCheck } from "./TechnicalQueryReadableParts";
import { splitMarks } from "./technicalQueryReadable";

afterEach(cleanup);

const POINT = (n: string) => `Number found on no page: ${n}. It may be worked out, or read from a picture. Compare it with the source before you approve. It stands in: “The gap is ${n} mm.”`;

describe("what the app found about its own run", () => {
  it("folds how the reply was made and keeps the number among the points", () => {
    const made = ["Read from a picture: Book, page 4.", "Read from a table: Book, page 6.", "Named, but no authority: Letter 1.", "Clause number not seen on its page: Book, clause 5.", "Papers not read for this reply: 3. If the subject could stand in one of them, look there."];
    expect(splitMarks([POINT("777"), ...made], false)).toEqual({ made, shown: [POINT("777")] });
  });

  it("joins several numbers under one line with their count", () => {
    render(<PointsToCheck marks={[POINT("777"), POINT("12.5")]} />);
    expect(screen.getByText("Number found on no page: 2 points")).toBeTruthy();
  });

  it("names the number beside its sentence once the checks are shown, and not before", () => {
    const letter: ReplyLetter = { header: null, text: "The gap is 777 mm.", flagged: 0,
      lines: [[{ t: "The gap is 777 mm.", n: 1, flag: false, numbers: ["777"] }]],
      evidence: [{ n: 1, sentence: "The gap is 777 mm.", class: "x", class_words: "x", flag: false, in_letter: true, checks: [], sources: [] }] };
    render(<LetterWithEvidence letter={letter} />);
    expect(screen.queryByTestId("letter-number")).toBeNull();
    fireEvent.click(screen.getByText(SHOW_CHECKS));
    expect(screen.getByTestId("letter-number").textContent).toBe(" (777: found on no page, check)");
  });

  it("says beside a sentence that it was read from a picture, once the checks are shown", () => {
    const letter: ReplyLetter = { header: null, text: "The lid is green.", flagged: 0,
      lines: [[{ t: "The lid is green.", n: 1, flag: false, picture: true }]],
      evidence: [{ n: 1, sentence: "The lid is green.", class: "x", class_words: "x", flag: false, in_letter: true, checks: [], sources: [] }] };
    render(<LetterWithEvidence letter={letter} />);
    expect(screen.queryByTestId("letter-picture")).toBeNull();
    fireEvent.click(screen.getByText(SHOW_CHECKS));
    expect(screen.getByTestId("letter-picture").textContent).toBe(" (read from a picture, compare it)");
  });
});

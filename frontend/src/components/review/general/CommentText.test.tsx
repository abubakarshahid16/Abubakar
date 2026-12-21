/** One issue per comment (owner, 17 Dec 2026): a new comment's finding, evidence and action are shown one per line; an older
 *  run's one-block comment reads exactly as before. Invented values only. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CommentText } from "./CommentText";
import { commentParts } from "./commentParts";

describe("CommentText", () => {
  it("splits a new comment into its finding, evidence and action, skipping empty lines", () => {
    expect(commentParts("The value is wrong.\n\n Paper 5; rule 10. \nCorrect it.")).toEqual(["The value is wrong.", "Paper 5; rule 10.", "Correct it."]);
    expect(commentParts(null)).toEqual([]);
  });

  it("keeps an older one-block comment as one part, word for word", () => {
    const old = "An invented older comment in one block. Revise the entry.";
    expect(commentParts(old)).toEqual([old]);
    render(<CommentText as="p" testId="c" text={old} />);
    expect(screen.getByTestId("c").textContent).toBe(old);
  });

  it("shows each part on its own line", () => {
    render(<CommentText as="p" testId="c" className="x" text={"Finding.\nEvidence.\nAction."} />);
    const el = screen.getByTestId("c");
    expect(el.tagName).toBe("P");
    expect(el.className).toBe("whitespace-pre-line x");
    expect(el.textContent).toBe("Finding.\nEvidence.\nAction.");
  });
});

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { LetterEvidence } from "../api/technicalQueries";
import { CHECKED_IT, HeldSentences } from "./TechnicalQueryHeldSentences";

const EVIDENCE = [{ n: 1, sentence: "The lid is grey.", sources: [{ label: "S2", document: "Lid book", page: 4, quote: "every lid is grey" }], checks: [] }] as unknown as LetterEvidence[];

describe("the sentences that hold a reply", () => {
  it("shows each with its reason and source, and checks only the one pressed", () => {
    const onCheck = vi.fn();
    render(<HeldSentences busy={false} evidence={EVIDENCE} onCheck={onCheck} points={[
      { n: 1, kinds: ["unsupported"], sentence: "The lid is grey.", sources: ["S2"], why: "The source it names may not say this.", can_check: true },
      { n: 2, kinds: ["quote"], sentence: "The door is red.", sources: ["S9"], why: "The words it quotes were not found in the source.", can_check: false },
    ]} />);
    expect(screen.getByText("2 sentences to check before you approve")).toBeInTheDocument();
    expect(screen.getByText(/Source: Lid book, page 4/)).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1); // a false quotation has no such button
    fireEvent.click(screen.getByRole("button", { name: CHECKED_IT }));
    expect(onCheck).toHaveBeenCalledWith({ n: 1, sentence: "The lid is grey." });
  });
  it("says nothing when nothing is held", () => {
    const { container } = render(<HeldSentences points={[]} evidence={[]} busy={false} onCheck={() => undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

/** Labels of the general review's "How this review was made" view: second look, audience, cost, blank cells. Invented values only. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { GeneralLine, GeneralReview } from "../../../api/generalReview";
import { confirmationsLine, HowReviewMade, secondLookWords, sixSteps, totalsByStep } from "./HowReviewMade";

const line = (n: number, over: Partial<GeneralLine> = {}): GeneralLine => ({
  n, field: `Invented field ${n}`, page: n, label: "Question", shown_label: "Question", comment: `invented comment ${n}`, quote: "",
  item_id: `C00${n}`, standard: "", clause: "", source: "not from a held standard", compared: "", compare_kind: "", ...over,
});

function review(over: Partial<GeneralReview> = {}): GeneralReview {
  const points = [line(1), line(2, { page: null, page_words: "no page (checklist item)", source: "engineering knowledge (book not held)", source_shown: "engineering knowledge, no held rule book", rule_book: "engineering knowledge, no held rule book" })];
  return {
    paper_document_id: "doc1", run_id: "g1", method: "aim-1", mark: "AI, to be checked", status: "completed",
    identity: { kind: "contract", equipment_type: null, subject: "invented agreement" },
    counts: { points: 2, comments: 2, by_label: {}, boundary: "this paper, this review", confirmations: 1, comment_lines: 2, confirmation_lines: 1 },
    comments: points, points, books: [], books_not_readable: 0, not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: "k", items: 1, always_items: 0, reused: false, built_from: "x" },
    cost: { usd: 0 }, seconds: 10, calls: [],
    completeness: { ok: true, page: 2, database: 2, file_rows: 2, sentence: null },
    ...over,
  } as unknown as GeneralReview;
}

describe("review labels", () => {
  it("counts the focused review's checking engineer as the second look", () => {
    const calls = [{ step: "aim_judge", model: "m", usd: 0 }, { step: "aim_check", model: "m2", usd: 0 }, { step: "aim_resolve", model: "m", usd: 0 }];
    const step = sixSteps(review({ calls })).find((x) => x.key === "second");
    expect(step?.line).not.toMatch(/No second look/);
    expect(step?.chip).toBe("Done");
    expect(secondLookWords(calls)).toMatch(/checking engineer/);
  });

  it("says why no second look ran when the record says so", () => {
    const off = sixSteps(review({ steps_not_applied: [{ step: "aim_check", why: "invented fault", sentence: "s" }] } as never));
    expect(off.find((x) => x.key === "second")?.line).toMatch(/No second look ran: invented fault/);
  });

  it("uses the paper's own audience in the confirmations sentence", () => {
    const company = review({ audience: "company", audience_words: { asked: "the paper's author (ACME)", for: "ACME", rows: "contract gaps for ACME" } });
    expect(confirmationsLine(company)).toMatch(/2 comments for ACME .* qualified for ACME/);
    expect(confirmationsLine(company)).not.toMatch(/contractor/);
    expect(confirmationsLine(review())).toMatch(/for the contractor/);
  });

  it("shows the Claude app's cost as one sentence, never 0 tokens", () => {
    const rows = totalsByStep([{ step: "aim_judge", model: "claude_mcp", engine: "claude_mcp", usd: 0 }, { step: "aim_edit", model: "m", usd: 0.5 }]);
    expect(rows[0].app).toBe(true);
    expect(rows[1].app).toBe(false);
  });

  it("never leaves the page, rule-book or equipment cell blank", () => {
    render(<HowReviewMade review={review()} />);
    fireEvent.click(screen.getByRole("button", { name: /Checked each point/ }));
    expect(screen.getAllByTestId("no-page")[0]).toHaveTextContent("no page (checklist item)");
    expect(screen.getAllByText(/engineering knowledge, no held rule book/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Named the paper/ }));
    expect(screen.getByTestId("how-paper")).toHaveTextContent("not applicable (contract paper)");
  });

  it("says unjudged checklist items as a label, not as a step that did not run", () => {
    const r = review({ items_not_judged: 2, items_not_judged_words: "2 checklist items could not be judged: the papers given do not answer them", steps_not_applied: [] });
    const checks = sixSteps(r).find((x) => x.key === "checks");
    expect(checks?.line).toMatch(/2 checklist items could not be judged: the papers given do not answer them/);
    expect(sixSteps(r).find((x) => x.key === "second")?.line).not.toMatch(/did not run/);
  });
});

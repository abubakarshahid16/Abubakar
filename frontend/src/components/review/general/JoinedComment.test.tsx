/** A comment joined from several lines of one point (the record of issues, architecture step 3): the page says how many lines were
 *  joined, and the joined card lists every line with its own page, each one opening it. Invented values only. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { GeneralLine, GeneralReview } from "../../../api/generalReview";
import { CommentCards } from "./CommentCards";
import { GeneralResults } from "./GeneralResults";
import { joinedLines, joinsSentence } from "./joined";

const MARK = "AI, to be checked";
const JOINED = "joined by code: one point raised on several lines (invented), each line's own words kept; to be checked";

const point = (n: number, page: number | null, field: string): GeneralLine => ({
  n, field, page, label: "AI opinion", shown_label: "AI opinion", comment: `invented words ${n}`, quote: "Item ZQ-990: to be advised",
  item_id: `W00${n}`, standard: "STD-X", clause: "4.1", source: "held standard",
});

const POINTS = [point(1, 2, "Invented value"), point(2, 5, "Other value"), point(3, 2, "Invented value"), point(4, null, "Invented value")];
const joinedRow: GeneralLine = {
  ...POINTS[0], lines: [1, 3, 4], severity: "Recommendation", title: "Invented problem", we_ask: "State the invented value.",
  applies_to: [{ page: 2, field: "Invented value", quote: "q" }], issue_flags: [JOINED],
};
const plainRow: GeneralLine = { ...POINTS[1], lines: [2], severity: "Recommendation", title: "Other problem", we_ask: "State it.",
  issue_flags: ["possibly the same as row with line 1: engineer to confirm"] };

function review(over: Partial<GeneralReview> = {}): GeneralReview {
  return {
    paper_document_id: "doc1", run_id: "g1", method: "aim-1", mark: MARK, status: "completed",
    identity: { kind: "datasheet", equipment_type: null, subject: null },
    counts: { points: 4, comments: 2, by_label: {}, boundary: "this paper, this review" },
    comments: [joinedRow, plainRow], confirmations: [], points: POINTS, books: [], not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: null, items: null, reused: null, built_from: null },
    cost: { usd: null }, completeness: { ok: true, page: 4, database: 4, file_rows: 4, sentence: null },
    ...over,
  } as GeneralReview;
}

describe("a comment joined from several lines of one point", () => {
  it("the page says in one plain line how many lines were joined into how many comments", () => {
    expect(joinsSentence({ lines: 3, issues: 1 })).toBe("3 lines were the same point and are joined into 1 comment.");
    expect(joinsSentence({ lines: 5, issues: 2 })).toBe("5 lines were the same point and are joined into 2 comments.");
    // the AI's joins (step 4) are counted apart
    expect(joinsSentence({ lines: 5, issues: 2, ai_lines: 2, ai_issues: 1 })).toBe(
      "5 lines were the same point and are joined into 2 comments; the AI found 2 of these lines to be the same point (1 comment, to be checked).",
    );
    render(<GeneralResults review={review({ issue_joins: { lines: 3, issues: 1, words: "x" } })} howTab={null} onViewPage={() => undefined} />);
    fireEvent.click(screen.getByRole("tab", { name: "How it was made" })); // round 3: the joins line is on the How it was made tab
    expect(screen.getByTestId("general-joins")).toHaveTextContent("3 lines were the same point and are joined into 1 comment.");
  });

  it("says nothing when no line is joined (an older review, or nothing repeated)", () => {
    render(<GeneralResults review={review()} howTab={null} onViewPage={() => undefined} />);
    expect(screen.queryByTestId("general-joins")).toBeNull();
  });

  it("the joined card lists every line with its own page, and each page opens", () => {
    const onViewPage = vi.fn();
    render(<CommentCards review={review()} mark={MARK} onViewPage={onViewPage} renderPlain={() => null} />);
    const [first, second] = screen.getAllByTestId("general-row");
    const box = within(first).getByTestId("card-joined");
    expect(box).toHaveTextContent("The same point was raised on 3 lines");
    const lines = within(box).getAllByTestId("card-joined-line");
    expect(lines.map((l) => l.textContent)).toEqual(["Line 1 · Invented value · p2", "Line 3 · Invented value · p2", "Line 4 · Invented value · no page"]);
    fireEvent.click(within(box).getByRole("button", { name: "line 3, page 2" }));
    expect(onViewPage).toHaveBeenCalledWith(2);
    // a row only flagged as a possible repeat is not a joined card
    expect(within(second).queryByTestId("card-joined")).toBeNull();
  });

  it("joinedLines needs the joined note and more than one line", () => {
    const r = review();
    expect(joinedLines(r, joinedRow).map((p) => p.n)).toEqual([1, 3, 4]);
    expect(joinedLines(r, plainRow)).toEqual([]);
    expect(joinedLines(r, { ...joinedRow, lines: [1] })).toEqual([]);
    // a row the AI judged one point (step 4) is a joined card too
    const byAi = { ...joinedRow, issue_flags: ["joined: the AI judged these the same point (to be checked)"] };
    expect(joinedLines(r, byAi).map((p) => p.n)).toEqual([1, 3, 4]);
    expect(joinedLines({ ...r, points: undefined } as unknown as GeneralReview, joinedRow)).toEqual([]);
  });
});

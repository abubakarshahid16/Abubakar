import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LetterClause } from "../api/technicalQueries";
import { CLAUSES_LIMIT, DecidingClauses, LATER, MISSING } from "./TechnicalQueryClauses";

const letterClauses = vi.hoisted(() => vi.fn());
vi.mock("../api/technicalQueries", () => ({ letterClauses }));
afterEach(cleanup);

const clause = (n: number, more: Partial<LetterClause> = {}): LetterClause => ({ document_id: "d1", document: "Lid book.pdf", page: n, clause: `4.${n}`, quotes: ["the lid is grey"], sentences: [`The lid ${n} stays grey.`], more_sentences: 0, note: "It ends here. Next in the paper: 4.9 Doors", whole: true,
  pieces: [{ t: "4.1 Lids\n", used: false }, { t: "The lid is grey", used: true }, { t: ", but blue where rain falls.", used: false }], ...more });
const found = (clauses: LetterClause[], more = {}) => letterClauses.mockResolvedValue({ ok: true, data: { draft_id: "v1", clauses, first: 3, closed: 0, ...more } });

describe("the clauses a reply decides by", () => {
  it("shows each whole with the quoted words marked, and never says that this is all", async () => {
    found([clause(1)]);
    render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={vi.fn()} />);
    const text = await screen.findByTestId("letter-clause-text");
    expect(text.textContent).toBe("4.1 Lids\nThe lid is grey, but blue where rain falls.");
    expect([...text.querySelectorAll("mark")].map((m) => m.textContent)).toEqual(["The lid is grey"]);
    expect(screen.getByText("Lid book, clause 4.1, page 1")).toBeTruthy();
    expect(screen.getByTestId("letter-clause-end").textContent).toBe("It ends here. Next in the paper: 4.9 Doors");
    expect(screen.getByText(CLAUSES_LIMIT)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/\b(?:all right|is right|correct|complete|nothing is missing)\b/i);
  });

  it("opens the remark with the clause or the later paper, and nothing where the reply cannot be corrected", async () => {
    found([clause(1)]);
    const onRemark = vi.fn();
    const { rerender } = render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={onRemark} />);
    fireEvent.click(await screen.findByText("Something is missing in the reply"));
    fireEvent.click(screen.getByText("I know a later paper on this"));
    expect(onRemark.mock.calls).toEqual([[MISSING(clause(1))], [LATER]]);
    rerender(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={null} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows three first and says how many there are", async () => {
    found([1, 2, 3, 4, 5].map((n) => clause(n)), { closed: 2 });
    render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={null} />);
    expect(await screen.findAllByTestId("letter-clause")).toHaveLength(3);
    expect(screen.getByText("Showing 3 of 5.")).toBeTruthy();
    expect(screen.getByText("2 sources of this letter stand in papers that you may not open.")).toBeTruthy();
    fireEvent.click(screen.getByText("Show 2 more"));
    expect(screen.getAllByTestId("letter-clause")).toHaveLength(5);
  });

  it("warns under a text that is not the whole clause", async () => {
    found([clause(1, { clause: "", whole: false, note: "These are only the lines around the quoted words." })]);
    render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={null} />);
    expect((await screen.findByTestId("letter-clause-end")).className).toContain("text-warn-500");
  });

  it("says so where a clause has no text, where loading failed, and shows nothing of another version", async () => {
    found([clause(1, { pieces: [] })]);
    const first = render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={null} />);
    expect(await screen.findByText(/could not lay out this clause/)).toBeTruthy();
    first.unmount();
    letterClauses.mockResolvedValue({ ok: false, error: { message: "no" } });
    const second = render(<DecidingClauses queryId="q" draftId="v1" busy={false} onRemark={null} />);
    expect(await screen.findByTestId("clauses-failed")).toBeTruthy();
    second.unmount();
    found([clause(1)]);
    render(<DecidingClauses queryId="q" draftId="v2" busy={false} onRemark={null} />);
    await new Promise((done) => setTimeout(done, 0));
    expect(screen.queryByTestId("deciding-clauses")).toBeNull();
  });
});

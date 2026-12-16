/** The comment cards of the general review (planner's design, 18 Nov 2026). Invented values only. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const decide = vi.fn();
vi.mock("../../../api/generalReview", async (orig) => ({
  ...(await orig<typeof import("../../../api/generalReview")>()),
  generalReview: { decide: (...a: unknown[]) => decide(...a) },
}));

import type { GeneralLine, GeneralReview } from "../../../api/generalReview";
import { COMMENTS_PAGE, CommentCards, SeverityTiles } from "./CommentCards";
import { splitAsk } from "./plainCard";

const MARK = "AI, to be checked";

const card = (n: number, over: Partial<GeneralLine> = {}): GeneralLine => ({
  n, field: `Field ${n}`, page: n, label: "Question", shown_label: "Question", comment: `invented comment ${n}`, quote: `invented quote ${n}`,
  item_id: `C00${n}`, standard: "STD-X", clause: `4.${n}`, source: "held standard",
  severity: "Check a value", title: `Invented problem ${n}`, paper_says: `paper value ${n}`, rule_says: `STD-X clause 4.${n}`, we_ask: `please confirm ${n}`,
  applies_to: [{ page: n, field: `Field ${n}`, quote: `invented quote ${n}` }], proven: MARK, ...over,
});

function review(comments: GeneralLine[], confirmations: GeneralLine[] = [], by?: GeneralReview["counts"]["by_severity"]): GeneralReview {
  return {
    paper_document_id: "doc1", run_id: "run1", comments, confirmations, counts: { points: 9, comments: comments.length, by_label: {}, boundary: "this paper", by_severity: by },
  } as unknown as GeneralReview;
}

function mount(r: GeneralReview, onViewPage = vi.fn(), more: { part?: "comments" | "confirmations"; signed?: boolean } = {}) {
  render(<CommentCards review={r} mark={MARK} onViewPage={onViewPage} renderPlain={(l) => <li key={l.n} data-testid="plain-row">{l.field}</li>} {...more} />);
  return onViewPage;
}

const THREE = [
  card(1, { severity: "Must fix", proven: "compared by code", title: "Backpressure over the limit" }),
  card(2, { severity: "Check a value" }),
  card(3, { severity: "Missing information", applies_to: [{ page: 3, field: "Size", quote: "q3" }, { page: 4, field: "Flow", quote: "q4" }] }),
];

describe("comment cards", () => {
  it("shows a small tag when the two readers differ and never puts it in the comment's text", () => {
    mount(review([card(1, { we_ask: "State the editions.", readers: { first: "AI opinion", second: "Met", reason: "Standards are stated." } })]));
    expect(screen.getByTestId("card-readers")).toHaveTextContent("Two readers differ (AI opinion / Met)");
    expect(screen.getByText("State the editions.")).toBeInTheDocument();
    expect(screen.queryByText(/First reader/)).toBeNull();
  });

  it("one flat card per comment: what was checked, ONE type chip, then the ask first, paper says, rule says (owner, 17 Dec 2026)", () => {
    mount(review(THREE));
    const first = screen.getAllByTestId("general-row")[0];
    // the title is the item CHECKED, never read as the conclusion
    expect(within(first).getByTestId("card-title").textContent).toBe("Checked: Backpressure over the limit");
    expect(within(first).getByTestId("card-severity")).toHaveTextContent("Must fix");
    const text = first.textContent ?? "";
    expect(text.indexOf("Asked:")).toBeLessThan(text.indexOf("Paper says"));
    expect(text.indexOf("Paper says")).toBeLessThan(text.indexOf("Rule says"));
    expect(first).toHaveTextContent("Comment 1");
    expect(within(first).getByTestId("card-mark")).toHaveTextContent("AI draft, to be checked · compared by code");
  });

  it("a card with several places has one chip per place, each opening its page; quotes are folded", () => {
    const open = mount(review(THREE));
    const third = screen.getAllByTestId("general-row")[2];
    expect(within(third).getByRole("button", { name: "page 3" })).toBeInTheDocument();
    fireEvent.click(within(third).getByRole("button", { name: "page 4" }));
    expect(open).toHaveBeenCalledWith(4);
    const evidence = within(third).getByTestId("card-evidence");
    expect(evidence.tagName).toBe("DETAILS");
    expect(evidence).not.toHaveAttribute("open");
    expect(evidence).toHaveTextContent("Details · 2 quotes");
  });

  it("a card never says 'AI, to be checked' twice when the card was not proven by code", () => {
    mount(review([card(2)]));
    expect(screen.getByTestId("card-mark").textContent).toBe("AI draft, to be checked");
  });

  it("the summary tiles count each severity and filter the list; a second press clears it", () => {
    const by = { "Must fix": 1, "Check a value": 1, "Missing information": 1, "Please confirm": 4 };
    const r = review(THREE, [], by);
    mount(r);
    const tiles = screen.getByTestId("severity-tiles");
    expect(tiles).not.toHaveTextContent("Please confirm"); // the points to confirm have their own tab
    fireEvent.click(within(tiles).getByRole("button", { name: /Missing information/ }));
    expect(screen.getAllByTestId("general-row")).toHaveLength(1);
    expect(screen.getByTestId("card-filter-count")).toHaveTextContent("1 of 3");
    fireEvent.click(within(tiles).getByRole("button", { name: /Missing information/ }));
    expect(screen.getAllByTestId("general-row")).toHaveLength(3);
  });

  it("the page filter keeps the comments that apply to that page", () => {
    mount(review(THREE));
    fireEvent.change(screen.getByLabelText("Show comments that apply to this page"), { target: { value: "4" } });
    expect(screen.getAllByTestId("general-row")).toHaveLength(1);
    expect(within(screen.getAllByTestId("general-row")[0]).getByTestId("card-title")).toHaveTextContent("Invented problem 3");
  });

  it("the six classes: a tile each with the count's boundary, a badge and the basis beside it, and a filter per class (2 Dec 2026)", () => {
    const six = [
      card(1, { severity: "Must fix", basis: "AI judgment, to be checked" }),
      card(2, { severity: "Clarification question", basis: "Question for the contractor" }),
      card(3, { severity: "Recommendation", basis: "Engineering advice, no held rule book" }),
    ];
    const by = { "Must fix": 1, "Check a value": 0, "Missing information": 0, "Clarification question": 1, "Recommendation": 1, "Please confirm": 0 };
    mount(review(six, [], by));
    const tiles = screen.getByTestId("severity-tiles");
    for (const word of ["Must fix", "Check a value", "Missing information", "Clarification question", "Recommendation"]) {
      expect(within(tiles).getByRole("button", { name: new RegExp(word) })).toBeInTheDocument();
    }
    expect(screen.getByTestId("severity-tiles-boundary")).toHaveTextContent("Counted: the comments of this paper."); // the boundary, visible (rule 4)
    const rows = screen.getAllByTestId("general-row");
    expect(within(rows[1]).getByTestId("card-severity")).toHaveTextContent("Clarification question");
    expect(within(rows[1]).getByTestId("card-basis")).toHaveTextContent("Question for the contractor");
    expect(within(rows[2]).getByTestId("card-basis")).toHaveTextContent("Engineering advice, no held rule book");
    fireEvent.click(within(tiles).getByRole("button", { name: /Recommendation/ }));
    expect(screen.getAllByTestId("general-row")).toHaveLength(1);
    expect(screen.getByTestId("card-severity")).toHaveTextContent("Recommendation");
  });

  it("a card of a review signed before the six classes has no basis tag", () => {
    mount(review([card(1, { severity: "Check a value", basis: null })]));
    expect(screen.queryByTestId("card-basis")).toBeNull();
  });

  it("a severity with no count is left out of the tiles, never shown as 0", () => {
    render(<SeverityTiles counts={{ "Must fix": 2 }} active={null} onPick={() => undefined} />);
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByText("0")).toBeNull();
  });

  it("an older answer without cards keeps the plain rows and shows no tiles or filters", () => {
    const plain = [{ ...card(1), severity: undefined, title: undefined }];
    mount(review(plain as GeneralLine[]));
    expect(screen.getAllByTestId("plain-row")).toHaveLength(1);
    expect(screen.queryByTestId("severity-tiles")).toBeNull();
  });

  it("the confirmations are cards too, in their OWN part (the To confirm tab), never among the comments", () => {
    const r = review([card(1)], [card(5, { severity: "Please confirm" })]);
    mount(r);
    expect(screen.queryByTestId("general-confirmations")).toBeNull();
    expect(screen.getAllByTestId("general-row")).toHaveLength(1);
    cleanup();
    mount(r, vi.fn(), { part: "confirmations" });
    const part = screen.getByTestId("general-confirmations");
    expect(part).toHaveTextContent("To confirm: 1 value the paper states that needs a yes from the vendor. Not sent.");
    expect(within(part).getByTestId("card-severity")).toHaveTextContent("Please confirm");
    expect(within(part).getAllByTestId("general-row")).toHaveLength(1);
  });

  it("under the one count of what goes to the contractor, a please-confirm question is issued: never \"not sent\" (CRS output audit A9)", () => {
    const r = review([card(1)], [card(5, { severity: "Please confirm" })]);
    const sentence = "2 points reviewed, 2 in the contractor's file. 2 rows for the contractor: 1 comment and 1 please-confirm question.";
    r.counts.issued = { points: 2, in_file: 2, not_issued: 0, rows: 2, comments: 1, confirmations: 1, waiting: 0, sentence,
      rows_words: "2 rows for the contractor: 1 comment and 1 please-confirm question" };
    mount(r, vi.fn(), { part: "confirmations" });
    const part = screen.getByTestId("general-confirmations");
    expect(within(part).getByTestId("confirm-intro").textContent).toBe("To confirm: 1 value the paper states that needs a yes from the vendor.");
    expect(within(part).getByTestId("confirm-counts")).toHaveTextContent("2 points checked: 2 in the file, 0 not in the file.");
    expect(part).toHaveTextContent(sentence);
    expect(part).not.toHaveTextContent("not sent");
    cleanup();
    render(<SeverityTiles counts={{ "Please confirm": 1 }} active={null} onPick={() => undefined} issued />);
    expect(screen.getByRole("button")).not.toHaveTextContent("not sent");
  });

  it("a signed review marks each decision button, and an unsigned one carries no mark (owner, 28 Nov 2026)", () => {
    mount(review([card(1)]), vi.fn(), { signed: true });
    expect(screen.getAllByTestId("card-signed-mark")).toHaveLength(3);
    for (const name of ["Accept", "Edit", "Reject"]) expect(screen.getByRole("button", { name })).toHaveAttribute("title", "This undoes the sign-off");
    cleanup();
    mount(review([card(1)]));
    expect(screen.queryByTestId("card-signed-mark")).toBeNull();
    expect(screen.getByRole("button", { name: "Accept" })).not.toHaveAttribute("title");
  });
});


const ok = (state: string, extra: Record<string, unknown> = {}) => ({
  ok: true, data: { run_id: "run1", comment: 1, part: "comment", decision: { state, words: state === "accept" ? "Accepted" : state === "edit" ? "Edited" : "Rejected", text: null, reason: null, by: "Dana Engineer", at: "2026-11-18T12:00:00+00:00", revisions: 1, ...extra } },
});

describe("H10: Accept / Edit / Reject on each card", () => {
  beforeEach(() => decide.mockReset());
  const first = () => screen.getAllByTestId("general-row")[0];

  it("says 'Not decided yet' and offers the three buttons", () => {
    mount(review(THREE));
    expect(within(first()).getByTestId("card-decision")).toHaveTextContent("Not decided yet");
    for (const name of ["Accept", "Edit", "Reject"]) expect(within(first()).getByRole("button", { name })).toBeInTheDocument();
  });

  it("Accept records the decision on the server and the card then says who decided", async () => {
    decide.mockResolvedValue(ok("accept"));
    mount(review(THREE));
    fireEvent.click(within(first()).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(within(first()).getByTestId("card-decision-state")).toHaveTextContent("Accepted by Dana Engineer"));
    expect(decide).toHaveBeenCalledWith("doc1", { run_id: "run1", comment: 1, part: "comment", state: "accept", text: undefined, reason: undefined });
  });

  it("Edit opens the AI's text, sends the engineer's own, and cannot be saved empty", async () => {
    decide.mockResolvedValue(ok("edit", { text: "My own words." }));
    mount(review(THREE));
    fireEvent.click(within(first()).getByRole("button", { name: "Edit" }));
    const box = within(first()).getByLabelText(/Your text for this comment/) as HTMLTextAreaElement;
    expect(box.value).toBe("please confirm 1");
    fireEvent.change(box, { target: { value: "  " } });
    expect(within(first()).getByRole("button", { name: "Save my text" })).toBeDisabled();
    fireEvent.change(box, { target: { value: "My own words." } });
    fireEvent.click(within(first()).getByRole("button", { name: "Save my text" }));
    await waitFor(() => expect(within(first()).getByTestId("card-decision-state")).toHaveTextContent("Engineer's text: My own words."));
    expect(decide.mock.calls[0][1]).toMatchObject({ state: "edit", text: "My own words." });
  });

  it("Reject needs a one-line reason of at least ten characters before it can be saved", async () => {
    decide.mockResolvedValue(ok("reject", { reason: "The paper states it on page 3." }));
    mount(review(THREE));
    fireEvent.click(within(first()).getByRole("button", { name: "Reject" }));
    const save = within(first()).getByRole("button", { name: "Save rejection" });
    expect(save).toBeDisabled();
    fireEvent.change(within(first()).getByLabelText(/why this comment is rejected/), { target: { value: "too short" } });
    expect(save).toBeDisabled();
    fireEvent.change(within(first()).getByLabelText(/why this comment is rejected/), { target: { value: "The paper states it on page 3." } });
    fireEvent.click(save);
    await waitFor(() => expect(within(first()).getByTestId("card-decision-state")).toHaveTextContent("Reason: The paper states it on page 3."));
    expect(decide.mock.calls[0][1]).toMatchObject({ state: "reject", reason: "The paper states it on page 3." });
  });

  it("shows the server's own sentence when it refuses, and says to sign in on a 401, and records nothing on the card", async () => {
    decide.mockResolvedValueOnce({ ok: false, error: { code: "invalid_parameter", message: "a rejected comment needs a one-line reason" } });
    mount(review(THREE));
    fireEvent.click(within(first()).getByRole("button", { name: "Accept" }));
    expect(await within(first()).findByTestId("card-decision-problem")).toHaveTextContent("a rejected comment needs a one-line reason");
    decide.mockResolvedValueOnce({ ok: false, error: { code: "unauthenticated", message: "sign in to continue" } });
    fireEvent.click(within(first()).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(within(first()).getByTestId("card-decision-problem")).toHaveTextContent("Sign in to record a decision."));
    expect(within(first()).getByTestId("card-decision")).toHaveTextContent("Not decided yet");
  });

  it("a confirmation is decided as a confirmation", async () => {
    decide.mockResolvedValue(ok("accept"));
    mount(review([card(1)], [card(5, { severity: "Please confirm" })]), vi.fn(), { part: "confirmations" });
    const part = screen.getByTestId("general-confirmations");
    fireEvent.click(within(within(part).getByTestId("general-row")).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(decide).toHaveBeenCalled());
    expect(decide.mock.calls[0][1]).toMatchObject({ comment: 5, part: "confirmation" });
  });

  it("a decision already on record is shown, with how many decisions the comment has", () => {
    const decided = card(1, { decision: { state: "reject", words: "Rejected", text: null, reason: "Not a real problem.", by: "Dana", at: "2026-11-18T12:00:00+00:00", revisions: 3 } });
    mount(review([decided]));
    expect(screen.getByTestId("card-decision-state")).toHaveTextContent("Rejected by Dana");
    expect(screen.getByTestId("card-decision-state")).toHaveTextContent("Not a real problem.");
    expect(screen.getByTestId("card-decision-state")).toHaveTextContent("3 decisions on record; the latest counts");
  });

  it("a card that lists several fields shows the server's note beside its Edit box; a card without one shows none", () => {
    const note = "Edited text may cover fewer fields than the count: check that an edit still lists every field.";
    mount(review([card(1, { edit_note: note }), card(2)]));
    expect(screen.queryByTestId("card-edit-note")).toBeNull();
    fireEvent.click(within(first()).getByRole("button", { name: "Edit" }));
    expect(within(first()).getByTestId("card-edit-note")).toHaveTextContent(note);
    fireEvent.click(within(screen.getAllByTestId("general-row")[1]).getByRole("button", { name: "Edit" }));
    expect(within(screen.getAllByTestId("general-row")[1]).queryByTestId("card-edit-note")).toBeNull();
  });

  it("the label shows as soon as the edit is saved, from the decision's own answer", async () => {
    decide.mockResolvedValue(ok("edit", { text: "Please state field 1.", warning: "Edited text does not name 2 of the 3 listed fields" }));
    mount(review(THREE));
    fireEvent.click(within(first()).getByRole("button", { name: "Edit" }));
    fireEvent.change(within(first()).getByLabelText(/Your text for this comment/), { target: { value: "Please state field 1." } });
    fireEvent.click(within(first()).getByRole("button", { name: "Save my text" }));
    expect(await within(first()).findByTestId("card-edit-warning")).toHaveTextContent("Edited text does not name 2 of the 3 listed fields");
  });

  it("an edit that leaves out listed fields carries the server's label, and the decision stands", () => {
    const decided = card(1, { decision: { state: "edit", words: "Edited", text: "Please state field 1.", reason: null, by: "Dana", at: "2026-11-18T12:00:00+00:00", revisions: 1,
      warning: "Edited text does not name 12 of the 13 listed fields" } });
    mount(review([decided]));
    expect(screen.getByTestId("card-decision-state")).toHaveTextContent("Edited by Dana");
    expect(screen.getByTestId("card-edit-warning")).toHaveTextContent("Edited text does not name 12 of the 13 listed fields");
  });
});

describe("card chips (planner 18 Nov 23:30-3)", () => {
  it("a chip shows the tag, the page and the value; a place with no verified quote shows no value", () => {
    const c = card(1, { applies_to: [
      { page: 1, field: "Set pressure (North skid)", quote: "315 psig", tag: "North skid", value: "315 psig" },
      { page: 2, field: "Effective area", quote: "76 Effective area", tag: "", value: "" },
    ] });
    mount(review([c]));
    expect(screen.getByRole("button", { name: "page 1" })).toHaveTextContent("North skid · p1 · 315 psig");
    expect(screen.getByRole("button", { name: "page 2" })).toHaveTextContent("Effective area · p2");
  });

  it("a long value is cut with a mark and the whole text stays in the chip's title", () => {
    const long = "315 psig (By Contractor, as per Code and the project rules for this unit)";
    const c = card(1, { applies_to: [{ page: 1, field: "Set pressure (Skid one)", quote: long, tag: "Skid one", value: long }] });
    mount(review([c]));
    const chip = screen.getByRole("button", { name: "page 1" });
    expect(chip.textContent).toContain("…");
    expect(chip.getAttribute("title")).toContain(long);
  });
});

describe("paired values tag (A's 1664fa01)", () => {
  it("shows a small tag when the AI paired the values, never inside We ask", () => {
    mount(review([card(1, { we_ask: "State the value on page 2; contractor to confirm the value.", paired: true })]));
    expect(screen.getByTestId("card-paired")).toHaveTextContent("Values paired by the AI. Compared by code.");
    expect(screen.getByTestId("card-ask").textContent).toBe("State the value on page 2; contractor to confirm the value."); // one sentence: never cut, never labelled
  });

  it("shows no tag when the values were not paired", () => {
    mount(review([card(1, { paired: false }), card(2)]));
    expect(screen.queryByTestId("card-paired")).toBeNull();
  });
});

describe("a paper the company issued, and one issue of a grouped comment (second reviewer, 2 Dec 2026)", () => {
  it("a company paper's ask is said as asked of your company; the stored text, head included, stays under Details (owner, 17 Dec 2026)", () => {
    mount(review([card(1, { we_ask: "Contract gap for COMPANY: COMPANY to confirm the invented warranty.", audience: "company" }), card(2, { we_ask: "Please state the invented value." })]));
    const asks = screen.getAllByTestId("card-ask");
    expect(asks[0].textContent).toBe("For your company: COMPANY to confirm the invented warranty.");
    expect(asks[1].textContent).toBe("Please state the invented value.");
    expect(screen.getByTestId("card-stored-ask").textContent).toBe("Stored text: Contract gap for COMPANY: COMPANY to confirm the invented warranty.");
  });

  it("splitAsk cuts only at the LAST request sentence, only with a sentence before it, and keeps every word (review of #2309)", () => {
    const join = (s: { finding: string; asked: string }) => [s.finding, s.asked].filter(Boolean).join(" ");
    // a finding that merely starts with a verb is never labelled Asked
    expect(splitAsk("State of the invented coating is not given.")).toEqual({ finding: "State of the invented coating is not given.", asked: "" });
    expect(splitAsk("Confirm the invented rating.")).toEqual({ finding: "Confirm the invented rating.", asked: "" });
    // two request sentences: the cut is at the last one
    const two = "The invented rating is 150. Please confirm the rating. The invented line is 300. Please revise the flange.";
    expect(splitAsk(two)).toEqual({ finding: "The invented rating is 150. Please confirm the rating. The invented line is 300.", asked: "Please revise the flange." });
    expect(join(splitAsk(two))).toBe(two);
    // "<someone> to <verb>" is a request too
    expect(splitAsk("The invented warranty is missing. Vendor to provide it.").asked).toBe("Vendor to provide it.");
    // no request sentence: no cut
    expect(splitAsk("The invented value is blank. The sheet is rev 2.").asked).toBe("");
  });

  it("splits the finding from the request only at the request's own sentence, word for word (owner, 17 Dec 2026)", () => {
    const words = "The invented flange is rated 150. The invented line is rated 300. Please confirm the rating on page 4.";
    mount(review([card(1, { we_ask: words }), card(2, { we_ask: "The invented value is blank on the sheet." })]));
    const [one, two] = screen.getAllByTestId("card-ask");
    expect(within(one).getByTestId("card-finding").textContent).toBe("The invented flange is rated 150. The invented line is rated 300.");
    expect(within(one).getByTestId("card-asked").textContent).toBe("Asked: Please confirm the rating on page 4.");
    expect(within(two).getByTestId("card-finding").textContent).toBe("The invented value is blank on the sheet.");
    expect(within(two).queryByTestId("card-asked")).toBeNull();
  });

  it("says Basis, not Rule says, when the comment rests on no held rule book", () => {
    mount(review([card(1, { standard: "", rule_says: "Engineering practice, invented." })]));
    expect(screen.getByText("Basis")).toBeInTheDocument();
    expect(screen.queryByText("Rule says")).toBeNull();
  });

  it("each issue of a grouped comment says which part of the group it is", () => {
    mount(review([card(1, { issue_group: { n: 1, index: 1, of: 2 } }), card(2, { issue_group: { n: 1, index: 2, of: 2 } }), card(3)]));
    expect(screen.getAllByTestId("card-group").map((p) => p.textContent)).toEqual([
      "Part 1 of 2 of one grouped comment. Each part is accepted or rejected on its own.",
      "Part 2 of 2 of one grouped comment. Each part is accepted or rejected on its own.",
    ]);
  });
});

describe("one chip per field (planner 19 Nov, item 3)", () => {
  it("a field on several pages is ONE chip with a button for each page", () => {
    const c = card(1, { applies_to: [{ page: 1, pages: [1, 2, 3], field: "Bonnet vent arrangement", quote: "Bolted closed", tag: "", value: "" }] });
    const open = mount(review([c]));
    const chip = screen.getByTestId("chip-field");
    expect(chip).toHaveTextContent("Bonnet vent arrangement");
    expect(within(chip).getAllByRole("button").map((b) => b.textContent)).toEqual(["p1", "p2", "p3"]);
    fireEvent.click(within(chip).getByRole("button", { name: "page 2" }));
    expect(open).toHaveBeenCalledWith(2);
    expect(screen.getAllByText(/Bonnet vent arrangement/)).toHaveLength(1);
  });

  it("shows every member's quote with its OWN page, never one quote beside the lowest page", () => {
    const c = card(1, { applies_to: [{ page: 1, pages: [1, 3], field: "Set pressure", quote: "page one says 10 bar", quotes: [{ page: 1, quote: "page one says 10 bar" }, { page: 3, quote: "page three says 12 bar" }] }] });
    mount(review([c]));
    const quotes = screen.getAllByTestId("card-quote").map((q) => q.textContent);
    expect(quotes).toEqual(["page 1page one says 10 bar", "page 3page three says 12 bar"]);
    expect(screen.getByText("Details · 2 quotes")).toBeTruthy();
  });
});

describe("side-claim cut mark (A, update 6)", () => {
  it("shows the page and the full text before the cut, never inside We ask", () => {
    const before = "The test is set to NO. The record is not named. State the test.";
    mount(review([card(1, { we_ask: "The test is set to NO. State the test.", cut: [{ page: 2, pages: [2, 5], before }] })]));
    expect(screen.getByTestId("card-cut")).toHaveTextContent(`Part answered on page 2, 5 taken out. Before: ${before}`);
    expect(screen.getByTestId("card-ask")).toHaveTextContent("The test is set to NO.Asked: State the test.");
    expect(screen.getByTestId("card-ask")).not.toHaveTextContent("taken out");
  });

  it("shows no mark when nothing was cut", () => {
    mount(review([card(1, { cut: [] }), card(2)]));
    expect(screen.queryByTestId("card-cut")).toBeNull();
  });
});

describe("a long review's cards (H's audit #58, #59)", () => {
  it("draws the first cards, states how many of how many, and shows the rest on request; a filter starts again from the top", () => {
    const many = Array.from({ length: COMMENTS_PAGE + 7 }, (_, i) => card(i + 1, { severity: i % 2 ? "Check a value" : "Missing information" }));
    mount(review(many, [], { "Check a value": 11, "Missing information": 11 }));
    expect(screen.getByText(`Invented problem ${COMMENTS_PAGE}`)).toBeInTheDocument();
    expect(screen.queryByText(`Invented problem ${COMMENTS_PAGE + 1}`)).toBeNull();
    expect(screen.getByText(`Showing ${COMMENTS_PAGE} of ${COMMENTS_PAGE + 7}.`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show 7 more" }));
    expect(screen.getByText(`Invented problem ${COMMENTS_PAGE + 7}`)).toBeInTheDocument();
    expect(screen.queryByTestId("comments-more")).toBeNull();
    fireEvent.click(within(screen.getByTestId("severity-tiles")).getByRole("button", { name: /Check a value/ }));
    expect(screen.queryByTestId("comments-more")).toBeNull(); // 11 of one kind: all on screen
    expect(screen.getByTestId("card-filter-count")).toHaveTextContent("11 of 22");
  });

  it("lays the severity boxes in the kit's even tile row", () => {
    render(<SeverityTiles counts={{ "Must fix": 0, "Check a value": 30 }} active={null} onPick={() => {}} />);
    const tiles = screen.getByTestId("severity-tiles");
    expect(tiles.className).toContain("kit-tiles");
    for (const b of within(tiles).getAllByRole("button")) expect(b.className).not.toMatch(/min-w-/);
  });

  it("on a phone the counts are one row of small chips; a zero is folded behind 'show all', never dropped (owner, 17 Dec 2026)", () => {
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(390);
    vi.stubGlobal("ResizeObserver", class { cb: () => void; constructor(cb: () => void) { this.cb = cb; } observe() { this.cb(); } disconnect() {} });
    try {
      const pick = vi.fn();
      render(<SeverityTiles counts={{ "Must fix": 1, "Check a value": 0, "Missing information": 2 }} active={null} onPick={pick} boundary="this paper" />);
      const row = screen.getByTestId("severity-tiles");
      expect(row.className).not.toContain("kit-tiles");
      expect([...row.querySelectorAll(".kit-chip")].map((b) => b.textContent)).toEqual(["1 must fix", "2 missing information"]);
      fireEvent.click(within(row).getByRole("button", { name: "show all" }));
      expect(within(row).getAllByRole("button").map((b) => b.textContent)).toContain("0 check a value");
      fireEvent.click(within(row).getByRole("button", { name: "1 must fix" }));
      expect(pick).toHaveBeenCalledWith("Must fix");
      expect(screen.getByTestId("severity-tiles-boundary")).toHaveTextContent("Counted: the comments of this paper."); // visible on a phone too
    } finally {
      width.mockRestore();
      vi.unstubAllGlobals();
    }
  });
});

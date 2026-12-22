/** PLAIN WORDS (owner, 17 Dec 2026: "for a manager this UI/UX is not easy to understand, and the writing is long paragraphs").
 *  Every state of the top of the general review page, the sign-off box, the quality card, the comment cards, the To confirm tab and
 *  the All points rows is drawn from INVENTED data, and every visible sentence is measured: none over 25 words, and no ';'. The AI's and
 *  the server's own sentences in the mock are short on purpose, so this measures the page's own words. */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { GeneralLine, GeneralReview, SignoffStatus } from "../../../api/generalReview";
import { CommentCards } from "./CommentCards";
import { GeneralResults, engineWords, writtenBySummary } from "./GeneralResults";
import { MeasuredBadge } from "./MeasuredBadge";
import { SignBar } from "./SignBar";

/** An INVENTED general review: every name, number and sentence is made up (no practice or live data). */
const card = (n: number, over: Partial<GeneralLine> = {}): GeneralLine => ({
  n, field: `Invented field ${n}`, page: n + 2, label: "Question", shown_label: "AI opinion: not met", comment: `The invented value on page ${n + 2} is blank.`,
  quote: `Invented value ${n}: blank`, item_id: `X${n}`, standard: "STD-INV-1", clause: `5.${n}`, source: "held standard",
  severity: "Check a value", title: `Invented checklist item ${n}`, paper_says: `Invented value ${n}: blank`, rule_says: `STD-INV-1 clause 5.${n} asks for the value.`,
  we_ask: `The invented value ${n} is blank on the sheet. Please state the value.`,
  applies_to: [{ page: n + 2, field: `Invented field ${n}`, quote: `Invented value ${n}: blank` }], proven: "AI, to be checked",
  ...over,
} as GeneralLine);

function mockSignoff(over: Partial<SignoffStatus> = {}): SignoffStatus {
  return {
    state: "not_signed", undecided_count: 10, codes: ["Approved", "Approved with Comments", "Rejected"], can_sign: false, may_sign: true, may_sign_words: null, signed: null,
    undecided: [...Array.from({ length: 8 }, (_, i) => ({ part: "comment" as const, n: i + 1, title: `T${i}` })), { part: "confirmation", n: 1, title: "P1" }, { part: "confirmation", n: 2, title: "P2" }],
    ...over,
  };
}

function mockReview(over: Partial<GeneralReview> = {}): GeneralReview {
  const comments = [
    card(1, { severity: "Must fix", proven: "compared by code", shown_label: "Fail, compared by code", compared: "12 bar <= 10 bar: false", we_ask: "The invented set pressure is 12 bar. The invented limit is 10 bar. Please revise the set pressure." }),
    card(2), card(3, { severity: "Missing information", standard: "", rule_says: "Engineering practice. Invented." }),
  ];
  const confirmations = [card(4, { severity: "Please confirm", shown_label: "Question", we_ask: "Please confirm the invented rating." })];
  return {
    paper_document_id: "doc-inv", run_id: "run-inv", method: "aim-1", mark: "AI, to be checked", status: "completed",
    identity: { kind: "datasheet", equipment_type: null, subject: null },
    counts: {
      points: 45, comments: 3, confirmations: 1, by_label: {}, boundary: "this paper, this review",
      by_severity: { "Must fix": 1, "Check a value": 1, "Missing information": 1, "Clarification question": 0, "Recommendation": 0, "Please confirm": 1 },
      issued: { points: 45, in_file: 15, not_issued: 30, rows: 4, comments: 3, confirmations: 1, waiting: 21,
        sentence: "45 points reviewed. 15 in the contractor's file. 30 not issued.", rows_words: "4 rows for the contractor" },
    },
    comments, confirmations, points: [...comments, ...confirmations, card(5, { severity: undefined, title: undefined, shown_label: "AI opinion: met" })],
    books: [], not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: null, items: null, reused: null, built_from: null },
    cost: { usd: 0 }, completeness: { ok: true, page: 45, database: 45, file_rows: 45, sentence: null },
    engine: { local: false, written_by: { sentence: "Written by Claude (claude-opus-5-5) through the Claude app. Steps: invented.", steps: [
      { step: "name", words: "Claude (claude-opus-5-5) through the Claude app" }, { step: "judge", words: "Claude (claude-opus-5-5) through the Claude app" }, { step: "checklist", words: "code" },
    ] } },
    steps_not_applied: [{ step: "aim_edit", why: "timeout", sentence: "The editor did not run." }],
    pages_not_read: [{ where: "page 9", why: "no_text", sentence: "Page 9 was not read." }],
    measured: { kind_label: "contract document", found: 5, target: 9, measured_against: 7, verdict: "below target",
      sentence: "Measured on 2 planted test copies.", false_alarm: { wrong: 10, of: 127, percent: 8, target_percent: 10, within_target: true, sentence: "Invented." } },
    signoff: mockSignoff(),
    ...over,
  } as unknown as GeneralReview;
}

const MAX_WORDS = 25;
const BLOCKS = "p, li, summary, button, h3, h4, dt, dd, label, strong, span";
/** Elements that hold blocks of their own: a list item that is a whole card is not one sentence. */
const HOLDERS = "p, li, div, dl, dt, dd, h3, h4, ul, details, blockquote";

/** The sentences a reader sees in `root`: each block's text, cut at a full stop, question or exclamation mark. */
function sentences(root: HTMLElement): string[] {
  const out: string[] = [];
  root.querySelectorAll<HTMLElement>(BLOCKS).forEach((el) => {
    if (el.querySelector(HOLDERS)) return; // a box of several blocks: its blocks are measured one by one
    // a label holds its select's options: measure only its own words
    const text = el.tagName === "LABEL" ? [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ") : el.textContent ?? "";
    for (const s of text.split(/(?<=[.!?])\s+/)) if (s.trim()) out.push(s.trim());
  });
  return out;
}

function expectPlain(root: HTMLElement) {
  // open every fold: what is behind "Details" and "Why?" is measured too
  root.querySelectorAll("details").forEach((d) => { d.open = true; });
  const text = root.textContent ?? "";
  expect(text.includes(";"), `a ';' in: ${text.slice(Math.max(0, text.indexOf(";") - 80), text.indexOf(";") + 20)}`).toBe(false);
  const long = sentences(root).filter((s) => s.split(/\s+/).length > MAX_WORDS);
  expect(long, "sentences over 25 words").toEqual([]);
}

afterEach(cleanup);

const mountResults = (r: GeneralReview) =>
  render(<GeneralResults review={r} howTab={null} onViewPage={vi.fn()} isAdmin />);

describe("plain words on the general review page", () => {
  it("the top of the page, the sign-off box and the quality card: unsigned, contractor paper", () => {
    mountResults(mockReview());
    expectPlain(screen.getByTestId("general-results"));
    expect(screen.getByTestId("general-verdict").textContent).toBe("8 comments and 2 items to confirm need your decision.");
    expect(screen.getByTestId("general-written-by-short").textContent).toBe("Written by Claude Opus 5.5 through the Claude app. Numbers and quotes checked by code.");
    expect(screen.getByTestId("general-measured-plain").textContent).toBe("On 2 test copies it found 5 of 10 known mistakes per copy, on average (goal 9). A strict reader checked 127 of its comments on those copies: 10 were wrong, 8%, within the 10% limit.");
  });

  it("a company paper: one plain line, the server's sentence under Why?", () => {
    const words = "No contractor copy. Invented company issued this paper.";
    mountResults(mockReview({ signoff: mockSignoff({ no_contractor_copy: words }) }));
    expectPlain(screen.getByTestId("general-results"));
    expect(screen.getByTestId("sign-company-paper").textContent).toBe("Company paper: comments stay with your team. Nothing goes to a contractor.");
    expect(screen.getByTestId("sign-company-why").textContent).toBe(words);
  });

  it("signed, changed after sign-off, and stopped", () => {
    const signed = { by: "Invented Engineer", at: "2026-12-01T10:00:00+00:00", code: "Approved", statement: null, copy_statement: "45 points reviewed. 4 in this file" };
    for (const r of [
      mockReview({ signoff: mockSignoff({ state: "signed", undecided: [], undecided_count: 0, signed }) }),
      mockReview({ signoff: mockSignoff({ state: "changed", undecided: [], undecided_count: 0, signed }) }),
      mockReview({ status: "stopped", stop_reason: "run_cap: invented" } as Partial<GeneralReview>),
    ]) {
      mountResults(r);
      expectPlain(screen.getByTestId("general-results"));
      cleanup();
    }
  });

  it("the To confirm tab and the All points rows", () => {
    mountResults(mockReview());
    fireEvent.click(screen.getByRole("tab", { name: /^To confirm/ }));
    expectPlain(screen.getByTestId("general-confirmations"));
    expect(screen.getByTestId("confirm-intro").textContent).toBe("To confirm: 1 value the paper states that needs a yes from the vendor.");
    fireEvent.click(screen.getByRole("tab", { name: /^All points/ }));
    expectPlain(screen.getByTestId("general-all"));
    const row = within(screen.getByTestId("general-all")).getAllByTestId("general-row")[0];
    expect(row).toHaveTextContent("Checked: Invented field 1");
    expect(row).toHaveTextContent("AI draft, to be checked");
  });

  it("the parts on their own: sign-off box with Accept all, the quality card, the comment cards", () => {
    const r = mockReview();
    render(<SignBar review={r} signoff={mockSignoff()} onStatus={vi.fn()} onChanged={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Accept all 10" })).toBeInTheDocument();
    expect(screen.getByTestId("sign-code-help")).toBeInTheDocument();
    expectPlain(screen.getByTestId("sign-bar"));
    cleanup();
    const { container } = render(<MeasuredBadge measured={r.measured} />);
    expectPlain(container as HTMLElement);
    cleanup();
    const cards = render(<CommentCards review={r} mark={r.mark} onViewPage={vi.fn()} renderPlain={() => null} />);
    expectPlain(cards.container as HTMLElement);
  });
});

describe("the check itself catches a fault (planted)", () => {
  it("fails on a ';' and on a sentence over 25 words, also behind a fold, and passes plain words", () => {
    const box = (html: string) => { const d = document.createElement("div"); d.innerHTML = html; return d; };
    expect(() => expectPlain(box("<p>One part; another part.</p>"))).toThrow();
    expect(() => expectPlain(box(`<p>${Array.from({ length: 26 }, (_, i) => `w${i}`).join(" ")}.</p>`))).toThrow();
    expect(() => expectPlain(box("<details><summary>Details</summary><p>Hidden; still measured.</p></details>"))).toThrow();
    expect(() => expectPlain(box("<p>Not signed yet.</p><p>Short and plain.</p>"))).not.toThrow();
  });
});

describe("readability: the summary card says each engine once (owner, 17 Dec 2026)", () => {
  const ENGINE = "Claude (claude-opus-5-5) through the Claude app";
  const nine = Array.from({ length: 9 }, (_, i) => ({ step: `invented step ${i + 1}`, words: ENGINE }));

  it("nine steps on one engine: the engine is said once, the fold says all nine", () => {
    const written_by = { sentence: `Written by ${ENGINE}. Steps: invented.`, steps: [...nine, { step: "invented count", words: "code" }] };
    mountResults(mockReview({ engine: { local: false, written_by } } as Partial<GeneralReview>));
    const line = screen.getByTestId("general-written-by").textContent ?? "";
    expect(line).toBe("Written by Claude Opus 5.5 through the Claude app. Numbers and quotes checked by code.");
    expect(line.match(/Claude Opus/g)).toHaveLength(1);
    fireEvent.click(screen.getByRole("tab", { name: "How it was made" })); // round 3: which AI did each step is on that tab
    const fold = screen.getByTestId("general-written-by-steps");
    expect(fold).toHaveTextContent("Claude Opus 5.5 through the Claude app (9 steps): invented step 1, invented step 2, invented step 3");
    expect(fold).toHaveTextContent("invented step 9.");
    expect(fold).toHaveTextContent("Code: invented count.");
    expect(screen.getByTestId("general-issued-sentence")).toHaveTextContent("45 points reviewed. 15 in the contractor's file. 30 not issued.");
  });

  it("a step on the computer's own model is named on the VISIBLE line, never only under the fold (review of #2321)", () => {
    const steps = [...nine.slice(0, 8), { step: "invented reader", words: "the AI on this computer (invented-small:9b)" }];
    const sum = writtenBySummary({ sentence: "Written by invented.", steps })!;
    expect(sum.line).toBe("Written by Claude Opus 5.5 through the Claude app. Invented reader: the AI on this computer (invented-small:9b). Numbers and quotes checked by code.");
    expect(sum.groups.map((g) => g.steps.length)).toEqual([8, 1]);
  });

  it("only the exact Claude id is renamed, other engines keep the server's words", () => {
    expect(engineWords("Claude (claude-sonnet-4-6) through the Claude API")).toBe("Claude Sonnet 4.6 through the Claude API");
    expect(engineWords("Claude (inv-app-1) through the Claude app")).toBe("Claude (inv-app-1) through the Claude app");
    expect(engineWords("the AI on this computer (invented-small:9b)")).toBe("the AI on this computer (invented-small:9b)");
  });

  it("the sign-off box does not repeat the count the summary card already says, and says why Sign off is off", () => {
    mountResults(mockReview());
    expect(screen.queryByTestId("sign-undecided")).toBeNull();
    expect(screen.getByTestId("general-verdict")).toHaveTextContent("8 comments and 2 items to confirm need your decision.");
    expect(screen.getByTestId("sign-why-off")).toHaveTextContent("Decide every item first, then choose a review code.");
    expect(screen.getByRole("tablist").className).toContain("flex-nowrap");
  });
});

describe("readability round 3: the summary card (owner, 22 Dec 2026)", () => {
  const local = { step: "invented picture reader", words: "the AI on this computer (invented-vision:7b)" };
  const withLocal = () => mockReview({ engine: { local: false, written_by: { sentence: "Written by invented.", steps: [
    { step: "name", words: "Claude (claude-opus-5-5) through the Claude app" }, { step: "judge", words: "Claude (claude-opus-5-5) through the Claude app" }, local,
  ] } } } as Partial<GeneralReview>);

  it("verdict, ONE status line that names every engine, ONE short contractor line, ONE Download menu, ONE warning row", () => {
    mountResults(withLocal());
    const card = screen.getByTestId("general-mark");
    expect(screen.getByTestId("general-status-line")).toHaveTextContent(
      "AI draft, to be checked by an engineer. Nothing is signed or sent yet. Written by Claude Opus 5.5 through the Claude app. Invented picture reader: the AI on this computer (invented-vision:7b).");
    // the draft label is body text, not secondary grey (owner's complaint)
    expect(screen.getByTestId("general-draft-line").className).toContain("text-slateish-200");
    expect(within(card).getByTestId("general-issued")).toHaveTextContent("4 rows for the contractor copy, after sign-off. See the counts");
    const menu = within(card).getByTestId("general-download-menu");
    expect(menu.tagName).toBe("DETAILS");
    expect(within(menu).getByTestId("general-download")).toBeInTheDocument();
    expect(within(menu).getByTestId("general-crs")).toBeInTheDocument();
    expect(within(card).getAllByTestId("general-warning-row")).toHaveLength(1);
  });

  it("the How it was made tab: which AI did each step (capital first), and the contractor counts under their own heading", () => {
    mountResults(withLocal());
    fireEvent.click(screen.getByRole("tab", { name: "How it was made" }));
    expect(within(screen.getByTestId("general-how-made")).getByTestId("general-written-by-steps"))
      .toHaveTextContent("The AI on this computer (invented-vision:7b) (1 step): invented picture reader.");
    const counts = screen.getByTestId("general-contractor-counts");
    expect(within(counts).getByRole("heading", { name: "What goes to the contractor" })).toBeInTheDocument();
    expect(within(counts).getByTestId("general-issued-sentence")).toHaveTextContent("45 points reviewed. 15 in the contractor's file. 30 not issued.");
    expect(within(screen.getByTestId("general-how-made")).queryByTestId("general-issued-sentence")).toBeNull();
  });

  it("pages without points, the only warning: 'See which' lands on a list of those pages", () => {
    mountResults(mockReview({ steps_not_applied: [], pages_not_read: [],
      pages_without_points: { pages: [3, 7], sentence: "2 pages gave no points." } } as Partial<GeneralReview>));
    const row = screen.getByTestId("general-warning-row");
    fireEvent.click(within(row).getByRole("button", { name: "See which" }));
    expect(screen.getByTestId("general-pages-without-points-list")).toHaveTextContent("Pages 3, 7.");
  });

  it("the server's run sentence (items not judged) joins the ONE warning row, never a second status line", () => {
    mountResults(mockReview({ steps_not_applied: [], pages_not_read: [],
      status_line: "complete, 3 checklist items not judged" } as Partial<GeneralReview>));
    const row = screen.getByTestId("general-warning-row");
    expect(within(row).getByTestId("general-run-words")).toHaveTextContent("Complete, 3 checklist items not judged.");
    expect(screen.getAllByTestId("general-status-line")).toHaveLength(1);
  });

  it("a phone has a sign-off bar that keeps the split and plurals, a button not named like the box's own, and a fade on the tab row", () => {
    mountResults(mockReview());
    expect(screen.getByTestId("sign-sticky").className).toContain("lg:hidden");
    expect(screen.getByTestId("sign-sticky-count")).toHaveTextContent("8 comments and 2 items to confirm still to decide");
    expect(within(screen.getByTestId("sign-sticky")).getByRole("button", { name: "Go to sign off" })).toBeInTheDocument();
    expect(screen.getByTestId("tabs-fade")).toHaveAttribute("aria-hidden", "true");
    cleanup();
    mountResults(mockReview({ signoff: mockSignoff({ undecided_count: 1, undecided: [{ part: "comment", n: 1, title: "T" }] }) }));
    expect(screen.getByTestId("sign-sticky-count")).toHaveTextContent("1 comment still to decide");
  });
});

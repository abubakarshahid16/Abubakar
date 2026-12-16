/** PLAIN WORDS (owner, 17 Dec 2026: "for a manager this UI/UX is not easy to understand, and the writing is long paragraphs").
 *  Every state of the top of the general review page, the sign-off box, the quality card, the comment cards, the To confirm tab and
 *  the All points rows is drawn from INVENTED data, and every visible sentence is measured: none over 25 words, and no ';'. The AI's and
 *  the server's own sentences in the mock are short on purpose, so this measures the page's own words. */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { GeneralReview } from "../../../api/generalReview";
import { CommentCards } from "./CommentCards";
import { GeneralResults } from "./GeneralResults";
import { MeasuredBadge } from "./MeasuredBadge";
import { SignBar } from "./SignBar";
import { mockReview, mockSignoff } from "./plainWordsMock";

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
    expect(screen.getByTestId("general-verdict").textContent).toBe("Draft ready: 8 comments and 2 items to confirm need your decision.");
    expect(screen.getByTestId("general-written-by-short").textContent).toBe("Written by Claude (claude-opus-5-5).");
    expect(screen.getByTestId("general-measured-plain").textContent).toBe("On 2 test copies it found 5 of 10 planted mistakes (target 9). 10 of its 127 comments were wrong, 8% (limit 10%).");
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

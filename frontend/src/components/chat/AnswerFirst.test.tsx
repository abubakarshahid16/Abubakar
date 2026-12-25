/** The answer first, everything about how it was made in one closed line (owner, 25 Dec 2026). Invented words only. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Message } from "../../types/api";
import { AssistantAnswer } from "./AssistantAnswer";
import { usedSources } from "./GeneratedAnswer";

const source = (n: number, name: string) => ({ n, document_id: `d${n}`, display_name: name, page: n, page_end: n, cited: n === 1 });
const passage = (n: number) => ({ chunk_id: `c${n}`, document_id: `d${n}`, filename: `Invented ${n}`, page_start: n, page_end: n, section: null, text: "invented words", score: 1 });
const message = (more: object = {}) => ({
  id: "m1", role: "assistant", answer_type: "generated", text: "**Yes, up to five units.** [S1]", used_line: "Checked 1 standard \u00b7 Claude \u00b7 72 s",
  verification: { verified: 1, total: 1, method: "x" }, engine: { words: "an invented engine" }, notices: ["Investigated with the Claude app: 1 question(s)"], suggestions: ["Next one", "Second one"],
  sources: [source(1, "Invented A"), source(2, "Invented B")], payload: { passages: [passage(1), passage(2)], cited: [1] }, ...more,
}) as unknown as Message;
const show = (m: Message, more: object = {}) => render(<AssistantAnswer message={m} question="q" activeSource={null} onSelectSource={() => undefined} onAsk={() => undefined} {...more} />);

describe("an answer is read first", () => {
  it("puts engine, time, checks and notes in one closed line under it", () => {
    show(message());
    const how = screen.getByText("How I got this").closest("details")!;
    expect(how).not.toHaveAttribute("open");
    for (const words of [/72 s/, /an invented engine/, /1 of 1 point/, /Investigated with the/, /not the document's own words/, /Also read, not used: Invented B/]) {
      expect(within(how).getByText(words)).toBeInTheDocument();
      expect(screen.getAllByText(words)).toHaveLength(1);
    }
    expect(screen.getByText(/Yes, up to five units/).compareDocumentPosition(how) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("offers one next step, and only the sources it uses", () => {
    const onAsk = vi.fn();
    show(message(), { onAsk });
    fireEvent.click(screen.getByRole("button", { name: "Next one" }));
    expect(onAsk).toHaveBeenCalledWith("Next one");
    expect(screen.getByText("How I got this").closest("details")).toContainElement(screen.getByRole("button", { name: "Second one" }));
    expect(screen.getByRole("button", { name: /^Source 1:/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Source 2:/ })).toBeNull();
  });

  it("keeps a real doubt in sight, in one plain sentence", () => {
    show(message({ unverified_points: [{ text: "Invented claim", reason: "not found" }], notices: ["Answered without the Claude app: this answer is weaker; ask again when the app is free."] }));
    const how = screen.getByText("How I got this").closest("details")!;
    expect(how).not.toContainElement(screen.getByText("1 statement was left out because it could not be checked."));
    expect(how).not.toContainElement(screen.getByText(/this answer is weaker; ask again/));
  });

  it("keeps the sources of a checked answer that was stopped", () => {
    show(message({ answer_type: "cancelled", notices: ["You stopped before the second check."] }));
    fireEvent.click(screen.getByRole("button", { name: /^Source 1:/ }));
    expect(screen.getAllByText(/Invented 1|Invented A/).length).toBeGreaterThan(0);
    expect(screen.getByText(/You stopped this answer/)).toBeInTheDocument();
    expect(screen.getAllByText("You stopped before the second check.")).toHaveLength(1);
  });

  it("shows every warning of the server it does not know, once, and hides none in the closed line", () => {
    const warnings = ["This answer is partial: it stopped early.", "2 document(s) were not read: blocked.", "An invented new warning."];
    show(message({ notices: ["Investigated with the Claude app: 1 question(s)", ...warnings] }));
    const how = screen.getByText("How I got this").closest("details")!;
    for (const w of warnings) expect(how).not.toContainElement(screen.getByText(w));
  });

  it("keeps an early stop in sight, also inside the line that says how it was made", () => {
    const line = "Investigated with the Claude app: 1 question(s); it stopped early: time.";
    show(message({ notices: [line] }));
    expect(screen.getAllByText(line)).toHaveLength(1);
    expect(screen.getByText("How I got this").closest("details")).not.toContainElement(screen.getByText(line));
  });

  it("keeps the count of unconfirmed points in sight when no part of the answer carries the doubt", () => {
    const line = "1 point(s) could not be confirmed on the pages they cited: shown without their citations.";
    const sections = [{ label: "unverified, needs confirmation", why: null, claimed: null, line: 0, anchor: "x" }];
    const { unmount } = show(message({ notices: [line] }));
    expect(screen.getByText("How I got this").closest("details")).not.toContainElement(screen.getByText(line));
    unmount();
    show(message({ notices: [line], verification: { verified: 0, total: 1, method: "x", evidence_labels: { sections, relabelled: 0, unconfirmed: 1, not_checked: 0 } } }));
    expect(screen.getByText("How I got this").closest("details")).toContainElement(screen.getByText(line));
  });

  it("offers to try again in sight when nothing was answered", () => {
    const onRetry = vi.fn();
    show(message({ answer_type: "model_unavailable", text: null, notices: [], suggestions: [], payload: {} }), { onRetry });
    const again = screen.getByRole("button", { name: "Try again" });
    expect(screen.queryByText("How I got this")?.closest("details")?.contains(again) ?? false).toBe(false);
    fireEvent.click(again);
    expect(onRetry).toHaveBeenCalled();
  });

  it("counts every source a mark names, and none that only stands in quoted words", () => {
    expect([...usedSources('So [S1, S2] and [S4 "class S9 pipe"].')]).toEqual([1, 2, 4]);
  });

  it("says in sight that general knowledge is not from the papers", () => {
    show(message({ answer_type: "general", text: "Invented.", used_line: "General knowledge, not from your documents \u00b7 3 s", sources: [], payload: {} }));
    expect(screen.getByText("How I got this").closest("details")).not.toContainElement(screen.getByText("General knowledge, not from your papers"));
  });

  it("a greeting beside a page stands alone", () => {
    show(message({ answer_type: "guidance", text: "Hello! What would you like to know?", notices: [], used_line: "" }), { beside: true, onFeedback: async () => true });
    expect(screen.getByRole("article").textContent).toBe("Hello! What would you like to know?");
  });

  it("a known question: a bold sentence and points for each part, its pages, one next step", () => {
    const onAsk = vi.fn();
    const quick = { parts: [{ head: "Mostly yes: 9 of 10 files can be searched.", points: [{ text: "1 cannot be searched.", to: "/documents" }] }, { head: "Start today with the 2 late questions.", points: [] }],
      next: { label: "Tell me what to decide", ask: "What should I decide today, and why?", note: null }, how: ["Counted by the app itself."] };
    show(message({ answer_type: "metadata", quick, suggestions: [] }), { onAsk });
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Mostly yes: 9 of 10 files can be searched.", "Start today with the 2 late questions."]);
    expect(screen.getByRole("link", { name: "Show: 1 cannot be searched." })).toHaveAttribute("href", "/documents");
    fireEvent.click(screen.getByRole("button", { name: "Tell me what to decide" }));
    expect(onAsk).toHaveBeenCalledWith("What should I decide today, and why?");
    expect(screen.getAllByText("How I got this")).toHaveLength(1);
  });
});

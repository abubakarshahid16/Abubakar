/** The assistant's first screen: every figure and every ready question asks Chat; nothing needs typing. Invented figures only. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AssistantBrief } from "../../types/api";
import { AssistantQuestions, AssistantToday, READY_QUESTIONS, greeting } from "./AssistantToday";

const brief: AssistantBrief = {
  on: true, first: "Send 2 overdue replies first: they are approved already.", first_ask: "What should I do first today?",
  figures: [{ key: "overdue", name: "Overdue", count: 3, detail: "3 CFCs", ask: "What is overdue?" }, { key: "ready", name: "Ready to send", count: 0, detail: "", ask: "Which queries are approved but not sent?" }],
  note: "4 open ones have no confirmed deadline, so they cannot show as overdue.", boundary: "Counted on 24 Dec 2026.",
};

describe("the assistant's first screen", () => {
  it("greets, says what to do first and asks Chat when a part is pressed", () => {
    const onAsk = vi.fn();
    render(<AssistantToday brief={brief} onAsk={onAsk} now={new Date(2026, 11, 24, 20)} />);
    expect(screen.getByTestId("chat-greeting")).toHaveTextContent("Good evening. I am your assistant.");
    fireEvent.click(screen.getByRole("button", { name: /Send 2 overdue replies first/ }));
    fireEvent.click(screen.getByRole("button", { name: "3 Overdue 3 CFCs" }));
    expect(onAsk.mock.calls).toEqual([["What should I do first today?"], ["What is overdue?"]]);
    expect(screen.getByRole("button", { name: "0 Ready to send none" })).toHaveAttribute("data-kind", "none");
  });

  it("draws no 'do this first' when nothing is late", () => {
    render(<AssistantToday brief={{ ...brief, first: null, first_ask: null }} onAsk={vi.fn()} />);
    expect(screen.queryByText("Do this first")).toBeNull();
  });

  it("offers the ready questions and says what the figures cannot know", () => {
    const onAsk = vi.fn();
    render(<AssistantQuestions brief={brief} onAsk={onAsk} />);
    fireEvent.click(screen.getByRole("button", { name: "Latest CFC" }));
    expect(onAsk).toHaveBeenCalledWith("Latest CFC");
    expect(screen.getAllByRole("button")).toHaveLength(READY_QUESTIONS.length);
    expect(screen.getByText(/no confirmed deadline/)).toBeInTheDocument();
  });

  it("greets by the hour", () => expect([3, 8, 13, 18].map(greeting)).toEqual(["Good evening", "Good morning", "Good afternoon", "Good evening"]));
});

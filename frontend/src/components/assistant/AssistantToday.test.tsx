/** The assistant's first screen: every figure and every ready question asks Chat; nothing needs typing. Invented figures only. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AssistantBrief } from "../../types/api";
import { AssistantQuestions, AssistantToday, READY_QUESTIONS, greeting, useAssistantBrief } from "./AssistantToday";

const { assistantBrief } = vi.hoisted(() => ({ assistantBrief: vi.fn() }));
vi.mock("../../api/client", () => ({ api: { assistantBrief } }));

const brief: AssistantBrief = {
  on: true, first: "Send 2 overdue replies first: they are approved already.", first_ask: "What should I do first today?",
  figures: [{ key: "overdue", name: "Overdue", count: 3, detail: "3 CFCs", ask: "What is overdue?" }, { key: "ready", name: "Ready to send", count: 0, detail: "", ask: "Which queries are approved but not sent?" }],
  note: "4 open ones have no confirmed deadline, so they cannot show as overdue.", boundary: "Counted on 24 Dec 2026.",
};

describe("the assistant's first screen", () => {
  afterEach(() => vi.useRealTimers());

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

  it("opens with what is new since the last visit, and why the first step comes first", () => {
    const now = new Date(2026, 11, 25, 16), since = new Date(2026, 11, 25, 11, 19).toISOString();
    vi.useFakeTimers({ toFake: ["Date"], now }); // "since 11:19" is said of the same day only: with the real clock this failed after every midnight
    const { rerender } = render(<AssistantToday brief={{ ...brief, since, changes: ["2 new CFCs", "1 more is past its date"], first_why: "The longest is 62 days late.", also: [{ text: "3 letters need our reply", ask: "Which letters need a reply?", late: false }, { text: "3 contractor questions are overdue", ask: "What is overdue?", late: true }] }} onAsk={vi.fn()} limits now={now} />);
    expect(screen.getByText(/2 new CFCs, 1 more is past its date\./)).toHaveTextContent("Since 11:19: 2 new CFCs");
    expect(screen.getByRole("button", { name: /Send 2 overdue replies first.*The longest is 62 days late/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "3 letters need our reply Show" })).toBeInTheDocument();
    expect(screen.queryByText("3 contractor questions are overdue")).toBeNull(); // its number stands below
    expect(screen.getByText(/no confirmed deadline/).closest("details")).not.toHaveAttribute("open");
    rerender(<AssistantToday brief={{ ...brief, since, changes: [] }} onAsk={vi.fn()} now={now} />);
    expect(screen.getByText("No new questions, letters or papers since 11:19.")).toBeInTheDocument();
  });

  it("is counted anew each minute while it is looked at, and a minute without an answer takes nothing away", async () => {
    vi.useFakeTimers();
    const Look = () => <p>{useAssistantBrief(true, "review", "u1", null)?.first ?? "none"}</p>;
    assistantBrief.mockResolvedValueOnce({ ok: true, data: brief }).mockResolvedValueOnce({ ok: true, data: { ...brief, first: "Newer." } }).mockResolvedValue({ ok: false });
    render(<Look />);
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(screen.getByText(/Send 2 overdue/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(screen.getByText("Newer.")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(screen.getByText("Newer.")).toBeInTheDocument();
    expect(assistantBrief).toHaveBeenCalledWith({ page: "review" });
  });

  it("greets by the hour", () => expect([3, 8, 13, 18].map(greeting)).toEqual(["Good evening", "Good morning", "Good afternoon", "Good evening"]));
});

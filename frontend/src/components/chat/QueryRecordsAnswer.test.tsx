/** The in-app assistant's answer about the technical queries: every query named opens its own page, and the page's list is offered with its own number. Invented queries only. */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Message, QueryRecords } from "../../types/api";
import { AnswerCard } from "./AnswerCard";
import { viewFromMessage } from "./AnswerCardContent";
import { GENERAL_STARTERS, QUERY_STARTERS, withQueries } from "./suggestions";

const records: QueryRecords = {
  summary: "**2 CFCs** overdue.\n1 open one has no confirmed deadline, so it is not in this count.",
  rows: [
    { id: "q7", ref: "INV-CFC-00007", title: "Invented valve title", received: "21 Dec 2026", status: "Awaiting approval", deadline: "1 day overdue (23 Dec 2026)", late: true, next_action: "Read the reply and approve it" },
  ],
  more: 1, view: "overdue", view_count: 5,
};
const message = (over: Partial<Message> = {}): Message => ({
  id: "m1", conversation_id: "c1", ordinal: 1, role: "assistant", text: "whole text", answer_type: "metadata", reason: null, created_at: "2026-12-24T09:00:00Z",
  payload: {}, query_records: records, ...over,
} as unknown as Message);
const show = (m: Message) => render(<AnswerCard view={viewFromMessage(m)} onSelectSource={() => undefined} activeSource={null} />);

describe("an answer about the technical queries", () => {
  it("shows the count in bold, links each query and offers the page's own list with its number", () => {
    show(message());
    expect(screen.getByText("2 CFCs").tagName).toBe("STRONG");
    const row = within(screen.getByRole("list", { name: "Queries in this answer" }));
    expect(row.getByRole("link", { name: "INV-CFC-00007" })).toHaveAttribute("href", "/technicalQueries/q7");
    expect(row.getByText("1 day overdue (23 Dec 2026)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the Overdue list" })).toHaveAttribute("href", "/technicalQueries?show=overdue");
    expect(screen.getByText(/5, TQs and CFCs together.*1 of this answer is only shown there/)).toBeInTheDocument();
  });

  it("reads a reopened chat's stored answer the same way", () => {
    show(message({ query_records: undefined, payload: { query_records: records } } as unknown as Partial<Message>));
    expect(screen.getByRole("link", { name: "INV-CFC-00007" })).toBeInTheDocument();
  });

  it("offers the questions about queries first, only where the app has them", () => {
    expect(withQueries(GENERAL_STARTERS, true).slice(0, 3)).toEqual(QUERY_STARTERS);
    expect(withQueries(GENERAL_STARTERS, true)).toHaveLength(4);
    expect(withQueries(GENERAL_STARTERS, false)).toBe(GENERAL_STARTERS);
  });
});

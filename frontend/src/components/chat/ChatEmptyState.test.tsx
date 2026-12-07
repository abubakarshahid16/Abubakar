import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ChatStarters } from "./ChatEmptyState";

describe("chat starter layout", () => {
  it("keeps long recent conversation names available without widening the chat", () => {
    const onOpen = vi.fn();
    const title = "Review of contractor submittals and all referenced engineering specifications";
    render(
      <ChatStarters
        onAsk={vi.fn()}
        recent={[{
          id: "conversation-1",
          title,
          document_id: null,
          message_count: 2,
          created_at: "2026-10-16T00:00:00Z",
          updated_at: "2026-10-16T00:00:00Z",
          first_question: title,
        }]}
        onOpen={onOpen}
      />,
    );

    const recent = screen.getByRole("button", { name: `Continue ${title}` });
    expect(recent).toHaveAttribute("title", title);
    fireEvent.click(recent);
    expect(onOpen).toHaveBeenCalledWith("conversation-1");
  });
});


describe("the first screen's ways in (owner, 7 Dec 2026)", () => {
  const chat = (id: string, title: string, updated = "2026-12-05T10:00:00Z") => ({
    id, title, document_id: null, message_count: 2, created_at: updated, updated_at: updated, first_question: title,
  });

  it("offers the suggested questions it is given, and the general ones only when it is given none", () => {
    const { rerender } = render(<ChatStarters onAsk={vi.fn()} recent={[]} onOpen={vi.fn()} suggestions={[{ ask: "Summarise Invented pump list in plain English", kind: "Your recent document" }]} />);
    expect(screen.getByText("Summarise Invented pump list in plain English")).toBeInTheDocument();
    expect(screen.queryByText("What is the difference between barg and bara?")).toBeNull();
    rerender(<ChatStarters onAsk={vi.fn()} recent={[]} onOpen={vi.fn()} />);
    expect(screen.getByText("What is the difference between barg and bara?")).toBeInTheDocument();
  });

  it("lists a repeated chat once, leaves out a test chat, cuts a long title at a word, and says the day", () => {
    const long = "Does the invented pump datasheet meet the hydrotest requirements of the referenced standard";
    render(<ChatStarters onAsk={vi.fn()} onOpen={vi.fn()} recent={[chat("1", long), chat("2", "hi"), chat("3", long), chat("4", "Second question", "2026-12-03T09:00:00Z")]} />);
    const nav = screen.getByRole("navigation", { name: "Recent conversations" });
    expect(within(nav).getAllByRole("button")).toHaveLength(2);
    expect(within(nav).queryByRole("button", { name: "Continue hi" })).toBeNull();
    const first = within(nav).getByRole("button", { name: `Continue ${long}` });
    expect(first).toHaveTextContent("…");
    expect(first).toHaveTextContent("5 Dec 2026");
    expect(first.textContent).not.toMatch(/requirem$/);
  });
});

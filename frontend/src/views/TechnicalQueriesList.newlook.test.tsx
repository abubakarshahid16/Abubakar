/** The query list in the new look after the walk of 22 Dec 2026: subject first and the number small, the query's own number not
 *  repeated in its subject, a mailbox problem said in words with what to do, and the shared setup advice under the list as quiet
 *  lines, never removed. Invented values only. */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { TechnicalQuery } from "../api/client";
import { TechnicalQueriesList } from "./TechnicalQueriesList";
import { listSubject, withoutOwnNumber } from "./technicalQueryQuestion";

vi.mock("../look", () => ({ NEW_LOOK: true }));

const base = { contractor_name: null, department: null, assignee_user_id: null, priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null, status: "awaiting_review", needs_person: 0 };
const items = [
  { ...base, id: "q1", subject: "90000-ABC-DEF-TQ-00080", ref_type: "TQ", ref_number: "80", discipline_code: "TQ", title_short: null },
  { ...base, id: "q2", subject: "Invented coating question", ref_type: "CFC", ref_number: "7", discipline_code: "PRO", title_short: null },
  { ...base, id: "q3", subject: "90000-ABC-DEF-TQ-00081 - Invented pump seal", ref_type: "TQ", ref_number: "81", discipline_code: null, title_short: null },
] as unknown as TechnicalQuery[];

function show(over: Partial<Parameters<typeof TechnicalQueriesList>[0]> = {}) {
  return render(<TechnicalQueriesList chip={{ words: "Mailbox problem" }} mailboxOpen={false} onToggleMailbox={() => {}} loading={false}
    items={items} activeFilters={0} quick={null} onQuick={() => {}} handOpen={false} onHand={() => {}} filtersOpen={false} onFilters={() => {}}
    importing={false} selectedId={null} onOpen={() => {}} assignees={[]} isAdmin
    panels={{ mailbox: null, messages: null, more: null, handForm: null, filters: null }} {...over} />);
}

describe("the query list, new look", () => {
  it("leads a row with its subject and says the number small on the second line; a row with no subject leads with its number", () => {
    show();
    const [first, second, third] = within(screen.getByLabelText("Technical query list")).getAllByRole("button");
    // the subject was only the query's own number: the row shows the number once, and no "TQ" discipline beside "TQ-80"
    expect(first.textContent).toBe("TQ-80");
    expect(second.querySelector(".kit-row-btn__first")?.textContent).toBe("Invented coating question");
    expect(within(second).getByTestId("query-tag").closest(".kit-row-btn__second")).toBeTruthy();
    expect(second.textContent).toContain("PRO");
    expect(third.querySelector(".kit-row-btn__first")?.textContent).toBe("Invented pump seal");
    expect(within(third).getByTestId("query-tag").textContent).toBe("TQ-81");
  });

  it("says what a mailbox problem means and what to do, to an administrator and to everyone else", () => {
    const { unmount } = show();
    expect(screen.getByTestId("mailbox-problem-help").textContent).toBe("New e-mails are not coming in. Press it to see why and connect the mailbox again.");
    unmount();
    show({ isAdmin: false });
    expect(screen.getByTestId("mailbox-problem-help").textContent).toMatch(/An administrator connects the mailbox again/);
  });

  it("puts the shared setup advice under the list as quiet lines, with its counts kept", () => {
    show();
    const notes = screen.getByTestId("list-setup-notes");
    const list = screen.getByLabelText("Technical query list");
    expect(list.compareDocumentPosition(notes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(notes).getByTestId("no-contractor-note").textContent).toContain("None of the 3 queries has a contractor yet.");
    expect(within(notes).getByTestId("nobody-assigned-note").textContent).toBe("Nobody is assigned to any of these 3 queries yet.");
    expect(notes.querySelector(".kit-notice")).toBeNull();
  });
});

describe("withoutOwnNumber", () => {
  it("drops only the query's own number, with or without its project prefix and zeros", () => {
    expect(withoutOwnNumber("90000-ABC-TQ-00080 - Invented seal", "TQ-80")).toBe("Invented seal");
    expect(withoutOwnNumber("TQ 80: Invented seal", "TQ-80")).toBe("Invented seal");
    expect(withoutOwnNumber("Invented seal, see TQ-00081", "TQ-80")).toBe("Invented seal, see TQ-00081"); // another query's number stays
    expect(withoutOwnNumber("Invented seal TQ-800", "TQ-80")).toBe("Invented seal TQ-800");
    expect(withoutOwnNumber("Invented seal", null)).toBe("Invented seal");
    expect(listSubject({ subject: "90000-ABC-TQ-00080", ref_type: "TQ", ref_number: "80" })).toBe("");
  });
});

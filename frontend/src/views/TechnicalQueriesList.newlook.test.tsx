/** The query list in the new look after the walk of 22 Dec 2026: subject first and the number small, the query's own number not
 *  repeated in its subject, a mailbox problem said in words with what to do, and the shared setup advice under the list as quiet
 *  lines, never removed. Invented values only. */
import { fireEvent, render, screen, within } from "@testing-library/react";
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
    const [second, first, third] = within(screen.getByLabelText("Technical query list")).getAllByRole("button"); // one day: by kind and number
    // the own number goes from the subject, the project prefix before it stays (round 3: nothing before the number is guessed away);
    // no "TQ" discipline beside "TQ-80"
    expect(first.querySelector(".kit-row-btn__first")?.textContent).toBe("90000-ABC-DEF");
    expect(within(first).getByTestId("query-tag").textContent).toBe("TQ-80");
    expect(first.textContent).not.toMatch(/TQ-00080|\bTQ\b(?!-)/);
    expect(second.querySelector(".kit-row-btn__first")?.textContent).toBe("Invented coating question");
    expect(within(second).getByTestId("query-tag").closest(".kit-row-btn__second")).toBeTruthy();
    expect(second.textContent).toContain("PRO");
    expect(third.querySelector(".kit-row-btn__first")?.textContent).toBe("90000-ABC-DEF - Invented pump seal");
    expect(within(third).getByTestId("query-tag").textContent).toBe("TQ-81");
  });

  it("groups the queries by the day they came, today first, and shows only today's on one press (owner, 23 Dec 2026)", () => {
    const now = new Date();
    const old = { ...items[0], received_at: "2026-01-01T00:00:00Z" }, fresh = { ...items[1], received_at: now.toISOString() }, next = { ...items[2], ref_number: "9", received_at: now.toISOString() };
    show({ items: [old, next, fresh] as TechnicalQuery[] });
    const list = screen.getByLabelText("Technical query list");
    const heads = within(list).getAllByTestId("day-heading").map((h) => h.textContent);
    expect(heads).toHaveLength(2);
    expect(heads[0]).toMatch(/^Today, .*\(2\)$/);
    expect(heads[1]).toMatch(/2026 \(1\)$/);
    expect(within(list).getAllByTestId("query-tag").map((t) => t.textContent)).toEqual(["CFC-07", "TQ-09", "TQ-80"]);
    expect(within(list).getAllByTestId("row-received")[0].textContent).toMatch(/^came \d\d:\d\d$/);
    fireEvent.click(screen.getByRole("button", { name: "Came today 2 (1 TQ, 1 CFC)" }));
    expect(within(list).getAllByRole("button")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Sort by number" }));
    expect(within(list).queryAllByTestId("day-heading")).toHaveLength(0);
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

  it("says how many have NO contractor when some have one (review A of #2323)", () => {
    const some = items.map((q, i) => (i === 1 ? { ...q, contractor_name: "Invented Builders" } : q)) as TechnicalQuery[];
    const { unmount } = show({ items: some });
    expect(screen.getByTestId("no-contractor-note").textContent).toMatch(/^2 of the 3 queries have no contractor yet\./);
    unmount();
    show({ items: some.map((q, i) => (i === 2 ? { ...q, contractor_name: "Invented Builders" } : q)) as TechnicalQuery[] });
    expect(screen.getByTestId("no-contractor-note").textContent).toMatch(/^1 of the 3 queries has no contractor yet\./);
  });
});

describe("withoutOwnNumber", () => {
  it("drops only the query's own number token with its zeros; a project prefix before it stays (accepted in review round 3)", () => {
    expect(withoutOwnNumber("90000-ABC-TQ-00080 - Invented seal", "TQ-80")).toBe("90000-ABC - Invented seal");
    expect(withoutOwnNumber("TQ 80: Invented seal", "TQ-80")).toBe("Invented seal");
    expect(withoutOwnNumber("Invented seal, see TQ-00081", "TQ-80")).toBe("Invented seal, see TQ-00081"); // another query's number stays
    expect(withoutOwnNumber("Invented seal TQ-800", "TQ-80")).toBe("Invented seal TQ-800");
    expect(withoutOwnNumber("Invented seal", null)).toBe("Invented seal");
    expect(listSubject({ subject: "90000-ABC-TQ-00080", ref_type: "TQ", ref_number: "80" })).toBe("90000-ABC");
    // nothing left would be an empty row: the subject is kept whole (owner, 7 Dec 2026)
    expect(withoutOwnNumber("TQ-00080", "TQ-80")).toBe("TQ-00080");
    expect(withoutOwnNumber("(TQ-80)", "TQ-80")).toBe("(TQ-80)");
  });

  // review A of #2323 (23 Dec 2026), round 3: nothing before the number is removed, whatever its case
  it.each([
    ["HOT-OIL-PUMP-TQ-00080", "HOT-OIL-PUMP"],
    ["SEAL-GAS-TQ-00080 FLANGE RATING", "SEAL-GAS FLANGE RATING"],
    ["PUMP-SKID-TQ-80 seal", "PUMP-SKID seal"],
    ["Hot-Oil-Pump-TQ-00080", "Hot-Oil-Pump"],
    ["Seal-gas-TQ-80 clarification", "Seal-gas clarification"],
    ["TQ-79-TQ-80 combined answer", "TQ-79 combined answer"],
    ["Item 2-TQ-80 per line 3", "Item 2 per line 3"],
    ["Pump (TQ-80) seal", "Pump seal"],
    ["Pump TQ-80.", "Pump."],
    ["TQ-80A pump", "TQ-80A pump"],
    ["Reply to TQ-81 and TQ-80", "Reply to TQ-81 and"],
    ["Pump seal TQ-80 clarification", "Pump seal clarification"],
    ["CFC-80 pump flange", "CFC-80 pump flange"],
    ["Answer to 90000-ABC-TQ-00079, follow-up 90000-ABC-TQ-00080", "Answer to 90000-ABC-TQ-00079, follow-up 90000-ABC"],
    ["Invented-Hot-Oil-90000-ABC-TQ-00080", "Invented-Hot-Oil-90000-ABC"],
    ["XTQ-80 pump", "XTQ-80 pump"],
    ["Pump-TQ-80-Rev2", "Pump-Rev2"],
    ["TQ-80 - Invented seal", "Invented seal"],
    ["", ""],
  ])("%s -> %s", (subject, shown) => expect(withoutOwnNumber(subject, "TQ-80")).toBe(shown));

  it("keeps a smaller or larger number with the same digits, and a subject of words is never emptied", () => {
    expect(withoutOwnNumber("Compressor TQ-1 and TQ-10", "TQ-1")).toBe("Compressor and TQ-10");
    expect(withoutOwnNumber("Compressor TQ-10", "TQ-1")).toBe("Compressor TQ-10");
    // a file-name subject reads as its words, the number said once by the row (main showed "Hot oil pump TQ-00080")
    expect(listSubject({ subject: "Hot-Oil-Pump-TQ-00080.pdf", ref_type: "TQ", ref_number: "80" })).toBe("Hot oil pump");
    expect(listSubject({ subject: "HOT-OIL-PUMP-TQ-00080.pdf", ref_type: "TQ", ref_number: "80" })).toBe("HOT-OIL-PUMP"); // never empty
  });
});

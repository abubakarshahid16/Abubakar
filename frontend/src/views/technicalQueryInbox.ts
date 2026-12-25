/**
 * THE CORRESPONDENCE INBOX of the TQ and CFC page (owner, 23 Dec 2026): what each filter holds and how a deadline is said. The server
 * works out every day, deadline, status and next action (`technical_query_inbox.py`); nothing here counts a day or decides a status.
 */
import type { InboxStatus, QueryInbox, TechnicalQuery } from "../api/client";
import { formatDay, parseWhen, saudiDay } from "../format/when";

type Row = Pick<TechnicalQuery, "status" | "received_at" | "due_at" | "needs_person" | "ref_type"> & { inbox?: QueryInbox | null };

const STATUS: Record<string, InboxStatus> = {
  awaiting_review: "Awaiting approval", approved: "Approved", send_pending: "Approved", sent: "Sent", awaiting_confirmation: "Sent",
  resolved: "Closed", duplicate: "Closed", cancelled: "Closed", failed: "Failed",
};

/** A query's line in the inbox. A row from a server that does not send one yet says only what its stored fields say. */
export function inboxOf(q: Partial<Row>): QueryInbox {
  if (q.inbox) return q.inbox;
  const at = q.received_at ?? null;
  return {
    received_at: at, follow_up_at: null, latest_at: at, day: saudiDay(at), status: STATUS[q.status ?? ""] ?? "In progress",
    deadline: q.due_at?.slice(0, 10) ?? null, deadline_state: q.due_at ? "confirmed" : "none", deadline_note: null, days_left: null, next_action: "",
  };
}

/** A status as the page says it. "Awaiting approval" was read as the reader's own approval (owner, 25 Dec 2026); the server's word stays. */
export const statusWords = (status: string): string => (status === "Awaiting approval" ? "An engineer must check it" : status);
/** The same in the list's narrow column: two lines, not four. */
export const chipStatus = (status: string): string => (status === "Awaiting approval" ? "Engineer to check" : status);

/** The filters, by the name each has in the address (`?show=today`). */
export type QuickView = "today" | "yesterday" | "week" | "due" | "overdue" | "waiting" | "approved" | "ready" | "compare" | "held" | "sent" | "record" | "soon" | "confirm" | "progress" | "draft" | "stopped" | "closed" | "person";

const OF_STATUS: Partial<Record<QuickView, InboxStatus>> = {
  progress: "In progress", draft: "Draft", waiting: "Awaiting approval", approved: "Approved", record: "Reply on record", sent: "Sent", stopped: "Failed", closed: "Closed",
};

/** The chips above the list, in the owner's order and words. */
export const CHIPS: ReadonlyArray<{ view: QuickView; words: string }> = [
  { view: "today", words: "Received Today" }, { view: "yesterday", words: "Yesterday" }, { view: "week", words: "Last 7 Days" },
  { view: "due", words: "Due Today" }, { view: "overdue", words: "Overdue" }, { view: "waiting", words: "Awaiting Review" },
  { view: "compare", words: "Approved, compare with COMPANY\u2019s text first" }, { view: "held", words: "Approved, but on hold" }, { view: "ready", words: "Approved and Ready to Send" }, { view: "sent", words: "Sent" },
];
export const QUICK_VIEWS: readonly QuickView[] = [...CHIPS.map((c) => c.view), "approved", "record", "soon", "confirm", "progress", "draft", "stopped", "closed", "person"];

/** `day` ("2026-12-23") moved by whole days. */
export function dayPlus(day: string, days: number): string {
  const at = new Date(`${day}T00:00:00Z`);
  at.setUTCDate(at.getUTCDate() + days);
  return at.toISOString().slice(0, 10);
}

/** Whether a query belongs to a filter; `today` is the Saudi day the server read the list on. */
export function quickMatch(view: QuickView, q: Partial<Row>, today: string): boolean {
  const line = inboxOf(q);
  if (line.test && view !== "person") return false; // a record made to try the app is in the list, never in a figure of work
  switch (view) {
    case "today": return line.day === today;
    case "yesterday": return line.day === dayPlus(today, -1);
    case "week": return line.day !== null && line.day > dayPlus(today, -7) && line.day <= today;
    case "due": return line.days_left === 0;
    case "soon": return line.days_left !== null && line.days_left >= 0 && line.days_left <= 7; // the Dashboard's "due within a week"
    case "overdue": return line.days_left !== null && line.days_left < 0;
    case "confirm": return asksDeadline(line);
    // an approved reply is ready to send only when COMPANY's own text in the form does not wait for a comparison
    case "ready": return line.status === "Approved" && !line.compare_first && !line.on_hold;
    case "compare": return line.status === "Approved" && Boolean(line.compare_first);
    case "held": return line.status === "Approved" && Boolean(line.on_hold);
    case "person": return Boolean(q.needs_person) || !q.ref_type;
    default: return line.status === OF_STATUS[view];
  }
}

/** A person is asked about the deadline, while an answer is still owed. */
export function asksDeadline(line: QueryInbox): boolean {
  return line.deadline_state === "uncertain" && !["Sent", "Closed", "Reply on record"].includes(line.status);
}

/** The count line: every query is in exactly one status, so the parts add up to the total. `ofThem` is a problem some of them have, said
 *  apart and never added (owner's live walk, 27 Nov 2026). */
export function countLine(items: Array<Partial<Row>>): { total: number; parts: Array<{ view: QuickView; n: number; words: string }>; ofThem: { view: QuickView; n: number; words: string } | null; tests: number } {
  const parts = (Object.entries(OF_STATUS) as Array<[QuickView, InboxStatus]>)
    .map(([view, status]) => ({ view, n: items.filter((q) => quickMatch(view, q, "")).length, words: view === "waiting" ? "for an engineer to check" : status.toLowerCase() }));
  const person = items.filter((q) => quickMatch("person", q, "")).length;
  const tests = items.filter((q) => inboxOf(q).test).length;
  return { tests, total: items.length - tests, parts: parts.filter((p) => p.n > 0), ofThem: person ? { view: "person", n: person, words: person === 1 ? "needs a query number" : "need a query number" } : null };
}

/** Who says that a reply exists, and what is not known of it. */
export function recordWords(r: NonNullable<QueryInbox["on_record"]>): string {
  if (r.state === "company_text") return "COMPANY\u2019s text is in the form, unsigned";
  return `Replied ${formatDay(r.replied_on!)}, by the ${r.source}${r.held ? "" : ". The app does not hold the reply"}`;
}

/** Days left in words, with the kit's tone of it: red only when overdue, blue on the day itself. */
export function daysWords(left: number | null): { words: string; tone: "late" | "check" | null } | null {
  if (left === null) return null;
  if (left < 0) return { words: `${-left} day${left === -1 ? "" : "s"} overdue`, tone: "late" };
  if (left === 0) return { words: "Due today", tone: "check" };
  return { words: `${left} day${left === 1 ? "" : "s"} left`, tone: null };
}

/** The deadline as the list says it; never empty. */
export function deadlineWords(line: QueryInbox): string {
  if (line.deadline) return formatDay(line.deadline);
  if (line.deadline_state === "uncertain") return /as per Contract/.test(line.deadline_note ?? "") ? "As per Contract" : "Date not clear";
  return line.deadline_note ?? "Not stated in the form";
}

/** "Today, 23 Dec 2026", "Yesterday, 22 Dec 2026", "21 Dec 2026". */
export function dayHeading(day: string | null, today: string): string {
  if (!day) return "No date";
  const words = formatDay(day);
  return day === today ? `Today, ${words}` : day === dayPlus(today, -1) ? `Yesterday, ${words}` : words;
}

/** The newest mail first; a query with no readable time comes last. */
export function newestFirst(a: Partial<Row>, b: Partial<Row>): number {
  const at = (q: Partial<Row>) => parseWhen(inboxOf(q).latest_at ?? "")?.getTime() ?? 0;
  return at(b) - at(a);
}

/** An answer is still owed on it: nothing approved, sent, closed, or replied on record; never a record made to try the app. */
const OWED: readonly InboxStatus[] = ["In progress", "Draft", "Awaiting approval", "Failed"];
export const stillOwed = (q: Partial<Row>): boolean => !inboxOf(q).test && OWED.includes(inboxOf(q).status);

/** Late, or due within a week, and not with the contractor as far as the app knows: a reply still owed, or an approved one nobody recorded as sent (the
 *  Dashboard counts both as late). These rows stand above the days: a manager opens the page to see them first. */
export function answerFirst(q: Partial<Row>): boolean {
  const left = inboxOf(q).days_left;
  return (stillOwed(q) || (!inboxOf(q).test && inboxOf(q).status === "Approved")) && left !== null && left <= 7;
}

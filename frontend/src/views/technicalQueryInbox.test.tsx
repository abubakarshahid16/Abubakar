/** The correspondence inbox of the TQ and CFC page (owner, 23 Dec 2026): its columns, its filters, its days and the deadline a person
 *  confirms. Every day, deadline and status is the server's. Invented values only. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { QueryInbox, TechnicalQuery } from "../api/client";
import { formatSaudi, saudiDay } from "../format/when";
import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { CHIPS, countLine, recordWords, dayHeading, dayPlus, daysWords, quickMatch, type QuickView } from "./technicalQueryInbox";

const api = vi.hoisted(() => ({
  list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(), givenUpSeen: vi.fn(), notTaken: vi.fn(), assignees: vi.fn(), routingRules: vi.fn(), reopenOffers: vi.fn(), setDeadline: vi.fn(), investigation: vi.fn(),
}));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: { ofDocument: vi.fn(), confirm: vi.fn() } }));

const TODAY = "2026-03-10";
const line = (over: Partial<QueryInbox>): QueryInbox => ({
  received_at: "2026-03-01T08:00:00Z", follow_up_at: null, latest_at: "2026-03-01T08:00:00Z", day: "2026-03-01", status: "In progress", deadline: null,
  deadline_state: "none", deadline_note: "Not stated in the form", days_left: null, next_action: "Wait for the draft", ...over,
});
const query = (id: string, type: string, number: string, status: string, inbox: Partial<QueryInbox>) => ({
  id, subject: `Invented subject ${id}`, ref_type: type, ref_number: number, status, needs_person: 0, contractor_name: null, department: null, assignee_user_id: null,
  priority: "normal", received_at: "2026-03-01T08:00:00Z", due_at: null, can_review: true, messages: [], evidence: [], drafts: [], decisions: [], inbox: line(inbox),
}) as unknown as TechnicalQuery;

const on = (at: string, first = at) => ({ received_at: first, follow_up_at: first === at ? null : at, latest_at: at, day: saudiDay(at) });
const rows = [
  query("old", "TQ", "5", "resolved", { ...on("2026-02-01T08:00:00Z"), status: "Closed", next_action: "Nothing to do" }),
  query("week", "TQ", "6", "sent", { ...on("2026-03-04T08:00:00Z"), status: "Sent", deadline: "2026-03-05", deadline_state: "form", deadline_note: null, next_action: "Nothing to do" }),
  query("yday", "CFC", "7", "approved", { ...on("2026-03-09T08:00:00Z"), status: "Approved", deadline: "2026-03-08", deadline_state: "form", deadline_note: null, days_left: -2, next_action: "Prepare the email and send it" }),
  query("due", "CFC", "8", "awaiting_review", { ...on("2026-03-10T06:00:00Z"), status: "Awaiting approval", deadline: TODAY, deadline_state: "confirmed", deadline_note: null, days_left: 0, next_action: "Read the reply and check it" }),
  query("again", "CFC", "9", "drafting", { ...on("2026-03-10T08:57:00Z", "2026-02-20T21:30:00Z"), deadline: "2026-04-03", deadline_state: "uncertain", deadline_note: "The day and the month could be the other way round.", next_action: "Confirm the deadline" }),
];

const list = () => screen.getByLabelText("Technical query list");
const rowsShown = () => [...list().querySelectorAll<HTMLElement>(".kit-grouped__row")];
const names = () => rowsShown().map((r) => /Invented subject ([a-z]+)/.exec(r.textContent!)![1]);
const chips = () => screen.getAllByRole("group", { name: /^(Inbox|More) filters$/ }).flatMap((g) => within(g).getAllByRole("button"));
const openFilters = () => fireEvent.click(screen.getByRole("button", { name: "Filters" }));

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/");
  api.list.mockResolvedValue({ ok: true, data: { items: rows, today: TODAY, can_review: true } });
  api.get.mockImplementation((id: string) => Promise.resolve({ ok: true, data: rows.find((r) => r.id === id) }));
  api.metrics.mockResolvedValue({ ok: true, data: { total: rows.length } });
  for (const read of [api.mailboxes, api.assignees, api.routingRules, api.reopenOffers]) read.mockResolvedValue({ ok: true, data: { items: [] } });
});

describe("Saudi time", () => {
  it("says a time three hours after UTC, wherever the reader is, and turns the day at 21:00 UTC", () => {
    expect(formatSaudi("2026-12-23T08:57:00Z")).toBe("23 Dec 2026, 11:57");
    expect([saudiDay("2026-03-09T20:59:59Z"), saudiDay("2026-03-09T21:00:00Z")]).toEqual(["2026-03-09", "2026-03-10"]);
    expect([formatSaudi(null), formatSaudi("32 March"), saudiDay("32 March")]).toEqual(["", "32 March", null]);
  });
  it("names the days", () => {
    expect([dayHeading(TODAY, TODAY), dayHeading("2026-03-09", TODAY), dayHeading("2026-03-01", TODAY), dayHeading(null, TODAY)]).toEqual(["Today, 10 Mar 2026", "Yesterday, 9 Mar 2026", "1 Mar 2026", "No date"]);
    expect(dayPlus("2026-03-01", -1)).toBe("2026-02-28");
  });
  it("counts days in words", () => {
    expect([-1, -3, 0, 1, 4].map((n) => daysWords(n)!.words)).toEqual(["1 day overdue", "3 days overdue", "Due today", "1 day left", "4 days left"]);
    expect([daysWords(-1)!.tone, daysWords(0)!.tone, daysWords(2)!.tone, daysWords(null)]).toEqual(["late", "check", null, null]);
  });
});

describe("the filters", () => {
  it.each<[QuickView, string[]]>([
    ["today", ["due", "again"]], ["yesterday", ["yday"]], ["week", ["week", "yday", "due", "again"]], ["due", ["due"]], ["overdue", ["yday"]],
    ["waiting", ["due"]], ["approved", ["yday"]], ["sent", ["week"]], ["confirm", ["again"]], ["closed", ["old"]],
  ])("%s", (view, ids) => expect(rows.filter((q) => quickMatch(view, q, TODAY)).map((q) => q.id)).toEqual(ids));

  it("the week is today and the six days before it", () => {
    const at = (day: string) => quickMatch("week", { inbox: line({ day }) }, TODAY);
    expect([at("2026-03-04"), at("2026-03-03"), at("2026-03-11")]).toEqual([true, false, false]);
  });
  it("a deadline nobody has confirmed is asked about only while an answer is owed", () => {
    expect(quickMatch("confirm", { inbox: line({ deadline_state: "uncertain", status: "Sent" }) }, TODAY)).toBe(false);
  });
  it("every status is counted once", () => expect(countLine(rows).parts.reduce((n, p) => n + p.n, 0)).toBe(rows.length));
});

describe("the inbox on the page", () => {
  it("shows the whole inbox first: the owner's columns, what is late or due soon on top, then the newest e-mail first, under its day", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    expect(within(list()).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["TQ/CFC number", "Subject", "Received(Saudi time)", "Latestfollow-up", "Responsedeadline", "Days left", "Status", "Next action"]);
    expect(names()).toEqual(["yday", "due", "again", "week", "old"]);
    expect(screen.getAllByTestId("day-heading").map((h) => h.textContent)).toEqual(["Do first: late or due within a week (2)", "Today, 10 Mar 2026 (1)", "4 Mar 2026 (1)", "1 Feb 2026 (1)"]);
    expect(api.get).not.toHaveBeenCalled(); // no query is opened by itself
    const again = rowsShown()[2]; // one row: when it first came and its follow-up
    expect(within(again).getByTestId("row-received").textContent).toBe("21 Feb 2026, 00:30");
    expect(within(again).getByTestId("row-follow-up").textContent).toBe("10 Mar 2026, 11:57");
    expect(within(rowsShown()[0]).getByTestId("row-days")).toHaveClass("kit-late");
    expect(within(rowsShown()[1]).getByTestId("row-days")).toHaveClass("kit-check");
    expect(within(rowsShown()[3]).queryByTestId("row-days")).toBeNull(); // sent: never overdue
    expect(rowsShown()[0].textContent).toContain("Prepare the email and send it");
  });

  it("late rows stand first, the most overdue on top; in a day the ones still owed stand before the finished; an empty filter is not offered", async () => {
    const day = on("2026-03-10T06:00:00Z");
    api.list.mockResolvedValue({ ok: true, data: { today: TODAY, can_review: true, items: [
      query("done", "CFC", "1", "approved", { ...on("2026-03-10T09:00:00Z"), status: "Approved", days_left: 3, deadline: "2026-03-13" }), query("open", "CFC", "2", "awaiting_review", { ...day, status: "Awaiting approval" }),
      query("late", "TQ", "3", "awaiting_review", { ...on("2026-02-01T08:00:00Z"), status: "Awaiting approval", deadline: "2026-03-09", days_left: -1 }),
      query("later", "TQ", "4", "awaiting_review", { ...on("2026-02-02T08:00:00Z"), status: "Awaiting approval", deadline: "2026-03-01", days_left: -9 }),
      query("far", "TQ", "5", "awaiting_review", { ...on("2026-02-03T08:00:00Z"), status: "Awaiting approval", deadline: "2026-04-09", days_left: 30 })] } });
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    expect(names()).toEqual(["later", "late", "done", "open", "far"]); // "done" is approved, due in 3 days and not recorded as sent
    openFilters();
    const offered = chips().map((b) => b.textContent);
    expect(offered).toContain("Received Today 2");
    expect(offered.filter((w) => / 0$/.test(w!))).toEqual([]);
  });

  it("each chip has its number, filters on a press, is kept in the address, and a second press shows all", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    // the work that waits stays in sight, every other figure is behind "Filters" (owner, 25 Dec 2026)
    expect(chips().map((b) => b.textContent)).toEqual(["Due Today 1", "Overdue 1", "Awaiting Review 1", "Approved and Ready to Send 1"]);
    openFilters();
    expect(chips().slice(4).map((b) => b.textContent)).toEqual(["Received Today 2", "Yesterday 1", "Last 7 Days 4", "Sent 1", "Due within a week 1", "Deadline to confirm 1"]);
    for (const { view, words } of CHIPS.filter((c) => c.view !== "compare" && c.view !== "held")) {
      const chip = () => screen.getAllByRole("button", { name: new RegExp(`^${words} \\d`) })[0];
      fireEvent.click(chip());
      expect(names().sort()).toEqual(rows.filter((q) => quickMatch(view, q, TODAY)).map((q) => q.id).sort());
      expect(chip()).toHaveAttribute("aria-pressed", "true");
      expect(window.location.search).toBe(`?show=${view}`);
      fireEvent.click(chip());
      expect(rowsShown()).toHaveLength(5);
    }
  });

  it("an approved reply beside COMPANY's own text is not called ready to send, and All shows all again", async () => {
    const both = [...rows, query("beside", "CFC", "10", "approved", { ...on("2026-03-09T08:00:00Z"), status: "Approved", compare_first: true, next_action: "Compare it with COMPANY's text in the form" }), query("held", "CFC", "11", "approved", { ...on("2026-03-09T08:00:00Z"), status: "Approved", on_hold: true })];
    api.list.mockResolvedValue({ ok: true, data: { items: both, today: TODAY, can_review: true } });
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(7));
    expect(screen.getByRole("button", { name: "Approved, but on hold 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approved and Ready to Send 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Approved, compare with COMPANY.s text first 1$/ }));
    expect(names()).toEqual(["beside"]);
    expect(screen.getByRole("button", { name: "All 7" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(screen.getByRole("button", { name: "All 7" }));
    expect(rowsShown()).toHaveLength(7);
  });

  it("says an e-mail that could not be read in, and lets a person say that they looked", async () => {
    const box = { id: "mb", email: "a@invented.test", connection_state: "active", import_job: null, given_up: ["2026-03-09T21:15:00Z"] };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [box] } });
    api.givenUpSeen.mockResolvedValue({ ok: true, data: { items: [{ ...box, given_up: [] }] } });
    render(<TechnicalQueriesView />);
    expect(await screen.findByText("1 e-mail could not be read in")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "I have looked at it in the mailbox" }));
    expect(api.givenUpSeen).toHaveBeenCalledWith("mb", "2026-03-09T21:15:00Z");
    await waitFor(() => expect(screen.queryByText("1 e-mail could not be read in")).toBeNull());
  });

  it("says a new e-mail that was not taken in, and a person decides what it is", async () => {
    const box = { id: "mb", email: "a@invented.test", connection_state: "active", import_job: null, not_taken: [{ id: "m1", subject: "An invented paper", received_at: "2026-03-09T21:15:00Z" }, { id: "m2", subject: null, received_at: null }] };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [box] } });
    api.notTaken.mockResolvedValue({ ok: true, data: { items: [{ ...box, not_taken: [box.not_taken[1]] }] } });
    render(<TechnicalQueriesView />);
    expect(await screen.findByText("2 e-mails not taken in: is it a question?")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Read it in" })[0]!);
    expect(api.notTaken).toHaveBeenCalledWith("mb", "m1", true);
    expect(await screen.findByText("1 e-mail not taken in: is it a question?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "No question" }));
    expect(api.notTaken).toHaveBeenLastCalledWith("mb", "m2", false);
  });

  it("names the e-mails to look at in one folded line, so the list of questions stays in sight", async () => {
    const box = { id: "mb", email: "a@invented.test", connection_state: "active", import_job: null, given_up: ["2026-03-09T21:15:00Z"], not_taken: [{ id: "m1", subject: "An invented paper", received_at: null }, { id: "m2", subject: null, received_at: null }] };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [box] } });
    render(<TechnicalQueriesView />);
    expect(await screen.findByText("3 e-mails are not in this list: a new question may be among them")).toBeInTheDocument();
    expect(screen.getByText("1 could not be read in, 2 not taken in: look at them")).toBeInTheDocument();
    expect(screen.getByTestId("mails-to-look-at")).not.toHaveAttribute("open");
    expect(within(screen.getByTestId("mails-to-look-at")).getAllByText(/^[12] e-mails? /)).toHaveLength(2);
  });

  it("finds a question by its number, however it is written, and by words of its subject", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    const find = (words: string) => fireEvent.change(screen.getByLabelText("Find a question"), { target: { value: words } });
    for (const typed of ["CFC-7", "cfc 7", "cfc7", "yday", "INVENTED yday", "invnted yday"]) { find(typed); expect(names()).toEqual(["yday"]); }
    find("");
    expect(rowsShown()).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "TQ 2" }));
    find("cfc 7");
    expect(rowsShown()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Show the 1 found among all questions" }));
    expect(names()).toEqual(["yday"]);
  });

  it("TQ or CFC goes together with a chip, and the numbers follow it", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    fireEvent.click(screen.getByRole("button", { name: "TQ 2" }));
    openFilters();
    fireEvent.click(screen.getByRole("button", { name: "Last 7 Days 1" }));
    expect(names()).toEqual(["week"]);
  });

  it("by number there are no day headings", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    fireEvent.click(screen.getByRole("button", { name: "Sort by number" }));
    expect(names()).toEqual(["yday", "due", "again", "old", "week"]);
    expect(screen.queryAllByTestId("day-heading")).toHaveLength(0);
  });

  it("a doubtful deadline says so and why; a person confirms it on the row", async () => {
    render(<TechnicalQueriesView />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    expect(within(rowsShown()[2]).getByTestId("row-deadline").textContent).toBe("3 Apr 2026 Please confirm");
    fireEvent.click(screen.getByRole("button", { name: "Please confirm" }));
    expect(screen.getByText(/day and the month could be the other way round/)).toBeInTheDocument();
    const box = screen.getByLabelText("Response deadline", { selector: "input" });
    expect(box).toHaveValue("2026-04-03");
    fireEvent.change(box, { target: { value: "2026-03-04" } });
    expect(screen.getByText("4 Mar 2026", { selector: ".kit-hint" })).toBeInTheDocument(); // said in words: the box writes day and month the browser's own way
    api.setDeadline.mockResolvedValue({ ok: true, data: { ...rows[4], inbox: { ...rows[4].inbox!, deadline: "2026-03-04", deadline_state: "confirmed", deadline_note: null, days_left: -6 } } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm this date" }));
    await waitFor(() => expect(within(rowsShown()[0]).getByTestId("row-days").textContent).toBe("6 days overdue"));
    expect(api.setDeadline).toHaveBeenCalledWith("again", "2026-03-04");
    expect(screen.queryByRole("button", { name: "Please confirm" })).toBeNull();
    expect(api.get).not.toHaveBeenCalled(); // confirming does not open the query
  });

  it("a refused date stays open and says why", async () => {
    api.setDeadline.mockResolvedValue({ ok: false, error: { message: "Sign in to change this." } });
    render(<TechnicalQueriesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Please confirm" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm this date" }));
    expect(await screen.findByText("Sign in to change this.")).toHaveAttribute("role", "alert");
  });

  it("a press on a row opens it beside the inbox, tells the address, and the way back closes it", async () => {
    const onShow = vi.fn();
    render(<TechnicalQueriesView onShow={onShow} />);
    await waitFor(() => expect(rowsShown()).toHaveLength(5));
    fireEvent.click(within(rowsShown()[0]).getByTestId("status-chip"));
    expect((await screen.findByTestId("query-deadline")).textContent).toContain("8 Mar 2026 (read from the form) · 2 days overdue");
    expect(screen.getByTestId("query-status").textContent).toBe("Approved. Next: prepare the email and send it.");
    expect(onShow).toHaveBeenLastCalledWith("yday");
    fireEvent.click(screen.getByTestId("back-to-list"));
    expect(screen.queryByTestId("query-deadline")).toBeNull();
    expect(rowsShown()).toHaveLength(5);
  });

  it("follows the address: the browser's Back shows the inbox again", async () => {
    const { rerender } = render(<TechnicalQueriesView queryId="due" />);
    await screen.findByTestId("query-deadline");
    rerender(<TechnicalQueriesView queryId={undefined} />);
    await waitFor(() => expect(screen.queryByTestId("query-deadline")).toBeNull());
    rerender(<TechnicalQueriesView queryId="yday" />);
    expect((await screen.findByTestId("query-deadline")).textContent).toContain("8 Mar 2026");
  });
});

describe("a reply on record and a record made to try the app (24 Dec 2026)", () => {
  it("the first has a filter of its own and is said with its source; the second is in no figure", () => {
    const replied = { state: "replied" as const, replied_on: "2026-12-04", held: false, source: "invented log of 4 Dec" };
    const rows = [
      query("a", "TQ", "1", "awaiting_review", { status: "Reply on record", days_left: null, on_record: replied }),
      query("b", "TQ", "2", "awaiting_review", { status: "Awaiting approval", days_left: -3, test: true }),
    ];
    expect(rows.map((r) => (["record", "waiting", "overdue"] as const).map((v) => quickMatch(v, r, "2026-12-24")))).toEqual([[true, false, false], [false, false, false]]);
    expect(countLine(rows)).toMatchObject({ total: 1, tests: 1, parts: [{ view: "record", n: 1 }] });
    expect(recordWords(replied)).toBe("Replied 4 Dec 2026, by the invented log of 4 Dec. The app does not hold the reply");
  });
});

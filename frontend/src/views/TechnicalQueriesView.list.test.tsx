/**
 * The query list page, tidied (owner, 27 Nov 2026: the same pattern as a tidy product list): the mailbox in one chip with its details one
 * click away, a count line that is also a filter, one toolbar, and each query in one or two lines with short chips. Invented values only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { mostCommon } from "./TechnicalQueriesList";
import { NEW_LOOK } from "../look";
import { agoWords, countLine, mailboxChip, partSays, problemChips, queryTag, quickMatch, replyChip, statusChip } from "./technicalQueryQuestion";

const base = { contractor_name: null, department: null, assignee_user_id: null, priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null, can_review: true, messages: [], evidence: [] };
const rows = [
  { ...base, id: "q1", subject: "S1", ref_type: "CFC", ref_number: "7", discipline_code: "PRO", title_short: "Invented coating question", status: "awaiting_review", needs_person: 0 },
  { ...base, id: "q2", subject: "S2", ref_type: "TQ", ref_number: "00012", discipline_code: "PIP", title_short: "Invented valve question", status: "drafting", needs_person: 0, contractor_name: "Invented Builders", assignee_user_id: "u2", due_at: "2026-12-03T00:00:00Z" },
  { ...base, id: "q3", subject: "Please advise", ref_type: null, ref_number: null, discipline_code: null, title_short: null, status: "drafting", needs_person: 1 },
];
const ago = (min: number) => new Date(Date.now() - min * 60000).toISOString();
const mailbox = { id: "mb1", email: "queries@example.com", connection_state: "active", label_id: "L1", last_checked_at: ago(4),
  import_job: { id: "j1", kind: "import", state: "done", total: 77, done: 77, imported: 33, failed: 0, failures: [], error: null } };

const api = vi.hoisted(() => ({
  saveQuestion: vi.fn(), classifyEvidence: vi.fn(), decide: vi.fn(), list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(),
  assignees: vi.fn(), routingRules: vi.fn(), generateDraft: vi.fn(), createByHand: vi.fn(), completeGmail: vi.fn(), fileIntoLibrary: vi.fn(),
  gmailLabels: vi.fn(), activateGmailLabel: vi.fn(), checkNow: vi.fn(), importAgain: vi.fn(), prepareAllPlan: vi.fn(), reopenOffers: vi.fn(), prepareAllStart: vi.fn(),
}));
const cls = vi.hoisted(() => ({ ofDocument: vi.fn(), confirm: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: cls }));

describe("the query list page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.list.mockResolvedValue({ ok: true, data: { items: rows } });
    api.get.mockResolvedValue({ ok: true, data: rows[0] });
    api.metrics.mockResolvedValue({ ok: true, data: { total: 3 } });
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [mailbox] } });
    api.assignees.mockResolvedValue({ ok: true, data: { items: [{ id: "u2", display_name: "Invented Engineer" }] } });
    api.routingRules.mockResolvedValue({ ok: true, data: { items: [] } });
  });

  it("shows the mailbox as one small chip; the address, the counts and the import buttons only after a click", async () => {
    render(<TechnicalQueriesView />);
    const chip = await screen.findByTestId("mailbox-chip");
    // the kit's chip: the word in its fixed colour, the detail beside it (owner, 27 Nov 2026 03:30)
    expect(within(chip).getByText("Mailbox connected").getAttribute("data-word")).toBe("Mailbox connected");
    expect(within(chip).getByText("checked 4 min ago")).toBeTruthy();
    expect(screen.queryByText("queries@example.com", { exact: false })).toBeNull();
    expect(screen.queryByText("Check now")).toBeNull();
    expect(screen.queryByText(/77 messages/)).toBeNull();
    fireEvent.click(chip);
    const panel = screen.getByTestId("mailbox-panel");
    expect(panel.textContent).toContain("queries@example.com");
    expect(within(panel).getByText("Check now")).toBeTruthy();
    expect(within(panel).getByText("Import the label again")).toBeTruthy();
  });

  it("has a count line that is also a filter, with only the states that exist now", async () => {
    render(<TechnicalQueriesView />);
    const line = await screen.findByTestId("count-line");
    // the status parts add up to the total; the one needing a person is said "of them", never added (owner's live walk, 27 Nov 2026)
    // owner's words, 27 Nov 2026; the new look says there which state carries no label (2 of 3 is a clear majority)
    expect(line.textContent).toBe(`3 queries: 1 waiting for approval, 2 in progress${NEW_LOOK ? " (no label)" : ""}. 1 of them needs a query number`);
    fireEvent.click(within(line).getByRole("button", { name: "1 waiting for approval" }));
    const list = screen.getByLabelText("Technical query list");
    expect(within(list).getAllByRole("button").length).toBe(1);
    expect(within(list).getByText("Invented coating question")).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("count-line")).getByRole("button", { name: "show all" }));
    expect(within(list).getAllByRole("button").length).toBe(3);
  });

  it("the contractor setup hint is for an administrator only; a manager reads the list without it, and the subjects read as words", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...rows[2], subject: "PRO_GEN_ Hot Oil Pump_Datasheet", title_short: null }] } });
    render(<TechnicalQueriesView />);
    await screen.findByText("PRO GEN Hot Oil Pump Datasheet");
    expect(screen.queryByTestId("no-contractor-note")).toBeNull();
    expect(screen.queryByText(/no label/)).toBeNull();
  });

  it("puts New query, Filters and More in one toolbar, with finding the sources for all inside More", async () => {
    render(<TechnicalQueriesView />);
    const bar = await screen.findByRole("toolbar", { name: "Query actions" });
    await waitFor(() => expect(within(bar).getByTestId("more-menu")).toBeTruthy());
    expect(within(bar).getAllByRole("button").filter((b) => !b.closest('[data-testid="more-menu"]')).map((b) => b.textContent)).toEqual(["New query", "Filters"]);
    const more = within(bar).getByTestId("more-menu");
    expect(within(more).getByText("More")).toBeTruthy();
    expect(within(more).getByText("Find the sources for every query not prepared yet")).toBeTruthy();
    expect(within(more).getByText(/Rules for who it goes to/)).toBeTruthy();
  });

  it("shows only the TQs or only the CFCs with one press, and the whole list again", async () => {
    render(<TechnicalQueriesView />);
    const kinds = await screen.findByRole("group", { name: "Show TQs or CFCs" });
    const list = screen.getByLabelText("Technical query list");
    fireEvent.click(within(kinds).getByRole("button", { name: "CFC 1" }));
    expect(within(list).getAllByTestId("query-tag").map((t) => t.textContent)).toEqual(["CFC-00007"]);
    fireEvent.click(within(kinds).getByRole("button", { name: "All 3" }));
    expect(within(list).getAllByRole("button").length).toBe(3);
  });

  it("marks a reply of the older AI and a query without a reply, and nothing on the others", () => {
    expect(replyChip({ status: "awaiting_review", reply_by: "local" })).toBe("Old reply");
    expect(replyChip({ status: "drafting", reply_by: null })).toBe("No reply yet");
    for (const q of [{ status: "awaiting_review", reply_by: "claude" }, { status: "awaiting_review", reply_by: "person" }, { status: "approved", reply_by: "local" }, { status: "drafting" }]) expect(replyChip(q)).toBeNull();
  });

  it("gives each query one or two lines: tag, discipline, short title, a status chip, who has it, the due date and short problem chips", async () => {
    render(<TechnicalQueriesView isAdmin />);
    const list = screen.getByLabelText("Technical query list");
    await waitFor(() => expect(within(list).getAllByRole("button").length).toBe(3));
    const [first, second, third] = within(list).getAllByRole("button");
    expect(within(first).getByTestId("query-tag").textContent).toBe("CFC-00007"); // one number style in one list (owner, 23 Dec 2026)
    expect(within(first).getByTestId("status-chip").textContent).toBe("Waiting for approval");
    expect(within(second).getByTestId("query-tag").textContent).toBe("TQ-00012"); // the number as written (review of #1938)
    expect(second.textContent).toContain("Invented Builders · Invented Engineer");
    expect(second.textContent).toContain("due 3 Dec 2026");
    expect(within(second).queryAllByTestId("problem-chip")).toEqual([]);
    expect(within(third).queryByTestId("query-tag")).toBeNull();
    // said once, never on each row: "No contractor" in the notice above (H's audit (d)), "No query number" in the count line
    // (owner's written order, 27 Nov 2026 10:59); the opened query still says both in full (see "says a row's problems in full")
    expect(within(third).queryAllByTestId("problem-chip")).toEqual([]);
    expect(screen.getByTestId("no-contractor-note").textContent).toContain("Rules for who it goes to");
    expect(screen.getByTestId("count-line").textContent).toContain("1 of them needs a query number");
    for (const row of [first, second, third]) expect(row.textContent).not.toMatch(/_|awaiting_review|drafting/);
  });

  it("clicking 'approved' lists only rows chipped Approved", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...rows[0], status: "approved" }, { ...rows[1], status: "sent" }] } });
    render(<TechnicalQueriesView />);
    const line = await screen.findByTestId("count-line");
    expect(line.textContent).toBe("2 queries: 1 approved, 1 sent");
    fireEvent.click(within(line).getByRole("button", { name: "1 approved" }));
    expect(within(screen.getByLabelText("Technical query list")).getAllByTestId("status-chip").map((c) => c.textContent)).toEqual(["Approved"]);
  });

  it("says a row's problems in full inside the query too", async () => {
    api.get.mockResolvedValue({ ok: true, data: rows[2] });
    api.list.mockResolvedValue({ ok: true, data: { items: [rows[2], rows[1]] } }); // another query HAS a contractor
    render(<TechnicalQueriesView />);
    const problems = await screen.findAllByTestId("query-problem");
    expect(problems.map((p) => p.textContent)).toEqual([
      "No query number. Check which query this is. The subject has no full TQ, CFC or IQ number.",
      "No contractor. Under More, \u201cRules for who it goes to\u201d, add this contractor's code once. Every query with this code then gets it.",
    ]);
  });

  it("does not repeat 'No contractor' inside the query when the list's notice already says none has one (Part 3 picture review)", async () => {
    api.get.mockResolvedValue({ ok: true, data: rows[2] });
    api.list.mockResolvedValue({ ok: true, data: { items: [rows[2]] } });
    render(<TechnicalQueriesView isAdmin />);
    const problems = await screen.findAllByTestId("query-problem");
    expect(problems.map((p) => p.textContent)).toEqual([
      "No query number. Check which query this is. The subject has no full TQ, CFC or IQ number.",
    ]);
    expect(screen.getByTestId("no-contractor-note")).toBeTruthy(); // said once, by the list
  });

  it("puts the count line's filter in the address and reads it back (F's walk, 27 Nov 2026)", async () => {
    window.history.replaceState(null, "", "/technicalQueries?show=person");
    render(<TechnicalQueriesView />);
    const list = screen.getByLabelText("Technical query list");
    await waitFor(() => expect(within(list).getAllByRole("button").length).toBe(1)); // read back: only the one needing a person
    fireEvent.click(within(await screen.findByTestId("count-line")).getByRole("button", { name: "show all" }));
    expect(window.location.search).toBe("");
    fireEvent.click(within(screen.getByTestId("count-line")).getByRole("button", { name: "1 waiting for approval" }));
    expect(window.location.search).toBe("?show=waiting");
    window.history.replaceState(null, "", "/");
  });

  it("opens the first match when the open query is not among a filter's matches (F's walk, 27 Nov 2026)", async () => {
    api.get.mockImplementation((id: string) => Promise.resolve({ ok: true, data: rows.find((r) => r.id === id) }));
    render(<TechnicalQueriesView />);
    expect(await screen.findByText("CFC-00007: Invented coating question", { selector: "h2" })).toBeTruthy(); // the first query opens on arrival
    fireEvent.click(within(await screen.findByTestId("count-line")).getByRole("button", { name: "1 of them needs a query number" }));
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith("q3"));
    expect(await screen.findByText("Please advise", { selector: "h2" })).toBeTruthy();
  });

  it("says 'nobody is assigned' once above the list when no query has anyone, not on every row", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: rows.map((r) => ({ ...r, assignee_user_id: null })) } });
    render(<TechnicalQueriesView />);
    expect((await screen.findByTestId("nobody-assigned-note")).textContent).toBe("Nobody is assigned to any of these 3 queries yet.");
    const list = screen.getByLabelText("Technical query list");
    expect(within(list).queryByText(/Nobody assigned/)).toBeNull();
  });

  it("says a stopped mailbox in red on the chip", async () => {
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [{ ...mailbox, connection_state: "error", status_note: "Gmail could not be read." }] } });
    render(<TechnicalQueriesView />);
    expect((await screen.findByTestId("mailbox-chip")).textContent).toBe("Mailbox problem");
  });
});

describe("the list page's words", () => {
  it("tags a query by its short number", () => {
    expect(queryTag({ ref_type: "TQ", ref_number: "00012" })).toBe("TQ-00012"); // kept as written: CFC-7 and CFC-007 are not one query
    expect(queryTag({ ref_type: "CFC", ref_number: "7" })).toBe("CFC-7");
    expect(queryTag({ ref_type: null, ref_number: null })).toBeNull();
    // the server's number wins, so screen and letter agree (stored number "78", subject "00078"; an IQ letter kept)
    expect(queryTag({ ref_type: "TQ", ref_number: "78", ref_display: "PRJ-CTR-CMP-TQ-00078" })).toBe("TQ-00078");
    expect(queryTag({ ref_type: "IQ", ref_number: "5", ref_display: "PRJ-CTR-CMP-IQ-A-0005" })).toBe("IQ-A-0005");
    expect(queryTag({ ref_type: "TQ", ref_number: "12", ref_display: null })).toBe("TQ-12");
  });
  it("puts every status in one of a few plain chips", () => {
    expect(statusChip("awaiting_review").words).toBe("Waiting for approval");
    for (const s of ["received", "triage", "drafting", "changes_requested", "some_new_state"]) expect(statusChip(s).words).toBe("In progress");
    expect(statusChip("approved").words).toBe("Approved");
    expect(statusChip("resolved").words).toBe("Closed");
  });
  it("says the problems short, the sentence kept for hover", () => {
    expect(problemChips({ needs_person: 0, ref_type: "TQ", contractor_name: "X" })).toEqual([]);
    expect(problemChips({ needs_person: 1, ref_type: "TQ", contractor_name: "X" }).map((p) => p.words)).toEqual(["No query number"]);
  });
  it("says how long ago the mailbox was checked", () => {
    const now = Date.parse("2026-11-27T10:00:00Z");
    expect(agoWords("2026-11-27T09:56:00Z", now)).toBe("4 min ago");
    expect(agoWords("2026-11-27T07:00:00Z", now)).toBe("3 h ago");
    expect(agoWords("2026-11-27T09:59:50Z", now)).toBe("just now");
    expect(agoWords(null, now)).toBeNull();
  });
  it("chooses the mailbox chip by its state", () => {
    expect(mailboxChip([], true)?.words).toBe("No mailbox connected");
    expect(mailboxChip([], false)).toBeNull();
    expect(mailboxChip([{ connection_state: "pending" }], true)?.words).toBe("Mailbox needs a label");
    expect(mailboxChip([{ connection_state: "active", import_job: { state: "running", kind: "import", done: 12, total: 77 } }], true)?.words).toBe("Mailbox: importing, 12 of 77 read");
    expect(mailboxChip([{ connection_state: "active", import_job: { state: "failed", kind: "import", done: 1, total: 77, error: "x" } }], true)?.tone).toBe("problem");
    // a connected mailbox whose checks have been failing for days is a problem, not "connected" (walk of 6 Dec 2026)
    const now = Date.parse("2026-01-10T12:00:00Z");
    const stale = mailboxChip([{ connection_state: "active", last_checked_at: "2026-01-07T09:00:00Z" }], true, now);
    expect(stale?.tone).toBe("problem");
    expect(stale?.words).toBe("Mailbox problem · last checked on 7 Jan");
    // a withdrawn Google grant is a real problem (live walk of 16 Dec 2026): the chip says so
    expect(mailboxChip([{ connection_state: "revoked" }], true)?.tone).toBe("problem");
    const fresh = mailboxChip([{ connection_state: "active", last_checked_at: "2026-01-10T11:00:00Z" }], true, now);
    expect(fresh).toEqual({ words: "Mailbox connected · checked 1 h ago", tone: "ok" });
  });
  it("puts each row in the bucket whose word its chip says, never 'approved' for a sent one (review of #1938)", () => {
    const rows = ["approved", "send_pending", "sent", "awaiting_confirmation", "resolved", "duplicate", "cancelled", "drafting"].map((status) => ({ status, ref_type: "TQ" }));
    expect(countLine(rows).parts.map((p) => `${p.n} ${p.words}`)).toEqual(["1 in progress", "2 approved", "2 sent", "3 closed"]);
    for (const view of ["waiting", "progress", "approved", "sent", "closed"] as const) {
      const words = rows.filter((r) => quickMatch(view, r)).map((r) => statusChip(r.status).words);
      expect(new Set(words).size).toBeLessThanOrEqual(view === "closed" ? 3 : 1);
    }
    expect(rows.filter((r) => quickMatch("approved", r)).map((r) => statusChip(r.status).words)).toEqual(["Approved", "Approved"]);
  });
  it("adds up: every status lands in exactly one part, and the parts sum to the total (owner's live walk, 27 Nov 2026)", () => {
    const statuses = ["received", "triage", "drafting", "awaiting_review", "changes_requested", "approved", "send_pending", "sent", "awaiting_confirmation", "resolved", "duplicate", "cancelled", "failed", "some_new_state"];
    const rows = statuses.flatMap((status) => [{ status, ref_type: "TQ", needs_person: 0 }, { status, ref_type: null, needs_person: 1 }]);
    const line = countLine(rows);
    expect(line.parts.reduce((sum, p) => sum + p.n, 0)).toBe(line.total);
    for (const r of rows) expect(line.parts.filter((p) => quickMatch(p.view, r)).length).toBe(1);
    expect(line.ofThem).toEqual({ view: "person", n: statuses.length, words: "need a query number" });
  });
  it("puts a drafting row that waits on a person in its own bucket, and only a drafting one (the chip and the count agree)", () => {
    expect(statusChip("drafting", true)).toEqual({ words: "Needs a person", tone: "wait" });
    expect(statusChip("drafting", false).words).toBe("In progress");
    expect(statusChip("drafting").words).toBe("In progress"); // an older server that sends no flag: as before
    for (const s of ["received", "triage", "awaiting_review", "changes_requested", "approved", "sent", "resolved", "failed"]) expect(statusChip(s, true)).toEqual(statusChip(s));
    const rows = [
      { status: "drafting", ref_type: "TQ", waiting_on_person: true }, { status: "drafting", ref_type: "TQ", waiting_on_person: false },
      { status: "awaiting_review", ref_type: "TQ", waiting_on_person: true }, { status: "drafting", ref_type: null, needs_person: 1, waiting_on_person: true },
    ];
    const line = countLine(rows);
    expect(line.parts.map((p) => `${p.n} ${p.words}`)).toEqual(["1 waiting for approval", "2 need a person", "1 in progress"]);
    expect(countLine(rows.slice(0, 2)).parts.map((p) => `${p.n} ${p.words}`)).toEqual(["1 needs a person", "1 in progress"]);
    expect(line.parts.reduce((sum, p) => sum + p.n, 0)).toBe(line.total);
    for (const r of rows) {
      const parts = line.parts.filter((p) => quickMatch(p.view, r));
      expect(parts).toHaveLength(1);
      expect(partSays(parts[0].view, statusChip(r.status, r.waiting_on_person).words)).toBe(true);
    }
    expect(partSays("person", "Needs a person")).toBe(false); // "need a query number" is a problem said apart, not a status bucket
  });
  it("counts only the states that exist", () => {
    expect(countLine([]).parts).toEqual([]);
    expect(countLine([{ status: "approved", ref_type: "TQ" }]).parts.map((p) => `${p.n} ${p.words}`)).toEqual(["1 approved"]);
    expect(quickMatch("person", { status: "drafting", needs_person: 0, ref_type: null })).toBe(true);
  });
});

describe("easy to read (owner, 27 Nov 2026 12:32: 'hard to read, too much text')", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // the page remembers a chosen quick view: start each of these with the whole list
    try { localStorage.clear(); sessionStorage.clear(); } catch { /* storage may be absent */ }
    window.history.replaceState({}, "", "/");
    api.get.mockResolvedValue({ ok: true, data: rows[0] });
    api.metrics.mockResolvedValue({ ok: true, data: { total: 3 } });
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [] } });
    api.assignees.mockResolvedValue({ ok: true, data: { items: [] } });
    api.routingRules.mockResolvedValue({ ok: true, data: { items: [] } });
  });

  it("mixed states: a row shows its state only when it differs from most rows, and the count sentence says which state has no label", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: rows } }); // 1 waiting for approval, 2 in progress
    render(<TechnicalQueriesView />);
    await screen.findByTestId("count-line");
    const chips = screen.getAllByTestId("status-chip").map((c) => c.textContent);
    if (NEW_LOOK) {
      expect(chips).toEqual(["Waiting for approval"]);
      // said in the count sentence, not as a note over the list (F's gate on #1987)
      expect(screen.getByTestId("count-line").textContent).toContain("2 in progress (no label)");
      expect(screen.getAllByTestId("no-label-part")).toHaveLength(1);
    } else {
      expect(chips).toHaveLength(3); // the classic look keeps a chip on every row
    }
  });

  it("a drafting query the server marks as waiting on a person says 'Needs a person', on its chip and in the count line", async () => {
    // q2 and q3 are stored as drafting; nothing runs for them and their reply is there, so the server marks them (TQ-90012 style rows)
    api.list.mockResolvedValue({ ok: true, data: { items: rows.map((r) => ({ ...r, waiting_on_person: r.status === "drafting" })) } });
    render(<TechnicalQueriesView />);
    const line = await screen.findByTestId("count-line");
    expect(line.textContent).toBe(`3 queries: 1 waiting for approval, 2 need a person${NEW_LOOK ? " (no label)" : ""}. 1 of them needs a query number`);
    expect(line.textContent).not.toContain("in progress");
    const chips = screen.getAllByTestId("status-chip").map((c) => c.textContent);
    expect(chips).toEqual(NEW_LOOK ? ["Waiting for approval"] : ["Waiting for approval", "Needs a person", "Needs a person"]);
    fireEvent.click(within(line).getByRole("button", { name: "2 need a person" }));
    expect(within(screen.getByLabelText("Technical query list")).getAllByRole("button").length).toBe(2);
  });

  it("one shared state: no row repeats it (the count line says it once), and no extra line", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: rows.map((r) => ({ ...r, status: "awaiting_review" })) } });
    render(<TechnicalQueriesView />);
    expect((await screen.findByTestId("count-line")).textContent).toContain("3 waiting for approval");
    if (NEW_LOOK) {
      expect(screen.queryAllByTestId("status-chip")).toHaveLength(0);
      expect(screen.queryByTestId("no-label-part")).toBeNull();
    } else {
      expect(screen.getAllByTestId("status-chip")).toHaveLength(3);
    }
  });

  it("a long title may take two lines before it is cut, and keeps its full text in the title", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: rows } });
    render(<TechnicalQueriesView />);
    const title = await screen.findByText("Invented coating question");
    expect(title.className).toBe(NEW_LOOK ? "kit-two-lines" : "kit-one-line");
    expect(title.getAttribute("title")).toBe("Invented coating question");
  });

  it("mostCommon: the word most share; the first met wins a tie", () => {
    expect(mostCommon(["a", "b", "b"])).toBe("b");
    expect(mostCommon(["a", "b"])).toBe("a");
    expect(mostCommon([])).toBeNull();
  });
  it("a near half/half split keeps every chip: only a clear majority loses its label", async () => {
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...rows[0], status: "approved" }, { ...rows[1], status: "sent" }] } });
    render(<TechnicalQueriesView />);
    expect((await screen.findByTestId("count-line")).textContent).toBe("2 queries: 1 approved, 1 sent");
    expect(within(screen.getByLabelText("Technical query list")).getAllByTestId("status-chip")).toHaveLength(2);
  });
});


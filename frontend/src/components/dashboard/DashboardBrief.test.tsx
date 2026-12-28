/** The Dashboard's first screen (owner, 24 Dec 2026): what is late or waiting comes first and in that order, each figure is the server's,
 *  and a figure that did not come is named, never shown as 0. Invented queries, papers and numbers only. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setToken } from "../../api/client";
import { forgetLast } from "./lastFigures";

import type { BriefQuery, DashboardBrief as Brief } from "../../api/dashboardBrief";
import { DashboardBrief } from "./DashboardBrief";
import { addedTitle, dueTitle, headline, missingFigures, missingNote, missingTitle, needs, readingNote, readingTitle, shortTag, systemFindings, weeksTitle, type Figures } from "./needsYou";

const q = (id: string, days: number | null, status = "In progress"): BriefQuery => ({
  id, ref: `INV-ACME-TQ-00${id}`, kind: "TQ", subject: `INV-ACME-TQ-00${id} invented lining`, title_short: null, about: null, deadline: null, days_left: days, status, next_action: "",
});
const READY = "Awaiting approval";

function brief(over: { late?: BriefQuery[]; waiting?: BriefQuery[]; shared?: number; role?: number } = {}): Brief {
  const { late = [], waiting = [], shared = 0, role = 0 } = over;
  return {
    as_of: "2026-03-10T09:00:00Z", today: "2026-03-10",
    queries: {
      open: 5, dated: 4, undated: 1, due_later: 0, weeks: [{ from: "2026-03-01", received: 3, approved: 1 }, { from: "2026-03-08", received: 2, approved: 0 }], late: { count: late.length, rows: late },
      waiting: { count: waiting.length, by_kind: { TQ: waiting.length }, rows: waiting },
      due: [{ day: "2026-03-10", queries: [] }, { day: "2026-03-11", queries: [q("7", 1), q("8", 1)] }],
    },
    documents: {
      total: 10, ready: 8, reading: 1, not_searchable: 1, boundary: "Invented boundary.",
      kinds: [{ id: "contract", label: "Contract", total: 10, ready: 8, reading: 1, not_searchable: 1 }],
      added: [{ day: "2026-03-09", count: 0 }, { day: "2026-03-10", count: 3 }],
      needs: [{ id: "role", count: role, of: 10, numbers: null }, { id: "same_number", count: shared * 2, of: 9, numbers: shared }],
      same_number: shared ? [{ document_id: "d1", number: "INV-1", title: "Invented plan", files: 2 }] : [],
    },
    changes: [{ at: "2026-03-10T08:00:00Z", what: "reply_written", count: null, ref: "INV-ACME-TQ-009", query_id: "9" }],
  };
}
const idle = { ...brief(), queries: { ...brief().queries!, open: 0, dated: 0, undated: 0 } };
const NO_REVIEWS = { reviews_awaiting_decision: 0, recent: [] } as never;
const NOTHING_LATE = { deliverables_total: 9, alerts: [] } as never;
const figures = (b: Brief | null | undefined, over: Partial<Figures> = {}): Figures => ({ brief: b, reviews: NO_REVIEWS, missing: [], delivery: NOTHING_LATE, ...over });

describe("the list of what needs a person", () => {
  it("puts late queries first, then replies waiting, then the papers, and leaves out what is at 0", () => {
    const f = figures(brief({ late: [q("1", -3), q("2", -1, READY)], waiting: [q("2", -1, READY)], shared: 4, role: 2 }));
    const list = needs(f);
    expect(list.map((x) => [x.id, x.count])).toEqual([["late", 2], ["waiting", 1], ["same_number", 4], ["role", 2]]);
    expect(headline(f, list)).toBe("2 contractor questions are late and 1 written reply waits for an engineer to check it");
    expect(list[0].title).toBe("1 of them has a written reply for an engineer to check");
    expect(list[0].why).toContain("Start with TQ-002: only an engineer\u2019s check is left.");
    expect(list[0].decide).toBe("Which engineer checks the replies today?");
    expect(list[0].action?.to).toEqual({ view: "technicalQueries", search: "?show=overdue" });
  });

  it("never says which file of a shared number governs", () => {
    const shared = needs(figures(brief({ shared: 1 })))[0];
    expect(shared.title).toBe("The app does not guess which file governs");
    expect(shared.rows[0].open).toEqual({ view: "documents", search: "?needs=same_number&open=d1" });
  });

  it("says a figure is missing, and never that nothing needs you while one is", () => {
    const f = figures(brief(), { delivery: null });
    expect(missingFigures(f)).toEqual(["deliverables"]);
    expect(headline(f, needs(f))).not.toBe("Nothing needs you right now");
    expect(headline(figures(null), [])).toBe("Today\u2019s figures could not be read");
    expect(headline(figures(idle), [])).toBe("Nothing needs you right now");
    expect(headline(figures(brief()), [])).toBe("5 contractor questions are open, none known to be late");
  });

  it("says nothing is late only when everything with a deadline was read", () => {
    const late = { deliverables_total: 9, alerts: [{ deliverable_id: "x", title: "Invented", days_overdue: 4 }] } as never;
    const say = (b: Brief, over: Partial<Figures> = {}) => { const f = figures(b, over); return headline(f, needs(f)); };
    const waiting = brief({ waiting: [q("2", 2, READY)] });
    expect(say(waiting, { delivery: late })).toBe("1 deliverable is late and 1 written reply waits for an engineer to check it");
    expect(say(waiting)).toBe("1 written reply waits for an engineer to check it"); // one open question has no deadline, so nobody can say none is late
    const dated = { ...waiting, queries: { ...waiting.queries!, undated: 0 } };
    expect(say(dated)).toBe("No known deadline has passed, and 1 written reply waits for an engineer to check it");
    expect(say(dated, { delivery: null })).toBe("1 written reply waits for an engineer to check it");
  });

  it("never says that nothing needs you while a figure is still on its way", () => {
    expect(headline(figures(idle, { missing: undefined }), [])).toBe("Reading today\u2019s figures");
  });

  it("an approved late reply is said to be approved, not missing", () => {
    expect(needs(figures(brief({ late: [q("1", -3, "Approved")] })))[0].title).toBe("It has an approved reply with no sending recorded");
  });

  it("the late rows stand worst first, and each reply that only waits for approval says so", () => {
    const [late] = needs(figures(brief({ late: [q("1", -9, "Approved"), q("2", -8), q("3", -7), q("4", -6), q("5", -5, READY)] })));
    expect(late.title).toBe("1 of them has a written reply for an engineer to check");
    expect(late.rows.map((r) => r.key)).toEqual(["1", "2", "3", "4"]);
    expect(late.foot).toBe("The 4 longest overdue of 5 are shown.");
    const [two] = needs(figures(brief({ late: [q("1", -9), q("2", -3, READY)] })));
    expect(two.rows.map((r) => r.note)).toEqual(["9 days overdue", "3 days overdue, reply ready"]);
  });

  it("claims no more than was read: a stopped reply, a reader with no papers", () => {
    const papers = figures(brief({ role: 5 }));
    expect(needs(papers).find((x) => x.id === "role")!.title).toBe("Say what each paper is for");
    expect(needs(figures(brief({ late: [q("1", -3, "Failed")] })))[0].title).toBe("It has stopped and needs a look");
    const none = { ...brief().documents, total: 0, ready: 0, reading: 0, not_searchable: 0 };
    expect([readingTitle(none), readingNote(none)]).toEqual(["There are no papers you can open yet", undefined]);
  });

  it("a standard that was asked for is still not held", () => {
    expect(missingTitle([], 0)).toBe("No missing standard is cited in the papers read so far");
    expect(missingTitle([], 2)).toBe("All 2 missing standards have been asked for");
    const gap = (identifier: string, cited: number) => ({ identifier, standard_family: "Invented", cited_by: Array.from({ length: cited }, (_, i) => `p${i}`), status: "MISSING" }) as never;
    const two = [gap("INV 1", 2), gap("INV 2", 2)];
    expect(missingTitle(two, 2)).toBe("2 cited standards are not in the library");
    expect(missingTitle(two, 3)).toBe("2 missing standards have not been asked for yet");
    expect(missingTitle([gap("INV 1", 2)], 2)).toBe("INV 1 is the one to ask for first"); // the other one may be cited more
    expect(missingNote(two, 3)).toContain("1 more is already asked for");
  });

  it("a deliverable due today is not late", () => {
    const alert = (days_overdue: number) => ({ deliverable_id: `x${days_overdue}`, wbs_code: "1", title: "Invented", due_date: "2026-03-10", days_overdue, escalation_level: 0, severity: "minor" as const });
    const delivery = { deliverables_total: 9, alerts: [alert(0), alert(4)] } as never;
    expect(needs(figures(brief(), { delivery })).map((x) => [x.id, x.count])).toEqual([["deliverables", 1]]);
  });

  it("shortens a number for its mark and says which way the pile goes", () => {
    const tag = (ref: string) => shortTag({ ...q("1", 1), ref });
    expect([tag("INV-ACME-CFC-00140"), tag("INV-ACME-TQ-009")]).toEqual(["CFC 140", "TQ 9"]);
    expect(weeksTitle([{ from: "2026-03-08", received: 2, approved: 3 }])).toBe("2 questions came in and 3 replies were approved");
  });

  it("words the findings from the figures", () => {
    expect(dueTitle(brief().queries!.due)).toBe("Wednesday 11 March is the busiest day: 2 replies are due");
    expect(dueTitle(Array.from({ length: 14 }, () => ({ day: "2026-03-10", queries: [] })))).toBe("No reply is due in the next 14 days");
    expect([[0, 3], [3, 0], [1, 2]].map((x) => addedTitle(x.map((count) => ({ count }))))).toEqual(["3 papers arrived today", "3 papers arrived yesterday", "3 papers arrived today and yesterday"]);
    expect(addedTitle([{ count: 5 }, { count: 0 }, { count: 0 }])).toBe("No paper arrived today or yesterday");
  });
});

describe("the page", () => {
  let answer: Brief | null = brief({ late: [q("1", -3)], waiting: [q("2", 2, READY)] });
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const path = String(input);
      const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
      if (path.includes("/dashboard/brief")) return answer ? json(answer) : json({ detail: { code: "x", message: "no" } }, 500);
      if (path.includes("/standards/missing")) return json([]);
      if (path.includes("/reviews/dashboard")) return json({ reviews_awaiting_decision: 0, reviews_running: 0, recent: [] });
      return json({ groups: [], total: 0 });
    });
  });
  afterEach(() => { forgetLast(); vi.restoreAllMocks(); });

  it("opens on the most urgent thing, shows another when chosen, and leads to its list", async () => {
    answer = brief({ late: [q("1", -3)], waiting: [q("2", 2, READY)] });
    const open = vi.fn();
    render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={open} />);
    expect(await screen.findByRole("heading", { level: 1, name: "1 contractor question is late and 1 written reply waits for an engineer to check it" })).toBeInTheDocument();
    const board = screen.getByRole("group", { name: "What needs a person, most urgent first" });
    fireEvent.click(within(board).getByRole("button", { name: /reply is written, for an engineer to check/ }));
    fireEvent.click(screen.getByRole("button", { name: "Read the replies" }));
    expect(open).toHaveBeenLastCalledWith({ view: "technicalQueries", search: "?show=waiting" });
    fireEvent.click(screen.getByRole("button", { name: "A new reply was written for TQ-009." }));
    expect(open).toHaveBeenLastCalledWith({ view: "technicalQueries", id: "9" });
  });

  it("draws every dated question on its day, says its subject when pointed at, opens it, and reads as a list", async () => {
    answer = brief({ late: [q("1", -3)] });
    const open = vi.fn();
    render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={open} />);
    const days = await screen.findByRole("list", { name: "Open questions by deadline" });
    const late = within(days).getByRole("button", { name: /3 days late, no reply ready yet/ });
    expect(within(days).getAllByRole("button")).toHaveLength(3); // one late, two due tomorrow
    fireEvent.pointerEnter(late);
    expect(screen.getByText(/3 days late, no reply ready yet/)).toBeInTheDocument();
    fireEvent.click(late);
    expect(open).toHaveBeenLastCalledWith({ view: "technicalQueries", id: "1" });
    fireEvent.click(screen.getByRole("button", { name: "Read as a list" }));
    expect(screen.getByText("Tomorrow")).toBeInTheDocument();
    expect(screen.getByTestId("weeks")).toHaveTextContent("5 questions came in and 1 reply was approved");
  });

  it("comes back with the last figures at once, and never with those of another sign-in", async () => {
    answer = brief({ late: [q("1", -3)] });
    const show = () => render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={() => undefined} />);
    const first = show();
    await screen.findByRole("list", { name: "Open questions by deadline" });
    first.unmount();
    const again = show();
    expect(screen.getByRole("list", { name: "Open questions by deadline" })).toBeInTheDocument(); // in the very first picture
    again.unmount();
    act(() => setToken("another"));
    const other = show();
    expect(screen.queryByRole("list", { name: "Open questions by deadline" })).toBeNull();
    // an answer asked for by the one who has gone is not kept for who comes next
    act(() => setToken(null));
    await screen.findByRole("list", { name: "Open questions by deadline" });
    other.unmount();
    show();
    expect(screen.queryByRole("list", { name: "Open questions by deadline" })).toBeNull();
  });

  it("shows nothing from memory once it can no longer be read", async () => {
    answer = brief({ late: [q("1", -3)] });
    const show = () => render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={() => undefined} />);
    const first = show();
    await screen.findByRole("list", { name: "Open questions by deadline" });
    first.unmount();
    answer = null;
    const refused = show();
    await waitFor(() => expect(screen.queryByRole("list", { name: "Open questions by deadline" })).toBeNull());
    refused.unmount();
    show();
    expect(screen.queryByRole("list", { name: "Open questions by deadline" })).toBeNull();
  });

  it("open questions without a deadline are never 'nothing', an approved reply is not called missing, and an older server draws no weeks", async () => {
    const b = brief();
    answer = { ...b, queries: { ...b.queries!, open: 12, dated: 0, undated: 12, due: [{ day: "2026-03-10", queries: [] }], weeks: undefined } };
    const show = () => render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={() => undefined} />);
    const first = show();
    expect(await screen.findByRole("heading", { level: 1, name: "12 contractor questions are open, none known to be late" })).toBeInTheDocument();
    expect(screen.getByTestId("due-days")).toHaveTextContent("12 open questions have no clear deadline");
    expect(screen.queryByTestId("weeks")).toBeNull();
    first.unmount();
    answer = brief({ late: [q("1", -3, "Approved")] });
    show();
    expect(await screen.findByRole("button", { name: /3 days late, reply approved, no sending recorded/ })).toBeInTheDocument();
  });

  it("the page is headed by the matter the server puts first, not by the first risk it finds itself", async () => {
    const b = brief({ late: [q("1", -3)] }), others = vi.mocked(globalThis.fetch).getMockImplementation()!; let broken = false;
    answer = { ...b, work: { kinds: [{ id: "TQ", label: "Technical queries", one: "technical query", many: "technical queries", sign: "other", total: 1, stages: { app: 1, engineer: 0, send: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0, soon: null, since: null, not_timed: 0, page: "technicalQueries", search: null, items: [] }], weeks: [] } } as unknown as Brief;
    const card = (title: string) => ({ title, text: `${title} matters.`, tone: "risk", proven: true, side: "delay", questions: [], papers: [] });
    const day = { allowed: true, state: "ready", made_at: b.as_of, headline: "H", against: null, decide: null, limits: null, dropped: 0, note: null, cards: [card("Yard"), card("Road")] };
    vi.mocked(globalThis.fetch).mockImplementation((input, init) => {
      const path = String(input), json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
      return path.includes("/assistant/today") ? json(day) : path.includes("/assistant/first") && !broken ? json({ of: "day", index: 1, title: "Road" }) : others(input, init);
    });
    render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={() => undefined} />);
    expect(await screen.findByRole("heading", { level: 1, name: /Decide first Road/ })).toBeInTheDocument();
    expect(screen.queryByText(/Which matter comes first could not be read/)).toBeNull();
    cleanup(); forgetLast(); broken = true;
    render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={() => undefined} />);
    broken = await screen.findByText(/Which matter comes first could not be read just now/) === null;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: /Decide first Road/ })).toBeInTheDocument();
  });

  it("shows every kind of contractor work, leads to each kind's own list, and names the papers only marked for review (owner, 24 Dec 2026)", async () => {
    const line = (id: string, label: string, page: string, over: object) => ({
      id, label, one: label, many: label, sign: "other", total: 1, stages: { app: 0, engineer: 1, send: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0, soon: null, since: null, not_timed: 0, page, search: null, items: [], ...over });
    const b = brief({ late: [q("1", -3)], waiting: [q("2", 2, READY)] });
    answer = { ...b, documents: { ...b.documents, kinds: [...b.documents.kinds, { id: "standard", label: "Standard", total: 6, ready: 6, reading: 0, not_searchable: 0 }], needs: [...b.documents.needs, { id: "for_review", count: 143, of: 200, numbers: null }] }, work: {
      kinds: [
        line("TQ", "Technical queries", "technicalQueries", { search: "?kind=TQ" }),
        line("submittal", "Submittals", "review", { items: [{ id: "run-1", name: "Invented pump sheet", text: null, days_left: null, stage: "engineer", document_id: "d1", reviewed_run: true, added: "2026-03-01", reviewed: "2026-03-02", signed: null, comments: 4 }] }),
        line("letter", "Letters", "documents", { stages: null, total: 14 }),
        line("transmittal", "Transmittals", "documents", { total: 0, stages: { app: 0, engineer: 0, send: 0, done: 0 } }),
      ],
      weeks: [{ from: "2026-03-01", counts: { submittal: 1 } }, { from: "2026-03-08", counts: { TQ: 1 } }],
    } } as unknown as Brief;
    const open = vi.fn(), titles = new Set<string>(), watch = new MutationObserver(() => document.querySelectorAll("h1").forEach((h) => titles.add(h.textContent!)));
    watch.observe(document.body, { childList: true, subtree: true, characterData: true });
    render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={open} />);
    const doors = await screen.findByRole("region", { name: "All contractor work and papers" });
    watch.disconnect();
    expect([...titles]).toEqual(["Reading today\u2019s figures", screen.getByRole("heading", { level: 1 }).textContent]); // one headline, never a first one and then another
    const list = within(doors).getAllByRole("list")[0]!;
    // the counts first, the drawn figures of the same work under them, in one part; the row of links leads there
    expect(within(doors).getByRole("heading", { name: "What changed yesterday and today" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "On this page" })).getAllByRole("button").map((b) => b.textContent)).toEqual(["What matters today", "Contractor work"]);
    fireEvent.click(within(list).getByRole("button", { name: /Technical queries/ }));
    expect(open).toHaveBeenLastCalledWith({ view: "technicalQueries", search: "?kind=TQ" });
    fireEvent.click(within(list).getByRole("button", { name: /Submittals/ }));
    expect(open).toHaveBeenLastCalledWith({ view: "review", search: "?of=submittal" }); // the row's own papers, not every review
    fireEvent.click(within(list).getByRole("button", { name: /Standards/ }));
    expect(open).toHaveBeenLastCalledWith({ view: "documents", search: "?kind=standard" });
    fireEvent.click(within(list).getByRole("button", { name: /All documents/ }));
    expect(open).toHaveBeenLastCalledWith({ view: "documents" });
    expect(within(list).getByText("in the app, answers not recorded")).toBeInTheDocument();
    expect(within(list).queryByRole("button", { name: /Transmittals/ })).toBeNull(); // nothing to open
    // the board of every step is kept, one press away
    fireEvent.click(within(doors).getByText("Show every step of every kind of work"));
    const board = within(doors).getByRole("region", { name: "Every step of every kind of work" });
    expect(within(board).getByText("14 kept, answers not recorded")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What changed yesterday and today" })).toBeInTheDocument();
    const days = screen.getByRole("list", { name: "Open questions by deadline" });
    expect(within(days).queryByRole("button", { name: /late/ })).toBeNull(); // what is late is said once, above
    fireEvent.click(screen.getByRole("button", { name: /143 library papers carry the mark/ }));
    expect(open).toHaveBeenLastCalledWith({ view: "documents", search: "?needs=for_review" });
    expect(screen.queryByText(/System details/)).toBeNull();
  });

  describe("the first opening: each part when its own answer is here", () => {
    const now = new Date().toISOString();
    const reading = { allowed: true, state: "ready", made_at: now, headline: "H", against: null, decide: null, limits: null, dropped: 0, note: null, cards: [{ title: "Road", text: "Road matters.", tone: "risk", proven: true, side: "delay", questions: [], papers: [] }] };
    const counted = () => { const b = brief({ late: [q("1", -3)] }); return { ...b, work: { kinds: [{ id: "TQ", label: "Technical queries", one: "technical query", many: "technical queries", sign: "other", total: 1, stages: { app: 1, engineer: 0, send: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0, soon: null, since: null, not_timed: 0, page: "technicalQueries", search: null, items: [] }], weeks: [] } }; };
    /** A server whose answers to the named paths never come until `let_go` is called. */
    function server(held: string) {
      const paths: string[] = [], others = vi.mocked(globalThis.fetch).getMockImplementation()!;
      let go: () => void = () => undefined;
      const later = new Promise<void>((r) => { go = r; });
      vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
        const path = String(input), json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
        paths.push(path);
        if (path.includes(held)) await later;
        return path.includes("/dashboard/brief") ? json(counted()) : path.includes("/assistant/today") ? json(reading) : path.includes("/assistant/first") ? json({ of: "day", index: 0, title: "Road" }) : others(input, init);
      });
      render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={() => undefined} />);
      return { paths, go };
    }

    it("shows the first matter while the counts are still read, and asks for the lower parts only after them", async () => {
      const { paths, go } = server("/dashboard/brief");
      expect(await screen.findByRole("heading", { level: 1, name: /Decide first Road/ })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Contractor questions and letters" })).toBeInTheDocument();
      expect(screen.queryByText(/still open/)).toBeNull(); // no count before it is read, and no zero in its place
      expect(paths.filter((p) => /reviews\/dashboard|standards\/missing|dashboard\/insight|\/news/.test(p))).toEqual([]);
      expect(paths.filter((p) => p.endsWith("/money"))).toHaveLength(1); // two parts ask, one answer
      go();
      expect(await screen.findByRole("heading", { name: /1 contractor question or letter is still open/ })).toBeInTheDocument();
      await waitFor(() => expect(paths.some((p) => p.includes("/reviews/dashboard"))).toBe(true));
    });

    it("shows the counts while the AI's reading is still on its way, and draws no headline that would change", async () => {
      const { go } = server("/assistant/today");
      expect(await screen.findByRole("heading", { name: /1 contractor question or letter is still open/ })).toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/^Reading today\u2019s figures$/);
      go();
      await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).not.toHaveTextContent("Reading today"));
    });
  });

  it("says the figures could not be read, with no zero in their place", async () => {
    answer = null;
    render(<DashboardBrief delivery={undefined} isAdmin={false} onRetry={() => undefined} onOpen={() => undefined} />);
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Today\u2019s figures could not be read"));
    expect(screen.getByText(/Not known right now: queries and papers/)).toBeInTheDocument();
    expect(screen.queryByTestId("reading")).toBeNull();
  });
});

it("a warning that is only a fact needs nobody, and one finding said of many papers counts once", () => {
  const w = (code: string, severity: string) => ({ code, severity, message: "" }) as unknown as Parameters<typeof systemFindings>[0] extends readonly (infer W)[] | null | undefined ? W : never;
  expect(systemFindings([w("no_text", "warn"), w("no_text", "warn"), w("low_memory", "info")]).size).toBe(1);
  expect(systemFindings(null).size).toBe(0);
});

it("the project's film stands over everything, before the figures are read and after", async () => {
  let done: (r: Response) => void = () => undefined;
  const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
    const path = String(input);
    if (path.includes("/dashboard/brief")) return new Promise<Response>((r) => { done = r; });
    return Promise.resolve(path.endsWith("/project-view") ? json({ open: true, may_set: false, people: [] }) : path.endsWith("/name") ? json({ name: "Zorvo Field" }) : json({}));
  }));
  render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={() => undefined} />);
  const film = await screen.findByTestId("project-3d"), over = () => film.compareDocumentPosition(screen.getByRole("heading", { level: 1 })) & Node.DOCUMENT_POSITION_FOLLOWING;
  expect(over()).toBeTruthy();
  await act(async () => { done(json(brief())); await new Promise((r) => setTimeout(r, 20)); });
  expect(screen.getByTestId("project-3d")).toBe(film); // the same one: the film does not begin again
  expect(over()).toBeTruthy();
  vi.unstubAllGlobals();
});

it("keeps the film's place from the first moment where it stood the last time, and gives it back when the reader may no longer see it", async () => {
  localStorage.setItem("sanad-project-film", "1");
  let done: (r: Response) => void = () => undefined;
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => (String(input).endsWith("/project-view") ? new Promise<Response>((r) => { done = r; }) : Promise.resolve(new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })))));
  const { container } = render(<DashboardBrief delivery={undefined} isAdmin onRetry={() => undefined} onOpen={() => undefined} />);
  expect(container.querySelector(".kit-scene")).not.toBeNull();
  await act(async () => { done(new Response(JSON.stringify({ open: false, may_set: false, people: [] }), { status: 200, headers: { "Content-Type": "application/json" } })); await new Promise((r) => setTimeout(r, 20)); });
  expect(container.querySelector(".kit-scene")).toBeNull();
  expect(localStorage.getItem("sanad-project-film")).toBeNull();
  vi.unstubAllGlobals();
});

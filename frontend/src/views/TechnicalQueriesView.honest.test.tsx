/** The query screen reads question, reply, sources; every system note is in ONE closed fold; older replies are labelled and folded;
 *  every count says what it counts (invented queries only). */
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { querySteps } from "./technicalQueryEngine";
import { itemSourcesLine, plainStatus, queryHeadline, splitDrafts, statusNote, decisionFor } from "./technicalQueryQuestion";
import { inboxOf, statusWords } from "./technicalQueryInbox";

const api = vi.hoisted(() => ({
  saveQuestion: vi.fn(), classifyEvidence: vi.fn(), keepAndReject: vi.fn(), decide: vi.fn(), list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(),
  assignees: vi.fn(), routingRules: vi.fn(), generateDraft: vi.fn(), createByHand: vi.fn(), completeGmail: vi.fn(), fileIntoLibrary: vi.fn(),
  gmailLabels: vi.fn(), activateGmailLabel: vi.fn(), checkNow: vi.fn(), importAgain: vi.fn(), prepareAllPlan: vi.fn(), reopenOffers: vi.fn(), prepareAllStart: vi.fn(),
}));
const cls = vi.hoisted(() => ({ ofDocument: vi.fn(), confirm: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: cls }));

const ASK = "About Invented tie-in, the contractor asks for the following:\n1. Invented first request\n2. Invented second request\n3. Invented third request";
const ev = (id: string, extra: object = {}) => ({ id, document_id: "c1", page_start: 4, locator: "Clause 7.1", source_name: "Invented contract", source_kind: "contract", exact_quote: `Invented quote ${id}.`, evidence_state: "verified", supersession_state: "current", for_current_question: true, ...extra });
const draft = (id: string, version: number, extra: object = {}) => ({ id, version, answer: `Invented reply ${id}.`, assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 4, exact_quote: "Invented quote e1." }]), model: "invented-small:9b", system: true, question: ASK, ...extra });
const ready = (extra: object = {}) => ({ question: ASK, question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "ready", draft_fresh: true, draft_note: null, marks: ["Invented system mark about the sources."], items: ["a", "b", "c"], ...extra });
const base = { id: "q1", subject: "Invented subject", contractor_name: null, department: null, assignee_user_id: null, extracted_question: "See attached.", proposed_question: ASK, proposed_questions: [], status: "awaiting_review", priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null, can_review: true, messages: [], evidence: [ev("e1")], attachment_reading: [{ filename: "a.pdf", line: "Invented attachment line." }], evidence_coverage: { searched: 1, of: 1, hits_in: 1, failed: 0, line: "Invented search note." } };

beforeEach(() => {
  api.list.mockResolvedValue({ ok: true, data: { items: [base] } });
  api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
  api.mailboxes.mockResolvedValue({ ok: false, error: { message: "no" } });
  api.assignees.mockResolvedValue({ ok: false, error: { message: "no" } });
  api.routingRules.mockResolvedValue({ ok: false, error: { message: "no" } });
});

describe("the query screen order and its one notes fold", () => {
  it("shows the question, then the reply, then what it rests on; every system note is inside one closed fold with its count", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...base, drafts: [draft("d1", 1)], ready: ready() } });
    render(<TechnicalQueriesView queryId="q1" />);
    const question = await screen.findByRole("heading", { name: "Contractor\u2019s question" });
    const reply = screen.getByRole("heading", { name: /^Proposed COMPANY response/ });
    const sources = screen.getByRole("heading", { name: "Contractual basis" });
    const before = (a: Node, b: Node) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    expect(before(question, reply) && before(reply, sources)).toBe(true); // the owner's order of 23 Dec 2026
    // each source shows its name, its clause and its page
    expect(within(screen.getByTestId("reply-source")).getByText(/Invented contract \(contract\), Clause 7\.1, page 4/)).toBeTruthy();
    const notes = screen.getByTestId("team-notes") as HTMLDetailsElement;
    expect(notes.open).toBe(false);
    expect(within(notes).getByText(/^Notes for the team \(\d+\)$/)).toBeTruthy();
    for (const id of ["attachment-reading", "evidence-coverage"]) expect(within(notes).getAllByTestId(id).length).toBeGreaterThan(0);
    // who wrote the reply is said once, beside it, and not again inside the notes (owner, 22 Dec 2026: the model named once)
    expect(screen.getByTestId("draft-engine").closest("[data-testid=team-notes]")).toBeNull();
    expect(screen.getAllByText("Written by the AI on this computer (earlier version, invented-small:9b).")).toHaveLength(1);
    // reviewer B, F7: the marks a decision depends on stay beside the decision, outside the closed fold
    for (const node of screen.getAllByTestId("question-mark")) expect(node.closest("[data-testid=team-notes]")).toBeNull();
    expect(screen.getAllByTestId("team-notes")).toHaveLength(1);
    // none of those notes sits outside the fold
    for (const id of ["attachment-reading", "evidence-coverage"]) for (const node of screen.queryAllByTestId(id)) expect(node.closest("[data-testid=team-notes]")).not.toBeNull();
    // the note count is the number of notes in it
    const count = Number(/\((\d+)\)/.exec(within(notes).getByText(/^Notes for the team/).textContent ?? "")![1]);
    expect(notes.querySelectorAll(".kit-fold__body > div")).toHaveLength(count);
  });

  it("readability (22 Dec 2026): the folds under the reply are headings with one rule above, not stacked boxes; sources are not cards", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...base, drafts: [draft("d1", 1)], ready: ready() } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("reply-source");
    // every part is awaited: the question and the folds may render a moment after the sources (review A of #2323: flaky when read at once)
    for (const id of ["more-actions", "tq-folded-evidence", "who-it-goes-to", "tq-folded-email-question", "tq-folded-mail", "review-history"]) {
      const fold = (await screen.findByTestId(id)) as HTMLDetailsElement;
      expect(fold.open).toBe(false); // still folded, nothing removed
      expect(fold.className).toContain("border-t");
      expect(fold.className).not.toMatch(/\brounded border\b/);
    }
    expect(screen.getByTestId("reply-source").querySelector(".kit-card")).toBeNull();
    expect((await screen.findByTestId("question-readable")).className).not.toMatch(/\bborder\b/);
  });

  it("an older reply is labelled and folded; only the newest is the current reply", async () => {
    const drafts = [draft("d1", 1), draft("d2", 2, { question: "Invented older wording" }), draft("d3", 3)];
    api.get.mockResolvedValue({ ok: true, data: { ...base, drafts: drafts.map((d, i) => ({ ...d, is_current: i === 2, replaced_by_newer: i < 2, for_earlier_wording: i === 1 })), ready: ready() } });
    render(<TechnicalQueriesView queryId="q1" />);
    const current = await screen.findByTestId("reply-text");
    expect(current.textContent).toContain("Invented reply d3.");
    expect(current.textContent).not.toContain("Invented reply d1.");
    const fold = screen.getByTestId("earlier-replies") as HTMLDetailsElement;
    expect(fold.open).toBe(false);
    expect(within(fold).getByText("Earlier replies (2)")).toBeTruthy();
    const rows = within(fold).getAllByTestId("earlier-reply");
    expect(rows.map((r) => r.querySelector("p")?.textContent)).toEqual(["Written for an earlier wording of the question", "Replaced by a newer reply"]);
  });

  it("a newest reply written for an earlier wording is not shown as the reply and cannot be approved", async () => {
    const stale = { ...draft("d1", 1, { question: "Invented older wording" }), for_earlier_wording: true };
    api.get.mockResolvedValue({ ok: true, data: { ...base, drafts: [stale], ready: ready({ draft_fresh: false }) } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByTestId("reply-earlier-wording")).toBeTruthy();
    expect(screen.queryByTestId("reply-text")).toBeNull();
    expect(screen.queryByTestId("approve-once")).toBeNull();
    expect(screen.getByTestId("status-note").textContent).toContain("earlier wording");
    // the way on stands there, not only inside the closed Redo fold (audit of 28 Dec 2026, fault T18)
    expect(within(screen.getByTestId("reply-for-new-wording")).getByRole("button", { name: "Write the reply again" })).toBeTruthy();
    expect(within(screen.getByTestId("earlier-replies")).getByText("Invented reply d1.")).toBeTruthy();
  });

  it("a person's own reply to an earlier wording is edited, never offered to the AI, which is refused there", async () => {
    const own = { ...draft("d1", 1, { question: "Invented older wording" }), model: null, for_earlier_wording: true };
    api.get.mockResolvedValue({ ok: true, data: { ...base, status: "awaiting_review", drafts: [own], ready: ready({ draft_fresh: false }) } });
    render(<TechnicalQueriesView queryId="q1" />);
    const way = await screen.findByTestId("reply-for-new-wording");
    expect(within(way).getAllByRole("button").map((b) => b.textContent)).toEqual(["Edit the response"]);
  });

  it("offers no second writing while the new reply is on its way", async () => {
    const stale = { ...draft("d1", 1, { question: "Invented older wording" }), for_earlier_wording: true };
    api.get.mockResolvedValue({ ok: true, data: { ...base, status: "drafting", drafts: [stale], ready: ready({ draft_fresh: false }), inbox: { status: "Draft", next_action: "Wait for the new reply" } } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("reply-earlier-wording");
    expect(screen.queryByTestId("reply-for-new-wording")).toBeNull();
  });

  it("says once that nothing is found, and once that no reply exists", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...base, status: "drafting", evidence: [], drafts: [], ready: ready({ evidence: "none", draft: "none", marks: [] }) } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("no-source-line");
    expect(screen.getAllByText(/No source found yet/)).toHaveLength(1);
    expect(screen.queryByText(/No source kept yet/)).toBeNull();
    expect(screen.getAllByText(/No reply has been written yet/)).toHaveLength(1);
    expect(screen.queryByText(/No draft yet/)).toBeNull();
  });

  it("the header does not say 'asks one question' when no question was found", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...base, extracted_question: "", proposed_question: "", ready: null, drafts: [] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("query-headline")).textContent).toMatch(/^No question has been found in this query yet/);
    expect(screen.getByTestId("no-question-line")).toBeTruthy();
  });

  it("counts the request items that have a kept source, from the server's counts only", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...base, drafts: [draft("d1", 1)], item_sources: { items: 3, with_kept_source: 1, with_found_source: 2 }, ready: ready() } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("item-sources")).textContent).toBe("1 of 3 request items have a kept source among the sources the search linked to each item; 1 more has a source found but not kept yet (sources added by hand are not counted here).");
  });
});

describe("honest words", () => {
  it("states only counts the server made", () => {
    expect(itemSourcesLine(null)).toBeNull();
    expect(itemSourcesLine({ items: 1, with_kept_source: 1, with_found_source: 1 })).toBeNull();
    expect(itemSourcesLine({ items: 4, with_kept_source: 0, with_found_source: 0 })).toBe("0 of 4 request items have a kept source among the sources the search linked to each item (sources added by hand are not counted here).");
    expect(itemSourcesLine({ items: 4, with_kept_source: 2, with_found_source: 4 })).toBe("2 of 4 request items have a kept source among the sources the search linked to each item; 2 more have a source found but not kept yet (sources added by hand are not counted here).");
  });
  it("splitDrafts: the newest is current, the others carry their reason, newest first", () => {
    const d = [{ id: "a", answer: "1" }, { id: "b", answer: "2", for_earlier_wording: true }, { id: "c", answer: "3" }];
    const s = splitDrafts(d);
    expect(s.current?.id).toBe("c");
    expect(s.earlier.map((e) => [e.draft.id, e.label])).toEqual([["b", "Written for an earlier wording of the question"], ["a", "Replaced by a newer reply"]]);
    expect(splitDrafts([])).toEqual({ current: null, earlier: [] });
  });
  it("a reply that leaves requests unanswered is never a plain tick", () => {
    const q = { status: "awaiting_review", drafts: [{ citations_json: '[{"evidence_id":"e1"}]' }], evidence: [{}], ready: { draft: "ready", draft_fresh: true, marks: ["Look whether questions 2, 3 are answered. The app only compares words and found no match."] } };
    expect(querySteps(q, ASK)[2]).toEqual({ label: "Reply written: look whether every request is answered", state: "warn" });
    expect(querySteps({ ...q, ready: { ...q.ready, marks: [] } }, ASK)[2].state).toBe("done");
    expect(querySteps({ ...q, status: "approved" }, ASK)[2]).toEqual({ label: "Reply written", state: "done" }); // a person approved it
  });
  it("the header's status agrees with the list row's chip, and a status the data does not support says so", () => {
    // a query the server sent no inbox line for: the same word on the header and the row
    for (const status of ["received", "drafting", "awaiting_review", "changes_requested", "approved", "send_pending", "sent", "resolved"]) {
      expect(plainStatus(status).toLowerCase()).toContain(statusWords(inboxOf({ status }).status).toLowerCase());
    }
    expect(inboxOf({ status: "send_pending" }).status).not.toBe("Sent");
    expect(statusNote({ status: "resolved", resolution_reason: "This e-mail brought several forms. Each has its own query now: A, B.", drafts: [{}] })).toMatch(/now: A, B\. Do not use the reply below/);
    expect(statusNote({ status: "resolved", resolution_reason: "Answered by mail", drafts: [] })).toBeNull();
    expect(statusNote({ status: "awaiting_review", drafts: [] })).toMatch(/no reply is saved/);
    // reviewer B, F5: only a draft the server KNOWS is for an earlier wording is called so; an unknown wording is not
    expect(statusNote({ status: "awaiting_review", drafts: [{ for_earlier_wording: true }] })).toMatch(/earlier wording/);
    expect(statusNote({ status: "awaiting_review", drafts: [{ for_earlier_wording: null }], ready: { draft_fresh: false } })).toBeNull();
    expect(statusNote({ status: "awaiting_review", drafts: [{}], ready: { draft_fresh: true } })).toBeNull();
    expect(statusNote({ status: "drafting", drafts: [] })).toBeNull();
    expect(decisionFor({ status: "awaiting_review", can_review: true, drafts: [{ for_earlier_wording: true }] }).kind).toBe("none");
    expect(queryHeadline({ subject: "Invented" }, "")).toBe("No question has been found in this query yet, which is about Invented.");
  });
});

describe("a cited quote shows the pages the quote check matched; older replies say their quotes were not re-checked", () => {
  it("says 'pages 4-5' for a quote that runs onto the next page, and labels an older reply", async () => {
    const spanning = JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 4, page_end: 5, pages: "pages 4-5", exact_quote: "Invented quote e1." }]);
    api.get.mockResolvedValue({
      ok: true,
      data: { ...base, evidence: [ev("e1", { quote_page_start: 4, quote_page_end: 5, pages_label: "pages 4-5" })], drafts: [draft("d1", 1), draft("d2", 2, { citations_json: spanning })], ready: ready() },
    });
    render(<TechnicalQueriesView queryId="q1" />);
    expect(within(await screen.findByTestId("reply-source")).getByText(/Clause 7\.1, pages 4-5/)).toBeTruthy();
    expect(screen.getByText(/Earlier draft, quotes not re-checked\./)).toBeTruthy();
  });
});

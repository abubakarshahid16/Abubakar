/**
 * The opened query's references, preview and editor (owner, 23 Dec 2026): every named basis and source mark opens its document at its
 * page, the contractor's completed form is previewed inside the page only when asked, one "Edit the response" opens the one editor, and
 * what a person must check stays in sight. Invented values only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { linkedPieces } from "./TechnicalQuerySourceLinks";
import { pointGroups } from "./technicalQueryReadable";

const LONG = `The invented lid is round. ${"It is checked by hand and written down each day. ".repeat(8)}`.trim();
const source = { label: "S1", document_id: "c1", document: "Invented Schedule B.pdf", source_kind: "contract", page: "pages 4-5", quote: LONG };
const other = { label: "S2", document_id: "c2", document: "Invented Book Nine", source_kind: "standard", page: 7, quote: "Lids are grey." };
const HOLD = "One sentence has no source that confirms it.";
const cite = (label: string, evidence_id: string, document_id: string, page: number, exact_quote: string, pages?: string) => ({ label, evidence_id, document_id, page, exact_quote, pages });
const query = {
  id: "q1", subject: "TQ-0099 Invented lid", ref_type: "TQ", ref_number: "0099", contractor_name: null, department: null, assignee_user_id: null, proposed_question: "1. Is the lid round?", proposed_questions: [],
  status: "awaiting_review", priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null, can_review: true, decisions: [], messages: [],
  evidence: [
    { id: "e1", document_id: "c1", page_start: 4, source_name: "Invented Schedule B.pdf", exact_quote: LONG, evidence_state: "proposed", supersession_state: "unknown", for_current_question: true, match_count: 4, match_terms: 6 },
    { id: "e2", document_id: "c2", page_start: 7, source_name: "Invented Book Nine", exact_quote: "Lids are grey.", evidence_state: "proposed", supersession_state: "current", for_current_question: true, match_count: 1, match_terms: 6 }],
  drafts: [{ id: "r1", version: 1, answer: "The round lid is accepted [S1].", assumptions_json: "[]", unresolved_json: "[]", model: "claude invented", system: true,
    citations_json: JSON.stringify([cite("S1", "e1", "c1", 4, LONG, "pages 4-5"), cite("S2", "e2", "c2", 7, "Lids are grey."), cite("S3", "e1", "c1", 4, LONG, "pages 4-5")]),
    letter: { header: null, text: "", flagged: 1, checks: [], lines: [[{ t: "The round lid is accepted.", n: 1, flag: true }], [{ t: "**Basis**", n: null, flag: false }],
      [{ t: "- Invented Schedule B, clause 2: the lid is round.", n: 2, flag: false }], [{ t: "- The lid book: lids are grey.", n: 3, flag: false }]],
    evidence: [[1, source], [2, source], [3, other]].map(([n, s]) => ({ n, sentence: "x", class: "x", class_words: "verified contract fact", flag: n === 1, in_letter: true, checks: [], sources: [s] })) } }],
  reply_holds: { draft_id: "r1", points: [{ n: 1, kinds: ["x"], sentence: "The round lid is accepted.", why: "No source confirms this sentence.", sources: ["S1"], can_check: true }] },
  ready: { question: "1. Is the lid round?", question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "ready", draft_fresh: true, marks: ["Invented point to check by hand."], approval_hold: HOLD,
    cited: [{ line: "Invented Book Nine, clause 3: held", held: true }, { line: "Invented Book Ten: not held", held: false }] },
};
const FORM = { kind: "word", approved: false, label: "AI draft, to be checked by an engineer", filename: "f.docx", sentence: "Written into: table 1.", placed: "in_form", fallback: null, attachment_id: "a1",
  choices: [], email_enabled: true, email_ready: false, email_why_not: "After approval.", email_how: "", reply_text: null, email_to: null, email_to_from: "", email_cc: [], email_caution: null };
const api = vi.hoisted(() => ({
  list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(), assignees: vi.fn(), routingRules: vi.fn(), reopenOffers: vi.fn(), returnedDocument: vi.fn(), returnedDocumentView: vi.fn(), createDraft: vi.fn(), classifyEvidence: vi.fn(), keepAndReject: vi.fn(), decide: vi.fn(),
}));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: {}, returnedFileHref: (id: string, _a: string, kind: string) => `/invented/${id}/${kind}` }));

const open = async (extra: object = {}) => {
  const q = { ...query, ...extra };
  api.list.mockResolvedValue({ ok: true, data: { items: [q] } });
  api.get.mockResolvedValue({ ok: true, data: q });
  render(<TechnicalQueriesView queryId="q1" isAdmin />);
  await screen.findByTestId("returned-open");
};
const hrefs = (box: HTMLElement) => within(box).getAllByTestId("source-link").map((a) => [a.textContent, a.getAttribute("href")]);

describe("the opened query: references, preview, editor", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
    for (const one of [api.mailboxes, api.assignees, api.routingRules]) one.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.returnedDocument.mockResolvedValue({ ok: true, data: FORM });
    api.returnedDocumentView.mockResolvedValue({ ok: true, data: { pages: ["data:image/png;base64,AA", "data:image/png;base64,AA"], total_pages: 2, html: null, note: null, reply_page: 2 } });
  });

  it("says beside a cited source what the other edition of its standard says", async () => {
    await open({ evidence: [query.evidence[0], { ...query.evidence[1], other_edition: "Quoted from the edition of 2019; invented note." }] });
    expect(screen.getAllByTestId("source-other-edition").map((n) => n.textContent)).toEqual(["Quoted from the edition of 2019; invented note."]);
    expect(within(screen.getAllByTestId("reply-source")[1]).getByTestId("source-other-edition")).toBeInTheDocument();
  });

  it("says that the question is on its way until it is on the page, and stops when it cannot be opened", async () => {
    let answer: (value: unknown) => void = () => {};
    api.list.mockResolvedValue({ ok: true, data: { items: [query] } });
    api.get.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    render(<TechnicalQueriesView queryId="q1" isAdmin />);
    expect(await screen.findByText("Opening the question\u2026")).toBeInTheDocument();
    answer({ ok: false, error: { message: "Invented reason." } });
    expect(await screen.findByText("Invented reason.")).toBeInTheDocument();
    expect(screen.queryByText("Opening the question\u2026")).toBeNull();
  });

  it("each named basis opens its own document at its page: in the letter, in the contractual basis, in the held sentence", async () => {
    await open();
    // a name the letter prints is the link; a basis line in other words has its page at its end; the letter's words do not change
    expect(hrefs(screen.getByTestId("letter-text"))).toEqual([["Invented Schedule B", "/api/documents/c1/original#page=4"], ["Open page 7", "/api/documents/c2/original#page=7"]]);
    expect(hrefs(screen.getByTestId("contractor-cites"))).toEqual([["Invented Book Nine", "/api/documents/c2/original#page=7"]]); // the one not held is no link
    expect(hrefs(screen.getByTestId("held-sentences"))).toEqual([["Invented Schedule B.pdf, pages 4-5", "/api/documents/c1/original#page=4"]]);
    const cards = screen.getAllByTestId("reply-source");
    expect(cards).toHaveLength(2); // S1 and S3 are the same words on the same page: listed once, both marks named
    expect(cards[0]).toHaveTextContent("[S1] [S3]");
    for (const [i, href] of ["/api/documents/c1/original#page=4", "/api/documents/c2/original#page=7"].entries()) {
      for (const a of within(cards[i]).getAllByRole("link")) expect(a).toHaveAttribute("href", href);
    }
    // a source that still waits for its confirmation can be opened too
    expect(within(cards[0]).getByRole("link", { name: "Open page 4" })).toBeInTheDocument();
    expect(within(cards[0]).getByTestId("confirm-source")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("letter-checks-toggle"));
    expect(hrefs(screen.getByTestId("evidence-panel"))[2]).toEqual(["S2, standard: Invented Book Nine, page 7", "/api/documents/c2/original#page=7"]);
  });

  it("source marks are links; common or longer words are not; the words never change", () => {
    const refs = [{ label: "S1", name: "Invented Book", documentId: "c1", page: 2 }, { label: "S2", name: "Lid", documentId: "c2", page: null }];
    const text = "See [S1], Invented Book, Invented Bookshop and the Lid [S2].";
    const pieces = linkedPieces(text, refs);
    expect(pieces.map((p) => p.text).join("")).toBe(text);
    expect(pieces.filter((p) => p.source).map((p) => [p.text, p.source!.documentId])).toEqual([["[S1]", "c1"], ["Invented Book", "c1"], ["[S2]", "c2"]]);
  });

  it("a longer number is another document, and a name two documents share opens neither", () => {
    const linked = (text: string, refs: Parameters<typeof linkedPieces>[1]) => linkedPieces(text, refs).filter((p) => p.source).map((p) => p.text);
    const one = { label: "S1", name: "Invented Std 60", documentId: "c1", page: 2 };
    expect(linked("See Invented Std 60-14, Invented Std 60\u201314 and Invented Std 60.2.", [one])).toEqual([]);
    expect(linked("See Invented Std 60.pdf, page 2.", [one])).toEqual(["Invented Std 60"]);
    expect(linked("See Invented Std 60. Then Invented Std 60, clause 1 [S1]-[S1].", [one])).toEqual(["Invented Std 60", "Invented Std 60", "[S1]", "[S1]"]);
    expect(linked("See Invented Std 60 [S2].", [one, { label: "S2", name: "Invented Std 60.pdf", documentId: "c2", page: 1 }])).toEqual(["[S2]"]);
  });

  it("a source link carries its quoted words beside its address, never in it", async () => {
    await open();
    for (const a of [...screen.getAllByTestId("basis-link"), ...within(screen.getByTestId("letter-text")).getAllByTestId("source-link")]) {
      expect(["Lids are grey.", LONG]).toContain(a.getAttribute("data-quote"));
      expect(decodeURIComponent(a.getAttribute("href")!)).not.toMatch(/lid/i);
    }
  });

  it("each point to check stands once; those of one kind are one line with a count that opens to all of them", async () => {
    const point = (n: number, s: string) => `A sentence is not supported. Point ${n}: \u201c${s}\u201d.`;
    const marks = ["Invented point to check by hand.", point(1, "The lid is blue."), "Invented point to check  by hand", point(2, "The lid is flat."), point(3, "The round lid is accepted."),
      "Clause check: clause 1 is in the contract.", "Clause check: clause 9 was not found.", "Request item 3 is not answered.", "Request item 4 is not answered."];
    await open({ ready: { ...query.ready, marks } });
    const box = screen.getByTestId("decision-marks");
    expect(within(box).getByText("8 points to check before approval")).toBeInTheDocument();
    expect(within(box).getAllByTestId("question-mark")).toHaveLength(8); // every different point is on the page
    expect(within(box).getAllByTestId("question-mark-group").map((g) => g.querySelector("summary")!.textContent)).toEqual(["A sentence is not supported: 2 points", "Clause check: 2 points",
      "Request item 3 is not answered. And 1 more like it", "Listed above, with the sentences to check: 1 point"]);
    expect(within(box).getByText("Invented point to check by hand.").closest("details")).toBeNull();
    expect(screen.getByRole("button", { name: "Approve the reply" })).toBeDisabled(); // the hold is the server's, unchanged
  });

  it("points that differ in more than a number keep their own lines", () => {
    expect(pointGroups(["The lid is round.", "The lid is flat."]).groups.map((g) => g.title)).toEqual(["The lid is round.", "The lid is flat."]);
    expect(pointGroups([])).toEqual({ total: 0, groups: [] });
  });

  it("with a query open, the list is in its own short area and one press leads back to the inbox", async () => {
    const q2 = { ...query, id: "q2", ref_number: "0100" };
    api.list.mockResolvedValue({ ok: true, data: { items: [query, q2] } });
    api.get.mockResolvedValue({ ok: true, data: query });
    render(<TechnicalQueriesView queryId="q1" />);
    const back = await screen.findByRole("button", { name: "← Back to the inbox" });
    const list = screen.getByLabelText("Technical query list");
    expect(list).toHaveClass("kit-short-list");
    expect(within(list).getAllByRole("button")).toHaveLength(2);
    fireEvent.click(back);
    expect(screen.queryByTestId("query-summary")).toBeNull();
    expect(screen.getByLabelText("Technical query list")).not.toHaveClass("kit-short-list");
  });

  it("a Word form's text is laid out to its frame's width", async () => {
    api.returnedDocumentView.mockResolvedValue({ ok: true, data: { pages: [], total_pages: 0, html: "<table><tr><td>Invented</td></tr></table>", note: null, reply_page: null } });
    await open();
    const part = screen.getByTestId("form-preview") as HTMLDetailsElement;
    part.open = true;
    fireEvent(part, new Event("toggle"));
    expect((await within(part).findByTestId("returned-frame")).getAttribute("srcdoc")).toMatch(/overflow-wrap:anywhere.*max-width:100%/);
  });

  it("the completed form is previewed inside the page, fetched only when it is opened", async () => {
    await open();
    const part = screen.getByTestId("form-preview") as HTMLDetailsElement;
    expect(part).toHaveTextContent("Preview the contractor\u2019s completed form");
    expect(api.returnedDocumentView).not.toHaveBeenCalled();
    part.open = true;
    fireEvent(part, new Event("toggle"));
    expect(await within(part).findAllByTestId("returned-page")).toHaveLength(2);
    expect(api.returnedDocumentView).toHaveBeenCalledWith("q1", "a1");
    expect(within(part).getByTestId("returned-viewer-at")).toHaveTextContent("page 2");
    expect(screen.getByRole("button", { name: "Open form" })).toBeInTheDocument(); // full window, as before
  });

  it("one visible Edit the response opens the editor under its title; saving waits for approval; Cancel keeps the reply", async () => {
    await open();
    const box = screen.getByLabelText("Write the reply yourself") as HTMLTextAreaElement;
    expect(box).not.toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Edit the response" }));
    expect(box).toBeVisible();
    expect(box.closest("details")).toBeNull();
    fireEvent.change(box, { target: { value: "Changed" } });
    fireEvent.click(within(screen.getByTestId("response-editor")).getByRole("button", { name: "Cancel" }));
    expect(box).not.toBeVisible();
    expect(box.value).toBe("The round lid is accepted [S1].");
    fireEvent.click(screen.getByRole("button", { name: "Edit the response" }));
    fireEvent.change(box, { target: { value: "The square lid is accepted." } });
    api.createDraft.mockResolvedValue({ ok: true, data: { ...query, drafts: [...query.drafts, { ...query.drafts[0], id: "r2", version: 2 }] } });
    fireEvent.click(screen.getByRole("button", { name: "Save my reply for approval" }));
    expect(api.createDraft).toHaveBeenCalledWith("q1", "The square lid is accepted.", query.drafts[0].id);
    await waitFor(() => expect(box).not.toBeVisible());
  });

  it("a newer reply saved meanwhile is never covered unseen: the words stay in the box and the next press saves", async () => {
    await open();
    const box = screen.getByLabelText("Write the reply yourself") as HTMLTextAreaElement;
    fireEvent.click(screen.getByRole("button", { name: "Edit the response" }));
    fireEvent.change(box, { target: { value: "My words." } });
    api.createDraft.mockResolvedValue({ ok: false, disconnected: false, error: { message: "A newer reply was saved while you were typing." } });
    api.get.mockResolvedValue({ ok: true, data: { ...query, drafts: [...query.drafts, { ...query.drafts[0], id: "r9", version: 9 }] } });
    fireEvent.click(screen.getByRole("button", { name: "Save my reply for approval" }));
    expect(await screen.findByText(/A newer reply was saved/)).toBeInTheDocument();
    expect(box.value).toBe("My words.");
    expect(box).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Save my reply for approval" }));
    await waitFor(() => expect(api.createDraft).toHaveBeenLastCalledWith("q1", "My words.", "r9"));
  });

  it("approving with no confirmed source is refused before anything is saved, and asks the server afresh each time", async () => {
    const evidence = query.evidence.map((e) => ({ ...e, supersession_state: "unknown" }));
    const ready = { ...query.ready, approval_hold: null };
    await open({ evidence, ready, reply_holds: null });
    fireEvent.click(screen.getByRole("button", { name: "Approve the reply" }));
    await waitFor(() => expect(screen.getByTestId("approve-refused").textContent).toContain("Confirm source document"));
    expect(api.keepAndReject).not.toHaveBeenCalled();
    // an administrator confirmed the document on another computer: the same press goes through, without a reload
    const confirmed = { ...query, ready, reply_holds: null };
    api.get.mockResolvedValue({ ok: true, data: { ...confirmed } });
    api.keepAndReject.mockResolvedValue({ ok: true, data: confirmed });
    api.decide.mockResolvedValue({ ok: true, data: { ...confirmed, status: "approved" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve the reply" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("q1", "approve", "r1"));
  });

  it("an approved reply offers no edit until its approval is taken back", async () => {
    await open({ status: "approved", reply_holds: null });
    expect(screen.queryByTestId("edit-response")).toBeNull();
    expect(screen.queryByLabelText("Write the reply yourself")).toBeNull();
    expect(screen.getByRole("button", { name: /Take back the approval/ })).toBeInTheDocument();
  });

  it("warnings, holds and points to check stay in sight; the search's own details are in the closed part; no action is lost", async () => {
    await open();
    const seen = [screen.getByTestId("approve-held"), screen.getByTestId("held-sentence"), screen.getByTestId("decision-marks"), screen.getByTestId("revision-line"), screen.getByTestId("letter-flagged-count"),
      screen.getByText(/Invented Book Ten: not held/), screen.getByTestId("returned-label")];
    for (const one of seen) expect(one.closest("details")).toBeNull();
    for (const why of screen.getAllByTestId("source-why")) expect(why.closest('[data-testid="query-more"]')).not.toBeNull();
    expect(within(screen.getAllByTestId("reply-source")[0]).getByText("Show the whole quote")).toBeInTheDocument();
    for (const name of ["Approve the reply", "Send back with a note", "Open form", "I checked this", "Write the reply again", "Save who handles it", "Edit the response"]) {
      expect(screen.getByRole("button", { name, hidden: true })).toBeInTheDocument();
    }
  });
});

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { attachmentsRead, notReadWhy, peopleLine, proposalNoteWords } from "../api/technicalQueries";
import { formatWhen } from "../format/when";
import { BOX_FOUND, CONFIRM_SOURCE_HINT, TechnicalQueriesView } from "./TechnicalQueriesView";

const query = {
  id: "q1",
  subject: "Coating question",
  contractor_name: null,
  department: null,
  assignee_user_id: null,
  extracted_question: "See attached.",
  proposed_question: "See attached.\n1. What is the minimum coating thickness?",
  proposed_questions: [{ question: "What is the minimum coating thickness?", filename: "query.pdf", page: 2 }],
  evidence_coverage: { searched: 19, of: 20, hits_in: 6, failed: 1, line: "Searched 19 of 20 contracts, hits in 6. 1 could not be searched." },
  status: "drafting",
  priority: "normal",
  received_at: "2026-01-01T00:00:00Z",
  due_at: null,
  can_review: true,
  messages: [],
  evidence: [],
};

const api = vi.hoisted(() => ({
  saveQuestion: vi.fn(),
  classifyEvidence: vi.fn(), keepAndReject: vi.fn(),
  decide: vi.fn(),
  list: vi.fn(),
  get: vi.fn(),
  metrics: vi.fn(),
  mailboxes: vi.fn(),
  assignees: vi.fn(),
  routingRules: vi.fn(),
  generateDraft: vi.fn(),
  createByHand: vi.fn(),
  completeGmail: vi.fn(),
  fileIntoLibrary: vi.fn(),
  gmailLabels: vi.fn(),
  activateGmailLabel: vi.fn(),
  checkNow: vi.fn(), importAgain: vi.fn(), prepareAllPlan: vi.fn(), reopenOffers: vi.fn(), prepareAllStart: vi.fn(),
}));

const cls = vi.hoisted(() => ({ ofDocument: vi.fn(), confirm: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: cls }));

describe("Technical Queries screen", () => {
  beforeEach(() => {
    api.list.mockResolvedValue({ ok: true, data: { items: [query] } });
    api.get.mockResolvedValue({ ok: true, data: query });
    api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
    api.mailboxes.mockResolvedValue({ ok: false, error: { message: "no" } });
    window.confirm = () => { throw new Error("the browser's own confirm box must never be used"); };
    api.assignees.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.routingRules.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.generateDraft.mockResolvedValue({ ok: false, error: { message: "The AI for the draft is not enabled on this server." } });
  });

  it("states how many contracts the evidence search covered", async () => {
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("evidence-coverage")).textContent).toBe("Searched 19 of 20 contracts, hits in 6. 1 could not be searched.");
  });

  it("opens with what the contractor is asking as one readable list: the lead-in, then each request numbered with where it was found (owner, 26 Nov 2026)", async () => {
    render(<TechnicalQueriesView queryId="q1" />);
    const readable = await screen.findByTestId("question-readable");
    expect(within(readable).getByText("See attached.")).toBeTruthy();
    expect(within(readable).getByText("What is the minimum coating thickness?")).toBeTruthy();
    expect(within(readable).getByText("found in query.pdf, page 2")).toBeTruthy();
    expect(screen.queryByText(/each as printed/)).toBeNull();
    // editing is one click away; the text is the same ask, numbered
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const text = screen.getByLabelText(/Edit the question/) as HTMLTextAreaElement;
    expect(text.value).toBe("See attached.\n1. What is the minimum coating thickness?");
    expect(screen.getByText("Confirm means you checked it. Nothing is sent.")).toBeTruthy(); // one short line (owner, 22:41)
  });

  it("lists only the first few found requests; the rest are marked as possibly missed and one can be added as the next number", async () => {
    const many = Array.from({ length: BOX_FOUND + 3 }, (_, i) => ({ question: `Please confirm invented item ${i + 1}?`, filename: "long.pdf", page: i + 1 }));
    api.get.mockResolvedValue({ ok: true, data: { ...query, extracted_question: "", extracted_question_main: "", proposed_questions: many } });
    render(<TechnicalQueriesView queryId="q1" />);
    const readable = await screen.findByTestId("question-readable");
    expect(within(readable).getAllByRole("listitem")).toHaveLength(BOX_FOUND);
    expect(screen.getByTestId("question-mark").textContent).toBe("3 more lines were found on the form and are not in the list: one may be a request. Check below.");
    const more = screen.getByTestId("found-more");
    fireEvent.click(within(more).getAllByText("Add to the list")[0]);
    expect(within(screen.getByTestId("question-readable")).getAllByRole("listitem")).toHaveLength(BOX_FOUND + 1);
    expect(screen.getByTestId("question-mark").textContent).toMatch(/^2 more lines/);
  });

  it("when the mail itself asks nothing, the lead-in is the subject and the requests found on the form follow, numbered", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, subject: "Fw: Invented tie-in", extracted_question: "", extracted_question_main: "", proposed_questions: [
      { question: "Please confirm the invented rating?", filename: "form.pdf", page: 1 },
      { question: "Please clarify the invented limit?", filename: "form.pdf", page: 3 },
    ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const readable = await screen.findByTestId("question-readable");
    expect(readable.textContent).toContain("About Invented tie-in, the contractor asks for the following:");
    expect(within(readable).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "1.Please confirm the invented rating?found in form.pdf, page 1",
      "2.Please clarify the invented limit?found in form.pdf, page 3",
    ]);
  });

  it("shows the evidence job's progress, and which attachment pages were not read", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, attachment_reading: [{ filename: "query.pdf", pages_read: 5, page_count: 12, line: "query.pdf: pages 1 to 5 of 12 read; pages 6 to 12 were not read." }], evidence_job: { id: "j1", state: "running", progress_done: 3, progress_total: 20, label: "searching contract 4 of 20", error: null } } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("evidence-progress")).textContent).toContain("searching contract 4 of 20 (3 of 20)");
    expect(screen.getByTestId("attachment-reading").textContent).toBe("query.pdf: pages 1 to 5 of 12 read; pages 6 to 12 were not read.");
  });

  it("shows the clause locator, the key-term count (information only) and the best passage's reranker score, and never says 'not covered'", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query,
      evidence_coverage: { searched: 20, of: 20, hits_in: 5, failed: 0, line: "Searched 20 of 20 contracts, hits in 5.", matching_passages: 0, key_terms: 5, top_rerank_score: 0.412 },
      evidence: [{ id: "e1", document_id: "c1", page_start: 4, locator: "6.1 Painting", match_count: 1, match_terms: 5, match_ok: 0, rank_score: 0.412, exact_quote: "x", evidence_state: "proposed", supersession_state: "current" }] } });
    const { container } = render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByText(/Open source, 6\.1 Painting, page 4/)).toBeTruthy();
    expect(screen.queryByTestId("evidence-top-score")).toBeNull(); // the raw relevance score is not shown (Q1)
    expect(screen.getByText(/suggested, not kept yet/)).toBeTruthy(); // the source's states in words (Q2)
    expect(screen.getByText(/Open source, 6\.1 Painting, page 4/)).toBeTruthy();
    expect(screen.getByTestId("evidence-match").textContent).toBe("Few words in common with the question"); // plain words (owner, 27 Nov 2026)
    expect(screen.getByTestId("evidence-match").getAttribute("title")).toBe("1 of 5 of the question's key words"); // the counts, one hover away
    // the owner asked for "weak match" in plain words (live walk, 27 Nov 2026 01:15); "not covered" is still never said from a count
    expect(container.textContent).not.toMatch(/not covered/i);
  });

  it("says which source each passage comes from: the contract document or the standard, by name (owner, 26 Nov 2026)", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query,
      evidence: [
        { id: "e1", document_id: "c1", page_start: 4, locator: "Schedule B, 4.2.1 Invented Lining", source_kind: "contract document", source_name: "ZQ-INVENTED-SCHEDULE-B", exact_quote: "x", evidence_state: "proposed", supersession_state: "current" },
        { id: "e2", document_id: "s1", page_start: 9, locator: "6.1 Invented Coating", source_kind: "company standard", source_name: "ZQ-STD-001", exact_quote: "y", evidence_state: "proposed", supersession_state: "current" },
      ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const sources = (await screen.findAllByTestId("evidence-source")).map((node) => node.textContent);
    // the name now sits INSIDE the link's own words (owner, 27 Nov 2026: a copied link must read as the document, not a raw address)
    expect(sources).toEqual(["ZQ-INVENTED-SCHEDULE-B (contract document)", "ZQ-STD-001 (company standard)"]);
    const link = screen.getAllByRole("link").find((a) => a.textContent?.includes("ZQ-STD-001"));
    expect(link?.textContent).toBe("ZQ-STD-001 (company standard), 6.1 Invented Coating, page 9");
    expect(link?.getAttribute("title")).toBe("Open ZQ-STD-001, page 9");
  });

  it("says what each source IS: a contract requirement, or the contractor's own proposal (owner, 2 Dec 2026, corrective action 2)", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query,
      evidence: [
        { id: "e1", document_id: "c1", page_start: 4, source_kind: "contract document", source_name: "ZQ-INVENTED-SCHEDULE-B", authority: "contract_requirement", authority_words: "contract requirement", exact_quote: "x", evidence_state: "proposed", supersession_state: "current" },
        { id: "e2", document_id: "l1", page_start: 2, source_kind: "document", source_name: "ZQ-INVENTED-LETTER", authority: "contractor_proposal", authority_words: "contractor's document, not a COMPANY requirement", exact_quote: "y", evidence_state: "proposed", supersession_state: "current" },
        { id: "e3", document_id: "x1", page_start: 1, source_kind: "document", source_name: "ZQ-OLD", exact_quote: "z", evidence_state: "proposed", supersession_state: "current" },
      ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const kinds = (await screen.findAllByTestId("evidence-authority")).map((node) => node.textContent);
    expect(kinds).toEqual(["contract requirement", "contractor's document, not a COMPANY requirement"]); // a row stored without it shows none
  });

  it("marks a found passage the draft was not given: not on the question's subject, by a word check (goal 17, 16 Dec 2026)", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query,
      evidence: [
        { id: "e1", document_id: "c1", page_start: 4, exact_quote: "x", evidence_state: "proposed", supersession_state: "current", not_given_to_draft: true },
        { id: "e2", document_id: "c2", page_start: 2, exact_quote: "y", evidence_state: "proposed", supersession_state: "current", not_given_to_draft: false },
      ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const marked = await screen.findAllByTestId("evidence-not-given");
    expect(marked.map((node) => node.textContent)).toEqual(["not used for the reply: a word check found it is about a different subject"]);
  });

  it("tells the engineer, before and after keeping, that a passage counts once its source document is confirmed (F's live check, 26 Nov 2026)", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query,
      evidence: [
        { id: "e1", document_id: "c1", page_start: 4, exact_quote: "x", evidence_state: "verified", supersession_state: "unknown" },
        { id: "e2", document_id: "c2", page_start: 5, exact_quote: "y", evidence_state: "verified", supersession_state: "current" },
        { id: "e3", document_id: "c3", page_start: 6, exact_quote: "z", evidence_state: "proposed", supersession_state: "unknown" },
        { id: "e4", document_id: "c4", page_start: 7, exact_quote: "w", evidence_state: "rejected", supersession_state: "unknown" },
      ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const notes = (await screen.findAllByTestId("evidence-needs-confirm")).map((node) => node.textContent);
    // the kept passage and the one not yet kept, both with an unconfirmed source; not the confirmed one, not the rejected one
    expect(notes).toEqual([
      "It is used in a reply once its document is confirmed under Documents, Details.",
      "To use it in a reply: keep it, and confirm its document under Documents, Details.",
    ]);
  });

  it("has no send button, and the AI gets only the documents the engineer ticks", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, status: "approved", confirmed_question: "What applies?", evidence: [{ id: "e1", document_id: "contract-1", page_start: 1, exact_quote: "x", evidence_state: "verified", supersession_state: "current" }],
      claude_documents: { contracts: [{ document_id: "contract-1", name: "contract-1" }], standards: [], waiting_revision: 0 } } });
    api.generateDraft.mockResolvedValue({ ok: true, data: query });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByText("Coating question", { selector: "h2" });
    expect(screen.queryByText("Send approved response")).toBeNull();
    expect(screen.getByText(/The app never emails the contractor/)).toBeTruthy(); // the owner has not approved sending (27 Nov wording)
    fireEvent.click(screen.getByLabelText("contract-1"));
    fireEvent.click(screen.getByText("Write the reply again"));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", ["contract-1"]));
  });

  it("shows the server's refusal when the AI is chosen for the draft", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, confirmed_question: "What applies?" } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByText("Coating question", { selector: "h2" });
    fireEvent.click(screen.getByText("Write the reply again"));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", []));
    expect((await screen.findByRole("alert")).textContent).toContain("not enabled on this server");
  });

  it("finishes the Gmail connection from the app's own return page, clears the address bar and says the admin line", async () => {
    api.completeGmail.mockResolvedValue({ ok: true, data: { result: "admin_must_allow", mailbox_id: null } });
    window.history.replaceState(null, "", "/technicalQueries/gmail-return?code=one-time&state=abc");
    render(<TechnicalQueriesView queryId="gmail-return" />);
    await waitFor(() => expect(api.completeGmail).toHaveBeenCalledWith({ code: "one-time", state: "abc", error: null }));
    expect(window.location.search).toBe("");
    expect(window.location.pathname).toBe("/technicalQueries");
    expect((await screen.findByRole("alert")).textContent).toBe("Your company's Google admin must allow this app.");
  });

  it("posts the Gmail return once even when the effect runs twice (React StrictMode, as on the dev build)", async () => {
    api.completeGmail.mockClear();
    api.completeGmail.mockResolvedValue({ ok: true, data: { result: "connected", mailbox_id: "mb" } });
    window.history.replaceState(null, "", "/technicalQueries/gmail-return?code=one-time&state=abc");
    render(<StrictMode><TechnicalQueriesView queryId="gmail-return" /></StrictMode>);
    await waitFor(() => expect(api.completeGmail).toHaveBeenCalled());
    expect(api.completeGmail).toHaveBeenCalledTimes(1);
    expect(api.completeGmail).toHaveBeenCalledWith({ code: "one-time", state: "abc", error: null });
    await screen.findByText("Gmail is connected. Choose the label to import below.");
    expect(screen.queryByText(/requires code and state/)).toBeNull();
  });

  it("says an unfiled mailbox attachment is kept out of the library and files it only when the engineer chooses a role", async () => {
    const withFile = { ...query, messages: [{ id: "m1", from_address: "a@b.example", to_addresses: [], cc_addresses: [], sent_at: null, received_at: "x", subject: "s", body: "b", raw_message_hash: null, attachments: [{ id: "a1", filename: "query.pdf", size_bytes: 10, document_id: "d1", filed_at: null, scan_status: "static_check_clean", parse_status: "ready" }] }] };
    api.get.mockResolvedValue({ ok: true, data: withFile });
    api.fileIntoLibrary.mockResolvedValue({ ok: true, data: { ...withFile, messages: [{ ...withFile.messages[0], attachments: [{ ...withFile.messages[0].attachments[0], filed_at: "2026-11-26T00:00:00Z" }] }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("attachment-unfiled")).textContent).toContain("kept out of the library");
    // the paper opens by the query's own route (the general document route says 404 for an unfiled attachment)
    // twice since 23 Dec 2026: under the question (the original document) and in the e-mail part, the same route
    expect(screen.getAllByRole("link", { name: "query.pdf" }).map((a) => a.getAttribute("href"))).toEqual(Array(2).fill("/api/technical-queries/q1/attachments/a1/original"));
    fireEvent.change(screen.getByLabelText("Role to add this file under"), { target: { value: "SPECIFICATION" } });
    fireEvent.click(screen.getByText("File into the library"));
    expect(api.fileIntoLibrary).not.toHaveBeenCalled(); // asked in the page first
    fireEvent.click(await screen.findByText("Yes, file it"));
    await waitFor(() => expect(api.fileIntoLibrary).toHaveBeenCalledWith("q1", "a1", "SPECIFICATION"));
    await waitFor(() => expect(screen.queryByTestId("attachment-unfiled")).toBeNull());
  });

  it("creates a query by hand with its papers, with no mailbox", async () => {
    api.createByHand.mockResolvedValue({ ok: true, data: { item: { ...query, id: "q2", subject: "By hand", status: "drafting", drafts: [] }, uploaded: 1 } });
    const editable = { ...query, status: "awaiting_review" };
    api.get.mockResolvedValue({ ok: true, data: editable });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await waitFor(() => { const found = document.querySelector("#technical-query-answer"); expect(found).not.toBeNull(); return found as HTMLTextAreaElement; });
    fireEvent.change(box, { target: { value: "Typed for another query." } });
    fireEvent.click(await screen.findByText("New query")); // the toolbar (owner, 27 Nov 2026)
    fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "By hand" } });
    fireEvent.change(screen.getByLabelText("The question, as asked"), { target: { value: "Is it allowed?" } });
    fireEvent.click(screen.getByText("Create query"));
    await waitFor(() => expect(api.createByHand).toHaveBeenCalledTimes(1));
    // words typed for the query that was open never stand in the new one's editor
    await waitFor(() => expect((document.querySelector("#technical-query-answer") as HTMLTextAreaElement).value).toBe(""));
    const form = api.createByHand.mock.calls[0][0] as FormData;
    expect(form.get("subject")).toBe("By hand");
    expect(form.get("body")).toBe("Is it allowed?");
  });

  it("activates the label with an in-page confirm, saves first, and shows the import progress, the failures by subject and the last check", async () => {
    const pending = { id: "mb", email: "box@example.test", connection_state: "needs_label", label_id: null };
    api.mailboxes.mockResolvedValueOnce({ ok: true, data: { items: [pending] } });
    api.gmailLabels.mockResolvedValue({ ok: true, data: { items: [{ id: "L1", name: "Technical queries", type: "user" }] } });
    api.activateGmailLabel.mockResolvedValue({ ok: true, data: { imported: 0, connection_state: "active", import_job: "j1" } });
    const running = { id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: "2026-11-26T01:20:00Z",
      import_job: { id: "j1", kind: "import", state: "running", total: 35, done: 12, failed: 1, error: null, failures: [{ subject: "Invented subject one", reason: "the message could not be imported (ValueError)" }] } };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [running] } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    fireEvent.click(await screen.findByText("Choose label"));
    fireEvent.click(await screen.findByText("Activate selected label"));
    expect(api.activateGmailLabel).not.toHaveBeenCalled(); // an in-page question first, never the browser's box
    fireEvent.click(await screen.findByText("Yes, save and start the import"));
    await waitFor(() => expect(api.activateGmailLabel).toHaveBeenCalledWith("mb", "L1"));
    expect((await screen.findByTestId("import-progress")).textContent).toContain("read 12 of 35 messages, 12 imported, 1 failed");
    expect(screen.getByTestId("import-failures").textContent).toContain("Invented subject one");
    expect(screen.getByTestId("last-checked").textContent).toMatch(/26 Nov 2026, \d{2}:\d{2}( \S+)?/);
  });

  it("says the finished import with every count's boundary: messages, queries, imported, our replies kept apart (first live import said 'imported 77 of 77' for 36)", async () => {
    const job = { id: "j", kind: "import", state: "done", total: 7, done: 7, failed: 0, error: null, failures: [], imported: 3, queries: 2,
      skipped: { "our replies, added to their query (sent by us)": 3, "sent from this mailbox, with no query of its thread or number yet": 1 } };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [{ id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null, import_job: job }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    expect((await screen.findByTestId("import-done")).textContent).toBe(
      "Import finished: 7 messages in 2 queries: 3 imported, 3 our replies, added to their query (sent by us), 1 sent from this mailbox, with no query of its thread or number yet.",
    );
  });

  it("never says 'imported 77 of 77' for an import that ran before the reasons were counted: it says what is stored", async () => {
    const old = { id: "j", kind: "import", state: "done", total: 77, done: 77, failed: 0, error: null, failures: [], imported: 77, skipped: {}, queries: 33, messages: 36, reasons_recorded: false };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [{ id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null, import_job: old }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    const said = (await screen.findByTestId("import-done")).textContent;
    expect(said).toBe("Import finished: processed 77 messages; 36 stored as messages of 33 queries; the reason the other 41 were not stored was not recorded for this import (it ran before this was counted).");
    expect(said).not.toMatch(/imported 77/);
  });

  it("hides 'Gmail is connected. Choose the label...' once a label is active (owner's screenshot during the import)", async () => {
    api.completeGmail.mockResolvedValue({ ok: true, data: { result: "connected", mailbox_id: "mb" } });
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [{ id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null, import_job: null }] } });
    window.history.replaceState(null, "", "/technicalQueries/gmail-return?code=one-time&state=abc");
    render(<TechnicalQueriesView queryId="gmail-return" />);
    await waitFor(() => expect(api.completeGmail).toHaveBeenCalled());
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    await screen.findByTestId("mailbox-status");
    expect(screen.queryByText("Gmail is connected. Choose the label to import below.")).toBeNull();
  });

  it("says the list is loading, never that nothing was imported, until the list has come", async () => {
    let arrive: (value: unknown) => void = () => undefined;
    api.list.mockReturnValue(new Promise((resolve) => { arrive = resolve; }));
    render(<TechnicalQueriesView />);
    expect(await screen.findByText("Loading queries")).toBeTruthy();
    expect(screen.queryByText("No technical queries have been imported.")).toBeNull();
    arrive({ ok: true, data: { items: [], visible_total: 0 } });
    expect(await screen.findByText("No technical queries have been imported.")).toBeTruthy();
  });

  it("fills the list while the import runs, and never says nothing was imported then", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const running = { id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null,
        import_job: { id: "j", kind: "import", state: "running", total: 77, done: 12, failed: 0, error: null, failures: [], imported: 12 } };
      api.mailboxes.mockResolvedValue({ ok: true, data: { items: [running] } });
      api.list.mockResolvedValue({ ok: true, data: { items: [] } });
      render(<TechnicalQueriesView queryId="q1" />);
      expect(await screen.findByText("The import is running: queries appear here as their messages arrive.")).toBeTruthy();
      expect(screen.queryByText("No technical queries have been imported.")).toBeNull();
      api.list.mockClear();
      api.list.mockResolvedValue({ ok: true, data: { items: [{ ...query, id: "q-new", subject: "Arrived during the import" }] } });
      await vi.advanceTimersByTimeAsync(3100);
      await waitFor(() => expect(api.list).toHaveBeenCalled());
      expect(await screen.findByText("Arrived during the import")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("folds a long To/Cc list to one count line and says when the question is in the attachment, not the email text (lead-4, 26 Nov 2026)", async () => {
    const people = Array.from({ length: 43 }, (_, n) => `person${n}@invented.example`);
    const message = { id: "m", from_address: "x@example.test", to_addresses: people.slice(0, 3), cc_addresses: people.slice(3), sent_at: null, received_at: "x", subject: "s", body: "b", raw_message_hash: null, attachments: [] };
    const note = "No question in the email text. The question is in the attachment: form.docx; the proposed question below comes from it.";
    api.get.mockResolvedValue({ ok: true, data: { ...query, extracted_question: "From: someone", extracted_question_main: "", email_question_note: note, messages: [message] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByText(note)).toBeTruthy();
    expect(screen.getAllByTestId("mail-people").map((p) => p.textContent)).toEqual(["To/Cc: 43 people"]);
    expect(screen.queryByText("From: someone")).toBeNull();
    expect(peopleLine(["a@x.example"], ["b@x.example"]).lines).toEqual(["To: a@x.example", "CC: b@x.example"]);
  });

  it("says how many of the query's attachments were read and names each one not read with why (nothing silently missing)", async () => {
    const att = (filename: string, media_type: string, read: boolean) => ({ id: filename, filename, media_type, size_bytes: 1, document_id: read ? "d" : null, scan_status: read ? "static_check_clean" : "pending", parse_status: read ? "ready" : "pending" });
    const message = { id: "m", from_address: "x@example.test", to_addresses: [], cc_addresses: [], sent_at: null, received_at: "x", subject: "s", body: "b", raw_message_hash: null,
      attachments: [att("query.pdf", "application/pdf", true), att("logo.png", "image/png", false), att("answer.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", false), att("calc.xlsm", "application/vnd.ms-excel.sheet.macroenabled.12", false)] };
    api.get.mockResolvedValue({ ok: true, data: { ...query, messages: [message] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("attachments-read");
    expect(box.textContent).toContain("1 of 4 attachments read.");
    expect(box.textContent).toContain("logo.png: picture, not read");
    expect(box.textContent).toContain("answer.docx: Word, not read yet");
    expect(box.textContent).toContain("calc.xlsm: macro file, not opened");
    expect(box.textContent).not.toContain("query.pdf");
    expect(attachmentsRead([{ attachments: [att("query.pdf", "application/pdf", true), { ...att("logo1.png", "image/png", false), inline_picture: 1 }, { ...att("logo2.gif", "image/gif", false), inline_picture: 1 }] }])?.line)
      .toBe("1 of 1 attachment read; 2 signature pictures, not attachments");
    // a picture no other query's mail holds may be a sketch: it is named, not called a signature (28 Dec 2026)
    const drawn = attachmentsRead([{ attachments: [att("query.pdf", "application/pdf", true), { ...att("image001.png", "image/png", false), inline_picture: 1, picture_not_read: true }, { ...att("logo2.gif", "image/gif", false), inline_picture: 1 }] }]);
    expect(drawn?.line).toBe("1 of 1 attachment read; 1 picture in the e-mail itself, not read; 1 signature picture, not attachments");
    expect(drawn?.notRead).toEqual([{ filename: "image001.png", why: "picture in the e-mail itself, not read" }]);
    expect(notReadWhy({ filename: "many.pdf", document_id: null, parse_status: "split", scan_status: "static_check_passed" })).toContain("each one now has its own entry");
    const opened = { filename: "papers.zip", document_id: null, parse_status: "pending", scan_status: "zip_opened" };
    expect(notReadWhy(opened)).toBeNull();
    expect(attachmentsRead([{ attachments: [opened, { filename: "form.pdf", document_id: "d1", parse_status: "ready", scan_status: "static_check_clean" }] }])?.line).toBe("1 of 1 attachment read");
    expect(notReadWhy({ filename: "papers.zip", document_id: null, parse_status: "pending", scan_status: "zip_not_opened", scan_detail: "it is locked with a password" })).toBe("zip file, not opened: it is locked with a password");
    // a file the app could not take in is named with its reason, never "not read yet" (28 Dec 2026)
    expect(notReadWhy({ filename: "broken.pdf", document_id: null, parse_status: "pending", scan_status: "static_check_unreadable", scan_detail: "That file is not a PDF" })).toBe("not stored and not read: That file is not a PDF. Open the e-mail itself");
    expect(notReadWhy({ filename: "checked.pdf", document_id: "d1", parse_status: "pending", scan_status: "static_check_unreadable", scan_detail: "[]" })).toBe("PDF, could not be checked");
    expect(notReadWhy({ filename: "old.doc", document_id: null, parse_status: "pending", scan_status: "pending" })).toBe("older Word format (.doc), not read: save it as .docx");
    expect(notReadWhy({ filename: "x.docx", document_id: null, parse_status: "pending", scan_status: "static_check_flagged" })).toBe("Word with active content, its text is not used");
    // a paper whose reading a person stopped is said so, never "not read yet" (owner order of 2 Dec 2026)
    expect(notReadWhy({ filename: "form.pdf", document_id: "d1", parse_status: "stopped", scan_status: "not_scanned" })).toBe("this attachment was stopped before it was fully read");
  });

  it("folds a mail's signature and notices behind 'show', and says each attachment's true state (never 'pending upload' for a picture)", async () => {
    const message = { id: "m", from_address: "x@example.test", to_addresses: [], cc_addresses: [], sent_at: null, received_at: "x", subject: "s", raw_message_hash: null,
      body: "Invented question?\n\nBest regards,\nInvented notice", body_main: "Invented question?", body_folded: "Best regards,\nInvented notice",
      attachments: [{ id: "a", filename: "logo.png", media_type: "image/png", size_bytes: 1, document_id: null, scan_status: "pending", parse_status: "pending" }] };
    api.get.mockResolvedValue({ ok: true, data: { ...query, messages: [message] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const folded = await screen.findByTestId("mail-folded");
    expect(folded.tagName).toBe("DETAILS");
    expect(folded.hasAttribute("open")).toBe(false);
    expect(folded.textContent).toContain("Invented notice");
    expect(screen.getByTestId("attachment-state").textContent).toBe("not read: picture, not read");
    expect(document.body.textContent).not.toContain("pending upload");
  });

  it("keeps the detail inside the window and brings it into view when a query is clicked, on any window (23 Dec 2026)", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...query, id: "q1", subject: "First" }, { ...query, id: "q2", subject: "Second" }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByText("Second"));
    await waitFor(() => expect(scroll.mock.calls.length).toBeGreaterThanOrEqual(2)); // the page top on arrival, then the detail
    const region = screen.getByRole("region", { name: "Technical Queries and CFCs" });
    expect(region.className).toContain("minmax(0,1fr)");
  });

  it("marks our own reply in a query's thread 'Sent by us'", async () => {
    const message = (id: string, inbound: number) => ({ id, is_inbound: inbound, from_address: "x@example.test", to_addresses: [], cc_addresses: [], sent_at: null, received_at: "x", subject: "s", body: "b", raw_message_hash: null, attachments: [] });
    api.get.mockResolvedValue({ ok: true, data: { ...query, messages: [message("in", 1), message("ours", 0)] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findAllByTestId("sent-by-us")).length).toBe(1);
  });

  it("marks our mail to the reviewing engineer as an internal review, never as sent to the contractor", async () => {
    const message = (id: string, more: object) => ({ id, is_inbound: 0, from_address: "x@example.test", to_addresses: [], cc_addresses: [], sent_at: null, received_at: "x", subject: "s", body: "b", raw_message_hash: null, attachments: [], ...more });
    api.get.mockResolvedValue({ ok: true, data: { ...query, messages: [message("a", { internal_review: true }), message("b", { internal_review: false })] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findAllByTestId("sent-by-us")).map((e) => e.textContent)).toEqual(["Internal review. Not sent to the contractor", "Sent by us"]);
  });

  it("imports the label again only after saying what it will do, in the page", async () => {
    const active = { id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null, import_job: { id: "j", kind: "import", state: "done", total: 77, done: 77, failed: 0, error: null, failures: [] } };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [active] } });
    api.importAgain.mockResolvedValue({ ok: true, data: { import_job: "j2" } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    fireEvent.click(await screen.findByText("Import the label again"));
    expect(api.importAgain).not.toHaveBeenCalled();
    expect(screen.getByTestId("confirm-import-again").textContent).toContain("reads all 77 emails of the label again");
    fireEvent.click(screen.getByText("Yes, read the label again"));
    await waitFor(() => expect(api.importAgain).toHaveBeenCalledWith("mb"));
  });

  it("offers the contractor code in the number first and says 'contractor not set' instead of 'Unknown'", async () => {
    api.routingRules.mockResolvedValue({ ok: true, data: { items: [] } });
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...query, id: "q1", subject: "Unmapped", contractor_name: null }] } });
    render(<TechnicalQueriesView queryId="q1" isAdmin />);
    // a short chip on the row, the full sentence on hover (owner, 27 Nov 2026)
    // said once above the list (H's audit, 27 Nov 2026 (d)), not as a chip on every row
    expect((await screen.findByTestId("no-contractor-note")).textContent).toMatch(/Add the contractor.s code once, under More, .Rules for who it goes to.\. Every query with that code then gets its contractor\./);
    expect(screen.queryByText(/Unknown contractor/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    const options = Array.from((screen.getByLabelText("Rule type") as HTMLSelectElement).options).map((o) => o.textContent);
    expect(options[0]).toBe("Contractor code in the number");
    expect(options).toContain("Discipline code");
  });

  it("prepares every unprepared query only after saying how many and how long, then shows how many are left", async () => {
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [] } });
    api.prepareAllPlan.mockResolvedValue({ ok: true, data: { unprepared: 33, minutes_each: 5, waiting_or_running: 0 } });
    api.prepareAllStart.mockResolvedValue({ ok: true, data: { unprepared: 0, minutes_each: 5, waiting_or_running: 33, queued_now: 33 } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByText("Find the sources for every query not prepared yet")); // in More (owner, 27 Nov 2026)
    expect((await screen.findByTestId("confirm-prepare-all")).textContent).toContain(
      "33 queries are not prepared yet, or were prepared by older question rules with no confirmed question (their question is proposed again from the attached form): about 5 min each (measured on the last prepared queries), one at a time in the background. Prepared queries and confirmed questions are kept.",
    );
    expect(api.prepareAllStart).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Yes, prepare them"));
    expect((await screen.findByTestId("prepare-all-progress")).textContent).toContain("33 still to do");
  });

  it("shows the redraft block in More for an administrator only, and sends the chosen cap", async () => {
    const status = { run: null, candidates: 71, max_per_run: 25, app: null };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(status), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [] } });
    const { unmount } = render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByTestId("redraft-local")).toBeTruthy();
    const pick = screen.getByLabelText("How many in this run") as HTMLSelectElement;
    expect(pick.value).toBe("3");
    await screen.findByTestId("redraft-waiting");
    fireEvent.change(pick, { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Let the AI write them" }));
    await waitFor(() => expect((fetchMock.mock.calls as unknown as [string, RequestInit?][]).some(([, init]) => init?.method === "POST")).toBe(true));
    const post = (fetchMock.mock.calls as unknown as [string, RequestInit?][]).find(([, init]) => init?.method === "POST") as [string, RequestInit];
    expect(JSON.parse(String(post[1].body))).toEqual({ cap: 10 });
    unmount();
    api.mailboxes.mockResolvedValue({ ok: false, error: { message: "no" } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("evidence-coverage");
    expect(screen.queryByTestId("redraft-local")).toBeNull();
    vi.unstubAllGlobals();
  });

  it("has a Check now button that queues one poll", async () => {
    const active = { id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null, import_job: { id: "j", kind: "import", state: "done", total: 3, done: 3, failed: 0, error: null, failures: [] } };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [active] } });
    api.checkNow.mockResolvedValue({ ok: true, data: { import_job: "j2" } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    expect((await screen.findByTestId("import-done")).textContent).toBe("Import finished: 3 messages: 3 imported.");
    fireEvent.click(await screen.findByText("Check now"));
    await waitFor(() => expect(api.checkNow).toHaveBeenCalledWith("mb"));
  });

  it("says a waiting import will try again by itself and keeps Check now usable", async () => {
    const waiting = { id: "mb", email: "box@example.test", connection_state: "active", label_id: "L1", last_checked_at: null,
      import_job: { id: "j", kind: "import", state: "queued", total: 0, done: 0, failed: 0, error: "Gmail could not be read just now. It will try again by itself, or use Check now.", failures: [] } };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [waiting] } });
    api.checkNow.mockResolvedValue({ ok: true, data: { import_job: "j" } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    await waitFor(() => expect(screen.getAllByRole("alert").some((a) => (a.textContent ?? "").includes("try again by itself"))).toBe(true));
    expect(screen.queryByTestId("import-progress")).toBeNull();
    fireEvent.click(await screen.findByText("Check now"));
    await waitFor(() => expect(api.checkNow).toHaveBeenCalledWith("mb"));
  });

  it("says why a stopped mailbox is not checked, and offers Check now (error) or Connect Gmail again", async () => {
    const stopped = { id: "mb", email: "box@example.test", connection_state: "error", label_id: "L1", last_checked_at: null, status_note: "Gmail could not be read after several tries, so the checking stopped.", import_job: null };
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [stopped] } });
    api.checkNow.mockResolvedValue({ ok: true, data: { import_job: "j" } });
    render(<TechnicalQueriesView queryId="q1" />);
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    expect((await screen.findByTestId("mailbox-stopped")).textContent).toContain("is not being checked. Gmail could not be read after several tries");
    fireEvent.click(await screen.findByText("Check now"));
    await waitFor(() => expect(api.checkNow).toHaveBeenCalledWith("mb"));
    expect(screen.getByText("Connect Gmail again")).toBeTruthy();
  });

  it("lists type, discipline, number and title, flags a subject with no number, and filters by them", async () => {
    const withRef = { ...query, id: "q1", subject: "PRJ-CON-CO-TQ-12 - PIPING_a_Coating question", ref_type: "TQ", ref_number: "12", discipline_code: "PIPING", title_short: "Coating question", needs_person: 0 };
    const noRef = { ...query, id: "q2", subject: "Please advise", needs_person: 1 };
    api.list.mockResolvedValue({ ok: true, data: { items: [withRef, noRef] } });
    render(<TechnicalQueriesView queryId="q1" />);
    // the row's tag, discipline and short title; a subject with no number gets a short chip, the sentence on hover (owner, 27 Nov 2026)
    expect((await screen.findAllByTestId("query-tag")).map((t) => t.textContent)).toEqual(["TQ-12"]);
    expect(screen.getByText("PIPING")).toBeTruthy();
    expect(within(screen.getByLabelText("Technical query list")).getByText("Coating question")).toBeTruthy();
    // "No query number" is said once, in the count line, not as a chip on the row (owner's written order, 27 Nov 2026 10:59)
    expect(screen.queryAllByTestId("problem-chip")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    expect(screen.getByTestId("count-line").textContent).toContain("1 of them needs a query number");
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "CFC" } });
    fireEvent.change(screen.getByLabelText("Discipline code"), { target: { value: "civil" } });
    fireEvent.change(screen.getByLabelText("Running number"), { target: { value: "7" } });
    fireEvent.click(screen.getByLabelText(/Needs a person/));
    api.list.mockClear();
    fireEvent.click(screen.getByText("Refresh and apply filters"));
    await waitFor(() => expect(api.list).toHaveBeenCalledWith(expect.objectContaining({ ref_type: "CFC", discipline: "civil", number: "7", needs_person: true })));
    expect(screen.getByRole("button", { name: "Filters (4 active)" })).toBeTruthy();
  });

  it("folds the filters behind one button, closed on arrival, with no send-only status, and puts the mailbox and the list first", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    api.list.mockResolvedValue({ ok: true, data: { items: [{ ...query, id: "q1", subject: "First query" }] } });
    api.mailboxes.mockResolvedValue({ ok: true, data: { items: [] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByText("First query")).toBeTruthy();
    expect(scroll).toHaveBeenCalled(); // the page opens at its top
    expect(screen.queryByLabelText("Status")).toBeNull(); // folded: none of the fields shows
    expect(screen.queryByLabelText("Contractor", { selector: "#query-contractor-filter" })).toBeNull();
    const toggle = screen.getByRole("button", { name: "Filters" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(await screen.findByTestId("mailbox-chip")); // the mailbox details sit behind its chip (owner, 27 Nov 2026)
    const connect = await screen.findByText("Connect Gmail");
    const list = screen.getByLabelText("Technical query list");
    expect(connect.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); // Connect Gmail comes before the list
    expect(toggle.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const options = Array.from((screen.getByLabelText("Status") as HTMLSelectElement).options).map((option) => option.textContent);
    expect(options).toContain("Awaiting review");
    expect(options).not.toContain("Sent");
  });

  it("reads top to bottom (owner, 26 Nov 2026 22:41; Part 3, 27 Nov): one sentence, the ask, the reply, what the sources say, then everything else folded", async () => {
    render(<TechnicalQueriesView queryId="q1" />);
    const headline = await screen.findByTestId("query-headline");
    const question = screen.getByRole("heading", { name: "Contractor\u2019s question" });
    const sources = screen.getByRole("heading", { name: "Contractual basis" });
    const reply = screen.getByRole("heading", { name: /^Proposed COMPANY response/ });
    const more = screen.getByTestId("more-actions");
    const evidence = screen.getByTestId("tq-folded-evidence");
    const who = screen.getByTestId("who-it-goes-to");
    const email = screen.getByTestId("tq-folded-email-question");
    const mail = screen.getByTestId("tq-folded-mail");
    const history = screen.getByTestId("review-history");
    const before = (a: Node, b: Node) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    // owner, 23 Dec 2026: the contractor's question, the proposed COMPANY response, then its contractual basis
    const order = [headline, question, reply, sources, more, evidence, who, email, mail, history];
    expect(order.slice(1).map((part, i) => before(order[i], part))).toEqual(order.slice(1).map(() => true));
    for (const part of [more, evidence, who, email, mail, history]) {
      expect(part.tagName).toBe("DETAILS");
      expect((part as HTMLDetailsElement).open).toBe(false); // folded on arrival
    }
    expect(within(more).getByRole("button", { name: "Write the reply again" })).toBeTruthy(); // the other actions are there, folded
    expect(within(screen.getByTestId("team-notes")).getByTestId("evidence-coverage")).toBeTruthy(); // the search note is in the one notes fold
  });

  it("says why no question was proposed from the attachment, never silently (lead-4, 26 Nov 2026)", () => {
    expect(proposalNoteWords("none_found", true)).toBe("The AI found no separate question in the attached file. The question below is copied from the form. Please check it.");
    expect(proposalNoteWords("not_on_page", false)).toMatch(/not word for word on the page, so none was kept\. Read the attached file below and type the question\./);
    expect(proposalNoteWords("model_unavailable", false)).toMatch(/^The AI did not answer, so it suggested no question from the attached file\./);
    expect(proposalNoteWords(null, true)).toBeNull();
  });

  it("shows the mail's received time and the confirmation time with their zone, never the stored UTC text (lead-4, 26 Nov 2026)", async () => {
    const at = "2026-11-20T08:30:00Z";
    const mail = { id: "m1", received_at: at, from_address: "contractor@example.test", to_addresses: [], cc_addresses: [], subject: "Invented", body: "Invented.", attachments: [] };
    api.get.mockResolvedValue({ ok: true, data: { ...query, confirmed_question: "Invented?", confirmed_question_at: at, messages: [mail] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect(await screen.findByText(`Received: ${formatWhen(at)}`)).toBeTruthy();
    expect(screen.getByText(new RegExp(`Checked by an engineer on ${formatWhen(at).replace(/[+]/g, "\\+")}`))).toBeTruthy();
    expect(screen.queryByText(new RegExp(at))).toBeNull();
  });

  it("an administrator confirms a source document in place: the same request as Save details, then the query is read again (F's click count)", async () => {
    const unconfirmed = { ...query, evidence: [{ id: "e1", document_id: "c1", page_start: 4, exact_quote: "x", evidence_state: "verified", supersession_state: "unknown" }] };
    const confirmed = { ...unconfirmed, evidence: [{ ...unconfirmed.evidence[0], supersession_state: "current" }] };
    api.get.mockResolvedValueOnce({ ok: true, data: unconfirmed }).mockResolvedValue({ ok: true, data: confirmed });
    cls.ofDocument.mockResolvedValue({ ok: true, data: { document_role: "CONTRACT_DOCUMENT", title: " Invented Schedule ", equipment_tags: ["P-1"], doc_type: null, discipline: null, doc_class: null, subjects: [] } });
    cls.confirm.mockResolvedValue({ ok: true, data: {} });
    render(<TechnicalQueriesView queryId="q1" isAdmin />);
    // the button says what it does and why, in one line beside it (owner, 27 Nov 2026)
    expect((await screen.findByTestId("confirm-source-hint")).textContent).toBe(CONFIRM_SOURCE_HINT);
    fireEvent.click(await screen.findByTestId("confirm-source"));
    await waitFor(() => expect(cls.confirm).toHaveBeenCalledTimes(1));
    const [id, body] = cls.confirm.mock.calls[0];
    expect(id).toBe("c1");
    expect(body).toMatchObject({ document_role: "CONTRACT_DOCUMENT", title: "Invented Schedule", equipment_tags: ["P-1"], revision: null });
    await waitFor(() => expect(screen.queryByTestId("evidence-needs-confirm")).toBeNull()); // read again: now counts for a draft
  });

  it("says what Confirm does once per page, beside its first button, however many documents wait (builder A's walk, 27 Nov 2026)", async () => {
    const docs = ["c1", "c2", "c3"].map((d, i) => ({ id: `e${i}`, document_id: d, page_start: 4, exact_quote: "x", evidence_state: "verified", supersession_state: "unknown" }));
    api.get.mockResolvedValue({ ok: true, data: { ...query, evidence: docs } });
    render(<TechnicalQueriesView queryId="q1" isAdmin />);
    await waitFor(() => expect(screen.getAllByTestId("confirm-source")).toHaveLength(3)); // one button per document, as before
    expect(screen.getAllByTestId("confirm-source-hint")).toHaveLength(1);
  });

  it("someone who may not confirm sees the way to do it, not a button", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, evidence: [{ id: "e1", document_id: "c1", page_start: 4, exact_quote: "x", evidence_state: "verified", supersession_state: "unknown" }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    expect((await screen.findByTestId("evidence-needs-confirm")).textContent).toContain("under Documents, Details");
    expect(screen.queryByTestId("confirm-source")).toBeNull();
    expect(screen.queryByTestId("confirm-source-hint")).toBeNull(); // no button, so no hint for it
  });

  it("with the server's ready state: says where the sources and the draft stand, who wrote the draft, and saves an edit without confirming", async () => {
    const ready = { question: "See attached.\n1. What is the minimum coating thickness?", question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "ready", draft_fresh: true, draft_note: null, marks: ["Invented server mark"] };
    const drafted = { ...query, ready, drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: "[]", model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    api.saveQuestion.mockResolvedValue({ ok: true, data: { ...drafted, ready: { ...ready, evidence: "refreshing" } } });
    render(<TechnicalQueriesView queryId="q1" />);
    // beside the reply, in plain sight, which engine wrote it (owner's second reviewer, 1 Dec 2026; the "earlier version" words of #2318)
    const engine = await screen.findByTestId("draft-engine");
    expect(engine.textContent).toBe("Written by the AI on this computer (earlier version, invented-small:9b).");
    expect(engine.closest("[data-testid=team-notes]")).toBeNull();
    // THE MODEL NAMED ONCE (owner, 22 Dec 2026): the closed "How this was made" fold does not say it a second time while it is
    // beside the reply (this replaces #2318's "also inside the fold"; the coordinator's rule for the merge)
    expect(screen.getAllByText("Written by the AI on this computer (earlier version, invented-small:9b).")).toHaveLength(1);
    cleanup();
    // an old reply whose rewrite stopped: no engine line (it would read as the author of a live reply); who wrote it is then in the
    // closed "How this was made" fold, one click away, never lost
    api.get.mockResolvedValue({ ok: true, data: { ...drafted, ready: { ...ready, draft_old: true, draft_note: "Invented note." } } });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("reply-old");
    expect(screen.queryByTestId("draft-engine")).toBeNull();
    const made = await screen.findByTestId("how-made");
    expect(made.tagName).toBe("DETAILS");
    expect((made as HTMLDetailsElement).open).toBe(false);
    expect(within(made).getAllByTestId("how-made-line").map((l) => l.textContent)).toContain("Written by the AI on this computer (earlier version, invented-small:9b).");
    cleanup();
    api.get.mockResolvedValue({ ok: true, data: drafted });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByTestId("draft-engine");
    expect(screen.getAllByTestId("question-mark").map((m) => m.textContent)).toContain("Invented server mark");
    fireEvent.click(await screen.findByRole("button", { name: "Edit" })); // shown once the ask has filled in
    fireEvent.change(screen.getByLabelText(/Edit the question/), { target: { value: "See attached.\n1. An invented edited request?" } });
    // after saving, the server reports the refresh under way on every read (the page polls while it is)
    api.get.mockResolvedValue({ ok: true, data: { ...drafted, ready: { ...ready, evidence: "refreshing" } } });
    fireEvent.click(screen.getByRole("button", { name: "Save and find the sources again" }));
    await waitFor(() => expect(api.saveQuestion).toHaveBeenCalledWith("q1", "See attached.\n1. An invented edited request?"));
    expect((await screen.findByTestId("ready-line")).textContent).toBe("Finding the sources for this question. The reply follows.");
  });

  it("sources found for an earlier wording are folded apart, never mixed with the current ones (builder A's for_current_question)", async () => {
    api.get.mockResolvedValue({ ok: true, data: { ...query, evidence: [
      { id: "e1", document_id: "c1", page_start: 4, exact_quote: "Invented current quote.", evidence_state: "proposed", supersession_state: "current", for_current_question: true },
      { id: "e2", document_id: "c2", page_start: 9, exact_quote: "Invented earlier quote.", evidence_state: "proposed", supersession_state: "current", for_current_question: false },
    ] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const earlier = await screen.findByTestId("evidence-earlier");
    expect(within(earlier).getByText(/1 source found for an earlier wording of the question/)).toBeTruthy();
    expect(within(earlier).getByText("Invented earlier quote.")).toBeTruthy();
    expect((earlier as HTMLDetailsElement).open).toBe(false);
    expect(screen.getByText("Invented current quote.").closest("[data-testid=evidence-earlier]")).toBeNull();
  });

  it("a long ask from the server is shown whole (owner, 23 Dec 2026); the ones after six can be folded, none dropped", async () => {
    const asks = Array.from({ length: 9 }, (_, i) => `${i + 1}. Invented request ${i + 1}`).join("\n");
    const ready = { question: `About Invented, the contractor asks for the following:\n${asks}`, question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "none", draft_fresh: true, draft_note: null, marks: [] };
    api.get.mockResolvedValue({ ok: true, data: { ...query, ready } });
    render(<TechnicalQueriesView queryId="q1" />);
    const readable = await screen.findByTestId("question-readable");
    const more = within(readable).getByTestId("question-more");
    expect(within(more).getByText("3 more requests")).toBeTruthy();
    expect(within(readable).getAllByRole("listitem")).toHaveLength(9); // all on the page, the last three folded
    expect((more as HTMLDetailsElement).open).toBe(true);
  });

  it("one click keeps the sources the draft cites and rejects the others, in one request, and says what it did", async () => {
    const ev = (id: string, extra: object = {}) => ({ id, document_id: "c1", page_start: 2, exact_quote: `Invented quote ${id}.`, evidence_state: "proposed", supersession_state: "current", for_current_question: true, ...extra });
    const drafted = { ...query, status: "awaiting_review", can_review: true,
      evidence: [ev("e1"), ev("e2"), ev("e3"), ev("e4", { for_current_question: false })],
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 2, exact_quote: "x" }]), model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    api.keepAndReject.mockClear(); api.keepAndReject.mockResolvedValue({ ok: true, data: drafted });
    render(<TechnicalQueriesView queryId="q1" />);
    const row = await screen.findByTestId("keep-cited");
    expect(row.textContent).toContain("Keeps 1 the reply cites and marks the other 2 found as not used (they stay listed).");
    fireEvent.click(within(row).getByRole("button", { name: "Keep the sources the reply cites, do not use the others" }));
    await waitFor(() => expect(api.keepAndReject).toHaveBeenCalledTimes(1));
    expect(api.keepAndReject.mock.calls.map((c) => [c[0], (c[1] as { id: string }[]).map((e) => e.id), (c[2] as { id: string }[]).map((e) => e.id)])).toEqual([["q1", ["e1"], ["e2", "e3"]]]); // never e4 (an earlier wording)
    expect((await screen.findByTestId("keep-cited-done")).textContent).toBe("Kept 1 source the draft cites and marked 2 others as not used. Each can still be changed below before you approve.");
  });

  it("a clause the app found only by its number is shown beside Approve and waits for Keep or Do not use", async () => {
    const drafted = { ...query, status: "awaiting_review", can_review: true,
      evidence: [{ id: "e1", document_id: "c1", page_start: 2, exact_quote: "Invented clause.", evidence_state: "proposed", supersession_state: "current", for_current_question: true }],
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "S1", evidence_id: "e1", document_id: "c1", page: 2, exact_quote: "Invented clause.", suggested: true }]), model: "invented", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    api.classifyEvidence.mockResolvedValue({ ok: true, data: drafted });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("approve-once");
    expect((within(box).getByRole("button", { name: "Approve the reply" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("approve-held").textContent).toBe("Approve opens when you have pressed Keep or Do not use for the clause above.");
    fireEvent.click(within(screen.getByTestId("suggested-clauses")).getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(api.classifyEvidence).toHaveBeenCalledWith("q1", "e1", "verified", "current"));
    expect(api.decide).not.toHaveBeenCalled();
  });

  it("one Approve keeps the cited sources, rejects the others for this question, then approves; said before the press", async () => {
    const ev = (id: string, extra: object = {}) => ({ id, document_id: "c1", page_start: 2, exact_quote: `Invented quote ${id}.`, evidence_state: "proposed", supersession_state: "current", for_current_question: true, ...extra });
    const drafted = { ...query, status: "awaiting_review", can_review: true, evidence: [ev("e1"), ev("e2"), ev("e9", { for_current_question: false })],
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 2, exact_quote: "Invented quote e1." }]), model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    api.keepAndReject.mockClear(); api.keepAndReject.mockResolvedValue({ ok: true, data: drafted });
    api.decide.mockResolvedValue({ ok: true, data: { ...drafted, status: "approved" } });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("approve-once");
    expect(box.textContent).toContain("Approving keeps the 1 source the reply cites. The other 1 found stay listed as not used; nothing is deleted.");
    expect(within(screen.getByTestId("reply-sources")).getByText("Invented quote e1.")).toBeTruthy();
    fireEvent.click(within(box).getByRole("button", { name: "Approve the reply" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("q1", "approve", "d1"));
    expect(api.keepAndReject.mock.calls.map((c) => [c[0], (c[1] as { id: string }[]).map((e) => e.id), (c[2] as { id: string }[]).map((e) => e.id)])).toEqual([["q1", ["e1"], ["e2"]]]); // never e9 (an earlier wording)
  });

  it.each([["the cited one is kept already", "verified", false], ["a suggested clause still waits", "proposed", true]])("no cited source is left to keep (%s): says only what approving does to the undecided others", async (_name, state, suggested) => {
    const ev = (id: string, evidence_state: string) => ({ id, document_id: "c1", page_start: 2, exact_quote: `Invented quote ${id}.`, evidence_state, supersession_state: "current", for_current_question: true });
    api.get.mockResolvedValue({ ok: true, data: { ...query, status: "awaiting_review", can_review: true, evidence: [ev("e1", state), ev("e2", "proposed"), ev("e3", "proposed"), ev("e4", "rejected")],
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 2, exact_quote: "Invented quote e1.", suggested }]), model: "invented", created_at: "2026-01-01T00:00:00Z" }] } });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("approve-once");
    expect(box.textContent).toContain("Approving marks 2 sources, not cited and not decided yet, as not used. Nothing is deleted.");
    expect(box.textContent).not.toContain("Approving keeps");
  });

  it("a reply held for a false quote: Approve is off, the reason is beside it, and nothing is saved", async () => {
    const ev = { id: "e1", document_id: "c1", page_start: 2, exact_quote: "Invented quote e1.", evidence_state: "proposed", supersession_state: "current", for_current_question: true };
    const held = { ...query, status: "awaiting_review", can_review: true, evidence: [ev], ready: { marks: ["A quote in this reply is not in its source."] },
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "1", evidence_id: "e1", document_id: "c1", page: 2, exact_quote: "x" }]), model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: held });
    api.classifyEvidence.mockClear(); api.keepAndReject.mockClear();
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("approve-once");
    expect((within(box).getByRole("button", { name: "Approve the reply" }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(box).getByTestId("approve-held").textContent).toContain("A quote is not in its source");
    expect(api.classifyEvidence).not.toHaveBeenCalled();
    expect(api.keepAndReject).not.toHaveBeenCalled();
  });

  it("22 Dec walk: one page for label and button, no 'page page', a source quote stays exactly as the page has it, an old reply shows no raw markdown", async () => {
    const quote = "flow 10**6 to 10**7 Pa at 15 barg**.";
    const ev = { id: "e1", document_id: "c1", page_start: 4, quote_page_start: 5, pages_label: "page 5", locator: "Invented sheet page", source_name: "Invented spec", exact_quote: quote, evidence_state: "verified", supersession_state: "current", for_current_question: true };
    const e2 = { ...ev, id: "e2", page_start: 7, quote_page_start: 7, pages_label: "page 7", locator: "Invented sheet page", exact_quote: "Invented second quote.", evidence_state: "proposed" };
    const e3 = { ...ev, id: "e3", page_start: 9, quote_page_start: 9, pages_label: "page 9", locator: "page 9", exact_quote: "Invented third quote." };
    const ready = { question: "See attached.\n1. What is the minimum coating thickness?", question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "ready", draft_fresh: true, draft_note: null, marks: [] };
    const answer = "**Old heading**\n* Verify the invented value\n+ 5 bar stays";
    const drafted = { ...query, status: "awaiting_review", ready: { ...ready, draft_old: true }, evidence: [ev, e2, e3],
      drafts: [{ id: "d1", version: 1, answer, assumptions_json: "[]", unresolved_json: "[]", citations_json: JSON.stringify([{ label: "S1", evidence_id: "e1", document_id: "c1", page: 4, exact_quote: quote }, { label: "S2", evidence_id: "e3", document_id: "c1", page: 9, exact_quote: "Invented third quote." }]), model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    render(<TechnicalQueriesView queryId="q1" />);
    const old = await screen.findByTestId("reply-old");
    expect(old.textContent).toContain("Old heading\n• Verify the invented value\n+ 5 bar stays"); // markdown marks off, the plus sign kept
    expect(old.textContent).not.toContain("**");
    // the cited source: the button opens the page the label states (5), not the citation's own 4
    const button = await screen.findByRole("link", { name: "Open page 5" });
    expect(button.getAttribute("href")).toContain("#page=5");
    const card = screen.getAllByTestId("reply-source")[0];
    expect(card.textContent).toContain("[S1]");
    expect(card.textContent).not.toMatch(/page\s+page/i);
    expect(card.textContent).toContain("Invented sheet page 5"); // the locator ends in "page" and the label starts with it: said once
    // a locator that only repeats the page is dropped, in the source row too
    const rows = Array.from(document.querySelectorAll("blockquote"));
    expect(rows.some((b) => b.textContent?.includes("Invented second quote."))).toBe(true);
    expect(rows.every((b) => !/page,\s*page/i.test(b.textContent ?? ""))).toBe(true); // "Invented sheet page" + label "page 7": said once
    const second = screen.getAllByTestId("reply-source")[1];
    expect(second.textContent).toContain("page 9");
    expect(second.textContent).not.toMatch(/page 9,\s*page 9/); // a locator that only repeats the page is dropped
    // a verified quote is page text: shown exactly (a power and a footnote mark are not "markdown"), in the card and in the source row
    expect(card.textContent).toContain(quote);
    expect(rows.some((b) => b.textContent?.includes(quote))).toBe(true);
  });

  it("a refused approval says why right beside the button", async () => {
    const drafted = { ...query, status: "awaiting_review", can_review: true, evidence: [],
      drafts: [{ id: "d1", version: 1, answer: "Invented answer.", assumptions_json: "[]", unresolved_json: "[]", citations_json: "[]", model: "invented-small:9b", system: true }] };
    api.get.mockResolvedValue({ ok: true, data: drafted });
    api.decide.mockResolvedValue({ ok: false, error: { message: "Invented reason: the reply cites no source." } });
    render(<TechnicalQueriesView queryId="q1" />);
    const box = await screen.findByTestId("approve-once");
    fireEvent.click(within(box).getByRole("button", { name: "Approve the reply" }));
    expect((await within(box).findByTestId("approve-refused")).textContent).toBe("Invented reason: the reply cites no source.");
  });
});

describe("the queue's contractor chip (lead-4, 26 Nov 2026)", () => {
  it("names the code printed in the number when no rule names the contractor; never a guessed name", async () => {
    const { problemChips } = await import("./technicalQueryQuestion");
    const named = problemChips({ ref_type: "CFC", contractor_name: "Invented Contractor", contractor_code: "INVCO" });
    expect(named.find((c) => c.words === "No contractor")).toBeUndefined();
    const coded = problemChips({ ref_type: "CFC", contractor_name: null, contractor_code: "INVCO" }).find((c) => c.words === "No contractor");
    expect(coded?.why).toContain("say which contractor the code INVCO is");
    const bare = problemChips({ ref_type: "CFC", contractor_name: null, contractor_code: null }).find((c) => c.words === "No contractor");
    expect(bare?.why).toBe("Under More, “Rules for who it goes to”, add this contractor's code once. Every query with this code then gets it.");
  });
});

/**
 * The opened query in the owner's order (23 Dec 2026): title, the contractor's question, the proposed COMPANY response, its contractual
 * basis, then the actions, each always on the page under its own name; what holds the approval is never inside a closed part.
 * Invented values only.
 */
import { cleanup, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";

const ASK = "1. May the invented lid be round?";
const HOLD = `Invented reason that is long. ${"One sentence has no source that confirms it. ".repeat(5)}`.trim();
const base = {
  id: "q1", subject: "TQ-0099 Invented lid", title_short: "Invented lid", ref_type: "TQ", ref_number: "0099", contractor_name: null, department: null, assignee_user_id: null,
  proposed_question: ASK, proposed_questions: [], status: "awaiting_review", priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null, can_review: true, decisions: [],
  messages: [{ id: "m1", is_inbound: 1, from_address: "a@b.example", to_addresses: [], cc_addresses: [], received_at: "2026-01-01T00:00:00Z", body: "b", raw_message_hash: "h",
    attachments: [{ id: "a1", filename: "invented form.docx", size_bytes: 1, document_id: "d1", filed_at: null, scan_status: "static_check_clean" }] }],
  evidence: [{ id: "e1", document_id: "c1", page_start: 4, source_name: "Invented Schedule", exact_quote: "The lid is round.", evidence_state: "proposed", supersession_state: "unknown", for_current_question: true }],
  drafts: [{ id: "r1", version: 1, answer: "The round lid is accepted.", assumptions_json: "[]", unresolved_json: "[]", model: "claude invented", system: true,
    citations_json: JSON.stringify([{ label: "S1", evidence_id: "e1", document_id: "c1", page: 4, exact_quote: "The lid is round." }]) }],
  ready: { question: ASK, question_source: "proposed", evidence: "ready", evidence_fresh: true, draft: "ready", draft_fresh: true, marks: ["Invented point to check by hand."], approval_hold: HOLD },
};
const FORM = { kind: "word", approved: false, label: "AI draft, to be checked by an engineer", filename: "f.docx", sentence: "Written into: table 1.", placed: "in_form", fallback: null, attachment_id: "a1",
  choices: [], email_enabled: true, email_ready: false, email_why_not: "The reply email is made after an engineer approves the reply.", email_how: "", reply_text: null, email_to: null, email_to_from: "", email_cc: [], email_caution: null };

const api = vi.hoisted(() => ({
  list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(), assignees: vi.fn(), routingRules: vi.fn(), reopenOffers: vi.fn(), returnedDocument: vi.fn(),
}));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: {}, returnedFileHref: (id: string, _a: string, kind: string) => `/invented/${id}/${kind}` }));

const no = { ok: false, error: { message: "no" } };
const open = async (extra: object = {}) => {
  const q = { ...base, ...extra };
  api.list.mockResolvedValue({ ok: true, data: { items: [q] } });
  api.get.mockResolvedValue({ ok: true, data: q });
  render(<TechnicalQueriesView queryId="q1" />);
  await screen.findByTestId("query-kind");
};
const inOrder = (nodes: Node[]) => nodes.slice(1).every((n, i) => (nodes[i].compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0);

describe("the opened query in the owner's order", () => {
  beforeEach(() => {
    api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
    for (const one of [api.mailboxes, api.assignees, api.routingRules]) one.mockResolvedValue(no);
    api.returnedDocument.mockResolvedValue({ ok: true, data: FORM });
  });

  it("title, question with its original document, response, basis, then the four named actions; nothing of it inside a closed part", async () => {
    await open();
    const download = await screen.findByRole("link", { name: "Download Word" });
    expect(screen.getByTestId("query-kind")).toHaveTextContent(/^Technical Query$/);
    const heading = (name: string | RegExp) => screen.getByRole("heading", { name });
    const original = within(screen.getByTestId("original-documents")).getByRole("link", { name: "invented form.docx" });
    expect(original).toHaveAttribute("href", "/api/technical-queries/q1/attachments/a1/original");
    const email = await screen.findByTestId("contractor-later");
    const parts = [heading("TQ-0099: Invented lid"), heading("Contractor\u2019s question"), original, heading(/^Proposed COMPANY response/),
      // what is still open stands straight under the reply (owner, 25 Dec 2026: "fix all"): whoever approves reads it before the sources
      screen.getByTestId("revision-line"), screen.getByTestId("decision-marks"), heading("Contractual basis"), screen.getByTestId("reply-source"), heading("The form and the approval"),
      screen.getByRole("button", { name: "Open form" }), download, heading("Engineering approval"), screen.getByRole("button", { name: "Approve the reply" }), email, screen.getByTestId("query-more")];
    expect(inOrder(parts)).toBe(true);
    for (const part of parts.filter((p) => p !== email).slice(0, -1)) expect((part as HTMLElement).closest("details")).toBeNull();
    // approval first, unchanged: the email waits, and the whole reason that holds the approval is read without a press
    expect(screen.getByRole("button", { name: "Approve the reply" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Prepare email" })).toBeNull(); // one e-mail at a time (owner, 25 Dec 2026)
    expect(screen.getByTestId("approve-held")).toHaveTextContent(HOLD);
    expect(screen.getByTestId("approve-held").closest("details")).toBeNull();
  });

  it("the top of the page never says that nothing is open while the approval is held", async () => {
    await open({ ready: { ...base.ready, marks: [] } });
    const top = screen.getByTestId("what-now");
    expect(top).toHaveTextContent("All that still shuts the approval, beside the Approve button");
    expect(top).not.toHaveTextContent("Read the reply, then approve it");
  });

  it("what COMPANY has written in the form already stands before the app's own response, to compare", async () => {
    await open({ company_text: "Invented words of COMPANY." });
    const own = screen.getByTestId("company-text");
    expect(own).toHaveTextContent("Invented words of COMPANY.");
    expect(inOrder([own, screen.getByRole("heading", { name: /^Proposed COMPANY response/ })])).toBe(true);
  });

  it("the actions keep their place when they are not possible: no reply yet, or the form is switched off", async () => {
    await open({ status: "drafting", drafts: [] });
    for (const name of ["Open form", "Download Word", "Engineering approval", "Prepare email"]) expect(screen.getByRole("button", { name })).toBeDisabled();
    expect(api.returnedDocument).not.toHaveBeenCalled();
  });

  describe("a file nobody has read", () => {
    const UNREAD = "Not read, so this reply does not know what stands in it: list.xlsx. Open it yourself.";
    const ready = { ...base.ready, approval_hold: null, marks: [UNREAD, "Another invented point."] };

    it("stands in plain sight above an approved reply that is not sent, and the approval stays", async () => {
      await open({ status: "approved", ready });
      const line = screen.getByText(UNREAD);
      expect(line.closest("details")).toBeNull();
      expect(screen.getAllByText(UNREAD, { exact: false })).toHaveLength(1); // not a second time in the team notes
      expect(inOrder([screen.getByTestId("before-sending"), screen.getByTestId("what-now"), screen.getByRole("heading", { name: /^Proposed COMPANY response/ })])).toBe(true);
      expect(screen.getByTestId("before-sending")).not.toHaveTextContent("Another invented point");
      expect(within(screen.getByTestId("engineering-approval")).getByRole("button", { name: /Take back the approval/ })).toBeInTheDocument();
    });

    it("is named once, also when the file hangs on the query itself", async () => {
      const attachments = [{ id: "a1", filename: "list.xlsx", media_type: null, size_bytes: 9, document_id: null, parse_status: "pending", scan_status: "pending" }];
      const messages = [{ id: "m1", from_address: "a@vendor.example", to_addresses: [], cc_addresses: [], subject: "s", body: "b", received_at: "2026-12-01T00:00:00Z", is_inbound: 1, attachments }];
      await open({ status: "approved", ready, messages });
      expect(screen.getByTestId("before-sending")).toHaveTextContent("list.xlsx");
      expect(screen.queryByTestId("now-unread")).toBeNull();
      cleanup();
      await open({ status: "approved", ready: { ...ready, marks: [] }, messages });
      expect(screen.getByTestId("now-unread")).toHaveTextContent("list.xlsx");
    });

    it.each(["A paper of this query was read only after this reply was written.", "A later e-mail (1 Dec) brought invented papers."])("so does a later paper: %s", async (line) => {
      await open({ status: "approved", ready: { ...ready, marks: [line] } });
      expect(screen.getByTestId("before-sending")).toHaveTextContent(line);
    });

    it("stands among the points of a reply that waits, not in a second place", async () => {
      await open({ ready });
      expect(screen.queryByTestId("before-sending")).toBeNull();
      expect(screen.getByTestId("decision-marks")).toHaveTextContent(UNREAD);
    });

    it.each(["sent", "resolved"])("is kept in the team notes once a sending is recorded (%s)", async (status) => {
      await open({ status, ready });
      expect(screen.queryByTestId("before-sending")).toBeNull();
      expect(screen.getByTestId("team-notes")).toHaveTextContent(UNREAD);
    });
  });

  it("the form switched off: the reply letter is the Word download, approval and email stay named", async () => {
    api.returnedDocument.mockResolvedValue({ ok: false, error: { message: "switched off on this computer" } });
    await open({ status: "approved", ready: { ...base.ready, approval_hold: null } });
    expect(await screen.findByTestId("returned-off")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download Word" })).toHaveAttribute("href", "/api/technical-queries/q1/response.docx");
    expect(screen.getByRole("button", { name: "Prepare email" })).toBeDisabled();
    expect(within(screen.getByTestId("engineering-approval")).getByRole("button", { name: /Take back the approval/ })).toBeInTheDocument();
  });
});

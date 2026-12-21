/**
 * Goals 17 and 22 (owner, 16 Dec 2026): the Claude app writes the reply by default when it is connected, and the page says so plainly
 * when it is not; every reply names the model its run recorded; the answer comes first, the question as a short summary, and the
 * reply's sources are the top five with one line of why each, the rest folded with their count. Invented values only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { APP_AWAY, sourceWhy, writtenLocally } from "./technicalQueryEngine";

const APP = { claude: { available: true, why: null, via: "mcp", note: "invented note", look_minutes: null } };
const AWAY = { claude: { available: false, why: "the Claude app is not connected to this computer (Settings, Connect Claude)" } };
const quote = (n: number) => `Invented clause ${n}: the free height of the invented room shall be at least ${3000 + n} mm.`;
const cites = (count: number) => Array.from({ length: count }, (_, i) => ({ label: `S${i + 1}`, document_id: `doc-${i + 1}`, page: i + 1, exact_quote: quote(i + 1), evidence_id: `e${i + 1}` }));
const evidence = (count: number) => Array.from({ length: count }, (_, i) => ({ id: `e${i + 1}`, document_id: `doc-${i + 1}`, page_start: i + 1, exact_quote: quote(i + 1),
  evidence_state: "proposed", supersession_state: "current", for_current_question: true, source_kind: "contract document", source_name: `INV-${i + 1}`,
  named_number: i === 0 ? "INV-1234-DW-0001" : null, match_count: 2, match_terms: 4 }));
const localDraft = { id: "d2", version: 2, answer: "**Company evaluation**\nInvented evaluation.", assumptions_json: "[]", unresolved_json: "[]",
  citations_json: JSON.stringify(cites(7)), model: "invented-small:9b", system: true };
const appDraft = { id: "d1", version: 1, answer: "Invented older reply.", assumptions_json: "[]", unresolved_json: "[]", citations_json: "[]",
  model: "claude (through MCP) invented-app-model", system: true };
const LONG_ASK = Array.from({ length: 12 }, (_, i) => `${i + 1}. Invented request number ${i + 1} about the invented room height?`).join("\n");
const query = {
  id: "q1", subject: "CFC-0042-ARC Invented room height", contractor_name: null, department: null, assignee_user_id: null,
  proposed_question: LONG_ASK, proposed_questions: [], status: "drafting", priority: "normal", received_at: "2026-01-01T00:00:00Z", due_at: null,
  can_review: true, messages: [], decisions: [], evidence: evidence(7), drafts: [] as unknown[], draft_engines: APP,
};

const api = vi.hoisted(() => ({
  saveQuestion: vi.fn(), classifyEvidence: vi.fn(), decide: vi.fn(), list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(),
  assignees: vi.fn(), routingRules: vi.fn(), generateDraft: vi.fn(), createByHand: vi.fn(), completeGmail: vi.fn(), fileIntoLibrary: vi.fn(),
  gmailLabels: vi.fn(), activateGmailLabel: vi.fn(), checkNow: vi.fn(), importAgain: vi.fn(), prepareAllPlan: vi.fn(), reopenOffers: vi.fn(), prepareAllStart: vi.fn(),
  triage: vi.fn(), assign: vi.fn(), prepareEvidence: vi.fn(), stopInvestigation: vi.fn(), investigation: vi.fn(),
}));
const cls = vi.hoisted(() => ({ ofDocument: vi.fn(), confirm: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: api, classification: cls }));

function open(data: Record<string, unknown> = {}) {
  const q = { ...query, ...data };
  api.list.mockResolvedValue({ ok: true, data: { items: [q] } });
  api.get.mockResolvedValue({ ok: true, data: q });
  api.generateDraft.mockResolvedValue({ ok: true, data: q });
  render(<TechnicalQueriesView />);
  return screen.findByTestId("query-headline"); // the subject is in the one heading sentence (owner, 22 Dec 2026)
}

describe("the reply a company engineer would sign", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
    api.mailboxes.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.assignees.mockResolvedValue({ ok: true, data: { items: [] } });
    api.routingRules.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.investigation.mockResolvedValue({ ok: true, data: { running: false } });
  });


  it("a short question is shown whole, with no fold and no toggle (owner, 22 Dec 2026)", async () => {
    await open({ drafts: [localDraft], proposed_question: "1. Invented request about the invented room height?" });
    const readable = await screen.findByTestId("question-readable");
    expect(readable.getAttribute("data-folded")).toBe("false");
    expect(readable.className).not.toMatch(/max-h-/);
    expect(screen.queryByTestId("question-toggle")).toBeNull();
  });

  it("a reply is written by the local model only when its own record says so", () => {
    expect(writtenLocally({ system: true, model: "invented-small:9b" })).toBe(true);
    expect(writtenLocally({ system: true, model: "claude (through MCP) x" })).toBe(false);
    expect(writtenLocally({ system: false, model: null })).toBe(false);
  });

  it("the first 'Write the reply' asks the Claude app when it is connected", async () => {
    await open();
    const first = screen.getByTestId("first-reply");
    fireEvent.click(within(first).getByRole("button", { name: "Write the reply" }));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", []));
    expect(screen.queryByTestId("claude-away")).toBeNull();
  });

  it("when the app is away it says so plainly, offers a Retry for the Claude app and never the local model", async () => {
    await open({ draft_engines: AWAY });
    const first = screen.getByTestId("first-reply");
    expect(first.textContent).toContain(APP_AWAY);
    expect(within(first).queryByRole("button", { name: /AI on this computer/ })).toBeNull();
    fireEvent.click(within(first).getByRole("button", { name: "Retry: write the reply" }));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", []));
    expect(api.generateDraft).not.toHaveBeenCalledWith("q1", "local", expect.anything());
  });

  it("a reply the AI on this computer wrote names it and offers Claude's reply while the app is connected", async () => {
    await open({ drafts: [appDraft, localDraft] });
    expect(screen.getByTestId("draft-engine").textContent).toBe("Written by the AI on this computer (earlier version, invented-small:9b).");
    const offer = screen.getByTestId("claude-offer");
    fireEvent.click(within(offer).getByRole("button", { name: "Write this reply with Claude" }));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", []));
    // the earlier reply names the model ITS run recorded, not the current engine
    const earlier = screen.getByTestId("earlier-replies");
    expect(within(earlier).getByTestId("earlier-engine").textContent).toBe(
      "Written by Claude (invented-app-model) through the Claude app.");
  });

  it("the label follows the run record, not the configured engine: a local reply under a connected app still says local", async () => {
    await open({ drafts: [{ ...localDraft, model: "invented-local:4b" }], draft_engines: APP });
    expect(screen.getByTestId("draft-engine").textContent).toContain("invented-local:4b");
    expect(screen.getByTestId("draft-engine").textContent).not.toMatch(/Claude/);
  });

  it("the ask first (owner, 22 Dec 2026), then the reply; a long question folds with its line count and opens in full; the reply's sources are the top five with why, the rest folded", async () => {
    await open({ drafts: [localDraft] });
    const reply = screen.getByRole("heading", { name: /^Proposed reply/ });
    const question = screen.getByRole("heading", { name: "What the contractor is asking" });
    expect(question.compareDocumentPosition(reply) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const readable = await screen.findByTestId("question-readable");
    expect(screen.getByTestId("question-toggle").textContent).toBe("Show the full question (12 lines)");
    expect(readable.getAttribute("data-folded")).toBe("true");
    expect(within(readable).getByText(/Invented request number 12/)).toBeTruthy(); // folded, never removed
    fireEvent.click(screen.getByTestId("question-toggle"));
    expect(screen.getByTestId("question-readable").getAttribute("data-folded")).toBe("false");
    expect(within(screen.getByTestId("reply-sources")).getAllByTestId("reply-source")).toHaveLength(5);
    const more = screen.getByTestId("reply-sources-more");
    expect(more.tagName).toBe("DETAILS");
    expect(within(more).getByText("2 more sources the reply cites")).toBeTruthy();
    expect(within(more).getAllByTestId("reply-source")).toHaveLength(2);
    const why = within(screen.getByTestId("reply-sources")).getAllByTestId("source-why").map((n) => n.textContent);
    expect(why[0]).toBe("Why: the query names this document (INV-1234-DW-0001).");
    expect(why[1]).toBe("Why: found by the search (contract document)."); // no key-word arithmetic (owner, 22 Dec 2026)
  });

  it("says why a source is there in one line", () => {
    expect(sourceWhy(null)).toBeNull();
    expect(sourceWhy({ item_no: 3 })).toBe("Why: found by the search for request 3.");
  });
});

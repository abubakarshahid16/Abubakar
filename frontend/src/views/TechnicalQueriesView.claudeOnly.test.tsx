/**
 * Round 2 of the owner's live CFC (16 Dec 2026), invented text only:
 *  - CLAUDE ONLY: while the Claude app lane is on, no "AI on this computer" button; when the app is away a press waits and the page says
 *    the reply will be written when it reconnects; a waiting reply is said, never offered again;
 *  - "Claude is writing the reply…" from the press until the new reply lands, which replaces the old one in place without a reload;
 *  - the proposed position in a labelled box, never its raw markers; the Basis folded after three points; the notes under the reply
 *    one line with their list folded inside.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueriesView } from "./TechnicalQueriesView";
import { BASIS_SHOWN, POSITION_BOX_TITLE, ReplyText, replyParts } from "./TechnicalQueryReadableParts";
import { APP_AWAY, appAway, draftEngine } from "./technicalQueryEngine";
import { readyLine } from "./technicalQueryQuestion";

const ONLY = { claude: { available: true, why: null, via: "mcp", note: "invented note", look_minutes: null, connected: true }, local: { available: false }, claude_only: true };
const ONLY_AWAY = { ...ONLY, claude: { ...ONLY.claude, connected: false, why: "the AI is not connected to this computer" } };
const localDraft = { id: "d1", version: 1, answer: "Invented local reply.", assumptions_json: "[]", unresolved_json: "[]", citations_json: "[]", model: "invented-small:9b", system: true };
const appDraft = { id: "d2", version: 2, answer: "Invented reply by the app.", assumptions_json: "[]", unresolved_json: "[]", citations_json: "[]", model: "claude (through MCP) invented-app-model", system: true };
const query = {
  id: "q1", subject: "CFC-0042-ARC Invented room height", contractor_name: null, department: null, assignee_user_id: null,
  proposed_question: "Please confirm the invented room height?", proposed_questions: [], status: "drafting", priority: "normal",
  received_at: "2026-01-01T00:00:00Z", due_at: null, can_review: true, messages: [], decisions: [], evidence: [], drafts: [] as unknown[], draft_engines: ONLY,
};

const api = vi.hoisted(() => ({
  saveQuestion: vi.fn(), classifyEvidence: vi.fn(), keepAndReject: vi.fn(), decide: vi.fn(), list: vi.fn(), get: vi.fn(), metrics: vi.fn(), mailboxes: vi.fn(),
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
  render(<TechnicalQueriesView queryId="q1" />);
  return screen.findByText(q.subject as string, { selector: "h2" });
}

describe("The AI only, and a page that reads easily", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.metrics.mockResolvedValue({ ok: true, data: { total: 1 } });
    api.mailboxes.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.assignees.mockResolvedValue({ ok: true, data: { items: [] } });
    api.routingRules.mockResolvedValue({ ok: false, error: { message: "no" } });
    api.investigation.mockResolvedValue({ ok: true, data: { running: false } });
  });
  afterEach(() => vi.useRealTimers());

  it("reads the server's AI-only answer", () => {
    expect(appAway(ONLY)).toBe(false);
    expect(appAway(ONLY_AWAY)).toBe(true);
  });

  it("with the app away the press waits for it; the AI on this computer is never offered", async () => {
    await open({ draft_engines: ONLY_AWAY });
    const first = screen.getByTestId("first-reply");
    expect(within(first).getByText(APP_AWAY)).toBeTruthy();
    expect(within(first).queryByRole("button", { name: /AI on this computer/ })).toBeNull();
    fireEvent.click(within(first).getByRole("button", { name: "Retry: write the reply" }));
    await waitFor(() => expect(api.generateDraft).toHaveBeenCalledWith("q1", "claude", []));
    expect(screen.queryByTestId("claude-writing")).toBeNull(); // it waits: never said to be writing
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("a waiting reply is said in the ready line and not offered again", async () => {
    const APP_WAITING_AWAY = "Waiting for the AI: it is not connected. The reply will be written when it reconnects.";
    const ready = { question: "Please confirm the invented room height?", evidence: "ready", draft: "waiting_app", draft_fresh: false, draft_note: APP_WAITING_AWAY, marks: [] };
    expect(readyLine(ready as never)).toBe(APP_WAITING_AWAY);
    await open({ ready });
    expect((await screen.findByTestId("ready-line")).textContent).toBe(APP_WAITING_AWAY);
    expect(screen.queryByTestId("first-reply")).toBeNull();
  });

  it("names the model from each draft's own record: the server's words, else the same words read from the stored model", async () => {
    expect(draftEngine({ system: true, model: "claude (through MCP) claude-opus-5-5" })).toBe("Written by the AI.");
    expect(draftEngine({ system: true, model: "claude (through MCP)" })).toBe("Written by the AI.");
    expect(draftEngine({ system: true, model: "claude (through MCP; model not reported)" })).toBe("Written by the AI.");
    await open({ drafts: [{ ...appDraft, written_by: "Written by the AI." }] });
    expect(screen.getByTestId("draft-engine").textContent).toBe("Written by the AI.");
  });

  it("a local reply stays readable with its label and a button to have the AI write it", async () => {
    await open({ drafts: [localDraft] });
    expect(screen.getByTestId("draft-engine").textContent).toContain("invented-small:9b");
    expect(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" })).toBeTruthy();
  });

  it("says the AI is writing until the new reply lands, then shows it in place without a reload", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open({ drafts: [localDraft] });
    api.generateDraft.mockResolvedValue({ ok: false, error: { message: "The request took too long." } }); // the long request ended
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    expect(await screen.findByTestId("claude-writing")).toBeTruthy();
    api.get.mockResolvedValue({ ok: true, data: { ...query, drafts: [localDraft, appDraft] } });
    await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
    await waitFor(() => expect(screen.getByTestId("reply-text").textContent).toContain("Invented reply by the app."));
    expect(screen.queryByTestId("claude-writing")).toBeNull();
  });

  it("the deadline line stands once while the AI writes, however often the page looks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const at = "2026-01-01T00:00:00Z";
    const inbox = { received_at: at, follow_up_at: null, latest_at: at, day: "2026-01-01", status: "In progress", deadline: null, deadline_state: "none", deadline_note: "Not stated in the form", days_left: null, next_action: "Wait for the draft" };
    const waiting = { ...query, inbox, drafts: [localDraft] };
    await open({ inbox, drafts: [localDraft] });
    api.generateDraft.mockResolvedValue({ ok: true, data: waiting });
    api.get.mockImplementation(async () => ({ ok: true, data: { ...waiting } }));
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    expect(await screen.findByTestId("claude-writing")).toBeTruthy();
    for (let look = 0; look < 4; look += 1) await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
    expect(screen.getAllByTestId("query-deadline")).toHaveLength(1);
  });

  it("a press the app refused never goes on saying that AI is writing", async () => {
    await open({ drafts: [localDraft] });
    api.generateDraft.mockResolvedValue({ ok: false, disconnected: false, error: { message: "An invented refusal." } });
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    expect(await screen.findByText(/An invented refusal/)).toBeTruthy();
    expect(screen.queryByTestId("claude-writing")).toBeNull();
  });

  it("a press answered at once whose reply is then not written says why, and never goes on saying that AI is writing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const base = { question: "Please confirm the invented room height?", evidence: "ready", draft_fresh: true, marks: [] };
    const waiting = { ...query, drafts: [appDraft], ready: { ...base, draft: "waiting_app", draft_note: "Waiting for the AI to write the reply." } };
    await open({ drafts: [localDraft] });
    api.generateDraft.mockResolvedValue({ ok: true, data: { ...waiting, drafts: [localDraft] } });
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    expect(await screen.findByTestId("claude-writing")).toBeTruthy();
    const note = "The AI did not write the reply: the sources were not enough";
    api.get.mockResolvedValue({ ok: true, data: { ...query, drafts: [localDraft], ready: { ...base, draft: "ready", draft_note: note } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
    await waitFor(() => expect(screen.getByTestId("ready-line").textContent).toBe(`A new reply was not written: ${note}. The reply below stays as it was.`));
    expect(screen.queryByTestId("claude-writing")).toBeNull();
  });

  it("a second try after a failure waits like the first, and its reply also fills the edit box", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const base = { question: "Please confirm the invented room height?", evidence: "ready", draft_fresh: true, marks: [] };
    const note = "The AI did not write the reply: no answer came";
    await open({ drafts: [localDraft], ready: { ...base, draft: "ready", draft_note: note } });
    const waiting = { ...query, drafts: [localDraft], ready: { ...base, draft: "waiting_app", draft_note: "Waiting for the AI to write the reply." } };
    api.generateDraft.mockResolvedValue({ ok: true, data: waiting });
    api.get.mockResolvedValue({ ok: true, data: waiting });
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
    expect(screen.getByTestId("claude-writing")).toBeTruthy();
    api.get.mockResolvedValue({ ok: true, data: { ...query, drafts: [localDraft, appDraft], ready: { ...base, draft: "ready", draft_note: null } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
    await waitFor(() => expect(screen.queryByTestId("claude-writing")).toBeNull());
    expect([...document.querySelectorAll("textarea")].some((box) => box.value.includes("Invented reply by the app."))).toBe(true);
    expect([...document.querySelectorAll("textarea")].some((box) => box.value === localDraft.answer)).toBe(false);
  });

  it("a reply that lands long after the page stopped saying it is being written still fills the edit box", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const base = { question: "Please confirm the invented room height?", evidence: "ready", draft_fresh: true, marks: [] };
    const waiting = { ...query, drafts: [localDraft], ready: { ...base, draft: "waiting_app", draft_note: "Waiting for the AI to write the reply." } };
    await open({ drafts: [localDraft] });
    api.generateDraft.mockResolvedValue({ ok: true, data: waiting });
    api.get.mockResolvedValue({ ok: true, data: waiting });
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
    vi.setSystemTime(Date.now() + 16 * 60 * 1000);
    await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
    await waitFor(() => expect(screen.queryByTestId("claude-writing")).toBeNull());
    api.get.mockResolvedValue({ ok: true, data: { ...query, drafts: [localDraft, appDraft], ready: { ...base, draft: "ready", draft_note: null } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
    await waitFor(() => expect([...document.querySelectorAll("textarea")].some((box) => box.value.includes("Invented reply by the app."))).toBe(true));
  });

  it("words the engineer is typing stay when a reply written in the line lands", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const base = { question: "Please confirm the invented room height?", evidence: "ready", draft_fresh: true, marks: [] };
    const waiting = { ...query, drafts: [localDraft], ready: { ...base, draft: "waiting_app", draft_note: "Waiting for the AI to write the reply." } };
    api.get.mockResolvedValue({ ok: true, data: waiting });
    await open(waiting);
    const box = () => document.querySelector("#technical-query-answer") as HTMLTextAreaElement;
    fireEvent.change(box(), { target: { value: "Invented words of the engineer." } });
    const landed = { ...query, drafts: [localDraft, appDraft], ready: { ...base, draft: "ready", draft_note: null } };
    api.get.mockResolvedValue({ ok: true, data: landed });
    const asked = api.get.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(api.get.mock.calls.length).toBeGreaterThan(asked);
    expect(box().value).toBe("Invented words of the engineer.");
  });

  it("while the AI writes one reply another query can be opened and used, and the late answer never pulls the person back", async () => {
    const other = { ...query, id: "q2", subject: "TQ-0043-ARC Invented door width", drafts: [localDraft] };
    const first = { ...query, drafts: [localDraft] };
    api.list.mockResolvedValue({ ok: true, data: { items: [first, other] } });
    api.get.mockResolvedValue({ ok: true, data: first });
    render(<TechnicalQueriesView queryId="q1" />);
    await screen.findByText(query.subject, { selector: "h2" });
    let answer: (v: unknown) => void = () => undefined;
    api.generateDraft.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    fireEvent.click(within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }));
    api.get.mockResolvedValue({ ok: true, data: other });
    fireEvent.click((await screen.findAllByRole("button", { name: /Invented door width/ }))[0]!);
    await screen.findByText(other.subject, { selector: "h2" });
    expect((within(screen.getByTestId("claude-offer")).getByRole("button", { name: "Let the AI write this reply" }) as HTMLButtonElement).disabled).toBe(false);
    await act(async () => { answer({ ok: true, data: { ...query, drafts: [localDraft, appDraft] } }); });
    expect(screen.getByText(other.subject, { selector: "h2" })).toBeTruthy();
    expect(screen.getByTestId("reply-text").textContent).toContain("Invented local reply.");
  });

  it("a reply built from the app's fields opens on the page: its headings, the numbers line, the basis and the position box", async () => {
    // the shape `technical_query_reply_format.assemble` writes (invented text)
    const answer = [
      "**Company evaluation**", "COMPANY does not accept the invented reduced height [S1].", "",
      "Numbers compared: 4.5 m (invented required) against 4.2 m (invented proposed); difference 0.3 m. (difference checked by code)", "",
      "**Resolution / instruction**", "- The contractor shall revise the invented layout.", "Next step: submit the revised invented drawing.", "",
      "**Basis**", "- Invented specification, clause 7.1 [S1].", "",
      "[[PROPOSED POSITION]]", "Not accepted at any cost to COMPANY.", "Basis: engineering judgement", "[[END PROPOSED POSITION]]",
    ].join("\n");
    await open({ drafts: [{ ...appDraft, answer }] });
    const text = (await screen.findByTestId("reply-text")).textContent ?? "";
    for (const words of ["Company evaluation", "Resolution / instruction", "difference checked by code", "Next step: submit", "clause 7.1"]) {
      expect(text).toContain(words);
    }
    expect(text).not.toContain("[[");
    expect(within(screen.getByTestId("reply-position-box")).getByText(/Not accepted at any cost/)).toBeTruthy();
  });

  it("the proposed position shows in a labelled box, never as raw markers", () => {
    const answer = "**Company evaluation**\nInvented answer.\n[[PROPOSED POSITION]]\nCOMPANY does not accept the invented extra cost.\n[[END PROPOSED POSITION]]\n**Basis**";
    expect(replyParts(answer).map((p) => p.position)).toEqual([false, true, false]);
    render(<ReplyText answer={answer} />);
    const text = screen.getByTestId("reply-text").textContent ?? "";
    expect(text).not.toContain("[[");
    const box = screen.getByTestId("reply-position-box");
    expect(within(box).getByText(POSITION_BOX_TITLE)).toBeTruthy();
    expect(box.textContent).toContain("invented extra cost");
  });

  it("an older draft's label written after a marker is kept inside the box, never lost", () => {
    const label = "(no source given for this - to be checked)";
    const parts = replyParts(`Invented answer.\n[[PROPOSED POSITION]] ${label}\nCOMPANY does not accept the invented cost.\n[[END PROPOSED POSITION]] ${label}`);
    expect(parts).toHaveLength(2);
    expect(parts[1].position).toBe(true);
    expect(parts[1].text.split("\n")).toEqual([label, "COMPANY does not accept the invented cost.", label]);
    expect(parts.map((p) => p.text).join("\n")).not.toContain("[[");
  });

  it("the Basis shows three points and folds the rest, never removing one", () => {
    const basis = Array.from({ length: 6 }, (_, i) => `- Invented clause ${i + 1} [S${i + 1}].`).join("\n");
    render(<ReplyText answer={`**Company evaluation**\nInvented answer.\n\n**Basis**\n${basis}\n\n**Next step**\nInvented next step.`} />);
    const more = screen.getByTestId("basis-more");
    expect(more.tagName).toBe("DETAILS");
    expect(within(more).getByText(`Show ${6 - BASIS_SHOWN} more basis points`)).toBeTruthy();
    expect(within(more).getByText(/Invented clause 6/)).toBeTruthy();
    expect(within(more).queryByText(/Invented clause 3/)).toBeNull();
    expect(screen.getByText(/Invented clause 1/)).toBeTruthy();
    expect(screen.getByText(/Invented next step/)).toBeTruthy(); // after the Basis: still shown
  });

  it("the points to check before approval are counted and listed in plain sight, never inside a closed fold (owner, 23 Dec 2026)", async () => {
    const marks = ["Invented point one to check.", "Invented point two to check.", "Invented point three to check."];
    await open({ drafts: [appDraft], ready: { question: "Please confirm the invented room height?", evidence: "ready", draft: "ready", draft_fresh: true, marks } });
    const fold = await screen.findByTestId("decision-marks");
    expect(fold.closest("details")).toBeNull();
    expect(within(fold).getByText("3 points to check before approval")).toBeTruthy();
    expect(within(fold).getAllByTestId("question-mark").length).toBeGreaterThanOrEqual(3);
  });
});

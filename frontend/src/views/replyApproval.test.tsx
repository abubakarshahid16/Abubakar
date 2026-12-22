/** "How replies are approved" (owner, 22 Dec 2026): the Administration choice, the bulk approval on the list and one reply's approval
 *  status. The screens mirror the server: its mode, its cap, its refusals and its row-by-row result. Invented queries and people. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { approvalChipWords } from "../api/replyApproval";
import { ReplyApprovalModeSection } from "./admin/ReplyApprovalModeSection";
import { TechnicalQueryApprovalStatus } from "./TechnicalQueryApprovalStatus";
import { TechnicalQueryBulkApproval } from "./TechnicalQueryBulkApproval";
import { TechnicalQueriesList } from "./TechnicalQueriesList";
import type { TechnicalQuery } from "../api/client";

const req = vi.hoisted(() => vi.fn());
vi.mock("../api/core", async (importOriginal) => ({ ...(await importOriginal<object>()), request: (...a: unknown[]) => req(...a) }));

const ok = (data: unknown) => ({ ok: true, data });
const MODES = [
  { mode: "individual", title: "One at a time", words: "Each reply is approved on its own page by a Query reviewer." },
  { mode: "bulk", title: "Several at once", words: "A Query reviewer can also approve several waiting replies at once from the list." },
  { mode: "optional", title: "Approval optional", words: "A reply can be downloaded before approval. The file says it is a draft, not approved by COMPANY." },
];
const setting = (over: object = {}) => ({ enabled: true, mode: "individual", changed_by: "Ada Admin", changed_at: "2026-12-22T09:00:00Z",
  modes: MODES, bulk_cap: 50, can_change: true, can_approve: false, ...over });
const row = (n: number, over: object = {}) => ({ query_id: `q${n}`, ref: `TQ-9000${n}`, title: `Invented valve ${n}`, draft_id: `d${n}`,
  version: 1, ai_written: true, problem: null, warnings: [], ...over });

beforeEach(() => { req.mockReset(); });

describe("Administration: how replies are approved", () => {
  it("shows the three options in the server's words, who chose the current one and when, and saves through PUT", async () => {
    req.mockImplementation(async (_p: string, init?: RequestInit) =>
      ok(setting(init?.method === "PUT" ? { mode: JSON.parse(String(init.body)).mode } : {})));
    render(<ReplyApprovalModeSection />);
    const group = await screen.findByTestId("reply-approval-modes");
    expect(within(group).getAllByRole("radio")).toHaveLength(3);
    expect(group).toHaveTextContent("Approval optional. A reply can be downloaded before approval.");
    expect(screen.getByTestId("reply-approval-current")).toHaveTextContent("Now: One at a time, chosen by Ada Admin on 2026-12-22.");
    await userEvent.click(within(group).getByRole("radio", { name: /Several at once/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(req).toHaveBeenCalledWith("/technical-query-approval/mode", expect.objectContaining({ method: "PUT", body: JSON.stringify({ mode: "bulk" }) }), expect.any(Function));
    expect(await screen.findByTestId("reply-approval-current")).toHaveTextContent("Now: Several at once");
  });

  it("a person who may not change it sees it locked with no Save; switched off or technical queries off: nothing", async () => {
    req.mockResolvedValue(ok(setting({ can_change: false })));
    const { unmount } = render(<ReplyApprovalModeSection />);
    expect(await screen.findByTestId("reply-approval-modes")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    unmount();
    req.mockResolvedValue(ok(setting({ enabled: false })));
    const off = render(<ReplyApprovalModeSection />);
    await vi.waitFor(() => expect(req).toHaveBeenCalledTimes(2));
    expect(off.container).toBeEmptyDOMElement();
    off.unmount();
    req.mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "x" } });
    const { container } = render(<ReplyApprovalModeSection />);
    await vi.waitFor(() => expect(req).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Technical Queries list: approve several replies", () => {
  function serve(waiting: object, result?: object) {
    req.mockImplementation(async (path: string) => (path === "/technical-query-approval/bulk" ? ok(result) : ok(waiting)));
  }

  it("shows nothing outside Bulk mode (the server's mode decides)", async () => {
    serve({ mode: "individual", enabled: true, can_approve: true, cap: 50, rows: [row(1)], not_shown: 0, more: false });
    const { container } = render(<TechnicalQueryBulkApproval />);
    await vi.waitFor(() => expect(req).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("selects the waiting rows, leaves a row the server refuses unticked, names the warnings and sends what the person chose", async () => {
    const result = { batch_id: "b1", approved: 1, checked: 0, left_out: 1, refused: 0, failed: 0, may_not_open: 1, rows: [
      { query_id: "q1", ref: "TQ-90001", outcome: "approved", reason: null },
      { query_id: "q2", ref: "TQ-90002", outcome: "left_out", reason: "The last evidence search failed." }] };
    serve({ mode: "bulk", enabled: true, can_approve: true, cap: 50, not_shown: 1, more: false, rows: [
      row(1), row(2, { warnings: ["The last evidence search failed."] }), row(3, { problem: "a source is not kept" })] }, result);
    const onDone = vi.fn();
    render(<TechnicalQueryBulkApproval onDone={onDone} />);
    await userEvent.click(await screen.findByRole("button", { name: "Select" }));
    expect(screen.getAllByTestId("tq-bulk-row")).toHaveLength(3);
    expect(screen.getAllByText("AI, to be checked")).toHaveLength(3);
    expect(screen.getByRole("checkbox", { name: /TQ-90003/ })).toBeDisabled();
    expect(screen.getByText("Open it to approve: a source is not kept")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /Select all waiting/ }));
    expect(screen.getByTestId("tq-bulk-bar")).toHaveTextContent("2 replies selected");
    await userEvent.click(screen.getByRole("button", { name: "Approve 2" }));
    expect(screen.getByTestId("tq-bulk-confirm")).toHaveTextContent("Approve 1 reply: TQ-90001.");
    expect(screen.getByText(/TQ-90002: The last evidence search failed./)).toBeInTheDocument();
    const also = screen.getByRole("checkbox", { name: "Also approve rows with warnings" });
    expect(also).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Approve 1" }));
    expect(req).toHaveBeenCalledWith("/technical-query-approval/bulk", expect.objectContaining({
      method: "POST", body: JSON.stringify({ items: [{ query_id: "q1", draft_id: "d1" }, { query_id: "q2", draft_id: "d2" }], include_warnings: false }) }),
    expect.any(Function));
    expect(await screen.findByTestId("tq-bulk-result")).toHaveTextContent("1 approved, 0 checked, 1 left out, 0 not approved, 1 you may not open.");
    expect(screen.getByText(/TQ-90001: Approved by COMPANY/)).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it("ticking 'Also approve rows with warnings' sends it; the server's cap limits the selection", async () => {
    serve({ mode: "bulk", enabled: true, can_approve: true, cap: 1, not_shown: 0, more: false, rows: [
      row(1, { warnings: ["The Claude app was not used for this reply (another AI wrote it)."] }), row(2)] },
    { batch_id: "b", approved: 1, checked: 0, left_out: 0, refused: 0, failed: 0, may_not_open: 0, rows: [] });
    render(<TechnicalQueryBulkApproval />);
    await userEvent.click(await screen.findByRole("button", { name: "Select" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /TQ-90001/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /TQ-90002/ }));
    expect(screen.getByTestId("tq-bulk-bar")).toHaveTextContent("1 reply selected");
    await userEvent.click(screen.getByRole("button", { name: "Approve 1" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Also approve rows with warnings" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve 1" }));
    expect(req).toHaveBeenCalledWith("/technical-query-approval/bulk", expect.objectContaining({
      body: JSON.stringify({ items: [{ query_id: "q1", draft_id: "d1" }], include_warnings: true }) }), expect.any(Function));
  });

  it("a person without the Query reviewer role is told each reply is recorded as checked, not approved", async () => {
    serve({ mode: "bulk", enabled: true, can_approve: false, cap: 50, not_shown: 0, more: false, rows: [row(1)] });
    render(<TechnicalQueryBulkApproval />);
    await userEvent.click(await screen.findByRole("button", { name: "Select" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /TQ-90001/ }));
    await userEvent.click(screen.getByRole("button", { name: "Mark as checked 1" }));
    expect(screen.getByText(/recorded as checked by you, not approved by COMPANY/)).toBeInTheDocument();
  });
});

describe("one reply's approval", () => {
  const reply = (over: object = {}) => ({ query_id: "q1", draft_id: "d1", mode: "optional", enabled: true, state: "draft",
    words: "Draft (not approved by COMPANY).", ai_written: true, version: 2, checks: [], released_without_approval: 0,
    can_approve: false, can_check: true, can_release: true, problem: null, ...over });

  it("a draft says so in one sentence, offers the draft download in Optional mode and Mark as checked", async () => {
    req.mockResolvedValue(ok(reply({ checks: [{ by: "Mo Member", role: "team member without the approval role", at: "x", mode: "optional" }] })));
    render(<TechnicalQueryApprovalStatus queryId="q1" />);
    expect(await screen.findByTestId("tq-approval-words")).toHaveTextContent("Draft (not approved by COMPANY).");
    // the page's own "AI, to be checked" mark beside the reply is not repeated here
    expect(screen.queryByText("AI, to be checked")).toBeNull();
    expect(screen.getByText(/Checked by Mo Member \(team member without the approval role\): not an approval by COMPANY/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download the draft reply (not approved)" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mark as checked" }));
    expect(req).toHaveBeenCalledWith("/technical-query-approval/q1/check", expect.objectContaining({ method: "POST", body: JSON.stringify({ draft_id: "d1" }) }), expect.any(Function));
  });

  it("an approved reply reads 'Approved by COMPANY' only when the server says so, with no draft download and no AI mark", async () => {
    req.mockResolvedValue(ok(reply({ state: "approved", words: "Approved by COMPANY: Rita Reviewer, version 2.", ai_written: false,
      can_release: false, can_check: false })));
    render(<TechnicalQueryApprovalStatus queryId="q1" />);
    expect(await screen.findByTestId("tq-approval-words")).toHaveTextContent("Approved by COMPANY: Rita Reviewer, version 2.");
    expect(screen.queryByText("AI, to be checked")).toBeNull();
    expect(screen.queryByRole("button", { name: /Download the draft/ })).toBeNull();
  });

  it("switched off on the server: nothing is shown (the page is as before)", async () => {
    req.mockResolvedValue(ok(reply({ enabled: false, mode: "individual" })));
    render(<TechnicalQueryApprovalStatus queryId="q1" />);
    await vi.waitFor(() => expect(req).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId("tq-approval-status")).toBeNull();
  });

  it("the server's refusal of a draft download is shown in its words, and no file is claimed", async () => {
    req.mockResolvedValue(ok(reply()));
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: { message: "The reply still has points to check." } }),
      { status: 409, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      render(<TechnicalQueryApprovalStatus queryId="q1" />);
      await userEvent.click(await screen.findByRole("button", { name: "Download the draft reply (not approved)" }));
      expect(await screen.findByText(/The draft reply could not be downloaded. The reply still has points to check./)).toBeInTheDocument();
      expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/technical-query-approval/q1/release.docx"), expect.objectContaining({ method: "POST" }));
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("selecting at the cap and in place of the list (reviewer B of #2328)", () => {
  it("a box past the cap is not ticked and one line says why; selecting tells the page to show this list instead of the rows", async () => {
    req.mockResolvedValue(ok({ mode: "bulk", enabled: true, can_approve: true, cap: 1, not_shown: 0, more: false, rows: [row(1), row(2)] }));
    const onSelecting = vi.fn();
    render(<TechnicalQueryBulkApproval onSelecting={onSelecting} />);
    await userEvent.click(await screen.findByRole("button", { name: "Select" }));
    expect(onSelecting).toHaveBeenLastCalledWith(true);
    await userEvent.click(screen.getByRole("checkbox", { name: /TQ-90001/ }));
    expect(screen.queryByTestId("tq-bulk-cap")).toBeNull();
    await userEvent.click(screen.getByRole("checkbox", { name: /TQ-90002/ }));
    expect(screen.getByRole("checkbox", { name: /TQ-90002/ })).not.toBeChecked();
    expect(screen.getByTestId("tq-bulk-cap")).toHaveTextContent("At most 1 reply at once: that one was not ticked.");
    await userEvent.click(screen.getByRole("button", { name: "Stop selecting" }));
    expect(onSelecting).toHaveBeenLastCalledWith(false);
  });

  it("the query list hides its rows while the selection stands in their place, and shows them again after", () => {
    const item = { id: "q1", subject: "TQ-90001 Invented valve", status: "awaiting_review", contractor_name: null, department: null,
      assignee_user_id: null, due_at: null, received_at: "2026-12-01T00:00:00Z" } as unknown as TechnicalQuery;
    const props = { chip: null, mailboxOpen: false, onToggleMailbox: () => {}, loading: false, items: [item], activeFilters: 0,
      quick: null, onQuick: () => {}, handOpen: false, onHand: () => {}, filtersOpen: false, onFilters: () => {}, importing: false,
      selectedId: null, onOpen: () => {}, assignees: [], panels: { mailbox: null, messages: null, more: null, handForm: null, filters: null } };
    const { rerender } = render(<TechnicalQueriesList {...props} rowsHidden />);
    expect(screen.queryByLabelText("Technical query list")).toBeNull();
    rerender(<TechnicalQueriesList {...props} rowsHidden={false} />);
    expect(screen.getByLabelText("Technical query list")).toBeInTheDocument();
  });
});

describe("the list", () => {
  it("the bulk approval tells the list the server's mode; switched off it tells null", async () => {
    req.mockResolvedValue(ok({ mode: "optional", enabled: true, can_approve: true, cap: 50, rows: [], not_shown: 0, more: false }));
    const onMode = vi.fn();
    const { unmount } = render(<TechnicalQueryBulkApproval onMode={onMode} />);
    await vi.waitFor(() => expect(onMode).toHaveBeenCalledWith("optional"));
    unmount();
    req.mockResolvedValue(ok({ mode: "individual", enabled: false, can_approve: true, cap: 50, rows: [], not_shown: 0, more: false }));
    const off = vi.fn();
    render(<TechnicalQueryBulkApproval onMode={off} />);
    await vi.waitFor(() => expect(off).toHaveBeenCalledWith(null));
  });
});

describe("the list's status words", () => {
  it("in Optional mode a waiting reply reads 'Draft (not approved)', never 'Approved'; other modes keep the list's own words", () => {
    expect(approvalChipWords("awaiting_review", "optional", "Waiting for approval")).toBe("Draft (not approved)");
    expect(approvalChipWords("approved", "optional", "Approved")).toBe("Approved");
    expect(approvalChipWords("awaiting_review", "bulk", "Waiting for approval")).toBe("Waiting for approval");
    expect(approvalChipWords("awaiting_review", null, "Waiting for approval")).toBe("Waiting for approval");
    // a state the list words say more precisely keeps its words (never turned into "Draft")
    expect(approvalChipWords("changes_requested", "optional", "Needs a person")).toBe("Needs a person");
  });
});

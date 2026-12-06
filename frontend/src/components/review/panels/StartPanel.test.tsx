/**
 * The pre-start panel: the engine, whether text leaves the Mac, the cost and the list of documents come from the plan; the
 * start carries exactly the list shown; a plan that cannot be loaded offers no Claude start.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { StartPanel } from "./StartPanel";

const plan = vi.fn();
vi.mock("../../../api/reviewPlan", () => ({
  reviewPlan: { plan: (...a: unknown[]) => plan(...a) },
}));

const connection = vi.fn();
vi.mock("../../../api/claudeConnection", () => ({
  claudeConnection: { get: () => connection(), connect: vi.fn(), disconnect: vi.fn() },
}));

const claudePlan = {
  choice: "automatic",
  parts: [],
  text_leaves: true,
  refused: null,
  sentence: "The AI review runs on Claude. Text of this paper leaves this computer.",
  cost: { at_most_usd: 30, basis: "rule check: at most USD 15; AI review: at most USD 15; together at most USD 30" },
  documents: {
    leaving: [
      { id: "doc_1", title: "Pump datasheet rev B.pdf", kind: "paper", why: "paper under review" },
      { id: "doc_2", title: "API 610 rule book.pdf", kind: "rule book", why: "cited by the paper" },
    ],
    not_sent: [{ id: "doc_3", title: "Supply contract.pdf", kind: "contract", why: "cited by the paper", reason: "a contract goes only with the owner's recorded yes" }],
    not_readable: 1,
  },
};
const localPlan = {
  ...claudePlan, choice: "local", text_leaves: false, cost: { at_most_usd: null, basis: null },
  documents: { leaving: [], not_sent: [], not_readable: 0, summary: "Nothing leaves this Mac" },
};

beforeEach(() => {
  connection.mockReset();
  connection.mockResolvedValue({ ok: false, status: 0, message: "not asked in this test" });
  plan.mockReset();
  plan.mockImplementation(async (_id: string, engine: string) => ({ ok: true, data: engine === "local" ? localPlan : claudePlan }));
});

function panel(onStart = vi.fn()) {
  render(<StartPanel submittalId="doc-sub" starting={false} onStart={onStart} onCancel={vi.fn()} />);
  return onStart;
}

const OFFER = { id: "doc_s", title: "Schedule C milestones.pdf", part: "Schedule C", why: "cited by this paper; tick to compare it" };

describe("StartPanel: held Schedules the paper cites", () => {
  it("offers them unticked with the one line; ticking asks the plan again with the id, shows it on the list and Start carries it", async () => {
    plan.mockImplementation(async (_id: string, _engine: string, ticked: string[] = []) => ({
      ok: true,
      data: ticked.includes("doc_s")
        ? { ...claudePlan, documents: { ...claudePlan.documents,
            leaving: [...claudePlan.documents.leaving, { id: "doc_s", title: OFFER.title, kind: "reference paper", why: "cited by this paper; chosen by you to compare" }],
            offered: [{ ...OFFER, ticked: true }] } }
        : { ...claudePlan, documents: { ...claudePlan.documents, offered: [{ ...OFFER, ticked: false }] } },
    }));
    const onStart = panel();
    const box = await screen.findByRole("checkbox", { name: "Compare Schedule C" });
    expect(box).not.toBeChecked();
    expect(screen.getByText(/cited by this paper; tick to compare it/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    expect(onStart).toHaveBeenLastCalledWith("automatic", ["doc_1", "doc_2"]); // untouched: nothing extra is sent
    await userEvent.click(box);
    await screen.findByText(/chosen by you to compare/);
    expect(plan).toHaveBeenLastCalledWith("doc-sub", "automatic", ["doc_s"]);
    expect(screen.getByRole("checkbox", { name: "Compare Schedule C" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    expect(onStart).toHaveBeenLastCalledWith("automatic", ["doc_1", "doc_2", "doc_s"], ["doc_s"]);
  });

  it("offers nothing when Local only is chosen (nothing leaves, so nothing is compared)", async () => {
    plan.mockImplementation(async (_id: string, engine: string) => ({
      ok: true,
      data: engine === "local" ? localPlan : { ...claudePlan, documents: { ...claudePlan.documents, offered: [{ ...OFFER, ticked: false }] } },
    }));
    panel();
    await screen.findByRole("checkbox", { name: "Compare Schedule C" });
    await userEvent.click(screen.getByRole("radio", { name: "Local only" }));
    await screen.findByText("Text leaves this Mac: no");
    expect(screen.queryByRole("checkbox", { name: "Compare Schedule C" })).toBeNull();
  });
});

describe("StartPanel", () => {
  it("shows the engine, that text leaves, the cost and the documents that will be sent, then starts with that list", async () => {
    const onStart = panel();
    expect(await screen.findByText("Text leaves this Mac: yes")).toBeInTheDocument();
    expect(plan).toHaveBeenCalledWith("doc-sub", "automatic");
    expect(screen.getByText(/together at most USD 30/)).toBeInTheDocument();
    expect(screen.getByText("These documents will be sent to Claude")).toBeInTheDocument();
    expect(screen.getByText("Pump datasheet rev B.pdf")).toBeInTheDocument();
    expect(screen.getByText(/a contract goes only with the owner's recorded yes/)).toBeInTheDocument();
    expect(screen.getByText(/1 more document\(s\) cited are ones you may not read/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Automatic" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    expect(onStart).toHaveBeenCalledWith("automatic", ["doc_1", "doc_2"]);
  });

  it("puts Start and Cancel by the engine choice, above the lists, with the counts said first (walk finding W20)", async () => {
    panel();
    await screen.findByText("Text leaves this Mac: yes");
    const start = screen.getByRole("button", { name: "Start review" });
    const cancel = screen.getByRole("button", { name: "Cancel" });
    const engine = screen.getByRole("radio", { name: "Automatic" });
    const list = screen.getByText("These documents will be sent to Claude");
    // document order: engine choice, what leaves and how many, buttons, then the lists
    const follows = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(engine, screen.getByText("Text leaves this Mac: yes"))).toBe(true);
    expect(follows(screen.getByText("Text leaves this Mac: yes"), start)).toBe(true);
    expect(follows(screen.getByTestId("start-counts"), start)).toBe(true);
    expect(follows(screen.getByTestId("start-counts"), cancel)).toBe(true);
    expect(engine.compareDocumentPosition(start) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(start.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(cancel.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByTestId("start-counts")).toHaveTextContent("2 documents will be sent, 1 will not.");
    // the lists are still shown in full, and Start carries exactly them
    expect(screen.getByText("Pump datasheet rev B.pdf")).toBeInTheDocument();
    expect(screen.getByText("Supply contract.pdf")).toBeInTheDocument();
  });

  it("says no counts when nothing leaves (Local only)", async () => {
    panel();
    await screen.findByText("Text leaves this Mac: yes");
    await userEvent.click(screen.getByLabelText("Local only"));
    await screen.findByText("Text leaves this Mac: no");
    expect(screen.queryByTestId("start-counts")).toBeNull();
  });

  it("shows, before Start, the plan's own lines: the pictures of the paper that will go as images are listed", async () => {
    const line = "Pictures inside this paper that the connected Claude will read as images: 2 (pictures 1, 2). They go with the paper.";
    plan.mockResolvedValue({ ok: true, data: { ...claudePlan, notes: [line] } });
    panel();
    expect(await screen.findByText(line)).toBeInTheDocument();
    expect(screen.getAllByTestId("start-plan-note")).toHaveLength(1);
  });

  it("says nothing leaves for Local only and starts with an empty list", async () => {
    const onStart = panel();
    await screen.findByText("Text leaves this Mac: yes");
    await userEvent.click(screen.getByRole("radio", { name: "Local only" }));
    expect(await screen.findByText("Text leaves this Mac: no")).toBeInTheDocument();
    expect(screen.getByText("Nothing leaves this Mac.")).toBeInTheDocument();
    expect(screen.getByText(/No cost/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    expect(onStart).toHaveBeenCalledWith("local", []);
  });

  it("fails closed: with no plan, only Local only is offered and no Claude start is possible", async () => {
    plan.mockResolvedValue({ ok: false, error: { message: "boom" } });
    const onStart = panel();
    expect(await screen.findByRole("alert")).toHaveTextContent("Claude is not offered");
    expect(screen.queryByRole("radio", { name: "Claude" })).toBeNull();
    expect(screen.queryByRole("radio", { name: "Automatic" })).toBeNull();
    expect(screen.getByRole("radio", { name: "Local only" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    expect(onStart).toHaveBeenCalledWith("local", []);
  });

  it("offers no start when the plan refuses, and when the list could not be worked out", async () => {
    plan.mockResolvedValue({ ok: true, data: { ...claudePlan, refused: "Claude is not available for this paper" } });
    panel();
    expect(await screen.findByText("Claude is not available for this paper")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start review" })).toBeDisabled();
  });

  it("offers no Claude start when the list of documents could not be worked out", async () => {
    plan.mockResolvedValue({ ok: true, data: { ...claudePlan, documents: { leaving: [], not_sent: [], not_readable: 0, unreadable: true, summary: "could not be worked out" } } });
    panel();
    expect(await screen.findByText(/could not be worked out/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start review" })).toBeDisabled();
  });

  it("never names a document the reader may not open", async () => {
    panel();
    await screen.findByText("Text leaves this Mac: yes");
    expect(screen.queryByText(/doc_[0-9]/)).toBeNull();
  });

  it("says in one plain line, before Start, that a contract's text goes to Claude when Claude was chosen", async () => {
    plan.mockImplementation(async (_id: string, engine: string) => ({
      ok: true,
      data: {
        ...claudePlan, choice: engine, text_leaves: engine !== "local",
        documents: { ...claudePlan.documents, leaving: [{ id: "doc_9", title: "Supply contract.pdf", kind: "contract", why: "cited by the paper", contract: true }] },
      },
    }));
    panel();
    await screen.findByText("Text leaves this Mac: yes");
    expect(screen.queryByTestId("contract-line")).toBeNull(); // Automatic: no choice of Claude, nothing sends a contract
    await userEvent.click(screen.getByRole("radio", { name: "Claude" }));
    expect(await screen.findByTestId("contract-line")).toHaveTextContent(
      "This sends the contract's text to Claude (Anthropic). You chose Claude for this review.",
    );
    // and it is said before the Start button, not below it
    expect(screen.getByTestId("contract-line").compareDocumentPosition(screen.getByRole("button", { name: "Start review" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("adds the draft sentence for an unscored kind on the explicit choice, internal copy only", async () => {
    plan.mockResolvedValue({ ok: true, data: { ...claudePlan, unscored: true, unscored_note: "Treat every line as a draft." } });
    panel();
    await screen.findByText("Text leaves this Mac: yes");
    await userEvent.click(screen.getByRole("radio", { name: "Claude" }));
    expect(await screen.findByText(/Treat every line as a draft\. Internal copy only\./)).toBeInTheDocument();
  });
});

describe("Claude on this computer, on the pre-start panel", () => {
  const on = { ok: true, data: { enabled: true, connected: false, state: "disconnected", words: "Claude is disconnected. Press Connect Claude.", since: null } };

  it("says whether Claude is connected when the plan sends text, and nothing for Local only", async () => {
    connection.mockResolvedValue(on);
    panel();
    expect(await screen.findByText("Claude is disconnected. Press Connect Claude.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Connect Claude" })).toBeTruthy();
    await userEvent.click(screen.getByLabelText("Local only"));
    await screen.findByText("Text leaves this Mac: no");
    expect(screen.queryByTestId("claude-connection")).toBeNull();
  });
});

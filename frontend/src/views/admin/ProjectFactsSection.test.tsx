/** Project facts on the Administration page (owner order W19 section 9). Invented values: contract ZQ, dates in 2031. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ProjectFactsSection } from "./ProjectFactsSection";

const req = vi.hoisted(() => vi.fn());
vi.mock("../../api/core", async (importOriginal) => ({ ...(await importOriginal<object>()), request: (...a: unknown[]) => req(...a) }));

const ok = (data: unknown) => ({ ok: true, data });
const KINDS = [{ kind: "effective_date", words: "effective date" }, { kind: "bid_date", words: "bid date" }];
const BASES = ["owner-provided provisional", "engineer-confirmed", "from document"];
const fact = (id: number, value: string, over: object = {}) => ({
  id, kind: "effective_date", kind_words: "effective date", value, basis: "owner-provided provisional",
  basis_label: "owner-provided provisional, not from the contract", note: null, entered_by: "a", entered_at: "2031-01-01",
  superseded_by: null, current: true, ...over,
});

function serve() {
  let rows = [fact(1, "2031-03-01")];
  const calls: { path: string; body?: unknown }[] = [];
  req.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path.startsWith("/documents")) return ok([{ id: "ZQ", filename: "CONTRACT-ZQ.pdf" }]);
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      calls.push({ path, body });
      if (path.endsWith("/supersede")) rows = [fact(1, "2031-03-01", { current: false, superseded_by: 2 }), fact(2, body.value, { basis: body.basis })];
      else rows = [...rows, fact(3, body.value)];
      return ok(rows[rows.length - 1]);
    }
    const history = path.includes("history=true");
    return ok({ items: history ? rows : rows.filter((r) => r.current), kinds: KINDS, bases: BASES });
  });
  return calls;
}

import { ROLE_OPTIONS } from "../../components/classification/roleOptions";

describe("Project facts", () => {
  beforeEach(() => { req.mockReset(); });

  it("asks the document list for contracts with a role name the server knows", async () => {
    serve();
    render(<ProjectFactsSection />);
    await screen.findByRole("option", { name: "CONTRACT-ZQ.pdf" });
    const path = String(req.mock.calls.map((c) => c[0]).find((p) => String(p).startsWith("/documents")));
    const role = new URL(path, "http://x").searchParams.get("document_role");
    expect(ROLE_OPTIONS.map((o) => o.value)).toContain(role);
    expect(role).toBe("CONTRACT_DOCUMENT");
  });

  it("lists a contract's facts with their basis in plain words, nothing until a contract is chosen", async () => {
    serve();
    render(<ProjectFactsSection />);
    expect(screen.queryByTestId("project-fact-row")).toBeNull();
    await userEvent.selectOptions(await screen.findByLabelText("Contract"), "ZQ");
    const row = await screen.findByTestId("project-fact-row");
    expect(row).toHaveTextContent("effective date: 2031-03-01");
    expect(row).toHaveTextContent("Owner's provisional date (not from the contract)");
  });

  it("replacing a fact posts to the supersede route and the old line stays in the history, marked replaced", async () => {
    const calls = serve();
    render(<ProjectFactsSection />);
    await userEvent.selectOptions(await screen.findByLabelText("Contract"), "ZQ");
    await userEvent.click(await screen.findByRole("button", { name: "Replace" }));
    const input = screen.getByLabelText("Value");
    await userEvent.clear(input);
    await userEvent.type(input, "2031-04-15");
    await userEvent.selectOptions(screen.getByLabelText("Basis"), "engineer-confirmed");
    await userEvent.click(screen.getByRole("button", { name: "Save the replacement" }));
    expect(calls[0].path).toBe("/project-facts/1/supersede");
    expect(calls[0].body).toMatchObject({ scope_id: "ZQ", value: "2031-04-15", basis: "engineer-confirmed" });
    await userEvent.click(screen.getByLabelText(/Show replaced lines too/));
    const rows = await screen.findAllByTestId("project-fact-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("replaced");
  });

  it("a refused save is shown in the server's words", async () => {
    serve();
    const base = req.getMockImplementation()!;
    req.mockImplementation(async (path: string, init?: RequestInit) =>
      init?.method === "POST" ? { ok: false, error: { message: "That date does not exist on the calendar.", code: "x" } } : base(path, init));
    render(<ProjectFactsSection />);
    await userEvent.selectOptions(await screen.findByLabelText("Contract"), "ZQ");
    await userEvent.type(await screen.findByLabelText("Value"), "2031-02-30");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("does not exist");
  });
});

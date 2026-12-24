/** Who has the work, came in against answered, and the clauses behind the questions (owner, 24 Dec 2026, step 2). Invented figures and names. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { DashboardBrief } from "../../api/dashboardBrief";
import type { Insight } from "../../api/dashboardInsight";
import { clausesTitle, disciplineName, peopleTitle, trendTitle } from "./insightWords";
import { WhoAndWhy } from "./WhoAndWhy";

const row = (discipline: string | null, open: number, name: string | null = null, named = name ? open : 0) => ({ discipline, open, name, named });
const FIGURES: Insight = {
  people: [row("PRO", 4), row("QQQ", 2, "A. Example"), row(null, 1)], may_name: true,
  clauses: { naming: 3, of: 7, closed: 0, rows: [{ clause: "Schedule B, clause 4.2", queries: [{ id: "q1", ref: "INV-TQ-0001", kind: "TQ" }, { id: "q2", ref: "INV-TQ-0002", kind: "TQ" }] }] },
};
const week = (from: string, received: number, answered?: number) => ({ from, received, approved: 0, answered });
const brief = (weeks = [week("2026-03-01", 0, 0), week("2026-03-08", 3, 5)]) => ({ queries: { weeks } }) as unknown as DashboardBrief;
const calls: Array<{ url: string; body?: string }> = [];
const serve = (answer: (url: string) => { status: number; body: unknown }) => vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
  calls.push({ url: String(url), body: init?.body as string });
  const a = answer(String(url));
  return new Response(JSON.stringify(a.body), { status: a.status, headers: { "Content-Type": "application/json" } });
}));
afterEach(() => { vi.unstubAllGlobals(); calls.length = 0; });

it("says how many open questions nobody has, and in plain words when all have a person", () => {
  expect(peopleTitle(FIGURES.people)).toBe("Nobody is named for 5 of 7 open questions");
  expect(peopleTitle([row("PRO", 3)])).toBe("Nobody is named for the 3 open questions");
  expect(peopleTitle([row("PRO", 3, "A. Example")])).toBe("Every open question has a person");
  expect([disciplineName("PRO"), disciplineName("QQQ"), disciplineName(null)]).toEqual(["Process", "QQQ", "Discipline unknown"]);
});

it("says what came in and what was answered, each figure with its own word", () => {
  expect(trendTitle([week("a", 3, 5)])).toBe("3 questions came in and 5 were answered so far this week");
  expect(trendTitle([week("a", 1, 1)])).toBe("1 question came in and 1 was answered so far this week");
  expect(trendTitle([week("a", 9, 9), week("b", 0, 0)])).toBe("No question came in and none was answered so far this week");
  expect(clausesTitle({ rows: [], naming: 0, of: 7, closed: 0 })).toBe("No clause is named in more than one open question");
});

it("an administrator names a person, and the page says it gives no access", async () => {
  serve((url) => ({ status: 200, body: url.includes("people") ? { ...FIGURES, people: [row("PRO", 4, "B. Example")] } : FIGURES }));
  render(<WhoAndWhy brief={brief()} onOpen={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "name a person for Process" }));
  expect(screen.getByText(/It gives nobody more access/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Who answers for Process?"), { target: { value: "B. Example" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect(await screen.findByText("Every open question has a person")).toBeInTheDocument();
  expect(JSON.parse(calls.at(-1)!.body!)).toEqual({ discipline: "PRO", name: "B. Example" });
});

it("a name that was not saved is said, and the form stays open", async () => {
  serve((url) => (url.includes("people") ? { status: 500, body: {} } : { status: 200, body: FIGURES }));
  render(<WhoAndWhy brief={brief()} onOpen={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "name a person for Process" }));
  fireEvent.change(screen.getByLabelText("Who answers for Process?"), { target: { value: "B" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect(await screen.findByText("The name was not saved")).toBeInTheDocument();
});

it("who is no administrator reads the names and has nothing to press", async () => {
  serve(() => ({ status: 200, body: { ...FIGURES, may_name: false } }));
  render(<WhoAndWhy brief={brief()} onOpen={() => undefined} />);
  const people = await screen.findByTestId("people");
  expect(people).toHaveTextContent("4 open, Nobody yet");
  expect(within(people).queryByRole("button")).toBeNull();
});

it("a clause opens the very questions it counts", async () => {
  serve(() => ({ status: 200, body: FIGURES }));
  const onOpen = vi.fn();
  render(<WhoAndWhy brief={brief()} onOpen={onOpen} />);
  const part = await screen.findByTestId("clauses");
  expect(part).toHaveTextContent("3 of the 7 open questions read name a clause the app could place.");
  fireEvent.click(within(part).getByRole("button", { name: /^2 questions/ }));
  fireEvent.click(within(part).getByRole("button", { name: "TQ-0002" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", id: "q2" });
});

it("without the server's answer, or from an older server, the parts stay away and nothing reads 0", async () => {
  serve(() => ({ status: 404, body: {} }));
  const { container } = render(<WhoAndWhy brief={brief([{ from: "2026-03-08", received: 3, approved: 0 } as never])} onOpen={() => undefined} />);
  await waitFor(() => expect(calls.length).toBe(1));
  expect(container).toBeEmptyDOMElement();
});

/** Who has the work, came in against answered, and the standards they name (owner, 24 Dec 2026, step 2). Invented figures and names. */
import { useEffect, useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { forgetLast } from "./lastFigures";

import type { DashboardBrief } from "../../api/dashboardBrief";
import { dashboardInsight, type Insight } from "../../api/dashboardInsight";
import type { WorkKind } from "../../api/dashboardWork";
import { loads, peopleTitle, standardsTitle, trendTitle } from "./insightWords";
import type { Target } from "./needsYou";
import { NamedMost, WhoHasIt } from "./WhoAndWhy";

const kind = (id: string, label: string, app: number, engineer = 0, record = 0) => ({ id, label, stages: { app, engineer, send: 0, record, done: 9 } }) as unknown as WorkKind;
const KINDS = [kind("TQ", "Technical queries", 1, 1), kind("CFC", "CFCs", 4), kind("submittal", "Submittals", 0, 0, 3), { id: "letter", label: "Letters", stages: null } as unknown as WorkKind];
const FIGURES: Insight = {
  people: { TQ: "A. Example" }, may_name: true, accounts: ["B. Example", "C. Example"],
  standards: { naming: 3, of: 7, unread: 0, closed: 0, rows: [{ standard: "API 610", held: false, queries: [{ id: "q1", ref: "INV-TQ-0001", kind: "TQ" }, { id: "q2", ref: "INV-TQ-0002", kind: "TQ" }] }] },
};
const week = (from: string, received: number, answered?: number) => ({ from, received, approved: 0, answered });
const brief = (weeks = [week("2026-03-01", 0, 0), week("2026-03-08", 3, 5)]) => ({ queries: { weeks }, work: { kinds: KINDS } }) as unknown as DashboardBrief;
const calls: Array<{ url: string; body?: string }> = [];
const serve = (answer: (url: string) => { status: number; body: unknown }) => vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
  calls.push({ url: String(url), body: init?.body as string });
  const a = answer(String(url));
  return new Response(JSON.stringify(a.body), { status: a.status, headers: { "Content-Type": "application/json" } });
}));
/** The page holds the figures, because the decisions above name the same people. */
function Page({ brief: b, onOpen, naming }: { brief: DashboardBrief; onOpen: (to: Target) => void; naming?: string }) {
  const [figures, setFigures] = useState<Insight | null>(null);
  useEffect(() => { void dashboardInsight().then((r) => { if (r.ok) setFigures(r.data); }); }, []);
  return <><WhoHasIt brief={b} figures={figures} onFigures={setFigures} naming={naming} /><NamedMost figures={figures} onOpen={onOpen} /></>;
}
afterEach(() => { forgetLast(); vi.unstubAllGlobals(); calls.length = 0; });

it("says for which open work nobody is named, and in plain words when all have a person", () => {
  const rows = loads(KINDS);
  expect(rows.map((r) => [r.id, r.open])).toEqual([["CFC", 4], ["TQ", 2]]); // nothing left, or steps nobody records: no row
  expect(loads([{ id: "letter", label: "Letters", stages: null, answer_wanted: 3 } as unknown as WorkKind])).toEqual([{ id: "letter", label: "Letters", open: 3 }]); // letters that need a reply
  expect(peopleTitle(rows, FIGURES.people)).toBe("Nobody is named as responsible for CFCs");
  expect(peopleTitle([...rows, { id: "x", label: "X", open: 1 }], FIGURES.people)).toBe("Nobody is named for 2 of 3 kinds of open work");
  expect(peopleTitle(rows, {})).toBe("Nobody is named as responsible for the open work yet");
  expect(peopleTitle(rows, { TQ: "A", CFC: "B" })).toBe("Every kind of work listed here has a responsible person");
});

it("says what came in and what was answered, each figure with its own word", () => {
  expect(trendTitle([week("a", 3, 5)])).toBe("3 questions came in and 5 replies were approved or recorded so far this week");
  expect(trendTitle([week("a", 1, 1)])).toBe("1 question came in and 1 reply was approved or recorded so far this week");
  expect(trendTitle([week("a", 9, 9), week("b", 0, 0)])).toBe("No question came in and no reply was approved so far this week");
  expect(standardsTitle({ rows: [], naming: 0, of: 7, unread: 0, closed: 0 })).toBe("No standard is named in more than one open question");
});

it("an administrator names a person, and the page says it gives no access", async () => {
  serve((url) => ({ status: 200, body: url.includes("people") ? { ...FIGURES, people: { TQ: "A. Example", CFC: "B. Example" } } : FIGURES }));
  render(<Page brief={brief()} onOpen={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "name a person for CFCs" }));
  expect(screen.getByText(/It gives nobody more access/)).toBeInTheDocument();
  // the people with an account are offered; none is made up
  expect([...document.querySelectorAll("#person-names option")].map((o) => o.getAttribute("value"))).toEqual(["B. Example", "C. Example"]);
  fireEvent.change(screen.getByLabelText("Who is responsible for CFCs?"), { target: { value: "B. Example" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect(await screen.findByText("Every kind of work listed here has a responsible person")).toBeInTheDocument();
  expect(JSON.parse(calls.at(-1)!.body!)).toEqual({ kind: "CFC", name: "B. Example" });
});

it("asked for from a decision, the form stands open for that very work", async () => {
  serve(() => ({ status: 200, body: FIGURES }));
  render(<Page brief={brief()} onOpen={() => undefined} naming="CFC" />);
  expect(await screen.findByLabelText("Who is responsible for CFCs?")).toBeInTheDocument();
});

it("a name that was not saved is said, and the form stays open", async () => {
  serve((url) => (url.includes("people") ? { status: 500, body: {} } : { status: 200, body: FIGURES }));
  render(<Page brief={brief()} onOpen={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "name a person for CFCs" }));
  fireEvent.change(screen.getByLabelText("Who is responsible for CFCs?"), { target: { value: "B" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect(await screen.findByText("The name was not saved")).toBeInTheDocument();
});

it("who is no administrator reads the names and has nothing to press", async () => {
  serve(() => ({ status: 200, body: { ...FIGURES, may_name: false } }));
  render(<Page brief={brief()} onOpen={() => undefined} />);
  const people = await screen.findByTestId("people");
  expect(people).toHaveTextContent("4 open, nobody yet");
  expect(within(people).queryByRole("button")).toBeNull();
});

it("a standard opens the very questions it counts", async () => {
  serve(() => ({ status: 200, body: FIGURES }));
  const onOpen = vi.fn();
  render(<Page brief={brief()} onOpen={onOpen} />);
  const part = await screen.findByTestId("named-standards");
  expect(part).toHaveTextContent("3 of the 7 open questions read name a standard.");
  expect(part).toHaveTextContent("The app holds no copy of API 610, so it cannot check an answer against it.");
  fireEvent.click(within(part).getByRole("button", { name: /^2 questions/ }));
  fireEvent.click(within(part).getByRole("button", { name: "TQ-0002" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", id: "q2" });
});

it("says how many questions have no readable form, and calls no standard absent when the server does not say so", async () => {
  serve(() => ({ status: 200, body: { ...FIGURES, standards: { ...FIGURES.standards!, unread: 2, rows: FIGURES.standards!.rows.map((r) => ({ ...r, held: null })) } } }));
  render(<Page brief={brief()} onOpen={() => undefined} />);
  const part = await screen.findByTestId("named-standards");
  expect(part).toHaveTextContent("2 more have no form the app could read.");
  expect(part).not.toHaveTextContent("holds no copy");
});

it("without the server's answer, or from an older server, the parts stay away and nothing reads 0", async () => {
  serve(() => ({ status: 404, body: {} }));
  const { container } = render(<Page brief={brief([{ from: "2026-03-08", received: 3, approved: 0 } as never])} onOpen={() => undefined} />);
  await waitFor(() => expect(calls.length).toBe(1));
  expect(container).toBeEmptyDOMElement();
});

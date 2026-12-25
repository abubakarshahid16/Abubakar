/** The decisions and the news of the manager's page (owner, 25 Dec 2026). Invented figures and names. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { DashboardBrief } from "../../api/dashboardBrief";
import type { Insight } from "../../api/dashboardInsight";
import type { WorkKind } from "../../api/dashboardWork";
import { DecisionPart, ManagerBand, SinceLast } from "./ManagerPage";

const kind = (over: Partial<WorkKind> = {}) => ({ id: "CFC", label: "CFCs", one: "CFC", many: "CFCs", sign: "other", total: 3, stages: { app: 0, engineer: 3, send: 0, record: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0,
  soon: null, since: null, not_timed: 0, page: "technicalQueries", search: "?kind=CFC", items: [], ...over }) as WorkKind;
const people = (may_name: boolean, named: Record<string, string> = {}) => ({ people: named, may_name, standards: null }) as unknown as Insight;
const show = (k: WorkKind, who: Insight | null, onName = vi.fn(), onOpen = vi.fn()) => { render(<DecisionPart work={{ kinds: [k], weeks: [] }} today="2026-03-10" people={who} onName={onName} onOpen={onOpen} />); return { onName, onOpen }; };

it("a decision names who has it; only one who may name a person can press to do it", () => {
  const { onName, onOpen } = show(kind(), people(true));
  fireEvent.click(screen.getByRole("button", { name: /^nobody yet, name a person/ }));
  expect(onName).toHaveBeenCalledWith("CFC");
  fireEvent.click(screen.getByRole("button", { name: "Read the 3 replies" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", search: "?kind=CFC&show=waiting" });
});

it("for others the missing name is only said, a known name is shown, and an unread answer claims nothing", () => {
  show(kind(), people(false));
  expect(screen.getByText("nobody named yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^nobody yet, name a person/ })).toBeNull();
  show(kind(), people(true, { CFC: "A. Example" }));
  expect(screen.getByText("A. Example")).toBeInTheDocument();
  show(kind(), null);
  expect(screen.getAllByText("Who:")).toHaveLength(2);
});

it("closing what has a reply on record offers no name: that work is not in the list of names", () => {
  show(kind({ stages: { app: 0, engineer: 0, send: 0, record: 4, done: 0 } }), people(true));
  expect(screen.getByRole("heading", { name: "Close 4 CFCs that already have a reply" })).toBeInTheDocument();
  expect(screen.queryByText("Who:")).toBeNull();
});

it("a quiet day says that nothing waits", () => {
  show(kind({ total: 0, stages: { app: 0, engineer: 0, send: 0, record: 0, done: 0 } }), people(true));
  expect(screen.getByRole("heading", { name: "Nothing waits for you today, as far as the app can see" })).toBeInTheDocument();
});

it("says what is new since the last visit, in Saudi time, and how much more stands below", () => {
  const what = ["reply_written", "reply_approved", "query_received", "follow_up_received"];
  const brief = { today: "2026-03-10", changes: what.map((w, i) => ({ at: `2026-03-10T0${8 - i}:30:00Z`, what: w, count: null, ref: `INV-TQ-000${i + 1}`, query_id: String(i) })) } as unknown as DashboardBrief;
  const { rerender } = render(<SinceLast brief={brief} before={null} onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "New since yesterday:" })).toHaveTextContent("TQ-0004"); // one more is written, not counted
  rerender(<SinceLast brief={brief} before="2026-03-10T08:00:00Z" onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "New since the last visit at 11:00:" })).toHaveTextContent("A new reply was written for TQ-0001.");
  rerender(<SinceLast brief={brief} before="2026-03-10T09:00:00Z" onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "Nothing since the last visit at 12:00. Earlier changes stand further down." })).toBeInTheDocument();
  rerender(<SinceLast brief={{ ...brief, changes: [] }} before="2026-03-10T09:00:00Z" onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "Nothing new since the last visit at 12:00." })).toBeInTheDocument();
});

it("the point about money stands first, three decisions at most, and what is left over stays one press away", () => {
  const stages = { app: 0, engineer: 3, send: 0, record: 0, done: 0 }, onOpen = vi.fn();
  const kinds = ["TQ", "CFC", "submittal", "deliverable"].map((id) => kind({ id, label: `${id}s`, one: id, many: `${id}s`, stages, page: id === "submittal" ? "review" : id === "deliverable" ? "deliverables" : "technicalQueries" }));
  const part = (lead?: { key: string; title: string; note: string }) => <DecisionPart work={{ kinds, weeks: [] }} today="2026-03-10" people={null} lead={lead} onName={vi.fn()} onOpen={onOpen} />;
  const titles = (c: HTMLElement) => [...c.querySelectorAll(".kit-decision h3")].map((h) => h.textContent);
  const { container, rerender } = render(part());
  const counted = titles(container), after = () => screen.getAllByRole("button").filter((b) => b.closest(".kit-decide__then")).length;
  expect(counted).toHaveLength(3);
  const before = after();
  rerender(part({ key: "m", title: "Widget letter", note: "The AI\u2019s reading, today at 09:00." }));
  expect(titles(container)).toEqual(["Widget letter", counted[0], counted[1]]);
  expect(screen.getByRole("heading", { name: "3 things to decide today" })).toBeInTheDocument();
  expect(after()).toBe(before + 1); // the third is not lost
});

it("the band says each figure once and never two things that disagree; every part has its own name and opens its own list", () => {
  const onOpen = vi.fn(), band = (...kinds: WorkKind[]) => <ManagerBand work={{ kinds, weeks: [] }} today="2026-03-10" eyebrow="" onOpen={onOpen} />;
  const letter = kind({ id: "letter", one: "letter", many: "letters", label: "Letters", stages: null as never, page: "documents", answer_wanted: 6, answer_late: 2, days: [-9, -2, 3] });
  const { rerender } = render(band(kind({ late: 1, days: [-1, 0, 4] }), letter));
  fireEvent.click(screen.getByRole("button", { name: "2 letters, past their date" }));
  fireEvent.click(screen.getByRole("button", { name: "1 letter, due within a week" }));
  fireEvent.click(screen.getByRole("button", { name: "1 CFC, past their date" }));
  expect(onOpen.mock.calls.map((c) => c[0].search)).toEqual(["?kind=LETTER&show=overdue", "?kind=LETTER", "?kind=CFC&show=overdue"]);
  // letters wait, none late, no question open: nothing says that nothing waits
  rerender(band({ ...letter, answer_late: 0, days: [3] }));
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Open questions and letters of the contractor wait for an answer");
  // only approved replies are open: the headline is about them, the late deliverable and the reviews are named beside it
  const sent = kind({ total: 7, stages: { app: 0, engineer: 0, send: 7, record: 0, done: 0 }, days: [2] }), review = kind({ id: "review", one: "review", many: "reviews", page: "review", stages: { app: 0, engineer: 5, send: 0, record: 0, done: 0 } });
  const paper = kind({ id: "deliverable", one: "deliverable", many: "deliverables", page: "deliverables", late: 1, dated: 3, stages: { app: 4, engineer: 0, send: 0, record: 0, done: 0 }, soon: { app: 2, engineer: 0, send: 0, first: "2026-03-11" } });
  rerender(band(sent, review, paper));
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Approved replies have no sending recorded");
  expect(screen.getByText("5 reviews wait for a signature. 1 deliverable is late. 2 deliverables are due within a week.")).toBeInTheDocument();
  // no question open: what is due soon is still said
  rerender(band(paper));
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("1 deliverable is late");
  expect(screen.getByText("2 deliverables are due within a week.")).toBeInTheDocument();
  // only a review waits: said once
  rerender(band(kind({ id: "review", one: "review", many: "reviews", page: "review" })));
  expect(screen.getByRole("region").textContent!.match(/3 /g)).toHaveLength(1);
});

it("the first view: what to decide first with its button, how many points cost or save, one whole counted once, and the contract's next day", () => {
  const onOpen = vi.fn(), go = vi.fn(), to = vi.fn(), page = vi.fn();
  const work = { kinds: [kind({ total: 10, late: 1, days: [-1, 0, 4], stages: { app: 2, engineer: 3, send: 0, record: 2, done: 3 } })], weeks: [] };
  const row = (key: "lose" | "save", value: number) => ({ key, value, words: "money risks", names: ["A", "B", "C"].slice(0, value), none: "No saving found by the AI", more: value > 0 ? "2 more, not proven by a paper" : undefined, onOpen: to });
  const band = (next: { left: number; of?: number }) => <ManagerBand work={work} today="2026-03-10" eyebrow="" onOpen={onOpen} stand={{ by: "Read by the AI. A person checks it.", first: { key: "f", title: "Answer the letter", stake: "It may cost.", sum: "no sum known", known: "KJO has answered.", who: "Contract person", go: "Open letter", onGo: go }, tally: [row("lose", 3), row("save", 0)], next: { ...next, name: "Last day", when: "20 March 2026", onGo: page } }} />;
  const { container, rerender } = render(band({ left: 10, of: 90 }));
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Decide first Answer the letter");
  for (const words of ["It may cost. Sum: no sum known.", "KJO has answered.", "A; B; and 1 more", "No saving found by the AI", "5 contractor questions and letters are still open, 5 questions answered or closed", "Read by the AI. A person checks it.", "2 more, not proven by a paper"]) expect(screen.getByText(words)).toBeVisible();
  // five settled, one late, two due within a week, and the other two: ten, each once
  expect(screen.getByRole("img", { name: /^Contractor questions/ })).toHaveAccessibleName("Contractor questions and letters: 5 TQs and CFCs with a KJO reply on record, or closed, 1 past their date, 2 due within a week, 2 later, or without a date");
  expect(screen.getByText(/^By step, the rest are 2 questions still in work\. In the bar, each stands once by its date\./)).toBeVisible();
  expect(screen.getByRole("img", { name: "80 of 90 days are used" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open letter" })); fireEvent.click(screen.getByRole("button", { name: /money risks/ })); fireEvent.click(screen.getByRole("button", { name: "Open the contract page" }));
  expect([go, to, page].map((f) => f.mock.calls.length)).toEqual([1, 1, 1]);
  rerender(band({ left: 0 })); // the start is not known: no bar is drawn
  expect(container.querySelector(".kit-days-left")).toHaveTextContent(/^Today/);
  expect(container.querySelector(".kit-days-left__bar")).toBeNull();
});

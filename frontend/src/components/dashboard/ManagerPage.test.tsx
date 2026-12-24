/** The decisions and the news of the manager's page (owner, 25 Dec 2026). Invented figures and names. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { DashboardBrief } from "../../api/dashboardBrief";
import type { Insight } from "../../api/dashboardInsight";
import type { WorkKind } from "../../api/dashboardWork";
import { DecisionPart, SinceLast } from "./ManagerPage";

const kind = (over: Partial<WorkKind> = {}) => ({ id: "CFC", label: "CFCs", one: "CFC", many: "CFCs", sign: "other", total: 3, stages: { app: 0, engineer: 3, send: 0, record: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0,
  soon: null, since: null, not_timed: 0, page: "technicalQueries", search: "?kind=CFC", items: [], ...over }) as WorkKind;
const people = (may_name: boolean, named: Record<string, string> = {}) => ({ people: named, may_name, standards: null }) as unknown as Insight;
const show = (k: WorkKind, who: Insight | null, onName = vi.fn(), onOpen = vi.fn()) => { render(<DecisionPart work={{ kinds: [k], weeks: [] }} today="2026-03-10" people={who} onName={onName} onOpen={onOpen} />); return { onName, onOpen }; };

it("a decision names who has it; only one who may name a person can press to do it", () => {
  const { onName, onOpen } = show(kind(), people(true));
  fireEvent.click(screen.getByRole("button", { name: "name a person" }));
  expect(onName).toHaveBeenCalledWith("CFC");
  fireEvent.click(screen.getByRole("button", { name: "Read the 3 replies" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", search: "?kind=CFC&show=waiting" });
});

it("for others the missing name is only said, a known name is shown, and an unread answer claims nothing", () => {
  show(kind(), people(false));
  expect(screen.getByText("nobody named yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "name a person" })).toBeNull();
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
  expect(screen.getByRole("region", { name: "New since yesterday:" })).toHaveTextContent("And 1 more.");
  rerender(<SinceLast brief={brief} before="2026-03-10T08:00:00Z" onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "New since the last visit at 11:00:" })).toHaveTextContent("A new reply was written for TQ-0001.");
  rerender(<SinceLast brief={brief} before="2026-03-10T09:00:00Z" onOpen={() => undefined} />);
  expect(screen.getByRole("region", { name: "Nothing new since the last visit at 12:00." })).toBeInTheDocument();
});

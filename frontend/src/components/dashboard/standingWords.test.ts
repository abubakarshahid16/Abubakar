/** Where the work stands, in four figures and one chart (owner, 25 Dec 2026). Invented figures. */
import { expect, it } from "vitest";

import type { WorkKind } from "../../api/dashboardWork";
import { inWork, lateness, openAll, openLetters, otherWork, standing, standingTitle } from "./standingWords";

const TODAY = "2026-03-10";
const kind = (id: string, over: Partial<WorkKind> = {}): WorkKind => ({
  id, label: `${id}s`, one: id, many: `${id}s`, sign: "other", total: 9, stages: { app: 0, engineer: 0, send: 0, record: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0,
  soon: null, since: null, not_timed: 0, page: "technicalQueries", search: `?kind=${id}`, items: [], ...over,
});
const work = (...kinds: WorkKind[]) => ({ kinds, weeks: [] });
const stages = (app: number, engineer: number, send: number) => ({ app, engineer, send, record: 4, done: 5 });
const CFC = kind("CFC", { stages: stages(1, 2, 3), late: 3, late_to_send: 3, dated: 5, days: [-9, -2, -1, 0, 6] });
const TQ = kind("TQ", { stages: stages(0, 7, 0), since: "2026-02-28" });
const LETTER = kind("letter", { stages: null, page: "documents", answer_wanted: 6, answer_late: 2, days: [-41, -7, 9, 30] });
const REVIEW = kind("review", { page: "review", stages: stages(0, 2, 0) });

it("four figures, each with the parts that open its own list", () => {
  const w = work(CFC, TQ, LETTER, REVIEW), [late, soon, engineer, send] = standing(w, TODAY);
  expect([late.value, soon.value, engineer.value, send.value]).toEqual([5, 2, 9, 3]); // a review is signed, not answered
  expect(late.parts.map((p) => [p.words, p.show])).toEqual([["3 CFCs", "overdue"], ["2 letters", "overdue"]]);
  expect(late.change).toBe("3 of them in the last 7 days");
  expect(soon.change).toBe("the first today");
  expect(engineer.change).toBeUndefined(); // the CFCs' oldest may be one in work: no age for the nine together
  expect(standing(work(TQ, LETTER), TODAY)[2].change).toBe("the oldest came 10 days ago");
  expect(standing(work({ ...TQ, not_timed: 1 }), TODAY)[2].change).toBeUndefined();
  expect(openAll(w)).toBe(6 + 7 + 6); // what has a reply on record is not open
  expect(inWork(w)).toBe(1);
  expect(otherWork(w)).toBe("2 reviews wait for a signature.");
  expect(otherWork(work(kind("deliverable", { page: "deliverables", late: 1, soon: { app: 2, engineer: 0, send: 0, first: TODAY } })))).toBe("1 deliverable is late. 2 deliverables are due within a week.");
});

it("no figure is made up where nothing is known", () => {
  const [late, soon, engineer] = standing(work(kind("TQ")), TODAY);
  expect([late.change, soon.change, engineer.change]).toEqual([undefined, undefined, undefined]);
  // a server from before the days are sent: the week still counts
  expect(standing(work(kind("CFC", { soon: { app: 1, engineer: 2, send: 0, first: TODAY } })), TODAY)[1].value).toBe(3);
});

it("a letter whose reply is written and not sent still waits: late and open count it, as the Letters page does", () => {
  const one = work({ ...LETTER, answer_wanted: 6, answer_late: 2, answer_written: 3, answer_written_late: 3 });
  expect(openLetters(one)).toBe(9); // they have no steps: the first view names them by themselves
  const late = standing(one, "2026-12-25").find((s) => s.key === "late")!;
  expect([late.value, late.parts[0]!.words, openAll(one)]).toEqual([5, "5 letters", 9]);
});

it("the line at the top draws the conclusion, repeats no figure and never calls an approved reply unanswered", () => {
  expect(standingTitle(work(LETTER, TQ))).toBe("Some answers to the contractor are past their date, and written replies wait for an engineer\u2019s check");
  expect(standingTitle(work(CFC))).toBe("Find out whether the late approved replies went out; other written replies wait for an engineer\u2019s check");
  expect(standingTitle(work(TQ))).toBe("Written replies wait for an engineer\u2019s check");
  expect(standingTitle(work({ ...TQ, dated: 1 }))).toBe("Written replies wait for an engineer\u2019s check");
  expect(standingTitle(work({ ...LETTER, answer_late: 0, days: [9, 30] }))).toBe("Open questions and letters of the contractor wait for an answer");
  expect(standingTitle(work(kind("TQ")))).toBeNull();
  expect(standingTitle(work(kind("TQ", { stages: stages(0, 0, 2) })))).toBe("Approved replies have no sending recorded"); // not called unanswered
});

it("the chart holds every open one with a date once, and says how many have none", () => {
  const l = lateness(work(CFC, TQ, LETTER))!;
  expect(l.steps.map((s) => [s.name, s.counts.CFC, s.counts.letter])).toEqual([["Over 4 weeks", 0, 1], ["2 to 4 weeks", 0, 0], ["1 to 2 weeks", 1, 0], ["Up to a week", 2, 1], ["Within 7 days", 2, 0], ["8 to 14 days", 0, 1], ["Later", 0, 1]]);
  expect(l.steps.flatMap((s) => Object.values(s.counts)).reduce((a, b) => a + b, 0)).toBe(9);
  expect(l.title).toBe("Most of the late ones are CFCs");
  expect(l.note).toBe("The longest is 41 days late. Open questions and letters by their date. 10 more have no date the app knows.");
  expect(l.steps[3].about).toBe("2 CFCs and 1 letter up to a week late");
  expect(lateness(work(TQ))).toBeNull();
});

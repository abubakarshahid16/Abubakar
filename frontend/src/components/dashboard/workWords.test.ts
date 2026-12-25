/** The sentences of the work board (owner, 24 Dec 2026: every kind a contractor sends or asks for). Invented figures. */
import { describe, expect, it } from "vitest";

import type { WorkItem, WorkKind } from "../../api/dashboardWork";
import { busyWeeks, doorWords, firstThings, inOrder, managerHeadline, managerLead, openQuestions, outsideNote, trackOrder, waitNote, waitOf, weeksWords, wordsOf, workHeadline } from "./workWords";
import { openKind } from "./workTargets";

const TODAY = "2026-03-10";
const item = (over: Partial<WorkItem>): WorkItem => ({ id: "i", name: "INV-1", text: "Invented", days_left: null, stage: "engineer", ...over });
const kind = (id: string, one: string, engineer: number, over: Partial<WorkKind> = {}): WorkKind => ({
  id, label: `${one}s`, one, many: `${one}s`, sign: "other", total: engineer, stages: { app: 0, engineer, send: 0, record: 0, done: 0 }, late: 0, late_to_send: 0, dated: 0, stopped: 0,
  soon: null, since: null, not_timed: 0, page: "technicalQueries", search: null, items: [], ...over,
});
const work = (...kinds: WorkKind[]) => ({ kinds, weeks: [] });
const day = (iso: string) => iso;

describe("the first sentence", () => {
  it("adds what waits over every kind, and names the late kind only when it is one", () => {
    expect(workHeadline(work(kind("CFC", "CFC", 3, { late: 2, dated: 4 }), kind("submittal", "submittal", 5, { page: "review" })))).toBe("2 CFCs are late and 8 items wait for an engineer");
    expect(workHeadline(work(kind("CFC", "CFC", 0, { late: 2 }), kind("TQ", "TQ", 0, { late: 1 })))).toBe("3 items are late");
  });
  it("says no deadline has passed only when a deadline is known", () => {
    expect(workHeadline(work(kind("TQ", "TQ", 1)))).toBe("1 item waits for an engineer");
    expect(workHeadline(work(kind("TQ", "TQ", 1, { dated: 1 })))).toBe("No known deadline has passed, and 1 item waits for an engineer");
    expect(workHeadline(work())).toBe("Nothing from a contractor waits");
  });
});

describe("what a manager reads first (owner, 25 Dec 2026)", () => {
  const cfc = kind("CFC", "CFC", 16, { stages: { app: 5, engineer: 16, send: 20, record: 0, done: 0 }, late: 7, late_to_send: 7, soon: { app: 0, engineer: 2, send: 6, first: "2026-03-12" } });
  const sub = kind("submittal", "submittal", 5, { page: "review" });
  it("counts only what surely waits for our approval; an approved reply may have gone out, so it stands apart", () => {
    expect(managerHeadline(work(cfc, sub))).toBe("16 replies to the contractor are written. An engineer must check them.");
    expect(openQuestions(work(cfc, sub))).toEqual({ app: 5, engineer: 16, send: 20, all: 41 }); // a review is no question
    expect(managerLead(work(cfc, sub))).toEqual({ late: "7 approved replies are past their deadline.", rest: "8 questions are due within a week. 5 reviews wait for a signature." });
  });
  it("a quiet day says so, with nothing late", () => {
    expect(managerHeadline(work(kind("CFC", "CFC", 0)))).toBe("Nothing from a contractor waits");
    expect(managerLead(work(kind("CFC", "CFC", 0)))).toEqual({ late: "", rest: "" });
  });
  it("a decision asks whether approved late replies went out, and advises to check before sending", () => {
    const [late, soon] = firstThings(work(cfc), TODAY, day);
    expect([late.ask, late.go]).toEqual(["Did the 7 late CFC replies go out?", "Check the 7 late CFCs"]);
    expect(late.advice).toBe("check which went out already. Send the rest after an engineer has read them.");
    expect([soon.when, soon.advice]).toEqual(["First in 2 days", "have the 2 written ones checked first."]);
  });
  it("one word under each door, the most pressing", () => {
    const at = (over: object) => ({ stages: { app: 0, engineer: 0, send: 0, record: 0, done: 1, ...over }, total: 1 });
    expect([cfc, sub, kind("TQ", "TQ", 3), kind("TQ", "TQ", 0, at({ send: 1 })), kind("TQ", "TQ", 0, at({ record: 1 })), kind("TQ", "TQ", 0, at({})), kind("t", "t", 0)].map(doorWords))
      .toEqual(["7 past deadline", "5 to sign", "3 for an engineer to check", "1 approved, sending not recorded", "1 to close", "all done", "none here yet"]);
  });
  it("replies that wait are always a thing to decide, also when one of them has a later date", () => {
    const [t] = firstThings(work(kind("TQ", "TQ", 10, { dated: 1 })), TODAY, day);
    expect([t.key, t.stake]).toEqual(["order-TQ", "Our replies are written. The contractor gets them only after an engineer has checked them."]);
  });
  it("never calls an approved reply late, nor says a deadline is kept that may be missed", () => {
    const stages = { app: 0, engineer: 0, send: 7, record: 0, done: 0 }, sent = kind("CFC", "CFC", 0, { stages, late: 7, late_to_send: 7, dated: 7 });
    expect(managerHeadline(work(sent))).toBe("7 approved replies have no sending recorded, and none waits for an engineer");
    expect(managerHeadline(work(sent, sub))).toBe("5 items wait for an engineer");
    expect(managerHeadline(work(sent, sub, kind("TQ", "TQ", 0, { dated: 1 })))).toBe("5 items wait for an engineer"); // another kind's date changes nothing
    expect(managerHeadline(work({ ...sent, late: 9 }))).toBe("2 CFCs are late");
  });
  it("replies that wait stay a thing to do beside an approved late one; a paper already named as a submittal is not named twice", () => {
    const cfc15 = kind("CFC", "CFC", 15, { stages: { app: 0, engineer: 15, send: 1, record: 0, done: 0 }, late: 1, late_to_send: 1, dated: 1 });
    expect(firstThings(work(cfc15), TODAY, day).map((t) => t.ask)).toEqual(["Did the late CFC reply go out?", "Have 15 CFC replies checked by an engineer"]);
    // the oldest open one is the approved one: its age is not said of those that wait
    expect(firstThings(work({ ...cfc15, since: "2026-01-20" }), TODAY, day)[1]!.when).toBeUndefined();
    // some are late in work, others wait: the waiting ones are still named
    expect(firstThings(work(kind("TQ", "TQ", 3, { stages: { app: 3, engineer: 3, send: 0, record: 0, done: 0 }, late: 3, dated: 3 })), TODAY, day).map((t) => t.key)).toEqual(["late-TQ", "order-TQ"]);
    expect(firstThings(work(kind("deliverable", "deliverable", 1, { page: "deliverables", twice: 1 })), TODAY, day)).toEqual([]);
  });
  it("to track: questions first, then letters, then the rest, and what holds nothing at the end", () => {
    const kinds = [kind("transmittal", "transmittal", 0), kind("submittal", "submittal", 50, { page: "review" }), kind("letter", "letter", 0, { total: 14, stages: null, page: "documents" }), kind("CFC", "CFC", 2), kind("TQ", "TQ", 9)];
    expect(trackOrder(kinds).map((k) => k.id)).toEqual(["TQ", "CFC", "letter", "submittal", "transmittal"]);
  });
  it("a late form that already holds our text says so on the card; a late deliverable is no question", () => {
    const [form] = firstThings(work(kind("CFC", "CFC", 0, { late: 3, late_with_text: 1 })), TODAY, day);
    expect(form.stake).toBe("The contractor may still be waiting for an answer. In 1 of the forms our answer is already filled in, unsigned.");
    expect(firstThings(work(kind("deliverable", "deliverable", 1, { page: "deliverables", soon: { app: 0, engineer: 1, send: 0, first: TODAY } })), TODAY, day)[0]).toMatchObject({ stake: "1 waits for an engineer.", advice: "name an engineer for the one that waits." });
    const own = kind("deliverable", "deliverable", 2, { page: "deliverables", late: 1 });
    expect(firstThings(work(own), TODAY, day)[0]).toMatchObject({ stake: "A late one can hold up the work that follows it.", advice: "ask who has it, and agree a new date." });
    expect(managerLead(work(own))).toEqual({ late: "1 deliverable is late.", rest: "2 deliverables wait for an engineer." });
  });
});

describe("a line of the board", () => {
  it("an empty kind and one without steps are said in words, never as 0, and stand last", () => {
    const none = kind("transmittal", "transmittal", 0), letters = kind("letter", "letter", 0, { total: 14, stages: null });
    expect([none, letters, kind("TQ", "TQ", 2)].map(wordsOf)).toEqual(["none in the app yet", "14 kept, answers not recorded", undefined]);
    expect(inOrder([none, letters, kind("TQ", "TQ", 2)]).map((k) => k.id)).toEqual(["TQ", "letter", "transmittal"]);
    // once their own page counts them, the tile says the same and leads there
    const counted = { ...letters, answer_wanted: 5, answer_late: 2 };
    expect([doorWords(letters), doorWords(counted), doorWords({ ...counted, answer_wanted: 1, answer_late: 0 }), doorWords({ ...counted, answer_wanted: 0, answer_late: 0 }), wordsOf(counted)])
      .toEqual(["in the app, answers not recorded", "5 need a reply, 2 late", "1 needs a reply", "none needs a reply", "14 kept, 5 need a reply, 2 late"]);
    expect(openKind(counted)).toEqual({ view: "technicalQueries", search: "?kind=LETTER" });
  });
  it("letters that wait for our answer are among the things to do: late ones before what is only due, none when none waits", () => {
    const letter = (over: object) => kind("letter", "letter", 0, { total: 14, stages: null, ...over }), cfc = kind("CFC", "CFC", 4, { soon: { engineer: 4, send: 0, app: 0, first: "2026-03-12" } as never });
    const things = (over: object) => firstThings(work(cfc, letter(over)), TODAY, day);
    const late = things({ answer_wanted: 5, answer_late: 2 });
    expect(late.map((t) => t.kind.id).slice(0, 2)).toEqual(["letter", "CFC"]);
    expect(late[0]).toMatchObject({ ask: "Answer 5 contractor letters", when: "2 late", late: true, go: "Open the letters", stake: "The contractor asks for a reply, and the app knows of none. For 2, the reply date has passed.",
      advice: "the late ones first. What speaks of money or the contract goes to the contract person." });
    expect(things({ answer_wanted: 1, answer_late: 1 })[0]!.stake).toContain("Its reply date has passed.");
    const calm = things({ answer_wanted: 1, answer_late: 0 });
    expect(calm.map((t) => t.kind.id).slice(0, 2)).toEqual(["CFC", "letter"]);
    expect([calm[1]!.ask, calm[1]!.when]).toEqual(["Answer 1 contractor letter", undefined]);
    for (const none of [{ answer_wanted: 0 }, {}]) expect(things(none).some((t) => t.kind.id === "letter")).toBe(false);
  });

  it("a waiting time is said only from a known day, and what it leaves out is said once", () => {
    const tq = kind("TQ", "TQ", 3, { since: "2026-03-01", not_timed: 2 });
    expect([waitOf(tq, TODAY), waitOf(kind("TQ", "TQ", 3), TODAY)]).toEqual(["oldest 9 days", undefined]);
    expect(waitNote(work(tq))).toContain("2 questions from papers loaded into the app are left out");
  });
});

describe("replies the app cannot see (coordinator, 24 Dec 2026)", () => {
  const late = kind("CFC", "CFC", 0, { late: 2, late_to_send: 2, stages: { app: 0, engineer: 0, send: 2, record: 0, done: 0 } });
  const on = (record: number) => ({ stages: { app: 0, engineer: 1, send: 0, record, done: 0 } });
  it("a late question is never a sure fact: check first, unless its form's own text is already named", () => {
    expect(firstThings(work(late), TODAY, day)[0].why).toContain("Some may already be answered outside the app: check before anything is sent.");
    expect(firstThings(work({ ...late, late_with_text: 1 }), TODAY, day)[0].why).not.toContain("Some may already");
  });
  it("under the board it is said for as long as one kind with open questions has none on record", () => {
    expect(outsideNote(work(late, kind("TQ", "TQ", 4)))).toContain("already be answered outside the app");
    expect(outsideNote(work(late, kind("TQ", "TQ", 4, on(1))))).not.toBe("");
    expect(outsideNote(work(kind("TQ", "TQ", 4, on(1))))).toBe("");
    expect(outsideNote(work(kind("submittal", "submittal", 4, { page: "review" })))).toBe("");
  });
});

describe("what to do first", () => {
  const CFC = kind("CFC", "CFC", 2, { late: 1, late_to_send: 1, dated: 3, items: [item({ id: "late", days_left: -4, stage: "send" })], soon: { app: 0, engineer: 1, send: 1, first: "2026-03-11" }, search: "?kind=CFC" });
  const TQ = kind("TQ", "TQ", 65, { since: "2026-02-01", items: [item({ id: "old", came: "2026-02-01" }), item({ id: "next", came: "2026-02-03" }), item({ id: "third", came: "2026-02-04" })] });
  const SUB = kind("submittal", "submittal", 5, { page: "review", since: "2026-03-01" });
  it("late, then due this week, then the biggest pile without a deadline with its oldest named, then the submittals to sign (coordinator, 24 Dec 2026)", () => {
    const things = firstThings(work(SUB, TQ, CFC, kind("question", "other question", 1)), TODAY, day);
    expect(things.map((t) => t.key)).toEqual(["late-CFC", "soon-CFC", "order-TQ", "sign-submittal", "order-CFC", "order-question"]);
    expect(things[0]).toMatchObject({ title: "Check and send the late CFC", search: "?kind=CFC&show=overdue", late: true });
    expect(things[1].why).toBe("1 written, an engineer must check it; 1 approved, not recorded as sent. The first is due tomorrow.");
    expect(things[2]).toMatchObject({ title: "Have 65 TQ replies checked by an engineer" });
    expect(things[2].items!.map((i) => i.id)).toEqual(["old", "next"]);
    expect(things[2].why).toContain("The oldest came 37 days ago.");
    expect(things[3].title).toBe("Check and sign 5 submittal reviews");
  });
  it("a reply on record outside the app is closed, not approved; unsigned text in a late form is asked about; a stopped or unsent one is named (list check of 24 Dec 2026)", () => {
    const stages = { app: 0, engineer: 0, send: 3, record: 34, done: 0 };
    const cfc = kind("CFC", "CFC", 0, { stages, late: 2, late_to_send: 2, late_with_text: 1, record_not_held: 12, stopped: 1, search: "?kind=CFC" });
    const things = firstThings(work(cfc), TODAY, day);
    expect(things.map((t) => [t.key, t.title, t.search])).toEqual([
      ["late-CFC", "Finish the 2 late CFCs", "?kind=CFC&show=overdue"], ["stopped-CFC", "See why 1 CFC stopped", "?kind=CFC&show=stopped"],
      ["record", "Close 34 CFCs that already have a reply", "?kind=CFC&show=record"], ["send-CFC", "Check 3 approved CFC replies before sending", "?kind=CFC&show=approved"],
    ]);
    const both = firstThings(work(cfc, kind("TQ", "TQ", 0, { stages: { ...stages, send: 0, record: 13 }, search: "?kind=TQ" })), TODAY, day).find((t) => t.key === "record");
    expect([both?.title, both?.search]).toEqual(["Close 47 questions that already have a reply", "?show=record"]);
    expect(things[0].why).toContain("1 of the forms already holds our text, unsigned: ask whether it went out before anything is sent.");
    expect(things[2].why).toContain("The app does not hold 12 of the replies.");
    expect(workHeadline(work(kind("CFC", "CFC", 0, { stages })))).toBe("3 approved replies have no sending recorded, and none waits for an engineer");
  });
  it("one paper that waits as a submittal and as a deliverable is one item", () => {
    expect(workHeadline(work(kind("submittal", "submittal", 1, { page: "review" }), kind("deliverable", "deliverable", 1, { page: "deliverables", twice: 1 })))).toBe("1 item waits for an engineer");
  });
  it("nothing waits: nothing is listed", () => expect(firstThings(work(kind("transmittal", "transmittal", 0)), TODAY, day)).toEqual([]));
});

it("the weekly title names what came in this week, and says when nothing did", () => {
  const kinds = [kind("CFC", "CFC", 1), kind("submittal", "submittal", 1)];
  expect(weeksWords({ kinds, weeks: [{ from: "2026-03-01", counts: { CFC: 1 } }, { from: "2026-03-08", counts: { CFC: 25, submittal: 1 } }] }).title).toBe("25 new CFCs and 1 new submittal came in this week");
  expect(weeksWords({ kinds, weeks: [{ from: "2026-03-01", counts: { CFC: 1 } }, { from: "2026-03-08", counts: {} }] }).title).toBe("Nothing new came in this week");
});

it("names the busy weeks when most were empty, and leaves a busy period to the chart", () => {
  const seen = [kind("CFC", "CFC", 1)];
  const weekly = (counts: number[]) => ({ kinds: seen, weeks: counts.map((c, i) => ({ from: `2026-03-0${i + 1}`, counts: (c ? { CFC: c } : {}) as Record<string, number> })) });
  expect(busyWeeks(weekly([0, 0, 1, 0, 0, 0, 0, 25]))).toEqual({ empty: 6, rows: [{ from: "2026-03-08", now: true, total: 25, words: "25 CFCs" }, { from: "2026-03-03", now: false, total: 1, words: "1 CFC" }] });
  expect(busyWeeks(weekly([1, 2, 1, 0, 3, 0, 0, 25]))).toBeNull();
});

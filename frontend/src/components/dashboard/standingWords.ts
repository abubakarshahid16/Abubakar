/** WHERE THE WORK STANDS, in the few figures a manager reads first (owner, 25 Dec 2026). Pure: the server's counts put into words. A question is a
 *  TQ, a CFC or another one of the questions' page; a letter counts while its own page says that the contractor waits: no reply
 *  yet, or one that is written and not sent (the same count as the Letters page's headline). No change against an
 *  earlier day is worked out that the records cannot show: what passed its date in the last seven days can be, what an engineer checked cannot. */
import type { Work, WorkKind } from "../../api/dashboardWork";
import { daysBetween, nameOf } from "./workWords";

const n = (v: number) => v.toLocaleString("en-US");
const WEEK = 7;
const isQuestion = (k: WorkKind) => k.page === "technicalQueries";
const isLetter = (k: WorkKind) => typeof k.answer_wanted === "number";
/** What the contractor waits for an answer to. */
export const asked = (work: Work) => work.kinds.filter((k) => isQuestion(k) || isLetter(k));
const sum = (of: readonly WorkKind[], what: (k: WorkKind) => number) => of.reduce((a, k) => a + what(k), 0);
const lateOf = (k: WorkKind) => (isLetter(k) ? (k.answer_late ?? 0) + (k.answer_written_late ?? 0) : k.late);
const inDays = (k: WorkKind, from: number, to: number) => (k.days ?? []).filter((d) => d >= from && d <= to).length;
const soonOf = (k: WorkKind) => (k.days ? inDays(k, 0, WEEK) : k.soon ? k.soon.app + k.soon.engineer + k.soon.send : 0);
const split = (of: readonly WorkKind[], what: (k: WorkKind) => number) => {
  const parts = of.filter((k) => what(k) > 0).sort((a, b) => what(b) - what(a)).map((k) => `${n(what(k))} ${nameOf(k, what(k))}`);
  return parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
};

export interface Standing { key: "late" | "soon" | "engineer" | "send"; value: number; name: string; parts: Array<{ kind: WorkKind; words: string; /** The filter of the questions' page that holds exactly these; the letters' page has one for the late ones, and lists the rest by their date. */ show: string }>; change?: string }

/** All open questions and letters: what each figure is a part of. */
export const openAll = (work: Work) => sum(asked(work), (k) => (isLetter(k) ? (k.answer_wanted ?? 0) + (k.answer_written ?? 0) : k.stages ? k.stages.app + k.stages.engineer + k.stages.send : 0));

export function standing(work: Work, today: string): Standing[] {
  const all = asked(work), questions = all.filter(isQuestion);
  const engineer = (k: WorkKind) => k.stages?.engineer ?? 0, send = (k: WorkKind) => k.stages?.send ?? 0;
  const parts = (what: (k: WorkKind) => number, show: string) => all.filter((k) => what(k) > 0).sort((a, b) => what(b) - what(a)).map((k) => ({ kind: k, words: `${n(what(k))} ${nameOf(k, what(k))}`, show }));
  const fresh = sum(all, (k) => inDays(k, -WEEK, -1)), next = all.flatMap((k) => (k.days ?? []).filter((d) => d >= 0)).sort((a, b) => a - b)[0];
  // an age is claimed only where it is sure for every one counted: nothing else of its kind is open, and none has an unknown day
  const written = questions.filter((k) => engineer(k) > 0), sure = written.every((k) => k.since && k.stages!.app + send(k) === 0 && !k.not_timed);
  const since = sure ? written.map((k) => k.since!).sort()[0] : undefined;
  const late = sum(all, lateOf), soon = sum(all, soonOf), old = since ? daysBetween(since, today) : 0;
  return [
    { key: "late", value: late, name: "Past their date", parts: parts(lateOf, "overdue"), change: fresh === 0 ? undefined : fresh === late ? "all in the last 7 days" : `${n(fresh)} of them in the last 7 days` },
    { key: "soon", value: soon, name: "Due within a week", parts: parts(soonOf, "soon"), change: soon > 0 && next !== undefined ? `the first ${next === 0 ? "today" : next === 1 ? "tomorrow" : `in ${next} days`}` : undefined },
    { key: "engineer", value: sum(questions, engineer), name: "Written, an engineer must check", parts: parts(engineer, "waiting"), change: old > 1 ? `the oldest came ${n(old)} days ago` : undefined },
    { key: "send", value: sum(questions, send), name: "Approved, no sending recorded", parts: parts(send, "approved"), change: sum(questions, send) > 0 ? "check which went out" : undefined },
  ];
}

/** The conclusion about the questions and letters in one line, without a number: each stands once, in its figure below. null: none is open. */
export function standingTitle(work: Work): string | null {
  const all = asked(work), late = sum(all, lateOf), sent = sum(all, (k) => k.late_to_send), engineer = sum(all, (k) => k.stages?.engineer ?? 0);
  const check = "written replies wait for an engineer\u2019s check";
  if (late > sent) return engineer > 0 ? `Some answers to the contractor are past their date, and ${check}` : "Some answers to the contractor are past their date";
  if (late > 0) return engineer > 0 ? `Find out whether the late approved replies went out; other ${check}` : "Find out whether the late approved replies went out";
  if (engineer > 0) return `${check.charAt(0).toUpperCase()}${check.slice(1)}`;
  if (openAll(work) === 0) return null;
  // approved replies alone wait for nobody's answer
  return openAll(work) > sum(all, (k) => k.stages?.send ?? 0) ? "Open questions and letters of the contractor wait for an answer" : "Approved replies have no sending recorded";
}

/** Of the open ones, those the app or a person still works on: no figure of its own. */
export const inWork = (work: Work) => sum(asked(work), (k) => k.stages?.app ?? 0);
/** The open letters: they have no steps, so among the steps of the first view they are named by themselves. In the bar they stand by their date. */
export const openLetters = (work: Work) => sum(asked(work).filter(isLetter), (k) => (k.answer_wanted ?? 0) + (k.answer_written ?? 0));

/** What waits beside the questions and letters: reviews to sign, deliverables late or due soon. */
export function otherWork(work: Work, /** Only what is due soon: the headline says the rest itself. */ soonOnly = false): string {
  const rest = work.kinds.filter((k) => !isQuestion(k) && !isLetter(k)), signs = sum(rest.filter((k) => k.page === "review"), (k) => k.stages?.engineer ?? 0);
  const soon = rest.map((k) => { const c = soonOf(k); return c > 0 ? `${n(c)} ${nameOf(k, c)} ${c === 1 ? "is" : "are"} due within a week.` : ""; });
  if (soonOnly) return soon.filter(Boolean).join(" ");
  return [signs > 0 ? `${n(signs)} ${signs === 1 ? "review waits" : "reviews wait"} for a signature.` : "",
    ...rest.map((k) => (k.late > 0 ? `${n(k.late)} ${nameOf(k, k.late)} ${k.late === 1 ? "is" : "are"} late.` : "")), ...soon,
    ...rest.filter((k) => k.page !== "review").map((k) => { const c = (k.stages?.engineer ?? 0) - (k.twice ?? 0); return c > 0 ? `${n(c)} ${nameOf(k, c)} ${c === 1 ? "waits" : "wait"} for an engineer.` : ""; })].filter(Boolean).join(" ");
}

const STEPS: Array<{ key: string; name: string; from: number; to: number; about: string }> = [
  { key: "l4", name: "Over 4 weeks", from: -Infinity, to: -29, about: "more than 4 weeks late" },
  { key: "l2", name: "2 to 4 weeks", from: -28, to: -15, about: "2 to 4 weeks late" },
  { key: "l1", name: "1 to 2 weeks", from: -14, to: -8, about: "1 to 2 weeks late" },
  { key: "l0", name: "Up to a week", from: -7, to: -1, about: "up to a week late" },
  { key: "d0", name: "Within 7 days", from: 0, to: 7, about: "due within a week" },
  { key: "d1", name: "8 to 14 days", from: 8, to: 14, about: "due in 8 to 14 days" },
  { key: "d2", name: "Later", from: 15, to: Infinity, about: "due later" },
];
/** How late what is late is, and how much comes next: every open question and letter with a date, once. null: the server does not send the days, or none has one. */
export function lateness(work: Work): { title: string; note: string; kinds: WorkKind[]; steps: Array<{ key: string; name: string; late: boolean; about: string; counts: Record<string, number> }> } | null {
  const kinds = asked(work).filter((k) => (k.days?.length ?? 0) > 0);
  if (kinds.length === 0) return null;
  const steps = STEPS.map((s) => ({ key: s.key, name: s.name, late: s.to < 0, counts: Object.fromEntries(kinds.map((k) => [k.id, inDays(k, s.from, s.to)])),
    about: `${split(kinds, (k) => inDays(k, s.from, s.to)) || "Nothing"} ${s.about}` }));
  const late = kinds.map((k) => ({ k, c: inDays(k, -Infinity, -1) })).filter((x) => x.c > 0).sort((a, b) => b.c - a.c);
  const all = late.reduce((a, x) => a + x.c, 0), worst = -Math.min(0, ...kinds.flatMap((k) => k.days!));
  const undated = openAll(work) - sum(kinds, (k) => k.days!.length);
  return {
    title: all === 0 ? "Nothing with a known date is late" : late.length === 1 ? `Everything late is a ${late[0].k.one}` : late[0].c * 2 > all ? `Most of the late ones are ${late[0].k.many}` : "What is late, and what comes next",
    note: `${worst > 0 ? `The longest is ${n(worst)} ${worst === 1 ? "day" : "days"} late. ` : ""}Open questions and letters by their date.${undated > 0 ? ` ${n(undated)} more have no date the app knows.` : ""}`,
    kinds, steps,
  };
}

/** All questions and letters as one whole, each counted once: settled, late, due within a week, and the other open ones. */
export function wholeOf(work: Work, today: string): Array<{ key: "done" | "late" | "soon" | "rest"; value: number; words: string }> {
  const at = (key: string) => standing(work, today).find((s) => s.key === key)!.value, late = at("late"), soon = at("soon");
  return [{ key: "done", value: sum(work.kinds.filter((k) => isQuestion(k) && k.stages), (k) => k.stages!.record + k.stages!.done), words: "TQs and CFCs with a KJO reply on record, or closed" }, { key: "late", value: late, words: "past their date" },
    { key: "soon", value: soon, words: "due within a week" }, { key: "rest", value: Math.max(0, openAll(work) - late - soon), words: "later, or without a date" }];
}

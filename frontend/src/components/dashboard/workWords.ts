/**
 * THE WORDS OF THE WORK BOARD (owner, 24 Dec 2026: the Dashboard covers everything a contractor sends or asks). Pure: it turns the
 * server's counts into sentences, and it knows no kind by name except where a sentence would be wrong without it.
 */
import type { Work, WorkKind } from "../../api/dashboardWork";

const n = (v: number) => v.toLocaleString("en-US");
export const nameOf = (k: WorkKind, count: number) => (count === 1 ? k.one : k.many);
const listed = (parts: string[]) => (parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`);
const waits = (k: WorkKind) => k.stages?.engineer ?? 0;
const toSend = (k: WorkKind) => k.stages?.send ?? 0;

/** What is late first, then the most waiting; a kind with no steps, then one that holds nothing, at the end. */
export function inOrder(kinds: readonly WorkKind[]): WorkKind[] {
  const rank = (k: WorkKind) => (k.total === 0 ? 2 : k.stages === null ? 1 : 0);
  return [...kinds].sort((a, b) => rank(a) - rank(b) || Number(b.late > 0) - Number(a.late > 0) || waits(b) + toSend(b) - waits(a) - toSend(a) || a.label.localeCompare(b.label));
}

export function workHeadline(work: Work): string {
  const late = inOrder(work.kinds).filter((k) => k.late > 0);
  const waiting = work.kinds.reduce((s, k) => s + waits(k), 0);
  const count = late.reduce((s, k) => s + k.late, 0);
  if (count > 0) {
    const what = late.length === 1 ? `${n(count)} ${nameOf(late[0], count)} ${count === 1 ? "is" : "are"} late` : `${n(count)} items are late: ${listed(late.map((k) => `${n(k.late)} ${nameOf(k, k.late)}`))}`;
    const shown = late.flatMap((k) => k.items.filter((i) => (i.days_left ?? 0) < 0));
    const onlySending = shown.length === count && shown.every((i) => i.stage === "send");
    return onlySending ? `${what}, and only the sending is left` : waiting > 0 ? `${what}, and ${n(waiting)} more wait for an engineer` : what;
  }
  if (waiting > 0) return `${n(waiting)} ${waiting === 1 ? "item waits" : "items wait"} for an engineer, none known to be late`;
  return "Nothing from a contractor waits for you";
}

export function workLead(work: Work): string | undefined {
  const parts = [...work.kinds].filter((k) => waits(k) > 0).sort((a, b) => waits(b) - waits(a)).map((k) => `${n(waits(k))} ${nameOf(k, waits(k))}`);
  const waiting = work.kinds.reduce((s, k) => s + waits(k), 0);
  return waiting > 0 ? `${n(waiting)} ${waiting === 1 ? "item waits" : "items wait"} for an engineer: ${listed(parts)}.` : undefined;
}

export function lateWords(k: WorkKind): string {
  if (k.total === 0 || k.stages === null) return "";
  const open = k.total - k.stages.done;
  return open === 0 ? "" : k.dated === 0 ? "no deadline given" : "none late";
}
export const lineOf = (k: WorkKind) => (k.total === 0 ? "none in the app yet" : `${n(k.total)} in all`);

export interface WorkReason { title: string; why: string; decide?: string; action?: string }
export function reasonOf(k: WorkKind): WorkReason {
  const it = (c: number, one: string, many: string) => (c === 1 ? one : many);
  if (k.total === 0) return { title: `The app holds no ${k.many} yet`, why: `No paper in the app has the name or the number of one. When the first ${k.one} is added, it is counted here.` };
  if (k.stages === null) return { title: `${n(k.total)} ${nameOf(k, k.total)} ${it(k.total, "is", "are")} kept in Documents`, why: "The app can find and read them. It does not record whether a letter still needs an answer, so it cannot say that one waits.", action: "Open them" };
  const { app, engineer, send, done } = k.stages;
  const review = k.page === "review";
  if (k.late > 0) {
    const lateItems = k.items.filter((i) => (i.days_left ?? 0) < 0);
    const sent = lateItems.length === k.late && lateItems.every((i) => i.stage === "send");
    return {
      title: sent ? "Send the late ones first: their replies are approved" : `${n(k.late)} of ${n(k.total)} ${it(k.late, "is", "are")} past the deadline`,
      why: `A late reply can hold up the contractor\u2019s work. ${send > 0 ? `${n(send)} approved ${it(send, "reply waits", "replies wait")} to be sent, and ` : ""}${n(engineer)} more ${it(engineer, "waits", "wait")} for an engineer to read and approve.`,
      decide: sent ? "Who sends the approved replies today?" : "Who answers these today?", action: "Open the late ones",
    };
  }
  if (engineer > 0 && review) return {
    title: engineer === k.total ? `All ${n(k.total)} are reviewed. None is signed yet` : `${n(engineer)} of ${n(k.total)} wait for a signature`,
    why: "The app wrote the comments and marked them \u201cAI, to be checked\u201d. An engineer keeps, changes or drops each one, then signs. Nothing goes to the contractor before that.",
    decide: "Which engineer checks and signs them?", action: "Open the reviews to sign",
  };
  if (engineer > 0) return {
    title: engineer === k.total ? `All ${n(k.total)} have a reply to approve` : `${n(engineer)} of ${n(k.total)} ${it(engineer, "has", "have")} a reply to approve`,
    why: `The app has written ${it(engineer, "this reply", "these replies")}. Nothing goes to a contractor until an engineer has read a reply and approved it.${k.dated === 0 ? " None of them has a clear deadline, so the app cannot say which comes first." : ""}`,
    decide: k.dated === 0 ? "Which ones matter most, and who reads them?" : "Who reads and approves them?", action: "Read the replies",
  };
  if (send > 0) return { title: "Only the sending is left", why: "An engineer has approved these replies. The app never sends a reply by itself.", decide: "Who sends them?", action: "Open the approved ones" };
  if (app > 0) return { title: `${n(app)} ${it(app, "is", "are")} still being prepared`, why: "No person is needed yet.", action: "Open them" };
  return { title: `All ${n(done)} are done`, why: "Nothing of this kind waits for anybody.", action: "Open them" };
}

export function weeksWords(work: Work): { title: string; note: string } {
  const sum = (id: string) => work.weeks.reduce((s, w) => s + (w.counts[id] ?? 0), 0);
  const seen = work.kinds.filter((k) => sum(k.id) > 0).sort((a, b) => sum(b.id) - sum(a.id));
  const now = work.weeks.at(-1)?.counts ?? {};
  const week = Object.values(now).reduce((s, v) => s + v, 0);
  const all = seen.reduce((s, k) => s + sum(k.id), 0);
  return {
    title: week > 0 ? `${n(week)} new ${week === 1 ? "item" : "items"} came in this week` : all > 0 ? "Nothing new came in this week" : `Nothing came in during the last ${work.weeks.length} weeks`,
    note: `By the week they came in, ${work.weeks.length} weeks, ${n(all)} in all. Older papers that were loaded into the app are not counted as new.`,
  };
}

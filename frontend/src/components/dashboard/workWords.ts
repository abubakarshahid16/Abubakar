/**
 * THE WORDS OF THE WORK BOARD (owner, 24 Dec 2026: the Dashboard covers everything a contractor sends or asks). Pure: it turns the
 * server's counts into sentences and an order of what to do first. It counts nothing itself and knows no kind by name.
 */
import type { Work, WorkItem, WorkKind } from "../../api/dashboardWork";
import { CHECK_FIRST } from "./needsYou";

const n = (v: number) => v.toLocaleString("en-US");
const one = (c: number, single: string, several: string) => (c === 1 ? single : several);
export const nameOf = (k: WorkKind, count: number) => one(count, k.one, k.many);
const listed = (parts: string[]) => (parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`);
const waits = (k: WorkKind) => k.stages?.engineer ?? 0;
const toSend = (k: WorkKind) => k.stages?.send ?? 0;
const recorded = (k: WorkKind) => k.stages?.record ?? 0;
const isQuestion = (k: WorkKind) => k.page === "technicalQueries";
/** The kind's own list with one of the page's filters, so it holds exactly the ones counted. */
const filtered = (k: WorkKind, show: string) => (isQuestion(k) ? `${k.search ?? "?"}${k.search ? "&" : ""}show=${show}` : undefined);
const open = (k: WorkKind) => (k.stages ? k.stages.app + k.stages.engineer + k.stages.send : 0);
const isReview = (k: WorkKind) => k.page === "review";
const total = (work: Work, of: (k: WorkKind) => number) => work.kinds.reduce((s, k) => s + of(k), 0);

export const daysBetween = (from: string, to: string) => Math.round((Date.parse(`${to.slice(0, 10)}T00:00:00Z`) - Date.parse(`${from.slice(0, 10)}T00:00:00Z`)) / 86_400_000);

/** The most open work first; a kind with no steps recorded, then one that holds nothing, at the end. */
export function inOrder(kinds: readonly WorkKind[]): WorkKind[] {
  const rank = (k: WorkKind) => (k.total === 0 ? 2 : k.stages === null ? 1 : 0);
  return [...kinds].sort((a, b) => rank(a) - rank(b) || open(b) - open(a) || a.label.localeCompare(b.label));
}

/** What is late and what waits, over every kind. */
export function workHeadline(work: Work): string {
  const late = work.kinds.filter((k) => k.late > 0).sort((a, b) => b.late - a.late);
  const count = total(work, (k) => k.late), waiting = total(work, waits) - total(work, (k) => k.twice ?? 0), send = total(work, toSend);
  const what = late.length === 1 ? `${n(count)} ${nameOf(late[0], count)}` : `${n(count)} items`;
  const wait = `${n(waiting)} ${one(waiting, "item waits", "items wait")} for an engineer`;
  if (count > 0) return waiting > 0 ? `${what} ${one(count, "is", "are")} late and ${wait}` : `${what} ${one(count, "is", "are")} late`;
  if (waiting > 0) return total(work, (k) => k.dated) > 0 ? `No known deadline has passed, and ${wait}` : wait;
  if (send > 0) return `${n(send)} ${one(send, "approved reply has", "approved replies have")} no sending recorded, and none waits for an engineer`;
  return total(work, open) > 0 ? `${n(total(work, open))} ${one(total(work, open), "item is", "items are")} in work, none waits for an engineer` : "Nothing from a contractor waits";
}

/** What stands in place of a bar. */
export function wordsOf(k: WorkKind): string | undefined {
  if (k.total === 0) return "none in the app yet";
  if (k.stages === null) return `${n(k.total)} kept, answers not recorded`;
  return undefined;
}
export function waitOf(k: WorkKind, today: string): string | undefined {
  if (!k.since || open(k) === 0) return undefined;
  const d = daysBetween(k.since, today);
  return d <= 0 ? "since today" : `oldest ${n(d)} ${one(d, "day", "days")}`;
}
/** What the waiting times leave out, said once under the board. */
export function waitNote(work: Work): string | undefined {
  const timed = work.kinds.filter((k) => k.since && open(k) > 0);
  if (timed.length === 0) return undefined;
  const left = timed.reduce((s, k) => s + k.not_timed, 0);
  const how = timed.some(isReview) ? "Days since it came in, or since its review." : "Days since it came in.";
  return left > 0 ? `${how} ${n(left)} ${one(left, "question", "questions")} from papers loaded into the app ${one(left, "is", "are")} left out: the day ${one(left, "it", "they")} came is not known.` : how;
}

/** Late ones whose form already holds COMPANY's text: only a person knows whether it was sent. */
function text(k: WorkKind): string {
  const c = k.late_with_text ?? 0;
  if (c === 0) return isQuestion(k) ? ` ${one(k.late, "It", "Some")} may already be answered outside the app: check before anything is sent.` : "";
  return ` ${c === k.late ? one(c, "Its form", "Their forms") : `${n(c)} of the forms`} already ${one(c, "holds", "hold")} our text, unsigned: ask whether it went out before anything is sent.`;
}

/** Without a record of replies from outside, the app counts a question as open until its reply is sent from here: said under the board. */
export function outsideNote(work: Work): string {
  const waiting = work.kinds.filter((k) => isQuestion(k) && open(k) > 0);
  return waiting.some((k) => recorded(k) === 0) ? "Some questions counted here may already be answered outside the app. It cannot see all of them." : "";
}

export interface First { key: string; kind: WorkKind; title: string; why: string; late?: boolean; items?: WorkItem[]; more?: string; search?: string }
const MOST = 5;
const ITEMS = 3;
const OLDEST = 2;

/** What to do first, in the order a manager would take it: what is late, what is due this week, what only waits for a signature, and between them the
 *  biggest pile without a date. Each names one kind, a number and why now. */
export function firstThings(work: Work, today: string, day: (iso: string) => string): First[] {
  const out: First[] = [];
  const kinds = inOrder(work.kinds);
  for (const k of kinds.filter((x) => x.late > 0)) {
    const send = k.late_to_send === k.late;
    const worst = Math.max(0, ...k.items.map((i) => -(i.days_left ?? 0)));
    out.push({
      key: `late-${k.id}`, kind: k, late: true, title: `${send && !k.late_with_text ? "Check and send" : "Finish"} the ${k.late === 1 ? "" : `${n(k.late)} `}late ${nameOf(k, k.late)}`,
      why: `${send ? `${one(k.late, "Its reply is", "The replies are")} approved, with no sending recorded.` : k.late_to_send > 0 ? `${n(k.late_to_send)} ${one(k.late_to_send, "is", "are")} approved, with no sending recorded.` : "A late one can hold up the contractor\u2019s work."} The oldest is ${n(worst)} ${one(worst, "day", "days")} late, by the dates the app could read.${text(k)}`,
      items: k.items.filter((i) => (i.days_left ?? 0) < 0).slice(0, ITEMS), more: k.late > ITEMS ? `See all ${n(k.late)}` : undefined, search: filtered(k, "overdue"),
    });
  }
  for (const k of kinds.filter((x) => x.soon)) {
    const { engineer, send, app, first } = k.soon!;
    const left = daysBetween(today, first);
    const parts = [engineer ? `${n(engineer)} to approve` : "", send ? `${n(send)} to send` : "", app ? `${n(app)} still being written` : ""].filter(Boolean);
    const all = engineer + send + app;
    out.push({ key: `soon-${k.id}`, kind: k, search: filtered(k, "soon"), title: `${n(all)} ${nameOf(k, all)} ${one(all, "is", "are")} due within a week`, why: `${listed(parts)}. The first is due ${left === 0 ? "today" : left === 1 ? "tomorrow" : `on ${day(first)}`}.` });
  }
  for (const k of kinds.filter((x) => x.stopped > 0)) {
    out.push({ key: `stopped-${k.id}`, kind: k, title: `See why ${n(k.stopped)} ${nameOf(k, k.stopped)} stopped`, why: `The app could not finish ${one(k.stopped, "it", "them")}. Nothing moves until a person looks.`, search: filtered(k, "stopped") });
  }
  // the biggest pile without a deadline stands before the signatures (the longest list a person can shorten), the smaller ones after them
  const piles = kinds.filter((x) => !isReview(x) && waits(x) > 0 && x.dated === 0).sort((a, b) => waits(b) - waits(a));
  const pile = (k: WorkKind) => {
    const c = waits(k), d = k.since ? daysBetween(k.since, today) : null;
    const oldest = k.items.filter((i) => i.stage === "engineer" && i.came).slice(0, OLDEST);
    out.push({ key: `order-${k.id}`, kind: k, title: `Approve ${n(c)} ${nameOf(k, c)}, the oldest first`, why: `${one(c, "Its reply is", "The replies are")} written and ${one(c, "has", "have")} no deadline, so nothing reminds anybody.${d ? ` The oldest came ${n(d)} ${one(d, "day", "days")} ago.` : ""}`,
      search: filtered(k, "waiting"), items: oldest, more: c > oldest.length && oldest.length > 0 ? `See all ${n(c)}` : undefined });
  };
  if (piles.length > 0) pile(piles[0]);
  const sign = (k: WorkKind) => {
    const c = waits(k), d = k.since ? daysBetween(k.since, today) : null;
    out.push({ key: `sign-${k.id}`, kind: k, title: `Check and sign ${n(c)} ${k.id === "submittal" ? `${one(c, "submittal review", "submittal reviews")}` : nameOf(k, c)}`,
      why: `The app has written the comments. ${d ? `The oldest has waited ${n(d)} ${one(d, "day", "days")} for a signature.` : "An engineer keeps or drops each one, then signs."}`, search: `?show=unsigned&of=${k.id}` });
  };
  const reviewed = kinds.filter((x) => isReview(x) && waits(x) > 0);
  reviewed.filter((k) => k.id === "submittal").forEach(sign);
  // quick to clear: the reply exists already, only the closing is left; every kind of question in one line
  const known = kinds.filter((x) => isQuestion(x) && recorded(x) > 0);
  if (known.length > 0) {
    const c = known.reduce((a, k) => a + recorded(k), 0), gone = known.reduce((a, k) => a + (k.record_not_held ?? 0), 0);
    out.push({ key: "record", kind: known[0], title: `Close ${n(c)} ${known.length === 1 ? nameOf(known[0], c) : "questions"} that already ${one(c, "has", "have")} a reply`, search: known.length === 1 ? filtered(known[0], "record") : "?show=record",
      why: `A register or an e-mail records the reply, but the app never sent one. Look at it, then mark the question as answered.${gone ? ` The app does not hold ${n(gone)} of the replies.` : ""}` });
  }
  reviewed.filter((k) => k.id !== "submittal").forEach(sign);
  for (const k of kinds.filter((x) => isQuestion(x) && toSend(x) > x.late_to_send + (x.soon?.send ?? 0))) {
    const c = toSend(k);
    out.push({ key: `send-${k.id}`, kind: k, title: `Check and send ${n(c)} approved ${k.one} ${one(c, "reply", "replies")}`, why: `An engineer has approved ${one(c, "it", "them")}. ${CHECK_FIRST}`, search: filtered(k, "approved") });
  }
  piles.slice(1).forEach(pile);
  return out.slice(0, MOST);
}

/** The weeks in which something came in, newest first; null when most weeks were busy, so that a chart says more than a list. */
export function busyWeeks(work: Work): { rows: Array<{ from: string; now: boolean; total: number; words: string }>; empty: number } | null {
  const rows = work.weeks.map((w, i) => {
    const came = work.kinds.filter((k) => (w.counts[k.id] ?? 0) > 0);
    return { from: w.from, now: i === work.weeks.length - 1, total: came.reduce((s, k) => s + w.counts[k.id], 0), words: listed(came.map((k) => `${n(w.counts[k.id])} ${nameOf(k, w.counts[k.id])}`)) };
  }).filter((w) => w.total > 0).reverse();
  return rows.length > work.weeks.length / 2 ? null : { rows, empty: work.weeks.length - rows.length };
}

export function weeksWords(work: Work): { title: string; note: string } {
  const sum = (id: string) => work.weeks.reduce((s, w) => s + (w.counts[id] ?? 0), 0);
  const seen = work.kinds.filter((k) => sum(k.id) > 0).sort((a, b) => sum(b.id) - sum(a.id));
  const now = work.weeks.at(-1)?.counts ?? {};
  const week = Object.values(now).reduce((s, v) => s + v, 0);
  const all = seen.reduce((s, k) => s + sum(k.id), 0);
  const what = seen.filter((k) => (now[k.id] ?? 0) > 0).map((k) => `${n(now[k.id])} new ${nameOf(k, now[k.id])}`);
  return {
    title: week > 0 ? `${listed(what)} came in this week` : all > 0 ? "Nothing new came in this week" : `Nothing came in during the last ${work.weeks.length} weeks`,
    note: `Questions and submittals by the week they came in, ${n(all)} in ${work.weeks.length} weeks. Older papers loaded into the app are not counted as new.`,
  };
}

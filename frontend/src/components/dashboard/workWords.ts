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

/** For tracking (owner, 25 Dec 2026: TQs and CFCs matter most, and letters need an answer too): the questions, then the letters, then the rest. */
export function trackOrder(kinds: readonly WorkKind[]): WorkKind[] {
  const rank = (k: WorkKind) => (k.total === 0 ? 3 : isQuestion(k) ? 0 : k.stages === null ? 1 : 2);
  return inOrder(kinds).sort((a, b) => rank(a) - rank(b));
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

/** How the letters stand, where their own page counts them. */
export const lettersPast = (k: WorkKind) => (k.answer_late ?? 0) + (k.answer_written_late ?? 0);
const answers = (k: WorkKind) => {
  if (typeof k.answer_wanted !== "number") return undefined;
  const written = k.answer_written ?? 0, past = lettersPast(k);
  return [k.answer_wanted > 0 ? `${n(k.answer_wanted)} ${one(k.answer_wanted, "needs", "need")} a reply` : "", written > 0 ? `${n(written)} ${one(written, "has", "have")} a written reply that is not sent` : "", past > 0 ? `${n(past)} late` : ""].filter(Boolean).join(", ") || "none needs a reply";
};
/** The letters whose reply is written and only waits to go out: the quickest thing to clear. */
/** Never "sign and send": a reply can be older than the contractor\u2019s newest letter on the matter (live, 27 Dec 2026). */
const writtenWords = (c: number) => `check, then send, the written ${one(c, "reply", "replies")} to ${n(c)} ${one(c, "letter", "letters")}`;
export const quickest = (work: Work) => { const c = total(work, (k) => k.answer_written ?? 0); return c > 0 ? writtenWords(c) : undefined; };
/** The one thing worth knowing about a kind before its list is opened. */
export function doorWords(k: WorkKind): string {
  if (k.total === 0) return "none here yet";
  // how many are late or wait stands in the page's figures: said once, so here only that some do
  if (k.stages === null && (k.answer_wanted ?? 0) + (k.answer_written ?? 0) > 0) return lettersPast(k) > 0 ? "some are late" : (k.answer_wanted ?? 0) > 0 ? "some need a reply" : "some replies are not sent";
  if (isQuestion(k) && k.late > 0) return "some are late";
  if (isQuestion(k) && waits(k) + toSend(k) > 0) return waits(k) > 0 ? "some wait for a check" : "some may not have gone out";
  if (k.stages === null) return answers(k) ?? "in the app, answers not recorded";
  if (k.late > 0) return k.late === k.late_to_send ? `${n(k.late)} past deadline` : `${n(k.late)} late`;
  const s = k.stages;
  if (s.engineer > 0) return isReview(k) || !isQuestion(k) ? `${n(s.engineer)} to sign` : `${n(s.engineer)} for an engineer to check`;
  if (s.send > 0) return `${n(s.send)} approved, sending not recorded`;
  return s.app > 0 ? `${n(s.app)} in work` : s.record > 0 ? `${n(s.record)} to close` : "all done";
}

/** What stands in place of a bar. */
export function wordsOf(k: WorkKind): string | undefined {
  if (k.total === 0) return "none in the app yet";
  if (k.stages === null) return `${n(k.total)} kept, ${answers(k) ?? "answers not recorded"}`;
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

export interface First {
  key: string; kind: WorkKind; title: string; why: string; late?: boolean; items?: WorkItem[]; search?: string;
  /** The same as one of a manager's decisions: the question, what is at stake in a line, by when, and what the button does. */
  ask: string; stake: string; when?: string; go: string;
  /** What the app advises, once the check is made. */ advice?: string;
}
const ITEMS = 3;
const OLDEST = 2;

/** What to do first, in the order a manager would take it: what is late, what is due this week, what only waits for a signature, and between them the
 *  biggest pile without a date. Each names one kind, a number and why now. */
export function firstThings(work: Work, today: string, day: (iso: string) => string): First[] {
  const out: First[] = [];
  const kinds = inOrder(work.kinds);
  for (const k of kinds.filter((x) => x.late > 0)) {
    const send = k.late_to_send === k.late, held = k.late_with_text ?? 0;
    const worst = Math.max(0, ...k.items.map((i) => -(i.days_left ?? 0)), -(k.days?.[0] ?? 0));
    out.push({
      key: `late-${k.id}`, kind: k, late: true, title: `${send && !k.late_with_text ? "Check and send" : "Finish"} the ${k.late === 1 ? "" : `${n(k.late)} `}late ${nameOf(k, k.late)}`,
      why: `${send ? `${one(k.late, "Its reply is", "The replies are")} approved, with no sending recorded.` : k.late_to_send > 0 ? `${n(k.late_to_send)} ${one(k.late_to_send, "is", "are")} approved, with no sending recorded.` : "A late one can hold up the contractor\u2019s work."} The oldest is ${n(worst)} ${one(worst, "day", "days")} late, by the dates the app could read.${text(k)}`,
      items: k.items.filter((i) => (i.days_left ?? 0) < 0).slice(0, ITEMS), search: filtered(k, "overdue"),
      ask: send ? `Did the ${k.late === 1 ? "late" : `${n(k.late)} late`} ${k.one} ${one(k.late, "reply", "replies")} go out?` : `Finish the ${k.late === 1 ? "" : `${n(k.late)} `}late ${nameOf(k, k.late)}`,
      stake: `${send ? `${one(k.late, "It is", "They are")} approved, but no sending is recorded.${held > 0 ? "" : " The contractor may be waiting."}` : !isQuestion(k) ? "A late one can hold up the work that follows it."
        : k.late_to_send > 0 ? `${n(k.late_to_send)} ${one(k.late_to_send, "is", "are")} approved, the rest ${one(k.late - k.late_to_send, "has", "have")} no approved reply.` : "The contractor may still be waiting for an answer."}${held > 0 ? ` ${held === k.late ? one(held, "In its form", "In their forms") : `In ${n(held)} of the forms`} our answer is already filled in, unsigned.` : ""}`,
      when: k.late === 1 ? `${n(worst)} ${one(worst, "day", "days")} late` : `Up to ${n(worst)} ${one(worst, "day", "days")} late`, advice: k.late === 1 ? (isQuestion(k) ? `check first whether ${send ? "it" : "a reply"} already went out${send ? "; if not, send it after an engineer has read it" : ""}.` : "ask who has it, and agree a new date.") : send ? "check which went out already. Send the rest after an engineer has read them." : isQuestion(k) ? "check first whether a reply already went out, then finish the longest late one." : "ask who has the longest late one, and agree a new date.", go: `Check the ${k.late === 1 ? "" : `${n(k.late)} `}late ${nameOf(k, k.late)}`,
    });
  }
  // letters are not counted by steps, only by who still waits for our answer; late ones stand before what is only due
  const letters = kinds.find((k) => (k.answer_wanted ?? 0) + (k.answer_written ?? 0) > 0), lettersLate = letters?.answer_late ?? 0;
  const answerLetters = (k: WorkKind) => {
    const c = k.answer_wanted ?? 0, w = k.answer_written ?? 0, past = lettersPast(k);
    if (c === 0) {
      const send = writtenWords(w), title = `${send[0]!.toUpperCase()}${send.slice(1)}`, waits = `The contractor still waits: ${one(w, "the reply is", "the replies are")} written, but no sending is recorded.`;
      out.push({ key: `letters-${k.id}`, kind: k, late: past > 0, title, ask: title, stake: waits, why: waits, when: past ? `${n(past)} late` : undefined, advice: "check first which replies went out already, and whether the contractor has written again since.", go: `Open the ${one(w, "letter", "letters")}` });
      return;
    }
    const ask = `Answer ${n(c)} contractor ${one(c, "letter", "letters")}${w > 0 ? `, and check ${n(w)} written ${one(w, "reply", "replies")}` : ""}`; // both are in the number of the late ones
    const stake = `The contractor asks for a reply, and no reply of KJO is on record.${lettersLate ? ` ${lettersLate === c ? one(c, "Its reply date has", "All their reply dates have") : `For ${n(lettersLate)}, the reply date has`} passed.` : ""}${w > 0 ? ` ${n(w)} more ${one(w, "has", "have")} a written reply that is not sent.` : ""}`;
    out.push({ key: `letters-${k.id}`, kind: k, late: past > 0, title: ask, ask, stake, why: stake, when: past ? `${n(past)} late` : undefined,
      advice: `${w > 0 ? `${writtenWords(w)} first: the contractor may have written again since. ` : ""}${lettersLate && lettersLate < c ? `${w > 0 ? "Then the" : "the"} late ones${w > 0 ? "" : " first"}. ` : ""}${w > 0 || (lettersLate && lettersLate < c) ? "What" : "what"} speaks of money or the contract goes to the contract person.`, go: `Open the ${one(c, "letter", "letters")}` });
  };
  if (letters && lettersPast(letters) > 0) answerLetters(letters);
  for (const k of kinds.filter((x) => x.soon)) {
    const { engineer, send, app, first } = k.soon!;
    const left = daysBetween(today, first);
    const parts = [engineer ? (isQuestion(k) ? `${n(engineer)} written, an engineer must check ${one(engineer, "it", "them")}` : `${n(engineer)} ${one(engineer, "waits", "wait")} for an engineer`) : "", send ? `${n(send)} approved, not recorded as sent` : "", app ? `${n(app)} in work` : ""].filter(Boolean);
    const all = engineer + send + app;
    out.push({ key: `soon-${k.id}`, kind: k, search: filtered(k, "soon"), title: `${n(all)} ${nameOf(k, all)} ${one(all, "is", "are")} due within a week`, why: `${parts.join("; ")}. The first is due ${left === 0 ? "today" : left === 1 ? "tomorrow" : `on ${day(first)}`}.`,
      ask: `${n(all)} ${nameOf(k, all)} ${one(all, "is", "are")} due within a week`, stake: `${parts.join("; ")}.`, when: left === 0 ? "First today" : left === 1 ? "First tomorrow" : `First in ${n(left)} days`, advice: engineer ? !isQuestion(k) ? `name an engineer for the ${one(engineer, "one that waits", "ones that wait")}.` : `have the ${engineer === 1 ? "written one" : `${n(engineer)} written ones`} checked first.` : app ? "finish the ones in work first." : "check which went out. Send the others after an engineer has read them, before their date.", go: `Open the ${n(all)} ${nameOf(k, all)}` });
  }
  if (letters && lettersPast(letters) === 0) answerLetters(letters);
  for (const k of kinds.filter((x) => x.stopped > 0)) {
    out.push({ key: `stopped-${k.id}`, kind: k, title: `See why ${n(k.stopped)} ${nameOf(k, k.stopped)} stopped`, why: `The app could not finish ${one(k.stopped, "it", "them")}. Nothing moves until a person looks.`, search: filtered(k, "stopped"),
      ask: `Why did ${n(k.stopped)} ${nameOf(k, k.stopped)} stop?`, stake: `The app could not finish ${one(k.stopped, "it", "them")}. Nothing moves until a person looks.`, advice: "open each one, then have it written again.", go: k.stopped === 1 ? "See it" : `See the ${n(k.stopped)}` });
  }
  const mine = (k: WorkKind) => waits(k) - (k.twice ?? 0); // a paper that already waits as a submittal is named there
  // the biggest pile that no line above names in full stands before the signatures (the longest list a person can shorten), the smaller ones after them
  const piles = kinds.filter((x) => !isReview(x) && mine(x) > (x.soon?.engineer ?? 0)).sort((a, b) => mine(b) - mine(a));
  const pile = (k: WorkKind) => {
    const ask = `Have ${n(mine(k))} ${isQuestion(k) ? `${k.one} ${one(mine(k), "reply", "replies")}` : nameOf(k, mine(k))} checked by an engineer`;
    const c = mine(k), ready = isQuestion(k) ? one(c, "Our reply is written. The contractor gets it only after an engineer has checked it", "Our replies are written. The contractor gets them only after an engineer has checked them") : `${one(c, "It waits", "They wait")} for an engineer`;
    const oldest = k.items.filter((i) => i.stage === "engineer" && i.came).slice(0, OLDEST);
    // `since` is the oldest of every open one, also of those in work or approved: it is this pile's age only when nothing else is open
    const from = (k.dated === 0 ? oldest[0]?.came : null) ?? ((k.stages?.app ?? 0) + toSend(k) === 0 ? k.since : null), d = from ? daysBetween(from, today) : null;
    out.push({ key: `order-${k.id}`, kind: k, title: ask, why: `${ready}${k.dated === 0 ? `, and nothing reminds anybody: ${one(c, "it has", "they have")} no deadline` : ""}.${d ? ` The oldest came ${n(d)} ${one(d, "day", "days")} ago.` : ""}`,
      ask, stake: `${ready}.`, when: d ? `Oldest ${n(d)} ${one(d, "day", "days")}` : undefined, advice: c === 1 ? "give it to an engineer by name." : "give each one to an engineer by name, the oldest first.",
      go: isQuestion(k) ? `Read the ${c === 1 ? "reply" : `${n(c)} replies`}` : `Open the ${c === 1 ? "" : `${n(c)} `}${nameOf(k, c)}`,
      search: filtered(k, "waiting"), items: oldest });
  };
  if (piles.length > 0) pile(piles[0]);
  const sign = (k: WorkKind) => {
    const c = waits(k), d = k.since ? daysBetween(k.since, today) : null;
    out.push({ key: `sign-${k.id}`, kind: k, title: `Check and sign ${n(c)} ${k.id === "submittal" ? `${one(c, "submittal review", "submittal reviews")}` : nameOf(k, c)}`,
      why: `The app has written the comments. ${d ? `The oldest has waited ${n(d)} ${one(d, "day", "days")} for a signature.` : "An engineer keeps or drops each one, then signs."}`, search: `?show=unsigned&of=${k.id}`,
      ask: `Who signs the ${c === 1 ? "" : `${n(c)} `}${k.id === "submittal" ? one(c, "submittal review", "submittal reviews") : nameOf(k, c)}?`, stake: `The comments are written. The contractor gets ${one(c, "it", "them")} only after an engineer\u2019s signature.`, when: d ? `Oldest ${n(d)} ${one(d, "day", "days")}` : undefined, advice: "name one engineer to check the comments, starting with the oldest.", go: `Open the ${c === 1 ? "review" : `${n(c)} reviews`}` });
  };
  const reviewed = kinds.filter((x) => isReview(x) && waits(x) > 0);
  reviewed.filter((k) => k.id === "submittal").forEach(sign);
  // quick to clear: the reply exists already, only the closing is left; every kind of question in one line
  const known = kinds.filter((x) => isQuestion(x) && recorded(x) > 0);
  if (known.length > 0) {
    const c = known.reduce((a, k) => a + recorded(k), 0), gone = known.reduce((a, k) => a + (k.record_not_held ?? 0), 0);
    out.push({ key: "record", kind: known[0], title: `Close ${n(c)} ${known.length === 1 ? nameOf(known[0], c) : "questions"} that already ${one(c, "has", "have")} a reply`, search: known.length === 1 ? filtered(known[0], "record") : "?show=record",
      ask: `Close ${n(c)} ${known.length === 1 ? nameOf(known[0], c) : "questions"} that already ${one(c, "has", "have")} a reply`, stake: `A register or an e-mail records the reply. Marked as answered, ${one(c, "it leaves", "they leave")} your list.`, advice: "compare the reply on record with ours before closing.", go: c === 1 ? "See it" : `See the ${n(c)}`,
      why: `A register or an e-mail records the reply, but the app never sent one. Look at it, then mark the question as answered.${gone ? ` The app does not hold ${n(gone)} of the replies.` : ""}` });
  }
  reviewed.filter((k) => k.id !== "submittal").forEach(sign);
  for (const k of kinds.filter((x) => isQuestion(x) && toSend(x) > x.late_to_send + (x.soon?.send ?? 0))) {
    const c = toSend(k);
    out.push({ key: `send-${k.id}`, kind: k, title: `Check ${n(c)} approved ${k.one} ${one(c, "reply", "replies")} before sending`, why: `An engineer has approved ${one(c, "it", "them")}. ${CHECK_FIRST}`, search: filtered(k, "approved"),
      ask: `Did ${n(c)} approved ${k.one} ${one(c, "reply", "replies")} go out?`, stake: `No sending is recorded for ${one(c, "it", "them")}. ${CHECK_FIRST}`, go: c === 1 ? "Check it" : `Check the ${n(c)}` });
  }
  piles.slice(1).forEach(pile);
  return out;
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

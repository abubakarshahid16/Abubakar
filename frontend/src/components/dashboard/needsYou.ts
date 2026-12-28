/**
 * WHAT NEEDS A PERSON, MOST URGENT FIRST (owner, 24 Dec 2026: the Dashboard "doesn't show any intelligence or insights"). Pure: it turns
 * the figures the server counted into sentences and an order. It counts nothing itself, and a figure that did not come is named as
 * missing (`unknown`), never taken as 0.
 */
import { MISSING_SEARCH } from "../standards/missingAddress";
import type { BriefQuery, DashboardBrief } from "../../api/dashboardBrief";
import type { ManagementSummary, MetricWarning, MissingStandard, ReviewDashboard } from "../../types/api";
import { daysWords } from "../../views/technicalQueryInbox";
import { listSubject, queryTag } from "../../views/technicalQueryQuestion";
import type { RegisterNeedId } from "../../api/register";

/** A reply is sent by a person, outside the app. The report says the same (`management_words.CHECK_FIRST`). */
export const CHECK_FIRST = "The app does not send replies to contractors and may not know that one already went out, so check first.";

export type NeedId = "late" | "waiting" | "approved" | "same_number" | "missing" | "reviews" | "role" | "deliverables";
export type Target = { view: "technicalQueries" | "documents" | "standards" | "review" | "deliverables" | "dashboard"; id?: string; search?: string };
export interface Need {
  id: NeedId; count: number; late?: boolean; what: string; where: string;
  title: string; why: string;
  /** The question the reader has to settle, in a manager's words. */
  decide?: string;
  rows: Array<{ key: string; name?: string; text: string; note?: string; tone?: "late" | "check"; open?: Target }>;
  action?: { words: string; to: Target }; foot?: string;
}
export interface Figures {
  /** undefined: still loading; null: could not be loaded. */
  brief: DashboardBrief | null | undefined;
  reviews: ReviewDashboard | null | undefined;
  missing: MissingStandard[] | null | undefined;
  delivery: ManagementSummary | null | undefined;
}

const n = (value: number) => value.toLocaleString("en-US");
export const plural = (count: number, one: string, many: string) => (count === 1 ? one : many);
const ROWS = 4;

export const tagOf = (q: BriefQuery) => queryTag({ ref_display: q.ref }) ?? "";
export function subjectOf(q: BriefQuery): string {
  const words = listSubject({ subject: q.subject, title_short: q.title_short, about: q.about, ref_display: q.ref }) || tagOf(q);
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const queryRow = (q: BriefQuery) => {
  const days = daysWords(q.days_left);
  return {
    key: q.id, name: tagOf(q) || undefined, text: subjectOf(q), note: days?.words ?? "No clear deadline",
    tone: days?.tone ?? undefined, open: { view: "technicalQueries" as const, id: q.id },
  };
};

export const missingFirst = (rows: MissingStandard[]) =>
  rows.filter((r) => r.status === "MISSING_LOCALLY").sort((a, b) => b.cited_by.length - a.cited_by.length || (a.identifier < b.identifier ? -1 : 1));

/** The system's warnings that need a person, by kind: a plain fact needs nobody, and one finding said of a hundred papers is one thing to
 *  look at, not a hundred. They are listed on the Administration page. */
export function systemFindings(warnings: readonly MetricWarning[] | null | undefined): Map<string, MetricWarning[]> {
  const kinds = new Map<string, MetricWarning[]>();
  for (const w of warnings ?? []) if (w.severity !== "info") kinds.set(w.code, [...(kinds.get(w.code) ?? []), w]);
  return kinds;
}

export const needOf = (brief: DashboardBrief | null | undefined, id: RegisterNeedId) => brief?.documents.needs.find((x) => x.id === id);

export function needs(f: Figures): Need[] {
  const out: Need[] = [];
  const q = f.brief?.queries;
  if (q && q.late.count > 0) {
    const { count, rows } = q.late;
    const at = (status: string) => rows.filter((r) => r.status === status);
    const written = at("Awaiting approval"), approved = at("Approved"), failed = at("Failed");
    const of = (some: BriefQuery[]) => (some.length === count ? (count === 1 ? "It" : "All of them") : `${n(some.length)} of them`);
    const has = (some: BriefQuery[]) => (some.length === 1 ? "has" : "have");
    const told = written.length > 0 ? written : approved.length > 0 ? approved : failed;
    const ready = written.length > 0 ? "reply ready" : approved.length > 0 ? "approved, no sending recorded" : "stopped";
    const names = written.map(tagOf).filter(Boolean);
    const start = names.length === written.length && written.length <= 3 ? `Start with ${names.join(", ")}: only` : "Start with those: only";
    out.push({
      id: "late", count, late: true, where: "Technical Queries and CFCs",
      what: plural(count, "contractor question is past its deadline", "contractor questions are past their deadline"),
      title: written.length > 0 ? `${of(written)} ${has(written)} a written reply for an engineer to check` : approved.length > 0 ? `${of(approved)} ${has(approved)} an approved reply with no sending recorded`
        : failed.length > 0 ? `${of(failed)} ${has(failed)} stopped and ${failed.length === 1 ? "needs" : "need"} a look` : count === 1 ? "It has no reply ready yet" : "None of them has a reply ready",
      why: `A late reply can hold up the contractor\u2019s work. ${written.length > 0 ? `${start} an engineer\u2019s check is left. ` : approved.length > 0 ? `${CHECK_FIRST} ` : ""}`.trim(),
      decide: written.length > 0 ? "Which engineer checks the replies today?" : approved.length > 0 ? "Who checks and sends the approved replies today?" : "Who answers these today?",
      rows: rows.slice(0, ROWS).map((r) => { const line = queryRow(r); return told.includes(r) ? { ...line, note: `${line.note}, ${ready}` } : line; }), // the worst first, as the server sorts them
      action: { words: "Open the late questions", to: { view: "technicalQueries", search: "?show=overdue" } },
      foot: count > ROWS ? `The ${ROWS} longest overdue of ${n(count)} are shown.` : undefined,
    });
  }
  if (q && q.waiting.count > 0) {
    const { count, rows, by_kind: kinds } = q.waiting;
    const tq = kinds.TQ ?? 0, cfc = kinds.CFC ?? 0, rest = count - tq - cfc;
    const first = rows[0];
    out.push({
      id: "waiting", count, what: plural(count, "reply is written, for an engineer to check", "replies are written, for an engineer to check"),
      where: [tq ? `${n(tq)} ${plural(tq, "TQ", "TQs")}` : "", cfc ? `${n(cfc)} ${plural(cfc, "CFC", "CFCs")}` : "", rest ? `${n(rest)} other` : ""].filter(Boolean).join(", "),
      title: first?.days_left == null ? `${count === 1 ? "It has" : "None of them has"} ${count === 1 ? "no" : "a"} clear deadline` : `Read ${tagOf(first) || "the first one"} first: ${first.days_left < 0 ? "it is overdue" : first.days_left === 0 ? "it is due today" : "it is due soonest"}`,
      why: "The app has written these replies. Nothing goes to a contractor until an engineer has checked it.",
      decide: "Which engineer checks them?",
      rows: rows.slice(0, ROWS).map(queryRow), action: { words: "Read the replies", to: { view: "technicalQueries", search: "?show=waiting" } },
      foot: count > rows.length ? `The first ${n(rows.length)} of ${n(count)} are shown.` : undefined,
    });
  }
  if (q?.approved && q.approved.count > 0) {
    const { count, rows } = q.approved;
    out.push({
      id: "approved", count, what: plural(count, "approved reply has no sending recorded", "approved replies have no sending recorded"), where: "Technical Queries and CFCs",
      title: plural(count, "Check whether it went out, then send it", "Check whether they went out, then send them"),
      why: `An engineer has approved ${plural(count, "this reply. A person sends it, then marks the question as answered", "these replies. A person sends them, then marks the questions as answered")}. ${CHECK_FIRST}`,
      decide: plural(count, "Who sends it to the contractor?", "Who sends them to the contractor?"),
      rows: rows.slice(0, ROWS).map(queryRow), action: { words: "Open the approved replies", to: { view: "technicalQueries", search: "?show=approved" } },
      foot: count > ROWS ? `The first ${ROWS} of ${n(count)} are shown.` : undefined,
    });
  }
  // the server's list holds the ones due today too: those are not late yet (the same rule as `deliverablesRow`)
  const alerts = (f.delivery?.alerts ?? []).filter((a) => a.days_overdue > 0).sort((a, b) => b.days_overdue - a.days_overdue);
  const late = alerts.length;
  if (f.delivery && late > 0) {
    out.push({
      id: "deliverables", count: late, late: true, what: plural(late, "deliverable is late", "deliverables are late"), where: "Deliverables",
      title: `${n(late)} of ${n(f.delivery.deliverables_total)} deliverables in the register ${plural(late, "is", "are")} late`,
      why: "Their due date has passed and they are not approved. The longest overdue come first.",
      decide: "Chase the person responsible, or agree a new date?",
      rows: alerts.slice(0, ROWS).map((a) => ({ key: a.deliverable_id, text: a.title, note: daysWords(-a.days_overdue)?.words, tone: "late" as const })),
      action: { words: "Open the late deliverables", to: { view: "deliverables" } },
    });
  }
  const shared = needOf(f.brief, "same_number");
  if (f.brief && shared && shared.count > 0) {
    const numbers = shared.numbers ?? 0;
    out.push({
      id: "same_number", count: numbers, what: plural(numbers, "document number is used by more than one file", "document numbers are used by more than one file"), where: "Documents",
      title: "The app does not guess which file governs",
      why: `${n(numbers)} ${plural(numbers, "number appears", "numbers appear")} in ${n(shared.count)} files, and the app cannot tell from the papers which one to use. Until a person looks, any of them could be the one that counts.`,
      decide: "Which file should everyone use?",
      rows: f.brief.documents.same_number.map((s) => ({ key: s.document_id, name: s.number, text: s.title, note: `${n(s.files)} files`, tone: "check" as const, open: { view: "documents" as const, search: `?needs=same_number&open=${encodeURIComponent(s.document_id)}` } })),
      action: { words: "Compare the files", to: { view: "documents", search: "?needs=same_number" } }, foot: "Nothing is deleted.",
    });
  }
  const gaps = f.missing ? missingFirst(f.missing) : [];
  if (gaps.length > 0) {
    const cited = gaps.reduce((sum, g) => sum + g.cited_by.length, 0);
    const top = gaps.slice(0, 3);
    const share = top.reduce((sum, g) => sum + g.cited_by.length, 0);
    out.push({
      id: "missing", count: gaps.length, what: plural(gaps.length, "cited standard is missing and not asked for yet", "cited standards are missing and not asked for yet"), where: "Standards Library",
      title: gaps.length <= 3 ? "The app cannot check against a standard it does not hold" : `${top.length} standards account for ${n(share)} of the ${n(cited)} citations on this list`,
      why: "Our papers cite these standards. Until a licensed copy is added, a review says the standard is not held and leaves that point to an engineer.",
      decide: "Buy a licensed copy, or have an engineer check these points by hand?",
      rows: gaps.slice(0, ROWS).map((g) => ({ key: g.identifier, name: g.identifier, text: g.obtain?.publisher ?? "", note: `${n(g.cited_by.length)} ${plural(g.cited_by.length, "citation", "citations")}` })),
      action: { words: "See the missing standards", to: { view: "standards", search: MISSING_SEARCH } },
      foot: gaps.length > ROWS ? `The ${ROWS} cited most of ${n(gaps.length)} are shown.` : undefined,
    });
  }
  const unsigned = f.reviews?.reviews_awaiting_decision ?? 0;
  if (f.reviews && unsigned > 0) {
    const open = f.reviews.recent.filter((r) => r.status === "completed" && r.general_signoff !== "signed" && !r.engineer_final_code && !r.not_shown);
    out.push({
      id: "reviews", count: unsigned, what: plural(unsigned, "review is not signed off", "reviews are not signed off"), where: "AI Submittal Review",
      title: "An engineer signs before anything goes to the contractor",
      why: "The app wrote the comments and marked them \u201cAI, to be checked\u201d. An engineer keeps, changes or drops each one, then signs.",
      decide: "Which engineer checks and signs them?",
      foot: unsigned > Math.min(ROWS, open.length) ? `${open.length ? `The newest ${n(Math.min(ROWS, open.length))} of ${n(unsigned)} are shown. ` : ""}The list holds them all.` : undefined,
      rows: open.slice(0, ROWS).map((r) => {
        const comments = (r.general_counts as { comments?: number } | null | undefined)?.comments;
        return { key: r.review_run_id, text: r.submittal_filename ?? "A paper", note: typeof comments === "number" ? `${n(comments)} ${plural(comments, "comment", "comments")}` : undefined, open: { view: "review" as const, id: r.review_run_id } };
      }),
      action: { words: "Open the reviews to sign", to: { view: "review", search: "?show=unsigned" } },
    });
  }
  const role = needOf(f.brief, "role");
  if (role && role.count > 0) {
    const ready = Math.min(role.suggested ?? 0, role.count); // the register's own suggestions, the ones its list shows
    out.push({
      id: "role", count: role.count, what: plural(role.count, "paper still needs a person to say what it is for", "papers still need a person to say what they are for"), where: "Documents",
      title: ready === 0 ? "Say what each paper is for" : ready === role.count ? `The app has a suggestion for ${plural(role.count, "it", "each of them")}` : `The app has a suggestion for ${n(ready)} of the ${n(role.count)}`,
      why: "Each paper is the contract, a standard, or something to review. This tells the app whether to check other papers against it, or to check it.",
      decide: "What is each paper for: the contract, a standard, or something to review?",
      rows: [],
      action: { words: "Say what they are for", to: { view: "documents", search: "?needs=role" } }, foot: ready > 0 ? "Nothing is saved until a person confirms it." : undefined,
    });
  }
  return out;
}

/** The title while the figures that decide it are not all here. */
export const READING_FIGURES = "Reading today\u2019s figures";
/** The page's first sentence: what is late and what waits for approval; with neither, the first thing on the list. */
export function headline(f: Figures, list: Need[]): string {
  if (f.brief === undefined) return READING_FIGURES;
  if (f.brief === null) return "Today\u2019s figures could not be read";
  const q = f.brief.queries;
  const late = q?.late.count ?? 0, waiting = q?.waiting.count ?? 0;
  const lateWords = `${n(late)} contractor ${plural(late, "question is late", "questions are late")}`;
  const waitWords = `${n(waiting)} written ${plural(waiting, "reply waits for an engineer to check it", "replies wait for an engineer to check them")}`;
  if (late && waiting) return `${lateWords} and ${waitWords}`;
  if (late) return lateWords;
  const deliverables = list.find((x) => x.id === "deliverables")?.count ?? 0;
  if (deliverables) return `${n(deliverables)} ${plural(deliverables, "deliverable is late", "deliverables are late")}${waiting ? ` and ${waitWords}` : ""}`;
  // said only when everything that has a deadline was read; "known": a deliverable can have no date the app could read
  if (waiting) return q && q.dated > 0 && q.undated === 0 && f.delivery ? `No known deadline has passed, and ${waitWords}` : waitWords;
  const open = q?.open ?? 0;
  if (open) return `${n(open)} contractor ${plural(open, "question is", "questions are")} open, none known to be late`;
  const first = list[0];
  if (first) return `${n(first.count)} ${first.what}`;
  if (missingFigures(f).length > 0) return "Some of today\u2019s figures could not be read";
  if ([f.reviews, f.missing, f.delivery].some((x) => x === undefined)) return READING_FIGURES;
  return "Nothing needs you right now";
}

/** The parts of the list that could not be read, in words. */
export function missingFigures(f: Figures): string[] {
  return ([["queries and papers", f.brief], ["reviews", f.reviews], ["missing standards", f.missing], ["deliverables", f.delivery]] as const)
    .filter(([, value]) => value === null).map(([words]) => words);
}

// ------------------------------------------------------------------------------------------------- the findings under the list

const DAY = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** A calendar day of the server ("2026-12-27") in words, never moved by the reader's own time zone. */
export function dayParts(day: string): { name: string; short: string; date: number; month: string; weekend: boolean } {
  const at = new Date(`${day}T00:00:00Z`);
  const of = at.getUTCDay();
  return { name: DAY[of], short: DAY[of].slice(0, 3), date: at.getUTCDate(), month: MONTH[at.getUTCMonth()], weekend: of === 5 || of === 6 };
}

/** The number short enough for a mark: "CFC-00140" as "CFC 140". */
export function shortTag(x: BriefQuery): string {
  const tag = tagOf(x), m = /^(TQ|CFC|IQ)\b.*?(\d+)$/i.exec(tag);
  return m ? `${m[1].toUpperCase()} ${Number(m[2])}` : tag || "Open";
}

type Weeks = NonNullable<NonNullable<DashboardBrief["queries"]>["weeks"]>;
const total = (w: Weeks, of: "received" | "approved") => w.reduce((s, x) => s + x[of], 0);
/** The two sums side by side. An approval can answer an older question, so nothing is said of keeping up. */
export function weeksTitle(w: Weeks): string {
  const came = total(w, "received"), went = total(w, "approved");
  return `${n(came)} ${plural(came, "question", "questions")} came in and ${n(went)} ${plural(went, "reply was", "replies were")} approved`;
}
export const weeksNote = (w: Weeks) => `${w.length === 1 ? "This week" : `The last ${w.length} weeks`}, by the week they came in or were approved. A reply approved outside this app is not counted.`;

export function dueTitle(due: Array<{ day: string; queries: unknown[] }>): string {
  const busiest = due.reduce((a, b) => (b.queries.length > a.queries.length ? b : a), due[0]);
  if (!busiest || busiest.queries.length === 0) return `No reply is due in the next ${due.length} days`;
  const p = dayParts(busiest.day);
  const day = busiest === due[0] ? "Today" : `${p.name} ${p.date} ${p.month}`;
  const alone = due.filter((d) => d.queries.length === busiest.queries.length).length === 1;
  if (busiest.queries.length > 1 && alone) return `${day} is the busiest day: ${busiest.queries.length} replies are due`;
  const next = due.find((d) => d.queries.length > 0)!;
  const at = dayParts(next.day);
  return `The next reply is due ${next === due[0] ? "today" : `on ${at.name} ${at.date} ${at.month}`}`;
}

/** The busiest of the next days, where they stand right under it; how many are due in all is a figure at the top of the page. */
export function weekTitle(due: Array<{ day: string; queries: unknown[] }>): string {
  const week = due.slice(0, 8), most = Math.max(0, ...week.map((d) => d.queries.length)), top = week.filter((d) => d.queries.length === most);
  if (most === 0) return "No reply is due within a week";
  if (most === 1 || top.length > 1) return "What is due in the next seven days";
  const p = dayParts(top[0].day);
  return `${top[0] === week[0] ? "Today" : `${p.name} ${p.date} ${p.month}`} is the busiest day: ${n(most)} replies are due`;
}

/** What the list of due days holds and what it cannot hold. */
export function dueNote(q: NonNullable<DashboardBrief["queries"]>): string {
  const later = q.due_later ? `${n(q.due_later)} more ${plural(q.due_later, "is", "are")} due after ${q.due.length} days.` : "";
  const undated = q.undated ? `${n(q.undated)} open ${plural(q.undated, "question has", "questions have")} no clear deadline: open ${plural(q.undated, "it", "one")} to set a date.` : "";
  return [later, undated].filter(Boolean).join(" ");
}

export function readingTitle(d: DashboardBrief["documents"]): string {
  if (d.total === 0) return "There are no papers you can open yet";
  return d.ready === d.total ? `All ${n(d.total)} papers can be searched` : `${n(d.ready)} of ${n(d.total)} papers can be searched now`;
}
export function readingNote(d: DashboardBrief["documents"]): string | undefined {
  if (d.total === 0) return undefined;
  const parts = [d.reading ? `${n(d.reading)} ${plural(d.reading, "is", "are")} still being read.` : "", d.not_searchable ? `${n(d.not_searchable)} ${plural(d.not_searchable, "is", "are")} kept but cannot be searched${d.unsearchable?.length ? (d.unsearchable.length < d.not_searchable ? `. The first ${d.unsearchable.length} are named below, with the reason` : `. ${plural(d.not_searchable, "It is", "Each is")} named below, with the reason`) : ": a scan without words, a workbook, or a reading that stopped"}.` : ""];
  return parts.filter(Boolean).join(" ") || "Every paper has been read.";
}

export function addedTitle(added: Array<{ count: number }>): string {
  const last = added.slice(-2).reduce((s, d) => s + d.count, 0);
  const today = added.at(-1)?.count ?? 0;
  if (last > 0) return `${n(last)} ${plural(last, "paper", "papers")} arrived ${today === last ? "today" : today === 0 ? "yesterday" : "today and yesterday"}`;
  const all = added.reduce((s, d) => s + d.count, 0);
  return all > 0 ? "No paper arrived today or yesterday" : `No paper arrived in the last ${added.length} days`;
}

/** `rows`: those nobody has asked for yet; `cited`: how many cited standards are not held, asked for or not. */
export function missingTitle(rows: MissingStandard[], cited: number): string {
  const [first, second] = rows;
  if (!first && cited > 0) return `All ${n(cited)} missing standards have been asked for`.replace("All 1 missing standards have", "The one missing standard has");
  if (!first) return "No missing standard is cited in the papers read so far";
  const asked = cited > rows.length; // some are already asked for: then this list is not every missing standard
  if (!second || first.cited_by.length > second.cited_by.length) return asked ? `${first.identifier} is the one to ask for first` : `${first.identifier} is the missing standard cited most`;
  return asked ? `${n(rows.length)} missing standards have not been asked for yet` : `${n(rows.length)} cited standards are not in the library`;
}
/** How many missing standards the Dashboard names; the rest stand in their own list. */
export const MISSING_SHOWN = 8;
export function missingNote(rows: MissingStandard[], cited: number): string | undefined {
  if (rows.length === 0) return undefined;
  const asked = cited - rows.length;
  const which = rows.length > MISSING_SHOWN ? `The ${MISSING_SHOWN} cited most, of ${n(rows.length)} that our papers cite and the library does not hold` : "Our papers cite these and the library does not hold them";
  return asked > 0 ? `${which}. ${n(asked)} more ${plural(asked, "is", "are")} already asked for and not counted here.` : `${which}.`;
}

export function changeWords(c: DashboardBrief["changes"][number]): string {
  const k = c.count ?? 0;
  const ref = (c.ref && queryTag({ ref_display: c.ref })) || c.ref;
  switch (c.what) {
    case "papers_added": return `${n(k)} ${plural(k, "paper was", "papers were")} added to the library.`;
    case "submittals_added": return `${n(k)} ${plural(k, "submittal", "submittals")} came in.`;
    case "papers_reviewed": return `${n(k)} ${plural(k, "paper was", "papers were")} reviewed by the app.`;
    case "reviews_signed": return `${n(k)} ${plural(k, "review was", "reviews were")} signed by an engineer.`;
    case "values_corrected": return `${n(k)} register ${plural(k, "value was", "values were")} corrected by a person.`;
    case "query_received": return `${ref ?? "A query"} came in.`;
    case "follow_up_received": return `A follow-up came in on ${ref ?? "a query"}.`;
    case "reply_written": return `A new reply was written for ${ref ?? "a query"}.`;
    case "approval_overtaken": return `The reply to ${ref ?? "a query"} was approved, then written again. The new one is not approved yet.`;
    case "reply_approved": return `The reply to ${ref ?? "a query"} was approved.`;
    default: return "";
  }
}

/** Two or more of the same happening on one day are one line ("20 replies were approved"), at the time of the newest; what counts most to a
 *  reader comes before the loading of papers. */
export function groupChanges(changes: DashboardBrief["changes"], dayOf: (iso: string) => string | null): Array<{ key: string; at: string; words: string; query_id: string | null }> {
  const many: Record<string, (k: number) => string> = {
    query_received: (k) => `${n(k)} questions came in.`, follow_up_received: (k) => `Follow-ups came in on ${n(k)} questions.`, reply_written: (k) => `${n(k)} questions got a new reply.`,
    reply_approved: (k) => `${n(k)} replies were approved.`, approval_overtaken: (k) => `${n(k)} approved replies were written again and are not approved yet.`,
  };
  const groups = new Map<string, DashboardBrief["changes"]>();
  for (const c of changes) { const key = `${dayOf(c.at)}-${c.what}`; groups.set(key, [...(groups.get(key) ?? []), c]); }
  return [...groups].map(([key, of]) => ({ key, at: of.map((c) => c.at).sort().at(-1)!, words: of.length > 1 && many[of[0].what] ? many[of[0].what](of.length) : changeWords(of[0].count === null ? of[0] : { ...of[0], count: of.reduce((s, c) => s + (c.count ?? 0), 0) }), query_id: of.length > 1 ? null : of[0].query_id }))
    .filter((c) => c.words).sort((a, b) => b.at.localeCompare(a.at));
}

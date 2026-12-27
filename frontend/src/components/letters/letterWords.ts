/** The words, filters and figures of the letters page, apart from its screens. Every figure is counted from the rows its list shows. */
import { NO_REPLY, type Letter, type LetterKind, type LetterReply } from "../../api/letters";
import { formatDay } from "../../format/when";
import type { PaperFamily } from "../kit/PaperSign";

export { NO_REPLY };
export const CONFIRM = "Reply found, to confirm", WRITTEN = "Reply written, not sent";

interface KindWords { name: string; /** The task, after its count: "Answer 9 letters ..." */ about: string; advice: string; type: string; family: PaperFamily }
export const KINDS: Record<LetterKind, KindWords> = {
  contract: { name: "Contract, money or claim", about: "on contract, money or claims", advice: "Give these first to the person who may decide on money and time.", type: "contract", family: "contract" },
  subcontractor: { name: "Subcontractor", about: "asking to accept a subcontractor", advice: "Check each one against the contract\u2019s rules for subcontractors, then accept or refuse it.", type: "company", family: "contract" },
  staff: { name: "Staff approval", about: "asking to approve staff", advice: "Answer them together: each name is a yes, a no or a question.", type: "list", family: "written" },
  vendor_list: { name: "Vendor list", about: "with vendor lists", advice: "Answer them in one round, with the approved vendor list open.", type: "requisition", family: "data" },
  access: { name: "Access and permits", about: "on access and permits", advice: "Settle these early: they stop people from working.", type: "procedure", family: "rules" },
  technical: { name: "Technical", about: "on technical matters", advice: "Give each one to the engineer of its discipline.", type: "drawing", family: "drawing" },
  admin: { name: "Administration", about: "on meetings and administration", advice: "Settle them together in the next weekly meeting.", type: "correspondence", family: "unclear" },
  unsure: { name: "Not clear yet", about: "the app could not sort", advice: "Read each one once and set what it is about.", type: "other", family: "unclear" },
};
export const KIND_ORDER = Object.keys(KINDS) as LetterKind[];

export const PROBLEM_WORDS = {
  no_file: "In the log, but the letter itself is not in the app", not_in_log: "In the app, but not in the log",
  number_missing: "Numbers missing in the row", used_twice: "One number on two different letters",
  not_read: "A file is here, but no letter could be read in it yet: it may still be read, or be a scan or only an attachment",
  unsure: "The file\u2019s name holds a number like a letter\u2019s, but no letter could be read in it and none of that series is known: it may be a drawing, so it is not in the list",
  due_before_dated: "Reply asked for before the letter\u2019s own date: correct the date in your log and load it again",
} as const;

export type LetterFilter = "open" | "late" | "confirm" | "written" | "done" | "ours" | "all";
export const FILTERS: Array<[LetterFilter, string]> = [["open", "Need a reply"], ["late", "Late"], ["confirm", "Reply to confirm"], ["written", "Reply written, not sent"], ["done", "Finished"], ["ours", "Our letters"], ["all", "All"]];

export function shows(filter: LetterFilter, x: Letter): boolean {
  if (filter === "all") return true;
  if (x.side === "out") return filter === "ours";
  switch (filter) {
    case "open": return x.state === NO_REPLY;
    case "late": return x.days_late > 0 && (x.state === NO_REPLY || x.state === WRITTEN); // the contractor still waits: the same number as the headline and the Dashboard
    case "confirm": return x.state === CONFIRM;
    case "written": return x.state === WRITTEN;
    case "done": return x.state !== NO_REPLY && x.state !== CONFIRM && x.state !== WRITTEN;
    default: return false;
  }
}

/** How many replies of ours the letters with a written reply wait for: one reply may answer several letters. Null where a letter's reply is not known. */
export function unsentReplies(written: Letter[]): number | null {
  const waits = written.map((x) => x.replies.filter((r) => r.step));
  if (waits.some((w) => w.length === 0 || w.some((r) => r.letter.startsWith("hidden-")))) return null;
  return new Set(waits.flat().map((r) => r.letter)).size;
}

/** Written replies that a later letter of the contractor may have overtaken, one sentence each; the rest is counted. Empty: none found. */
export function overtaken(written: Letter[], most = 3): string {
  const old = written.filter((x) => x.newer?.length), left = old.length - most;
  if (old.length === 0) return "";
  const lines = old.slice(0, most).map((x) => { const y = x.newer!.map((n) => shortNumber(n.reference)); return `${y.slice(0, 3).join(", ")}${y.length > 3 ? ` and ${y.length - 3} more` : ""} came after ${shortNumber(x.reference)}, whose reply is not sent.`; });
  return `${lines.join(" ")}${left > 0 ? ` The same holds for ${plural(left, "more letter")}.` : ""} Each names the earlier letter or our reply, or has the same subject: read it before the reply goes.`;
}

/** Capitals read slowly: "REQUEST FOR ACCESS TO SAP" becomes "Request for Access to SAP". A subject already in small letters stays as it is. */
export function calmTitle(subject: string | null): string {
  if (!subject) return "The subject could not be read";
  if (/[a-z]/.test(subject)) return subject;
  const text = subject.replace(/[\p{L}\d][\p{L}\d.&'’]*/gu, (w) => {
    if (SMALL.has(w)) return w.toLowerCase();
    const word = w.replace(/['’.]?S?$/, ""); // "CONTRACTOR'S" and "SAP." are the same words
    if (/\d|&|\../.test(w) || !/[AEIOUY]/.test(word) || (w.length <= 3 && !SHORT.has(w))) return w;
    return w.charAt(0) + w.slice(1).toLowerCase();
  });
  return text.charAt(0).toUpperCase() + text.slice(1);
}
const SMALL = new Set("A AN AND AS AT BE BY FOR FROM IF IN IS OF ON OR TO THE VIA WITH".split(" "));
const SHORT = new Set("AIR ALL ANY ARE BOX DAY DRY DUE GAS HOT ITS KEY LAW LOW MAY NEW NO NOT OFF OIL ONE OUR OUT PAY PER PIT SET SUB TAX TOP TWO UP USE WE WET".split(" "));

export const shortNumber = (reference: string) => `L-${Number(/-L-0*(\d+)/.exec(reference)?.[1] ?? "0")}`;

export function finds(words: string, x: Letter): boolean {
  const hay = [x.reference, shortNumber(x.reference), x.subject, x.person, KINDS[x.kind].name, ...x.replies.map((r) => r.reference)].join(" ").toLowerCase();
  return words.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
}

/** Most days past the date first, then the nearest date; then the number. Inside one kind this is the server's `first_order`; the list shows all kinds by date. */
export const byUrgency = (a: Letter, b: Letter) => b.days_late - a.days_late || (a.due ?? "9999").localeCompare(b.due ?? "9999") || a.reference.localeCompare(b.reference);

/** True: its text can't be read in the app. A reply this person may not open is there, only not for them. */
export const textAway = (r: LetterReply) => !r.letter.startsWith("hidden-") && (!!r.unread || (!r.document_id && !r.with_question));

export const dueDay = (x: Letter) => x.due ? formatDay(x.due) : x.soon ? "Soon, no day given" : "No date given";
export const daysLate = (x: Letter) => `${x.days_late} day${x.days_late === 1 ? "" : "s"} late`;
/** Letters whose side the numbers do not tell are never called the contractor's. */
export const letterWord = (rows: Letter[]) => (rows.some((x) => x.side === null) ? "letter" : "contractor letter");
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export interface Task { kind: LetterKind; letters: Letter[]; late: number; oldest: Letter; /** Everybody named for them. */ people: string[]; /** Some of them have only initials from the log. */ marked: boolean; /** Those nobody is named for. */ nameless: Letter[] }
/** What still needs a reply, by kind: contract and money first, then the kind of the letter that waits longest, then the most late ones. */
export function tasks(rows: Letter[]): Task[] {
  const longest = [...rows].filter((x) => shows("late", x) && shows("open", x)).sort(byUrgency)[0]?.kind;
  const first = (t: Task) => (t.kind === "contract" ? 2 : t.kind === longest ? 1 : 0);
  return KIND_ORDER.map((kind) => {
    const letters = rows.filter((x) => x.kind === kind && shows("open", x)).sort(byUrgency);
    return { kind, letters, late: letters.filter((x) => x.days_late > 0).length, oldest: letters[0],
      people: [...new Set(letters.flatMap((x) => (initials(x) ? [] : x.person ?? [])))], marked: letters.some((x) => initials(x)), nameless: letters.filter((x) => !x.person) };
  }).filter((t) => t.letters.length > 0).sort((a, b) => first(b) - first(a) || b.late - a.late || b.letters.length - a.letters.length);
}

/** Initials copied from the log: the app does not know whose they are. The list says that once, not on each row. */
export const initials = (x: Letter) => (x.person && x.person_from_log && !/^(?:ALL|TBD|TBC|NA|NIL|KJO)$/.test(x.person) && /^[A-Z]{2,4}(\s*[/,&]\s*[A-Z]{2,4})*$/.test(x.person) ? x.person : null);

export interface Week { key: string; name: string; came: number; went: number; /** Of ours: written, but not signed and sent. */ unsent: number }
/** A letter whose own date cannot be right (read two ways, or still to come by this computer's day) stands in no week. */
export const dateDoubtful = (x: Letter, today = new Date().toLocaleDateString("en-CA")) => !!x.dated && (x.date_doubt || x.dated.slice(0, 10) > today);
/** Letters by the week of their own date (weeks start on Sunday), the last `count` weeks up to the newest letter. */
export function weeks(rows: Letter[], count = 8): Week[] {
  const by = new Map<string, Week>();
  for (const x of rows) {
    if (!x.dated || !x.side || dateDoubtful(x)) continue;
    const day = new Date(`${x.dated.slice(0, 10)}T00:00:00Z`);
    day.setUTCDate(day.getUTCDate() - day.getUTCDay());
    const key = day.toISOString().slice(0, 10);
    const week = by.get(key) ?? { key, name: formatDay(key).replace(/ \d{4}$/, ""), came: 0, went: 0, unsent: 0 };
    week[x.side === "in" ? "came" : "went"] += 1;
    if (x.side === "out" && x.state === WRITTEN) week.unsent += 1;
    by.set(key, week);
  }
  const keys = [...by.keys()].sort(), last = keys.at(-1);
  if (!last) return [];
  // the weeks one after another, the ones in which nothing was written too
  const out: Week[] = [];
  for (const day = new Date(`${last}T00:00:00Z`); out.length < count && day.toISOString().slice(0, 10) >= keys[0]; day.setUTCDate(day.getUTCDate() - 7)) {
    const key = day.toISOString().slice(0, 10);
    out.unshift(by.get(key) ?? { key, name: formatDay(key).replace(/ \d{4}$/, ""), came: 0, went: 0, unsent: 0 });
  }
  return out;
}

/** What the newest three weeks say, not the whole graph: an old backlog must not hide that things turned. */
export function trend(line: Week[]): string {
  const last = line.slice(-3), came = last.reduce((n, w) => n + w.came, 0), went = last.reduce((n, w) => n + w.went, 0);
  if (last.length === 0) return "No letter has a date yet";
  if (came === went) return `As many written as came in since ${last[0].name}: ${came}`;
  return `${went > came ? "More written than came in" : "Letters come in faster than we write"}: ${came} came in, ${went} written since ${last[0].name}`;
}

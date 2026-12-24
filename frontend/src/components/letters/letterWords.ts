/** The words and the filters of the letters list, apart from its screens. */
import type { Letter, LetterKind } from "../../api/letters";
import { formatDay } from "../../format/when";

export const KIND_WORDS: Record<LetterKind, string> = {
  contract: "Contract, money or claim", staff: "Staff approval", vendor_list: "Vendor list", admin: "Administration", technical: "Technical", unsure: "Not clear yet",
};
export const PROBLEM_WORDS = {
  no_file: "In the log, but the letter itself is not in the app", not_in_log: "In the app, but not in the log",
  number_missing: "Numbers missing in the row", used_twice: "One number on two different letters",
} as const;

export const NEEDS_WORK = ["No reply yet", "Reply found, to confirm", "Waiting for signature", "Signed, not sent"];
export type LetterFilter = "work" | "late" | "done" | "ours" | "all";
export const FILTERS: Array<[LetterFilter, string]> = [["work", "Not answered yet"], ["late", "Past the date"], ["done", "Finished"], ["ours", "Our letters"], ["all", "All"]];

export function shows(filter: LetterFilter, x: Letter): boolean {
  if (filter === "all") return true;
  if (filter === "ours" || x.side === "out") return filter === "ours" && x.side === "out";
  if (filter === "late") return x.days_late > 0;
  return NEEDS_WORK.includes(x.state ?? "") === (filter === "work");
}

export function finds(words: string, x: Letter): boolean {
  const hay = [x.reference, x.subject, x.person, KIND_WORDS[x.kind], ...x.replies.map((r) => r.reference)].join(" ").toLowerCase();
  return words.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
}

/** Most days past the date first, then the nearest date; the rest keeps the server's order (newest first). */
export const byUrgency = (a: Letter, b: Letter) => b.days_late - a.days_late || (a.due ?? "9999").localeCompare(b.due ?? "9999");

export const dueDay = (x: Letter) => x.due ? formatDay(x.due) : x.soon ? "Soon, no day given" : "No date given";
export const daysLate = (x: Letter) => `${x.days_late} day${x.days_late === 1 ? "" : "s"} ago`;
/** A date asked for that lies before the letter's own date: one of the two is wrong, and a person says which. */
export const dueDoubt = (x: Letter) => !!x.due && !!x.dated && x.due < x.dated;

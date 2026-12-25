/** THE WORDS OF "MONEY AND RISK" (owner, 25 Dec 2026: business insight in the company's interest). The server gives sums, days and pages; this
 *  file says them for a manager. No sum is worked out here. The sums are limits of the contract, not money in hand; the late cut is an estimate in
 *  whole weeks; what a clause means in a dispute is for the contract person, so nothing here rules on it. */
import type { Money, MoneyTerms, TermPage } from "../../api/money";
import { plural } from "./needsYou";
import { longDay } from "./workTargets";

/** "US$ 12.3 million". */
export const dollars = (usd: number) => (usd >= 1e9 ? `US$ ${(usd / 1e9).toFixed(2)} billion` : usd >= 1e6 ? `US$ ${(usd / 1e6).toFixed(1)} million` : `US$ ${Math.round(usd).toLocaleString("en-US")}`);
export const where = (at: TermPage) => (at.clause ? `${at.clause}, page ${at.page}` : `Page ${at.page}`);
const year = (day: string) => `${longDay(day).replace(/^\S+ /, "")} ${day.slice(0, 4)}`;

/** The limits the contract sets, and what the app cannot say of them. */
const HELD: Record<string, { name: string; use: (percent: number) => string }> = {
  delay: { name: "Price cut if not ready for start-up tests", use: (p) => `At most ${p}% of the price` },
  bond: { name: "Bank bond", use: (p) => `The contract asks for a bank bond of ${p}% of the price` },
  retention: { name: "Money held back from invoices", use: (p) => `We may hold back up to ${p}% of the price` },
};
export const heldName = (id: string) => HELD[id]?.name ?? id;
/** `gone`: the papers the app does not hold; a bond nobody has seen is not called held. */
export const heldUse = (id: string, percent: number, gone: string[]) => `${HELD[id]?.use(percent) ?? ""}${id === "bond" && gone.some((g) => g.includes("bond")) ? ". The app has not seen the signed bond" : ""}`;

/** What happens on the day, then what we must do: one short sentence each, a line of its own (owner, 25 Dec 2026: easier to read). */
const DAYS: Record<string, { name: string; words: (passed: boolean) => string[] }> = {
  conflicts: { name: "Conflicts in the design papers", words: (passed) => (passed ? ["The days for the contractor to report conflicts in our design papers are over.", "Ask the contract person about a conflict reported now."] : ["The contractor can report conflicts in our design papers until this day.", "Ask the contract person before a change is agreed."]) },
  damages: { name: "Price cut if not ready for start-up tests", words: (passed) => (passed ? ["This was the last day on time.", "Each late week since then can cut the price."] : ["This is the last day on time.", "After it, each late week cuts the price."]) },
  completion: { name: "Finish of the whole work", words: () => ["The contract\u2019s day for finishing everything."] },
};
export const dayName = (id: string) => DAYS[id]?.name ?? id;
export const dayWords = (id: string, left: number) => DAYS[id]?.words(left < 0) ?? [];

const LIMITS: Record<string, { name: string; words: (days: number) => string }> = {
  claim_notice: { name: "Claim", words: (d) => `the contractor must tell us in writing within ${d} days` },
  claim_details: { name: "Details", words: (d) => `within ${d} days after we get that letter` },
};
export const limitWords = (id: string, days: number) => (LIMITS[id] ? { name: LIMITS[id].name, words: LIMITS[id].words(days) } : null);
export const LATE_CLAIM = "Ask the contract person before you refuse a late claim: the day the count begins can be disputed.";

export const moneyTitle = (t: MoneyTerms) => `What protects us in a contract of ${dollars(t.price_usd)}`;
type Late = NonNullable<MoneyTerms["late"]>;
export const lateTitle = () => "What each week of delay takes off the price";
export const lateNote = (t: Late) => `Late means: not ready for start-up tests${t.from_day ? ` on ${year(t.from_day)}` : " on time"}. An estimate in whole weeks, on the original price. After week ${t.cap_week} it grows no more, so settle a slipping plan long before.`;
/** The line's points: where the server named a sum, and where a weekly rate changes; the last one is the limit. */
export function curveOf(t: Late): Array<{ at: number; value: number; words: string; named: boolean }> {
  const at = new Map<number, { value: number; named: boolean }>(t.steps.map((s) => [s.to_week, { value: s.sum_usd, named: false }]));
  for (const p of t.points) at.set(p.weeks, { value: p.usd, named: true });
  return [...at].sort((a, b) => a[0] - b[0]).map(([week, p]) => ({ at: week, value: p.value, words: dollars(p.value), named: p.named }));
}
/** Why the cut is not shown though the price is. */
export const NO_LATE = "The price cut for a late plant is not shown: the app could not prove every weekly rate and the limit on their pages.";

/** What the app cannot know, and why no sum is given. */
export function missingWords(m: Money): string | null {
  if (m.missing.length === 0) return null;
  return `No file name in the app looks like: ${m.missing.join(", ")}. They may be here under another name. The app does not work out what was spent, or what a change will cost.`;
}

const DAY = 86_400_000;
/** "36 days", "7 months", "3 years 8 months": how long from one day to another. */
export function apart(from: string, to: string): string {
  const days = Math.round((Date.parse(to) - Date.parse(from)) / DAY);
  if (days <= 120) return `${days} ${plural(days, "day", "days")}`;
  const months = Math.round(days / 30.44), y = Math.floor(months / 12), m = months % 12;
  return [y ? `${y} ${plural(y, "year", "years")}` : "", m ? `${m} ${plural(m, "month", "months")}` : ""].filter(Boolean).join(" ");
}
export interface MoneyMoment { key: string; when: string; name: string; lines: string[]; gap?: string; state?: "past" | "today" | "next"; at?: TermPage }
/** The start of the work, today, and every day that decides about money, in their order. Today is worked out from the server's own "days left". */
export function momentsOf(t: MoneyTerms): MoneyMoment[] {
  const ref = t.days[0], today = ref ? new Date(Date.parse(ref.day) - ref.left * DAY).toISOString().slice(0, 10) : null;
  const next = t.days.filter((d) => d.left >= 0).sort((a, b) => a.left - b.left)[0];
  const all: Array<MoneyMoment & { day: string }> = [
    ...(t.start ? [{ key: "start", day: t.start.day, when: year(t.start.day), name: "Start of the work", lines: ["Every day here is counted from it."], state: "past" as const, at: t.start.at }] : []),
    ...(today ? [{ key: "today", day: today, when: "Today", name: "", lines: [], state: "today" as const }] : []),
    ...t.days.map((d) => ({ key: d.id, day: d.day, when: d.left < 0 ? `${year(d.day)}, passed` : year(d.day), name: dayName(d.id), lines: dayWords(d.id, d.left), state: d.left < 0 ? "past" as const : d === next ? "next" as const : undefined, at: d.at })),
  ].sort((a, b) => a.day.localeCompare(b.day) || (a.key === "today" ? -1 : b.key === "today" ? 1 : 0));
  return all.map(({ day, ...m }, i) => ({ ...m, gap: i > 0 && day !== all[i - 1]!.day ? `${apart(all[i - 1]!.day, day)} later` : undefined }));
}
export function daysTitle(t: MoneyTerms): string {
  const next = t.days.filter((d) => d.left >= 0).sort((a, b) => a.left - b.left)[0];
  return next ? `Next important date: ${year(next.day)}, ${next.left === 0 ? "today" : `in ${next.left <= 120 ? `${next.left} ${plural(next.left, "day", "days")}` : apart(new Date(Date.parse(next.day) - next.left * DAY).toISOString().slice(0, 10), next.day)}`}` : "Days that decide about money";
}
const exact = (usd: number) => usd.toLocaleString("en-US", { maximumFractionDigits: 0 });
const pct = (n: number) => `${+n.toFixed(4)}%`;
/** The rows a reader can work out again on paper; the last one says that the limit stopped it. */
export const stepRows = (t: NonNullable<MoneyTerms["late"]>) => t.steps.map((s, i) => {
  const before = t.steps[i - 1]?.sum_percent ?? 0, weeks = s.to_week - s.from_week + 1, full = before + weeks * s.percent, stopped = full > s.sum_percent + 1e-9;
  return { key: String(s.from_week), at: s.at, weeks: s.from_week === s.to_week ? `${s.from_week}` : `${s.from_week} to ${s.to_week}`, rate: `${s.percent}% of the price`, week: exact(s.week_usd),
    sum: `${before ? `${pct(before)} + ` : ""}${weeks} x ${s.percent}% = ${pct(full)}${stopped ? `, stopped at the limit of ${pct(s.sum_percent)}` : ""}`, usd: exact(s.sum_usd) };
});
export const stepNote = (t: MoneyTerms) => `Price: US$ ${exact(t.price_usd)}. Each late week cuts the price by the rate shown for that week. The weeks are added up, to at most ${t.late?.cap_percent ?? 0}%. The contract does not say how part of a week counts. Ask the contract person what else we could claim.`;
/** Whose words these are, when they were read, and what was left out. */
export const heldNote = (t: MoneyTerms) => `Limits, not money in hand: do not add them up. The AI read them in the contract${t.read_on ? ` on ${year(t.read_on)}` : ""}, and the app finds their words on the page each time. The contract person has not confirmed them yet.${t.unproven > 0 ? ` ${t.unproven} ${plural(t.unproven, "term is", "terms are")} left out. For each, the app could not prove it on the page, found two entries for it, or cannot tell that its paper is the newest revision.` : ""}`;

const NAME_MOST = 48;
/** A paper's name, short enough for a card: a letter by the end of its number, a contract part by its letter, any other paper by its title without
 *  the code in front. The clause and the page follow once; a cut shows its mark, and the full name stays on the link. */
export function paperWord(name: string, page?: number | null): string {
  let title = name.replace(/(?:, pages? \d+(?:-\d+)?)+$/, ""), clause = "";
  const last = /^(.+?), (?:clause (\d[\w.()-]*)|([a-z]\)?|\d+(?:\.\d+)*\)?))$/i.exec(title);
  if (last) { title = last[1]; clause = last[2] ?? (/\d/.test(last[3]) ? last[3] : ""); }
  title = title.replace(/\.(?:pdf|docx?|xlsx?)$/i, "");
  // the whole name and nothing else: a contractor's letter filed as a question, and the answered form of one question
  const letter = /^(?:TQ|CFC|IQ) \d{5}-[A-Z]{2,6}-[A-Z]{2,4}-(L-\d{5})$/.exec(title), answer = /^(?:TQ|CFC) (?:(?:TQ|CFC)-\d+ - )?\d{5}-[A-Z]{2,6}-[A-Z]{2,4}-(TQ|CFC)-0*(\d+), RESPONSE$/.exec(title);
  if (letter) title = `Letter ${letter[1]}`;
  else if (answer) title = `${answer[1]}-${answer[2]}, the response`;
  const letters = /^letters?\b/i.test(title) ? [...new Set([...title.matchAll(/(?<![A-Za-z0-9])L-\d{3,}(?:-\d{2})?(?!\d)/g)].map((m) => m[0]))] : [];
  const part = /\b(?:Schedule|SCHEDULE)[ -]([A-Z])\b/.exec(title);
  if (letters.length > 0) title = `Letter${letters.length > 1 ? "s" : ""} ${letters.join(" and ")}`;
  else if (part) title = `Schedule ${part[1]}`;
  else {
    // only the contractor's own form code goes ("ABC_DOC-...-0001_", "ABC_GEN_"); any other code may be what the paper is known by
    const said = title.replace(/^[A-Z]{3}_(?:GEN|DOC-\d{6}[A-Z]?-\d{4}-[A-Z]{2}-\d{4}-\d{4})_\s*(?!rev|issue)(?=\S*[A-Za-z]{3})/i, "");
    title = said === title || /\s/.test(said) ? said : said.replace(/[-_]+/g, " ");
    if (title.length > NAME_MOST) title = `${title.slice(0, NAME_MOST).replace(/\s+\S*$/, "")}\u2026`;
  }
  return [title, clause, page ? `page ${page}` : ""].filter(Boolean).join(", ");
}

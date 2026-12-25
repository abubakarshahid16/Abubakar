/** THE WORDS OF "MONEY AND RISK" (owner, 25 Dec 2026: business insight in the company's interest). The server gives sums, days and pages; this
 *  file says them for a manager. No sum is worked out here. The sums are limits of the contract, not money in hand; the late cut is an estimate in
 *  whole weeks; what a clause means in a dispute is for the contract person, so nothing here rules on it. */
import type { Money, MoneyTerms, TermMeans, TermPage } from "../../api/money";
import { plural } from "./needsYou";
import { longDay } from "./workTargets";

/** "US$ 12.3 million". */
export const dollars = (usd: number) => (usd >= 1e9 ? `US$ ${(usd / 1e9).toFixed(2)} billion` : usd >= 1e6 ? `US$ ${(usd / 1e6).toFixed(1)} million` : `US$ ${Math.round(usd).toLocaleString("en-US")}`);
export const where = (at: TermPage) => (at.clause ? `${at.clause}, page ${at.page}` : `Page ${at.page}`);
const year = (day: string) => `${longDay(day).replace(/^\S+ /, "")} ${day.slice(0, 4)}`;

/** The limits the contract sets, and what the app cannot say of them. */
const HELD: Record<string, { name: string; use: (percent: number) => string }> = {
  delay: { name: "Price cut if not ready for start-up tests", use: (p) => `At most ${p}% of the price` },
  bond: { name: "A promise from the contractor\u2019s bank (bond)", use: (p) => `If the contractor does not keep the contract, its bank pays KJO up to this much. The contract asks for such a promise over ${p}% of the price` },
  retention: { name: "Money held back from invoices", use: (p) => `KJO may pay the contractor\u2019s invoices without this part, as a security: up to ${p}% of the price` },
};
export const heldName = (id: string) => HELD[id]?.name ?? id;
/** `gone`: the papers the app does not hold; a bond nobody has seen is not called held. */
export const heldUse = (id: string, percent: number, gone: string[]) => `${HELD[id]?.use(percent) ?? ""}${id === "bond" && gone.some((g) => g.includes("bond")) ? ". The app has not seen the signed bond" : ""}`;

/** What happens on the day, then what we must do: one short sentence each, a line of its own (owner, 25 Dec 2026: easier to read). */
const DAYS: Record<string, { name: string; words: (passed: boolean) => string[] }> = {
  conflicts: { name: "Last day to report conflicts", words: (passed) => (passed ? ["The days for the contractor to report conflicts in our design papers are over.", "Who acts: our contract person, when a conflict is reported now."] : ["Until then the contractor can report conflicts in our design papers.", "Who acts: the contractor reports. Our contract person reads it before a change is agreed."]) },
  damages: { name: "Plant ready for start-up tests", words: (passed) => (passed ? ["This was the last day on time. Each late week since then can cut the price.", "Who acts: our contract person."] : ["The last day on time. After it, each late week cuts the price.", "Who acts: the contractor."]) },
  completion: { name: "Finish of the whole work", words: () => ["The contract\u2019s day for finishing everything.", "Who acts: the contractor."] },
};
export const dayName = (id: string) => DAYS[id]?.name ?? id;
export const dayWords = (id: string, left: number) => DAYS[id]?.words(left < 0) ?? [];

const LIMITS: Record<string, { name: string; words: (days: number) => string }> = {
  claim_notice: { name: "If the contractor wants more money or time (a claim)", words: (d) => `it must tell us in writing within ${d} days` },
  claim_details: { name: "Then it must send the details", words: (d) => `within ${d} days after we get that letter` },
};
export const limitWords = (id: string, days: number) => (LIMITS[id] ? { name: LIMITS[id].name, words: LIMITS[id].words(days) } : null);
export const LATE_CLAIM = "Ask the contract person before you refuse a late claim: the day the count begins can be disputed.";

export const moneyTitle = (t: MoneyTerms) => `What protects KJO in this contract of ${dollars(t.price_usd)}`;
type Late = NonNullable<MoneyTerms["late"]>;
export const lateTitle = (t: Late) => `If the contractor finishes late, it loses up to ${dollars(t.cap_usd)}`;
export const lateNote = (t: Late) => `Late means: not ready for start-up tests${t.from_day ? ` on ${year(t.from_day)}` : " on time"}. KJO then pays the contractor less, and each late week adds to it until week ${t.cap_week}. An estimate in whole weeks, on the original price.`;
/** What the picture is not: it was read as KJO\u2019s own cost (owner, 25 Dec 2026). */
export const NOT_OURS = "This is the contractor\u2019s loss, not what a late start costs KJO: the app does not know KJO\u2019s own loss. If KJO causes a delay, the contractor may ask for more time or money, and no sum is known for that.";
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
  const next = nextDay(t);
  const all: Array<MoneyMoment & { day: string }> = [
    ...(t.start ? [{ key: "start", day: t.start.day, when: year(t.start.day), name: "Start of the work", lines: ["The contract\u2019s days are counted from here."], state: "past" as const, at: t.start.at }] : []),
    ...(today ? [{ key: "today", day: today, when: "Today", name: "", lines: [], state: "today" as const }] : []),
    ...t.days.map((d) => ({ key: d.id, day: d.day, when: d.left < 0 ? `${year(d.day)}, passed` : year(d.day), name: dayName(d.id), lines: d === next && d.means?.happens ? [] : dayWords(d.id, d.left), state: d.left < 0 ? "past" as const : d === next ? "next" as const : undefined, at: d.at })),
  ].sort((a, b) => a.day.localeCompare(b.day) || (a.key === "today" ? -1 : b.key === "today" ? 1 : 0));
  return all.map(({ day, ...m }) => ({ ...m, gap: today && day !== today ? (day > today ? `in ${apart(today, day)}` : `${apart(day, today)} ago`) : undefined }));
}
/** "today", "in 36 days", "in 2 years 6 months". */
export const gapWords = (d: { day: string; left: number }) => (d.left === 0 ? "today" : `in ${d.left <= 120 ? `${d.left} ${plural(d.left, "day", "days")}` : apart(new Date(Date.parse(d.day) - d.left * DAY).toISOString().slice(0, 10), d.day)}`);
export function daysTitle(t: MoneyTerms): string {
  const next = nextDay(t);
  return next ? `Next important date: ${year(next.day)}, ${gapWords(next)}. ${dayName(next.id)}` : "Days that decide about money";
}
/** A term's meaning as question and answer; what the private file does not say is left out. */
export const meansRows = (m: TermMeans | null | undefined, when?: string) => [{ name: "What happens", words: m?.happens }, { name: "What it means for KJO", words: m?.for_us }, { name: "What to do", words: m?.do }, { name: "Who", words: m?.who }, { name: "By when", words: m ? when : null }]
  .flatMap((r) => (r.words ? [{ name: r.name, words: r.words }] : []));
export const nextDay = (t: MoneyTerms) => t.days.filter((d) => d.left >= 0).sort((a, b) => a.left - b.left)[0];
export const dayInWords = (day: string) => year(day);
const exact = (usd: number) => usd.toLocaleString("en-US", { maximumFractionDigits: 0 });
const pct = (n: number) => `${+n.toFixed(4)}%`;
/** The rows a reader can work out again on paper; the last one says that the limit stopped it. */
export const stepRows = (t: NonNullable<MoneyTerms["late"]>) => t.steps.map((s, i) => {
  const before = t.steps[i - 1]?.sum_percent ?? 0, weeks = s.to_week - s.from_week + 1, full = before + weeks * s.percent, stopped = full > s.sum_percent + 1e-9;
  return { key: String(s.from_week), at: s.at, weeks: s.from_week === s.to_week ? `${s.from_week}` : `${s.from_week} to ${s.to_week}`, rate: `${s.percent}% of the price`, week: exact(s.week_usd),
    sum: `${before ? `${pct(before)} + ` : ""}${weeks} x ${s.percent}% = ${pct(full)}${stopped ? `, stopped at the limit of ${pct(s.sum_percent)}` : ""}`, usd: exact(s.sum_usd) };
});
export const stepNote = (t: MoneyTerms) => `Price: US$ ${exact(t.price_usd)}. Each late week cuts the price by the rate shown for that week. The weeks are added up, to at most ${t.late?.cap_percent ?? 0}%. The contract does not say how part of a week counts. Ask the contract person before relying on it.`;
/** Whose words these are, when they were read, and what was left out. */
export const heldNote = () => "These are limits, not money in hand: do not add them up.";
/** Said once, over the whole part. */
export const termsNote = (t: MoneyTerms) => `The AI read these terms in the contract${t.read_on ? ` on ${year(t.read_on)}` : ""}, and the app finds the words on their page each time. The contract person has not confirmed them yet.${t.unproven > 0 ? ` ${t.unproven} ${plural(t.unproven, "term is", "terms are")} left out. For each, the app could not prove it on the page, found two entries for it, or cannot tell that its paper is the newest revision.` : ""}`;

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

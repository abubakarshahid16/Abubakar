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

const DAYS: Record<string, { name: string; words: (passed: boolean) => string }> = {
  conflicts: { name: "Conflicts in the design papers", words: (passed) => (passed ? "The days for the contractor to report conflicts in our design papers are over. Ask the contract person what this means for a conflict reported now." : "Until this day the contractor can report conflicts in the design papers it got from us. Ask the contract person before a change is agreed.") },
  damages: { name: "Price cut if not ready for start-up tests", words: (passed) => (passed ? "This was the last day on time. Each week of delay since then can cut the price." : "This is the last day on time. After it, each week of delay cuts the price.") },
  completion: { name: "Finish of the whole work", words: () => "The contract\u2019s day for finishing everything." },
};
export const dayName = (id: string) => DAYS[id]?.name ?? id;
export const dayWords = (id: string, left: number) => DAYS[id]?.words(left < 0) ?? "";
export const dayWhen = (day: string, left: number) => (left < 0 ? `${year(day)}, passed` : left === 0 ? "today" : left <= 120 ? `${year(day)}, ${left} ${plural(left, "day", "days")} left` : year(day));

const LIMITS: Record<string, (days: number) => string> = {
  claim_notice: (d) => `The contract gives the contractor ${d} days to tell us of a claim in writing. Ask the contract person before you refuse a late one: when the ${d} days begin can be disputed.`,
  claim_details: (d) => `The details follow within ${d} days after we get the claim letter.`,
};
export const limitTitle = (limits: MoneyTerms["limits"]) => (limits[0]!.id === "claim_notice" ? `${limits[0]!.days} days` : "Days not proven");
export const limitWords = (id: string, days: number) => LIMITS[id]?.(days) ?? "";

export const moneyTitle = (t: MoneyTerms) => `What the contract lets us ask for (price ${dollars(t.price_usd)})`;
export const lateTitle = (t: NonNullable<MoneyTerms["late"]>) => `Not ready for start-up tests on time: a price cut of at most ${dollars(t.cap_usd)}`;
export const lateNote = (t: NonNullable<MoneyTerms["late"]>) => `An estimate in whole weeks, on the original price${t.from_day ? `, after ${year(t.from_day)}` : ""}. The cut stops growing in week ${t.cap_week}, so settle a slipping plan long before. The contract does not say how part of a week counts. Ask the contract person what else we could claim.`;
/** Why the cut is not shown though the price is. */
export const NO_LATE = "The price cut for a late plant is not shown: the app could not prove every weekly rate and the limit on their pages.";

/** What the app cannot know, and why no sum is given. */
export function missingWords(m: Money): string | null {
  if (m.missing.length === 0) return null;
  return `No file name in the app looks like: ${m.missing.join(", ")}. They may be here under another name. The app does not work out what was spent, or what a change will cost.`;
}

/** The opening sentence: the largest sum and the next date, both the server's. */
export function moneyLead(t: MoneyTerms): string {
  const next = t.days.find((d) => d.left >= 0);
  return [t.late ? `If the plant is not ready for start-up tests on time, the price is cut by at most ${dollars(t.late.cap_usd)}.` : `The contract is worth ${dollars(t.price_usd)}.`, next ? `The next money date is ${dayWhen(next.day, next.left)}: ${NEXT[next.id] ?? dayName(next.id)}.` : ""].filter(Boolean).join(" ");
}
const NEXT: Record<string, string> = { conflicts: "the last day in the contract for the contractor to report conflicts in our design papers", damages: "the last day on time for start-up tests", completion: "everything must be finished" };
const exact = (usd: number) => usd.toLocaleString("en-US", { maximumFractionDigits: 0 });
const pct = (n: number) => `${+n.toFixed(4)}%`;
/** The rows a reader can work out again on paper; the last one says that the limit stopped it. */
export const stepRows = (t: NonNullable<MoneyTerms["late"]>) => t.steps.map((s, i) => {
  const before = t.steps[i - 1]?.sum_percent ?? 0, weeks = s.to_week - s.from_week + 1, full = before + weeks * s.percent, stopped = full > s.sum_percent + 1e-9;
  return { key: String(s.from_week), at: s.at, weeks: s.from_week === s.to_week ? `${s.from_week}` : `${s.from_week} to ${s.to_week}`, rate: `${s.percent}% of the price`, week: exact(s.week_usd),
    sum: `${before ? `${pct(before)} + ` : ""}${weeks} x ${s.percent}% = ${pct(full)}${stopped ? `, stopped at the limit of ${pct(s.sum_percent)}` : ""}`, usd: exact(s.sum_usd) };
});
export const stepNote = (t: MoneyTerms) => `Price: US$ ${exact(t.price_usd)}. Each late week cuts the price by the rate shown for that week. The weeks are added up, to at most ${t.late?.cap_percent ?? 0}%.`;
export const startWords = (t: MoneyTerms) => (t.start ? `Counted from the start of the work, ${year(t.start.day)}.` : "");
/** Whose words these are, when they were read, and what was left out. */
export const heldNote = (t: MoneyTerms) => `The AI read the terms in the contract${t.read_on ? ` on ${year(t.read_on)}` : ""}; the app finds their words on the page each time. Not yet confirmed by the contract person. These are limits, not money in hand. Do not add them up.${t.unproven > 0 ? ` ${t.unproven} ${plural(t.unproven, "term is", "terms are")} left out. For each, the app could not prove it on the page, found two entries for it, or cannot tell that its paper is the newest revision.` : ""}`;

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

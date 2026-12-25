/** Money and risk (`/api/money`): what the contract gives COMPANY, each term proven on its page by code, and Claude's reading of the questions
 *  and letters for money, started by one press. A server without it answers 404: the part then stays away. */
import { request, type ShapeCheck } from "./client";
import { isToday, type Today } from "./today";

/** Where a term stands. */
export interface TermPage { document_id: string; name: string; page: number; /** Empty: its number does not stand near the words. */ clause: string; /** The contract's own words there. */ quote?: string }
/** What a term means for a manager, in plain words that stand in the app's private file and were proven with it. */
export interface TermMeans { happens?: string | null; for_us?: string | null; do?: string | null; who?: string | null }
export interface MoneyTerms {
  /** The day the terms were read from the contract. */ read_on: string;
  price_usd: number; price_at: TermPage;
  /** What COMPANY can hold on to, in US dollars worked out from the price. */
  held: Array<{ id: string; percent: number; usd: number; at: TermPage; means?: TermMeans | null }>;
  late: { from_day: string | null; cap_usd: number; cap_percent: number; cap_week: number; points: Array<{ weeks: number; usd: number }>;
    /** The contract's rates, each worked out up to the week in which the most is reached. */ steps: Array<{ from_week: number; to_week: number; percent: number; week_usd: number; sum_percent: number; sum_usd: number; at: TermPage }>; at: TermPage; means?: TermMeans | null } | null;
  /** The day the work started: every day here is counted from it. */ start: { day: string; at: TermPage } | null;
  /** Days after which a right or a protection changes. */
  days: Array<{ id: string; day: string; left: number; at: TermPage; means?: TermMeans | null }>;
  /** Time limits that begin with an event, in days. */
  limits: Array<{ id: string; days: number; at: TermPage; means?: TermMeans | null }>;
  /** Terms left out because their words are not on the page any more, or because the paper has a newer revision. */ unproven: number;
}
export interface Money { terms: MoneyTerms | null; /** Papers the app does not hold. */ missing: string[]; reading: Today }

const isMoney: ShapeCheck = (b) => { const m = b as Money | null; return !!m && typeof m === "object" && Array.isArray(m.missing) && isToday(m.reading) && (m.terms === null || (typeof m.terms?.price_usd === "number" && [m.terms.held, m.terms.days, m.terms.limits].every(Array.isArray))); };

export const readMoney = () => request<Money>("/money", undefined, isMoney);
export const startMoney = () => request<Money>("/money", { method: "POST" }, isMoney);

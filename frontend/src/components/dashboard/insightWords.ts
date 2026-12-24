/** The sentences about who has the work, what came in against what was answered, and the clauses behind the questions. Pure. */
import type { DashboardBrief } from "../../api/dashboardBrief";
import type { Insight, PeopleRow } from "../../api/dashboardInsight";
import { plural } from "./needsYou";

const n = (v: number) => v.toLocaleString("en-US");

/** Only the codes that can mean one thing; any other is shown as the question's own number writes it. */
const NAMES: Record<string, string> = { PRO: "Process", PIP: "Piping", ELE: "Electrical", INS: "Instruments", CIV: "Civil", STR: "Structural", MEC: "Mechanical", HSE: "Safety" };
export const disciplineName = (code: string | null) => (code === null ? "Discipline unknown" : NAMES[code] ?? code);

export function peopleTitle(rows: readonly PeopleRow[]): string {
  const open = rows.reduce((s, r) => s + r.open, 0), without = open - rows.reduce((s, r) => s + r.named, 0);
  if (without === 0) return `Every open question has a person`;
  return without === open ? `Nobody is named for the ${open === 1 ? "open question" : `${n(open)} open questions`}` : `Nobody is named for ${n(without)} of ${n(open)} open questions`;
}

type Weeks = NonNullable<NonNullable<DashboardBrief["queries"]>["weeks"]>;
export function trendTitle(w: Weeks): string {
  const now = w.at(-1), came = now?.received ?? 0, went = now?.answered ?? 0;
  if (came === 0 && went === 0) return "No question came in and none was answered this week";
  const turn = went > came ? "More answered than came in" : came > went ? "More came in than were answered" : "As many answered as came in";
  return `${turn} this week: ${n(went)} against ${n(came)}`;
}
export const TREND_NOTE = "Questions by the day they came by e-mail, and replies by the day they were approved here or are on record. Questions opened from papers loaded into the app are not counted as new.";

export function clausesTitle(c: Insight["clauses"]): string {
  const top = c.rows[0];
  return top ? `${top.clause} is named in ${n(top.queries.length)} questions` : "No clause is named in more than one question";
}
export const clausesNote = (c: Insight["clauses"]) => `Read from the references on the contractor\u2019s own forms. ${n(c.naming)} of ${n(c.of)} ${plural(c.of, "question names", "questions name")} a clause the app could place.`;

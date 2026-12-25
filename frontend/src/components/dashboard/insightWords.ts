/** The sentences about who has the work, what came in against what was answered, and the standards the questions name. Pure. */
import type { DashboardBrief } from "../../api/dashboardBrief";
import type { Insight, NamedStandards } from "../../api/dashboardInsight";
import type { WorkKind } from "../../api/dashboardWork";
import { plural } from "./needsYou";

const n = (v: number) => v.toLocaleString("en-US");

/** A kind of work and how many of it still need somebody. */
export interface Load { id: string; label: string; open: number }

/** The kinds with work left, the most first. A reply on record only has to be closed; a kind whose steps are not recorded has no figure to show. */
export const loads = (kinds: readonly WorkKind[]): Load[] => kinds
  .map((k) => ({ id: k.id, label: k.label, open: k.stages ? k.stages.app + k.stages.engineer + k.stages.send : (k.answer_wanted ?? 0) + (k.answer_written ?? 0) }))
  .filter((x) => x.open > 0).sort((a, b) => b.open - a.open);

export function peopleTitle(rows: readonly Load[], people: Insight["people"]): string {
  const without = rows.filter((r) => !people[r.id]);
  if (without.length === 0) return "Every kind of work listed here has a responsible person";
  if (without.length === rows.length) return "Nobody is named as responsible for the open work yet";
  return without.length === 1 ? `Nobody is named as responsible for ${without[0]!.label}` : `Nobody is named for ${without.length} of ${rows.length} kinds of open work`;
}

type Weeks = NonNullable<NonNullable<DashboardBrief["queries"]>["weeks"]>;
export function trendTitle(w: Weeks): string {
  const now = w.at(-1), came = now?.received ?? 0, went = now?.answered ?? 0;
  if (came === 0 && went === 0) return "No question came in and no reply was approved so far this week";
  return `${n(came)} ${plural(came, "question", "questions")} came in and ${n(went)} ${plural(went, "reply was", "replies were")} approved or recorded so far this week`;
}
export const TREND_NOTE = "Questions by the day they came by e-mail, replies by the day they were approved here or are on record. Questions opened from papers loaded into the app are in neither.";

export function standardsTitle(s: NamedStandards): string {
  const top = s.rows[0];
  return top ? `${top.standard} is named in ${n(top.queries.length)} open questions` : "No standard is named in more than one open question";
}
export const standardsNote = (s: NamedStandards) =>
  `Read from the contractor\u2019s own forms and their attachments. ${n(s.naming)} of the ${n(s.of)} open questions read ${plural(s.naming, "names", "name")} a standard.${s.unread ? ` ${n(s.unread)} more ${plural(s.unread, "has", "have")} no form the app could read.` : ""}${s.closed ? ` ${n(s.closed)} more ${plural(s.closed, "holds", "hold")} a paper you may not open.` : ""}`;

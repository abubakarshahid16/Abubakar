/** A comment joined from several lines of one point (the record of issues, architecture step 3; the AI's grouping, step 4): the
 *  page's plain line and the lines a joined card lists. Counts and line numbers only; the server writes no words into a joined row. */
import type { GeneralLine, GeneralReview } from "../../../api/generalReview";

/** The words that open the team note of a comment joined from several lines of one point by code (the server's `JOINED`). */
export const JOINED_NOTE = "joined by code";
/** The words that open the team note of a comment whose lines the AI judged one point (the server's `AI_JOINED`). */
export const AI_JOINED_NOTE = "joined: the AI judged";

/** The plain line of the page: "3 lines were the same point and are joined into 1 comment." When the AI judged some of them one
 *  point, how many of those is said too (to be checked). */
export function joinsSentence(j: { lines: number; issues: number; ai_lines?: number; ai_issues?: number }): string {
  const base = `${j.lines} lines were the same point and are joined into ${j.issues} comment${j.issues === 1 ? "" : "s"}`;
  if (!j.ai_issues) return `${base}.`;
  return `${base}; the AI judged ${j.ai_lines ?? 0} of these lines the same point (${j.ai_issues} comment${j.ai_issues === 1 ? "" : "s"}, to be checked).`;
}

/** The points of a comment joined from several lines of one point, each with its own page; [] for any other comment. */
export function joinedLines(review: GeneralReview, line: GeneralLine): GeneralLine[] {
  if (!(line.issue_flags ?? []).some((f) => f.startsWith(JOINED_NOTE) || f.startsWith(AI_JOINED_NOTE)) || (line.lines ?? []).length < 2) return [];
  const byN = new Map((review.points ?? []).map((p) => [p.n, p]));
  return (line.lines ?? []).map((n) => byN.get(n)).filter((p): p is GeneralLine => p != null);
}

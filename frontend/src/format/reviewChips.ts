/**
 * ONE definition of what a finished review says of itself, for every list that shows reviews (the Dashboard's Recent reviews, the
 * Review page's cards, the past-reviews list): "50 comments · 35 to confirm" (owner, 7 Dec 2026). Before this, two pages counted the
 * confirmations two ways and showed 35 and 39 for the same review.
 *
 * THE DEFINITION (live walk of release d17e373a, 16 Dec 2026: a list card said "63 to confirm" while the open review said 64,
 * because the card counted the FILE's rows and the page its own tabs): the comments and the points to confirm are the REVIEW's own
 * counts, the numbers its tabs show ("Comments (36)", "To confirm (64)"); the review page reads the same function for its tab
 * labels. What the file holds (`issued`: its rows, and the points still waiting for an engineer) is said behind the info icon,
 * with its own boundary, never in place of the review's count. An older answer with no confirmations count but an `issued`
 * part falls back to the file's count. The words never say who the file is for, so a paper the company wrote never reads
 * "for the contractor".
 */
export interface ReviewCountsLike {
  points?: number | null;
  comments: number;
  confirmations?: number | null;
  stopped?: boolean;
  issued?: { rows?: number; comments: number; confirmations: number; waiting?: number; rows_words?: string } | null;
}

export interface ReviewChips {
  comments: number;
  /** null when the review does not say (a count not known is never drawn as 0) */
  toConfirm: number | null;
  stopped: boolean;
  /** "50 comments · 35 to confirm" */
  text: string;
  /** What sits behind the info icon: the points reviewed and what each number counts. */
  detail: string;
}

const many = (n: number, one: string, more = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : more}`;

export function reviewChips(g: ReviewCountsLike): ReviewChips {
  const comments = g.comments;
  const toConfirm = typeof g.confirmations === "number" ? g.confirmations : g.issued ? g.issued.confirmations : null;
  const text = [many(comments, "comment"), toConfirm === null ? "" : `${toConfirm.toLocaleString("en-US")} to confirm`].filter(Boolean).join(" · ");
  const parts: string[] = [];
  if (typeof g.points === "number") parts.push(`${many(g.points, "point")} reviewed.`);
  parts.push("Comments are what the AI raised on the paper.");
  if (toConfirm !== null) parts.push("To confirm are questions an engineer answers first.");
  if (g.issued) {
    const rows = g.issued.comments + g.issued.confirmations;
    parts.push(`The file holds ${many(rows, "row")}: ${many(g.issued.comments, "comment")} and ${g.issued.confirmations.toLocaleString("en-US")} to confirm.`);
  }
  if (g.issued && g.issued.waiting) parts.push(`${many(g.issued.waiting, "point")} waiting for an engineer's decision.`);
  if (g.stopped) parts.push("The review stopped early.");
  return { comments, toConfirm, stopped: Boolean(g.stopped), text, detail: parts.join(" ") };
}

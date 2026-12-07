/**
 * ONE definition of what a finished review says of itself, for every list that shows reviews (the Dashboard's Recent reviews, the
 * Review page's cards, the past-reviews list): "50 comments · 35 to confirm" (owner, 7 Dec 2026). Before this, two pages counted the
 * confirmations two ways and showed 35 and 39 for the same review.
 *
 * THE DEFINITION: when the server states what the file holds (`issued`, the one count every file states), the comments and the
 * to-confirm questions are the file's rows. A review signed before that rule has no `issued`: its own comment and confirmation
 * counts are used. The words never say who the file is for, so a paper the company wrote never reads "for the contractor".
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
  const comments = g.issued ? g.issued.comments : g.comments;
  const toConfirm = g.issued ? g.issued.confirmations : typeof g.confirmations === "number" ? g.confirmations : null;
  const text = [many(comments, "comment"), toConfirm === null ? "" : `${toConfirm.toLocaleString("en-US")} to confirm`].filter(Boolean).join(" · ");
  const parts: string[] = [];
  if (typeof g.points === "number") parts.push(`${many(g.points, "point")} reviewed.`);
  parts.push("Comments are what the AI raised on the paper.");
  if (toConfirm !== null) parts.push("To confirm are questions an engineer answers first.");
  if (g.issued && g.issued.waiting) parts.push(`${many(g.issued.waiting, "point")} waiting for an engineer's decision.`);
  if (g.stopped) parts.push("The review stopped early.");
  return { comments, toConfirm, stopped: Boolean(g.stopped), text, detail: parts.join(" ") };
}

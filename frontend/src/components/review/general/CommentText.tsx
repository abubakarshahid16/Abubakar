/**
 * ONE place that lays out a comment's text (owner, 17 Dec 2026: one issue per comment, short, the action clear). A comment of a
 * new review is written as up to three lines by the server (`aim_review/comment_style.compose`): the finding, its evidence, the
 * action. Each line is shown on its own. An older review's comment is one block and reads exactly as before.
 */
import type { ElementType } from "react";

import { commentParts } from "./commentParts";

/** A comment's text, one line per part (finding, evidence, action). */
export function CommentText({ text, as: Tag = "span", className = "", testId }: {
  text: string | null | undefined; as?: ElementType; className?: string; testId?: string;
}) {
  return <Tag data-testid={testId} className={`whitespace-pre-line ${className}`.trim()}>{commentParts(text).join("\n")}</Tag>;
}

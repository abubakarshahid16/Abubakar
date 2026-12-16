/** The lines of a comment as the server laid them out (`aim_review/comment_style.compose`: finding, evidence, action, one per
 *  line); an older one-block comment is one line. Empty lines are skipped. */
export function commentParts(text: string | null | undefined): string[] {
  return String(text ?? "").split("\n").map((p) => p.trim()).filter((p) => p !== "");
}

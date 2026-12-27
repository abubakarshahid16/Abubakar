/** The reply in the editor: the letter and the notes for COMPANY's engineer in two boxes (audit of 28 Dec 2026: a line typed at the end of one box
 *  fell under the notes, which are not sent). The notes section is found as the server finds it (`technical_query_reply_format.notes_span`). */
export type ReplyEdit = { letter: string; notes: string; heading: string; /** the reply these words began from; "" when there was none */ base: string; /** its letter and notes, to know whether anything was typed */ was: string };

const HEADING = /^[ \t>#*_\-\u2022]{0,12}Notes for the engineer[ \t*_:.]{0,8}(?:\([^()]{0,40}\)[ \t\r*_:.]{0,8})?$/i;
const NOTE = /^[ \t]{0,8}(?:[-*\u2022][ \t]|\(Evidence for this part)/;
export const NO_EDIT: ReplyEdit = { letter: "", notes: "", heading: "", base: "", was: "" };

const words = (edit: { letter: string; notes: string }) => `${edit.letter}\n\n${edit.notes}`;

export function editOf(draft: { id: string; answer?: string | null } | null | undefined): ReplyEdit {
  const edit = split(draft);
  return { ...edit, was: words(edit) };
}

/** The editor holds words that are not saved. */
export const isTyped = (edit: ReplyEdit) => edit !== NO_EDIT && words(edit) !== edit.was;

/** A reply that comes in while the page is open: it fills the editor, never over words typed there. */
export const takenIn = (now: ReplyEdit, draft: Parameters<typeof editOf>[0]) => (isTyped(now) ? now : editOf(draft));

function split(draft: { id: string; answer?: string | null } | null | undefined): Omit<ReplyEdit, "was"> {
  const answer = draft?.answer ?? "";
  const lines = answer.split("\n");
  const first = lines.findIndex((line) => HEADING.test(line));
  if (first < 0) return { notes: "", heading: "", letter: answer, base: draft?.id ?? "" };
  let end = first;
  for (let i = first + 1; i < lines.length; i += 1) {
    if (NOTE.test(lines[i])) end = i;
    else if (lines[i].trim()) break;
  }
  const after = lines.slice(end + 1).join("\n").trim();
  return {
    letter: [lines.slice(0, first).join("\n").trimEnd(), after].filter(Boolean).join("\n\n"),
    notes: lines.slice(first + 1, end + 1).join("\n").trim(),
    heading: lines[first],
    base: draft?.id ?? "",
  };
}

/** The reply as it is stored; a line typed among the notes stays a note. */
export function replyOf(edit: ReplyEdit): string {
  const notes = edit.notes.split("\n").filter((line) => line.trim()).map((line) => (NOTE.test(line) ? line : `- ${line.trim()}`));
  return [edit.letter.trim(), ...(notes.length ? [[edit.heading || "Notes for the engineer", ...notes].join("\n")] : [])].join("\n\n");
}

/** The project's letters: the list, the loading of files and of the Excel log, and what a person decides (`/api/letters`). The app writes a reply and checks a letter of ours; nothing here sends anything. */
import { request, type Result, type ShapeCheck } from "./client";

export type LetterKind = "contract" | "subcontractor" | "staff" | "vendor_list" | "access" | "admin" | "technical" | "unsure";
export interface LetterStageChange { step?: number | null; aside?: string | null; reply_needed?: boolean | null; next_date?: string | null; note?: string | null }
export interface LetterReply { letter: string; reference: string; link: "proposed" | "confirmed"; /** What still has to happen to this reply before it answers anything. */ step: string | null; document_id: string | null; /** Its file came with a TQ or CFC e-mail: held, but not opened from here. */ with_question?: boolean; /** A file with its number is held, but no letter was read in it (yet). */ unread?: boolean }
export interface LetterMail { at: string | null; subject: string | null; /** What the e-mail itself says. */ body: string | null; left_out: string[] }
/** One line of the AI's reading (never a figure; null: the letter's words stand alone), and the letter's own words as printed on that page. */
export interface LetterLine { text: string | null; words: string; page: number }
/** What the letter asks and what it can cost. A null line: the AI could not show it in the letter's words. `stake_none`: the letter names no cost. */
export interface LetterAsks { asks: LetterLine | null; stake: LetterLine | null; stake_none: boolean; read: number; of: number }
export interface Letter {
  letter: string; reference: string; /** in: to the company; out: from it; null: the numbers do not say. */ side: "in" | "out" | null;
  subject: string | null; dated: string | null; date_doubt: boolean; /** Dates written in the letter that could not be read. */ unread_dates?: string[]; /** A file with this number is held, but no letter could be read in it (yet). */ unread: boolean; /** Its file came with a question and is no paper of the library yet. */ with_question: boolean; kind: LetterKind; kind_by_person: boolean; /** What in the letter speaks of contract, money or law: then a person reads it, whatever its kind. */ signs: string[]; person: string | null; /** The name stands in the log; nobody set it here. */ person_from_log: boolean;
  state: string | null; soon: boolean; due: string | null; due_from: string | null; /** Before the letter's own date: one of the two is wrong, and it is never counted as late. */ due_doubt: boolean; days_late: number; replies: LetterReply[];
  document_id: string | null; attachments: number; in_log: boolean; log_status: string | null; /** The office's own log: its stage, the contractor's side, the departments it went to and what came back. */ log_stage?: string | null; their_status?: string | null; sent_to?: string | null; came_back?: string | null; /** Parked in the log: never counted late. */ on_hold?: boolean; /** Where it stands in the office, 1 (received) to 7 (reply issued). */ step?: number | null; step_name?: string | null; aside?: string | null; reply_needed?: boolean | null; next_date?: string | null; note?: string | null; /** Its reply is written and not sent, and these later letters of the contractor on the matter came after it. */ newer?: Array<{ letter: string; reference: string }>;
  /** The e-mails kept with it, the newest first; `left_out`: their files that are not in the app. */ mails: LetterMail[];
  /** For administrators; null: not read by the AI yet. */
  asks: LetterAsks | null;
  /** The app's own reply or check: waiting, writing, failed, written, approved; for a letter of ours right, incomplete, wrong or unclear. Administrators only. */
  draft: string | null;
}
export interface LetterSource { n: number; document_id: string | null; name: string; page: number; clause: string; quote: string; found: "yes" | "table" | "picture" | "no"; clause_seen: boolean }
/** The letter the AI wrote, to be checked: with its source marks ([S1]) and what a person settles before it goes. */
export interface LetterText {
  version: number; subject: string; references: string[]; letter: string; /** Of our own letter: Right, Incomplete or Wrong, with one sentence. */ result: "right" | "incomplete" | "wrong" | "unclear" | null; verdict: string | null; findings: string[];
  decide: string[]; /** `decide`, each point cut for a quick reader: every word of it stands in one of these. */ choices: LetterChoice[]; notes: string[]; sources: LetterSource[]; faults: string[]; /** Places COMPANY has to fill in: they hold approval. */ blanks: string[]; /** The AI's first writing, when a second reader had it written again. */ first_letter?: string | null; /** Points of the second reader that the AI worked on when it wrote again. */ sent_back?: string[]; /** Stands for the points as they are shown now. */ points_key?: string | null; by_person: boolean;
  made_at: string; made_by: string | null; seconds: number | null; pages: number; papers: number; approved_at: string | null; approved_by: string | null;
}
export interface LetterChoice { question: string; yes: string | null; no: string | null; /** [label, words]: reasons, papers to read, exact words. */ more: string[][]; /** The letter already gives this answer: a person only has to agree. */ agree?: boolean }
export interface LetterDraft { letter: string; kind: "reply" | "check"; step: "waiting" | "writing" | null; pages_read: number | null; failed: string | null; text: LetterText | null; /** The reply mailed to our own reviewer for a check, the newest first, and what came back. */ check_mails: LetterCheckMail[]; /** May it be sent for a check now, and if not, why. null: nothing to send. */ check_send?: { can: boolean; why: string | null; /** The one review address. */ to?: string | null } | null }
export interface LetterCheckMail { at: string; state: "sending" | "sent" | "failed" | "uncertain"; kind: "ready" | "decide"; version: number; /** Where it went. */ to?: string; answers: { words: string; at: string }[] }
export interface Letters {
  rows: Letter[]; counts: Record<string, number>; late: number; /** Letters this person may not open: counted, never named. */ hidden: number;
  problems: Partial<Record<"number_missing" | "no_file" | "not_in_log" | "used_twice" | "not_read" | "unsure" | "due_before_dated", string[]>>; /** Loaded letters the app has still to read: not in the list yet. */ waiting: number; log_loaded_at: string | null; may_change: boolean;
  /** Open letters the AI has still to read, whether it is reading now, and why it stopped. */
  asks_left: number; asks_busy: boolean; asks_failed: string | null;
}
export interface LetterFile { filename: string; state: "loaded" | "known" | "log" | "refused"; words: string; letter: string | null }

/** The state of a letter that waits for our reply, as the server says it. */
export const NO_REPLY = "No reply yet";
const listeners = new Set<(open: number | null) => void>();
/** Hear how many letters need a reply whenever the list is read, wherever that happens: the menu's number and the page's are one. Null: there is
 *  no letter this person may see, so there is nothing to count. */
export function onLettersOpen(listener: (open: number | null) => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
const told = async (answer: Promise<Result<Letters>>): Promise<Result<Letters>> => {
  const r = await answer;
  if (r.ok) { const open = r.data.rows.length > 0 ? r.data.counts[NO_REPLY] ?? 0 : null; listeners.forEach((hear) => hear(open)); }
  return r;
};

const isLetters: ShapeCheck = (b) => !!b && typeof b === "object" && Array.isArray((b as Letters).rows) && !!(b as Letters).counts;
const isDraft: ShapeCheck = (b) => !!b && typeof b === "object" && "text" in b && "step" in b;
const send = (method: "GET" | "POST" | "PUT", letter: string, more: string, body?: unknown) =>
  request<LetterDraft>(`/letters/${encodeURIComponent(letter)}/draft${more}`, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, isDraft);
const put = (path: string, body: unknown) =>
  told(request<Letters>(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, isLetters));

export const lettersApi = {
  list: () => told(request<Letters>("/letters", undefined, isLetters)),
  /** Read the letter files that became ready since the last time. */
  read: () => told(request<Letters>("/letters/read", { method: "POST" }, isLetters)),
  /** The AI reads each open letter once, in the background: what it asks and what it can cost. */
  asks: () => told(request<Letters>("/letters/asks", { method: "POST" }, isLetters)),
  load: (file: File) => { const body = new FormData(); body.append("file", file); return request<LetterFile>("/letters/files", { method: "POST", body }); },
  /** A part left out stays as it is; an empty one goes back to what the app reads (kind) or takes the name away (person). */
  choose: (letter: string, change: { kind?: LetterKind | ""; person?: string }) => put(`/letters/${encodeURIComponent(letter)}`, change),
  reply: (letter: string, reply: string, agreed: boolean) => put(`/letters/${encodeURIComponent(letter)}/reply`, { reply, agreed }),
  /** Where the letter stands in the office; only the parts sent are changed. */
  stage: (letter: string, change: LetterStageChange) => put(`/letters/${encodeURIComponent(letter)}/stage`, change),
  history: (letter: string) => request<{ lines: Array<{ what: string; at: string; by: string | null }> }>(`/letters/${encodeURIComponent(letter)}/history`),
  draft: (letter: string) => send("GET", letter, ""),
  /** The app writes the reply (or checks our own letter); with a remark it writes the text again as asked. */
  write: (letter: string, remark?: string) => send("POST", letter, "", { remark: remark || null }),
  stopDraft: (letter: string) => send("POST", letter, "/stop"),
  edit: (letter: string, version: number, subject: string, references: string[], text: string) => send("PUT", letter, "", { version, subject, references, letter: text }),
  approve: (letter: string, version: number, settled: boolean, points_key?: string | null) => send("POST", letter, "/approve", { version, settled, points_key }),
  /** To the one stored address of our own engineer. `again`: the person saw that this text was sent before. */
  sendForCheck: (letter: string, version: number, again: boolean) => send("POST", letter, "/check-mail", { version, again }),
  writeAll: (which: "open" | "ours") => told(request<Letters>("/letters/write", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ which }) }, isLetters)),
};

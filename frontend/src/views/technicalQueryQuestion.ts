/**
 * WHAT THE CONTRACTOR IS ASKING, AS ONE READABLE ASK (owner, 26 Nov 2026 21:29 and 21:36: "it is so difficult for me to read ... if I
 * have to open the email and check, then what is the point"). The question box arrives filled: a lead-in line (the email's own question,
 * else the query's subject) and the requests found on the form as a numbered list; each numbered line is shown with the file and page it
 * was found on. Builds on the found questions (builder H: the first BOX_FOUND go in, the rest wait folded). Nothing here confirms or
 * sends anything: it is text the engineer reads, edits and confirms.
 */

export interface FoundQuestion {
  question: string;
  filename: string | null;
  page: number | null;
}

export interface QuestionSource {
  confirmed_question?: string | null;
  edited_question?: string | null;
  proposed_question?: string | null;
  proposed_questions?: FoundQuestion[] | null;
  extracted_question?: string | null;
  extracted_question_main?: string | null;
  subject?: string | null;
  title_short?: string | null;
}

/** Without the server's composed ask: how many found requests start in the list (builder H). With it, every request is in the ask and
 *  the page folds the list after this many ("N more requests"), hiding none. */
export const LIST_FOUND = 6;

const NUMBERED = /^\s*(\d{1,2})[.)]\s+(.*\S)\s*$/;

/** The subject without mail prefixes ("Fw:", "Re:"), for a lead-in when the email itself asks nothing. */
function plainSubject(q: QuestionSource): string {
  const subject = (q.title_short || q.subject || "").replace(/_+/g, " ").replace(/^\s*((fw|fwd|re)\s*:\s*)+/i, "").trim();
  return subject;
}

/** The text the question box starts with: the confirmed wording; else a lead-in and the found requests, numbered; else the form's own
 *  question section; else the email's question. */
export function startingText(q: QuestionSource & { ready?: { question?: string | null } | null }): string {
  // THE SERVER IS THE ONE HOME (builder A, 26 Nov 2026): it composes the ask by the same rule, keeps EVERY found request, and finds the
  // sources and writes the draft for exactly that text; the page shows it as it is. The rule below is only for a server without it.
  if (q.ready && typeof q.ready.question === "string") return q.ready.question;
  if (q.confirmed_question) return q.confirmed_question;
  if (q.edited_question) return q.edited_question; // the engineer's own wording, saved, not confirmed (builder A)
  const email = (q.extracted_question_main ?? q.extracted_question ?? "").trim();
  const found = [...new Set((q.proposed_questions ?? []).slice(0, LIST_FOUND).map((f) => f.question.trim()).filter((t) => t && !email.includes(t)))];
  if (found.length) {
    const subject = plainSubject(q);
    const lead = email || (subject ? `About ${subject}, the contractor asks for the following:` : "The contractor asks for the following:");
    return [lead, ...found.map((t, i) => `${i + 1}. ${t}`)].join("\n");
  }
  return (q.proposed_question ?? "").trim() || email;
}

export interface ReadableLine {
  kind: "lead" | "item";
  n?: number;
  text: string;
  /** "file, page N" when the line is a request found on the form. */
  source?: string;
}

/** A question kept before 27 Nov 2026 carries the old "[cut here: ...]" mark: shown as the plain sentence the server now writes. */
const OLD_CUT = /(?:\s+[^\s.?!,;:)\]]+)?\s*\[cut here: [^\]]*\]/g; // the word before an old mark may be cut mid-word: it goes too
const CUT_WORDS = "\u2026 The rest of the question is in the email files.";

/** The question text as the page shows it: the lead-in, then each numbered request with where it was found. */
export function readableLines(text: string, found: FoundQuestion[] | null | undefined): ReadableLine[] {
  const where = new Map<string, string>();
  for (const f of found ?? []) {
    const key = f.question.trim();
    if (key && !where.has(key)) where.set(key, [f.filename, f.page != null ? `page ${f.page}` : null].filter(Boolean).join(", "));
  }
  const out: ReadableLine[] = [];
  // a request that WRAPS onto the next line belongs to its item (the owner's regression query, 27 Nov 2026: item 3 ended "... before Mechanical" and its
  // last word "Completion?" was shown as a lead-in ABOVE the list); a blank line ends an item, as on the server (items_of)
  let inItem = false;
  for (const raw of text.split("\n")) {
    const line = raw.replace(OLD_CUT, CUT_WORDS).trim();
    if (!line) {
      inItem = false;
      continue;
    }
    const m = NUMBERED.exec(line);
    const last = out[out.length - 1];
    if (!m && inItem && last?.kind === "item") {
      last.text = `${last.text} ${line}`;
      continue;
    }
    if (!m) {
      // an older stored lead that names only a file ("About TQ-00012 - ....pdf, the contractor asks for the following:"): the file is said below
      const bare = line.replace(/^About .{0,300}\.(?:pdf|docx?), the contractor asks for the following:$/i, "The contractor asks for the following:");
      out.push({ kind: "lead", text: bare, source: where.get(line) || undefined });
      inItem = false;
      continue;
    }
    // a form's own list marker ("- Matching line list") is not part of the request: shown without it, its source still found
    const shown = m[2].replace(/^[-–•*]\s+/, "");
    out.push({ kind: "item", n: Number(m[1]), text: shown, source: where.get(m[2]) || where.get(shown) || undefined });
    inItem = true;
  }
  return out;
}

/** A long lead paragraph shown as short paragraphs of whole sentences (H's audit #51, 27 Nov 2026: a form's question section with no list
 *  read as one dense wall). Display only: the words and their order never change. A paragraph up to LEAD_PARA chars stays whole; a sentence
 *  ends at ". ", "? " or "! " before a capital or an opening bracket, never after a short abbreviation ("e.g.", "No.", "Rev."), an initial or
 *  a bare one- or two-digit number (a list marker "1."); an inline bullet ("• 1.5 litres ...") is a line of its own. */
export const LEAD_PARA = 320;
const NOT_AN_END = /(?:\b(?:e\.g|i\.e|etc|no|nos|fig|figs|rev|ref|refs|sec|cl|approx|min|max|vs|incl|para|vol|pp|ch|dwg|doc|mr|ms|dr)|(?:^|[^A-Za-z0-9-])[A-Za-z]|(?:^|[\s(])\d{1,2})\.$/i;
const BULLET = /^[•▪◦]\s/;
export function leadParagraphs(text: string): string[] {
  if (text.length <= LEAD_PARA) return [text];
  const pieces: string[] = [];
  let start = 0;
  const end = /(?:[.?!]["'”’)]?\s+(?=[A-Z(“"•▪◦])|[:;]?\s+(?=[•▪◦]\s))/g;
  for (let m = end.exec(text); m; m = end.exec(text)) {
    const upTo = m.index + m[0].trimEnd().length;
    if (upTo <= start) continue;
    if (/\.$/.test(text.slice(0, upTo)) && NOT_AN_END.test(text.slice(Math.max(0, upTo - 8), upTo))) continue;
    pieces.push(text.slice(start, upTo));
    start = m.index + m[0].length;
  }
  pieces.push(text.slice(start));
  const out: string[] = [];
  let lastBullet = false;
  for (const piece of pieces) {
    const bullet = BULLET.test(piece);
    const last = out[out.length - 1];
    if (last !== undefined && !bullet && !lastBullet && last.length + 1 + piece.length <= LEAD_PARA) out[out.length - 1] = `${last} ${piece}`;
    else out.push(piece);
    lastBullet = bullet;
  }
  return out;
}

/** The found requests not in the text (the ones beyond LIST_FOUND, or taken out): the "may have missed a request" mark counts them. */
export function notInText(text: string, found: FoundQuestion[] | null | undefined): FoundQuestion[] {
  return (found ?? []).filter((f) => f.question.trim() && !text.includes(f.question.trim()));
}

/** The text with one more request appended as the next number. */
export function withRequest(text: string, request: string): string {
  const items = readableLines(text, []).filter((l) => l.kind === "item").map((l) => l.n ?? 0);
  const next = (items.length ? Math.max(...items) : 0) + 1;
  return [text.trim(), `${next}. ${request.trim()}`].filter(Boolean).join("\n");
}

export interface EvidenceForMarks {
  match_count?: number | null;
  match_terms?: number | null;
  evidence_state: string;
  /** False when found for an earlier wording (builder A): never counted for the current question's marks. */
  for_current_question?: boolean | null;
}

/** The sources found for the wording the page works from (builder A's for_current_question; all of them on an older server). */
export function currentSources<T extends { for_current_question?: boolean | null }>(evidence: T[] | null | undefined): T[] {
  return (evidence ?? []).filter((e) => e.for_current_question !== false);
}

export interface MarksSource extends QuestionSource {
  evidence?: EvidenceForMarks[] | null;
  evidence_coverage?: { cited_first?: string[] | null } | null;
  evidence_job?: { state?: string | null } | null;
}

/** More key words than any question holds: the sources were searched for a whole mail or form text, not for the ask (measured on the
 *  stored queries, 26 Nov 2026: 200 to 560 key words, when a question holds tens). The ratio of key words then says nothing. */
export const QUESTION_KEY_WORDS_MAX = 60;

export function staleSources(q: MarksSource & { ready?: { question_terms?: number | null } | null }): boolean {
  // scored against MORE key words than the current question holds: searched for a longer text. The server says how many the question
  // holds; only an older server falls back to the fixed bound (a composed ask of several items can hold more than 60 by itself: lead-5's 1f)
  const own = q.ready?.question_terms;
  const bound = typeof own === "number" && own > 0 ? own : QUESTION_KEY_WORDS_MAX;
  return currentSources(q.evidence).some((e) => (e.match_terms ?? 0) > bound);
}

/** HONEST MARKS INSTEAD OF GATES (owner, 26 Nov 2026 21:36): one plain line per thing the system is unsure of, shown on the item it is
 *  about; nothing here blocks the page. `question` marks sit under the question, `evidence` marks above the sources. */
export function honestMarks(q: MarksSource, text: string): { question: string[]; evidence: string[] } {
  const question: string[] = [];
  const left = notInText(text, q.proposed_questions);
  if (left.length) question.push(`${left.length} more line${left.length === 1 ? " was" : "s were"} found on the form and ${left.length === 1 ? "is" : "are"} not in the list: one may be a request. Check below.`);
  const evidence: string[] = [];
  const running = q.evidence_job?.state === "queued" || q.evidence_job?.state === "running";
  const all = currentSources(q.evidence);
  if (!running && all.length === 0) evidence.push("No source found for this question yet. The reply has nothing to rest on.");
  const scored = all.filter((e) => (e.match_terms ?? 0) > 0);
  if (staleSources(q)) {
    evidence.push("These sources were found for the whole email, not for this question. Press Find the sources again.");
  } else if (scored.length) {
    const best = scored.reduce((a, b) => ((b.match_count ?? 0) / (b.match_terms ?? 1) > (a.match_count ?? 0) / (a.match_terms ?? 1) ? b : a));
    if ((best.match_count ?? 0) / (best.match_terms ?? 1) < 0.5) {
      evidence.push("The sources have few words in common with the question. Read them before you rely on the reply.");
    }
  }
  for (const line of q.evidence_coverage?.cited_first ?? []) {
    if (/not held|not found|not looked up/i.test(line)) evidence.push(`The form cites ${line.replace(/^(\w)/, (c) => c.toLowerCase())}.`);
  }
  return { question, evidence };
}

export interface ReadyState {
  evidence: "ready" | "refreshing" | "none" | "failed";
  evidence_fresh: boolean;
  draft: "ready" | "refreshing" | "none" | "not_written" | "waiting_app";
  draft_fresh: boolean;
  draft_note?: string | null;
  /** The reply shown is an AI draft from before today's checks; today's rewrite of it was stopped (draft_note says why). */
  draft_old?: boolean | null;
  marks?: string[];
  /** A search runs, but the reply shown stays: the search only writes a reply for a query still being drafted (2 Dec 2026). */
  reply_stays?: boolean | null;
}

/** The note of a reply the Claude app was asked for and did not write (`technical_query_app_draft.NOT_WRITTEN`), with its reason. */
export const notWritten = (r: ReadyState | null | undefined): boolean => !!r?.draft_note?.startsWith("The Claude app did not write the reply");

/** One plain line on where the sources and the draft stand (builder A's `ready`), or null when nothing is under way. */
export function readyLine(r: ReadyState | null | undefined): string | null {
  if (!r) return null;
  if (r.evidence === "refreshing" && r.reply_stays) return "Finding the sources for this question. The reply below stays as it is: write it again once the search has finished.";
  if (r.evidence === "refreshing") return "Finding the sources for this question. The reply follows.";
  if (r.draft === "refreshing") return "Writing the reply from the sources found.";
  if (r.evidence === "failed") return "The sources could not be found. Try Find the sources again.";
  if (r.draft === "waiting_app") return r.draft_note ?? "Waiting for the Claude app to write the reply.";
  if (r.draft === "not_written") return r.draft_note ? `No reply was written: ${r.draft_note}.` : "No reply was written.";
  if (r.draft === "ready" && r.draft_old) return `A new reply was not written: ${r.draft_note ?? "see the note below"}. The reply below is an older one.`;
  if (r.draft === "ready" && notWritten(r)) return `A new reply was not written: ${r.draft_note}. The reply below stays as it was.`;
  if (r.draft === "ready" && !r.draft_fresh) return "The reply answers an earlier wording of the question.";
  return null;
}

export interface SourceRow {
  id: string;
  evidence_state: string;
  supersession_state: string;
  for_current_question?: boolean | null;
}

/** THE ONE-CLICK SOURCE DECISION (lead-4, 26 Nov 2026, on the owner's "approve once"): which sources a press of "Keep the sources the
 *  draft cites, reject the others" would keep and which it would reject. Only the CURRENT wording's sources the system found and nobody
 *  has decided ("proposed"); never one found for an earlier wording, never one flagged for review (needs review, conflicting, ambiguous),
 *  never one already decided. Each decision is the same call as its own Keep or Reject button, so every one stays changeable. */
export function citedSplit(
  evidence: SourceRow[] | null | undefined,
  citationsJson: string | null | undefined,
): { keep: SourceRow[]; reject: SourceRow[]; citesNone: boolean } {
  let cited: Set<string>;
  try {
    cited = new Set((JSON.parse(citationsJson || "[]") as { evidence_id?: string }[]).map((c) => c.evidence_id ?? "").filter(Boolean));
  } catch {
    cited = new Set();
  }
  // NEVER REJECT EVERYTHING (H's review of the owner's file, Q3: a reply citing 0 sources offered to reject all 12): when the reply cites
  // none of this question's sources (no citation, or only sources of an earlier search), nothing is kept or rejected by the bulk step
  if (!currentSources(evidence).some((e) => cited.has(e.id))) return { keep: [], reject: [], citesNone: true };
  const open = currentSources(evidence).filter((e) => e.evidence_state === "proposed");
  return { keep: open.filter((e) => cited.has(e.id)), reject: open.filter((e) => !cited.has(e.id)), citesNone: false };
}

// ---------------------------------------------------------------------- the page read in ten seconds (owner, 26 Nov 2026 22:41)

/** A mail-subject slug in words (owner, 17 Dec 2026): hyphen-joined capitalised words become spaced words, a capitalised word in lower
 *  case, an acronym kept ("HVAC-Room-Height-GIS-Substation" -> "HVAC room height GIS substation"); a code keeps its hyphens
 *  ("Pump-P-101A-Seal" -> "Pump P-101A seal"). Anything else (spaces in it, a part in lower case, only codes) is left as written. */
export function slugWords(topic: string): string {
  const t = topic.trim();
  if (!/^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+$/.test(t)) return topic;
  const parts = t.split("-");
  if (!parts.every((p) => /^[A-Z0-9]/.test(p))) return topic;
  // a code part: a number, a single letter or an all-capital token (tag, standard family, query number, date). Between two code parts
  // the hyphen stays (P-101, TQ-90012, ISO-9001, SAES-A-007, 2024-12-17); only a WORD part is joined to its neighbour by a space
  const code = (p: string) => /\d/.test(p) || p.length === 1 || p.toUpperCase() === p;
  if (parts.every(code)) return topic;
  return parts
    .map((p, i) => {
      const word = i === 0 || code(p) ? p : p.toLowerCase();
      return `${i ? (code(p) && code(parts[i - 1]) ? "-" : " ") : ""}${word}`;
    })
    .join("");
}

/** The subject's topic: the short title, else the subject, without mail prefixes and a trailing "Clarification"; a slug in words. */
function topicOf(q: { title_short?: string | null; subject?: string | null }): string {
  return slugWords(
    (q.title_short || q.subject || "")
      .replace(/_+/g, " ")
      .replace(/^\s*((fw|fwd|re)\s*:\s*)+/i, "")
      .replace(/[\s_-]*clarification\s*$/i, "")
      .trim(),
  );
}

/** ONE plain sentence on top: who asks, how many things, about what ("The contractor asks for 6 items about MP fuel gas tie-in
 *  details."). The count is the numbered requests of the ask the page shows (one when it is a single question). */
export function queryHeadline(q: { contractor_name?: string | null; title_short?: string | null; subject?: string | null; about?: string | null }, askText: string): string {
  const who = (q.contractor_name ?? "").trim() || "The contractor";
  const n = readableLines(askText, []).filter((l) => l.kind === "item").length;
  // a subject that is only a number or a file name says nothing: the request itself does
  if (q.about && askText.trim()) return n > 1 ? `${who} asks for ${n} items. First: ${q.about}` : `${who} asks: ${q.about}`;
  const topic = topicOf(q);
  // no question found: never "asks one question" (a header must not claim more than the page holds)
  if (n === 0 && !askText.trim()) return `No question has been found in this query yet${topic ? `, which is about ${topic}` : ""}.`;
  const what = n > 1 ? `for ${n} items` : "one question";
  return `${who} asks ${what}${topic ? ` about ${topic}` : ""}.`;
}

/** The words for a query the server marks `waiting_on_person`: its stored status still says "drafting", but nothing is queued or running
 *  and the system's part is done (a draft, or a note why none was written), so the next step is a person's. One home for the wording. */
export const NEEDS_PERSON = "Needs a person";
export function needsPerson(status: string, waitingOnPerson?: boolean | null): boolean {
  return status === "drafting" && Boolean(waitingOnPerson);
}

/** The status in everyday words (owner: "DRAFTING - NORMAL means nothing to me"); a priority is said only when it is not normal. */
export function plainStatus(status: string, priority?: string | null, waitingOnPerson?: boolean | null): string {
  const word: Record<string, string> = {
    received: "In progress", triage: "In progress", drafting: "In progress", awaiting_review: "Waiting for approval",
    changes_requested: "In progress: the reply is being changed", approved: "Approved, not sent yet", send_pending: "Approved, being sent",
    sent: "Sent", awaiting_confirmation: "Sent, waiting for the contractor to confirm", resolved: "Closed",
    duplicate: "Closed as a duplicate", cancelled: "Cancelled", failed: "Stopped by an error",
  };
  const p = (priority ?? "").toLowerCase();
  const said = needsPerson(status, waitingOnPerson) ? NEEDS_PERSON : word[status] ?? status.replaceAll("_", " ");
  return `${said}${p && p !== "normal" ? ` · ${p} priority` : ""}`;
}

/** "file, page 1" said once under the list when every request was found in the same place (owner: it repeated under each item). */
export function sharedSource(lines: ReadableLine[]): string | null {
  const items = lines.filter((l) => l.kind === "item");
  if (items.length < 2 || items.some((l) => !l.source)) return null;
  return items.every((l) => l.source === items[0].source) ? items[0].source ?? null : null;
}

/** The short phrase that says what is asked, to be shown in bold, and the rest: up to a colon or the first comma when that part is
 *  short, else the first seven words. */
export function boldSplit(text: string): [string, string] {
  const colon = text.indexOf(":");
  if (colon > 0 && colon <= 80) return [text.slice(0, colon + 1), text.slice(colon + 1)];
  const comma = text.indexOf(", ");
  if (comma > 0 && comma <= 60) return [text.slice(0, comma + 1), text.slice(comma + 1)];
  const words = text.split(" ");
  return words.length <= 9 ? [text, ""] : [words.slice(0, 7).join(" "), ` ${words.slice(7).join(" ")}`];
}

/** A mark from the server in everyday words (the E3 word map): "the local model" is "the AI on this computer", a passage is a source. */
export function plainMark(mark: string): string {
  return mark
    .replace(/\bthe local (drafting )?model\b/gi, "the AI on this computer")
    .replace(/\bpassages\b/g, "sources")
    .replace(/\bpassage\b/g, "source");
}

// ------------------------------------------------------------------ the lower half: the decision, the quote, who handles it (owner, 27 Nov 2026 00:02)

/** At most this many characters of a source passage show before "Show the whole passage" (about three lines at laptop width). */
export const QUOTE_SHORT = 260;

/** The first part of a long passage, cut at a word, and whether it was cut (rule: no cut without a visible mark and the full text beside it). */
export function shortQuote(text: string, max = QUOTE_SHORT): { short: string; cut: boolean } {
  const plain = (text ?? "").replace(/\s+/g, " ").trim();
  if (plain.length <= max) return { short: plain, cut: false };
  const at = plain.lastIndexOf(" ", max);
  return { short: plain.slice(0, at > max * 0.6 ? at : max).trimEnd(), cut: true };
}

const STOP = new Set(["about", "above", "after", "again", "being", "below", "between", "could", "every", "following", "from", "have", "into",
  "other", "please", "provide", "shall", "should", "since", "that", "their", "there", "these", "this", "those", "under", "which", "while",
  "with", "would", "where", "what", "when", "confirm", "clarify", "contractor", "required", "requirement", "kindly"]);

/** The words of the ask that are worth marking in a passage: five letters or more, not common words, at most 12. */
export function askWords(ask: string): string[] {
  const seen = new Set<string>();
  for (const w of (ask ?? "").toLowerCase().match(/[a-z][a-z0-9-]{4,}/g) ?? []) if (!STOP.has(w)) seen.add(w);
  return [...seen].slice(0, 12);
}

/** The passage in pieces, each piece marked when it is one of the ask's words (whole words, any case). */
export function markedPieces(text: string, words: string[]): Array<{ text: string; hit: boolean }> {
  if (!words.length || !text) return [{ text, hit: false }];
  // the longest first, and a hyphen joins a word: "coating" is not marked inside "pre-coating" or "coating-free"
  const escaped = [...words].sort((a, b) => b.length - a.length).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const re = new RegExp(`(?<![\\p{L}\\p{N}_-])(${escaped.join("|")})(?![\\p{L}\\p{N}_]|-[\\p{L}\\p{N}])`, "giu");
  const out: Array<{ text: string; hit: boolean }> = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push({ text: text.slice(last, m.index), hit: false });
    out.push({ text: m[0], hit: true });
    last = m.index! + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last), hit: false });
  return out;
}

/** The decision under the reply, in the words a reviewer would say, and the one line of what happens next. */
export type Decision = { kind: "decide" | "no_role" | "none"; hint: string };
export function decisionFor(q: { status: string; can_review?: boolean; drafts?: Array<{ for_earlier_wording?: boolean | null }> | null; ready?: { draft_old?: boolean | null } | null }): Decision {
  if (q.status !== "awaiting_review" || !q.drafts?.length) return { kind: "none", hint: "" };
  // a reply written for an earlier wording of the question is not the current reply and is never offered for approval
  if (q.drafts[q.drafts.length - 1].for_earlier_wording) return { kind: "none", hint: "" };
  // an old reply (written before today's checks, its rewrite stopped) is never offered for approval (H's read of #2020)
  if (q.ready?.draft_old) return { kind: "none", hint: "" };
  if (!q.can_review) return { kind: "no_role", hint: "Approving needs the query reviewer role. Ask an administrator to give it to you." };
  return { kind: "decide", hint: "Approve means the reply is ready to send. The app does not send it. Download it as a Word file and send it yourself." };
}

/** Why approval is held now, in one line, or null. The server refuses to approve a reply with a quote not in its source, a quote check
 *  with points not found, or one that speaks as "I"; these marks are in `ready.marks`, so the page knows before the press. */
export function approvalHold(ready: { marks?: readonly string[] | null; approval_hold?: string | null } | null | undefined): string | null {
  if (ready?.approval_hold) return ready.approval_hold;
  for (const mark of ready?.marks ?? []) {
    if (mark.startsWith("A quote in this reply is not in its source") || /^Quote check: .*?(?<!\d)[1-9]\d* not found\b/.test(mark)) return "A quote is not in its source. Write the reply again, or write it yourself.";
    if (mark.startsWith("This reply speaks as")) return "The reply says \u201cI\u201d, not COMPANY. Write it again, or write it yourself.";
  }
  return null;
}

/** Why the Word reply cannot be downloaded yet, or null when it can (the server serves it once a reply is approved). */
export function wordReplyWhyNot(q: { status: string; drafts?: unknown[] | null }): string | null {
  if (!q.drafts?.length) return "There is no reply yet.";
  if (!["approved", "sent", "awaiting_confirmation", "resolved"].includes(q.status)) return "Available once the reply is approved.";
  return null;
}

/** "From the subject: contractor code ABC, discipline PRO" beside empty fields, so they are never blank with no hint; null when nothing was read. */
export function fromSubjectHint(q: { contractor_code?: string | null; discipline_code?: string | null }): string | null {
  const parts = [q.contractor_code ? `contractor code ${q.contractor_code}` : "", q.discipline_code ? `discipline ${q.discipline_code}` : ""].filter(Boolean);
  return parts.length ? `From the subject: ${parts.join(", ")}. Under More, “Rules for who it goes to”, add a rule once. Every query with this code then gets it.` : null;
}

/** The decisions so far in plain words; empty: "Nobody has approved this yet." */
export function historyWords(decisions: Array<{ decision: string; comment?: string | null }> | null | undefined): string[] {
  const words: Record<string, string> = { approve: "Approved", approved: "Approved", request_changes: "Sent back", changes_requested: "Sent back", reject: "Rejected" };
  if (!decisions?.length) return ["Nobody has approved this yet."];
  return decisions.map((d) => `${words[d.decision] ?? d.decision}${d.comment ? `: ${d.comment}` : ""}`);
}

// ------------------------------------------------------------------ the list page (owner, 27 Nov 2026: "the same pattern as a tidy list")

/** The short tag a query is known by ("CFC-7"), from the number read in its subject, exactly as written there (review of #1938: leading
 *  zeros are kept, so CFC-7 and CFC-007 never look like one query); null when the subject carries none. */
export function queryTag(q: { ref_type?: string | null; ref_number?: string | null; ref_display?: string | null }): string | null {
  // the server's one number (`ref_display`, the same the Word letter prints) cut to its type and running number; only without it the stored parts
  const shown = /(?:TQ|CFC|IQ)(?:-[A-Za-z])?-\d+$/i.exec(q.ref_display ?? "");
  if (shown) return shown[0].toUpperCase();
  if (!q.ref_type || !q.ref_number) return null;
  return `${q.ref_type}-${q.ref_number}`;
}

/** ONE NUMBER STYLE IN ONE LIST (owner, 23 Dec 2026: "TQ-80" stood beside "TQ-00007"): how many digits the longest number of the list has. */
export function numberWidth(items: Array<Parameters<typeof queryTag>[0]>): number {
  return Math.max(0, ...items.map((q) => /\d+$/.exec(queryTag(q) ?? "")?.[0].length ?? 0));
}
/** A query's number written with as many digits as the others of its list; the stored number is not changed. */
export function evenTag(tag: string | null, width: number): string | null {
  return tag ? tag.replace(/\d+$/, (n) => n.padStart(width, "0")) : null;
}
/** What the latest reply is, when it is not one to approve as it stands: written by the older AI on this computer, or none. */
export function replyChip(q: { status: string; reply_by?: string | null }): string | null {
  if (["approved", "send_pending", "sent", "awaiting_confirmation", "resolved", "duplicate", "cancelled"].includes(q.status)) return null;
  return q.reply_by === "local" ? "Old reply" : q.reply_by === null ? "No reply yet" : null; // undefined: an older server does not say
}

const FILE_NAME_SUBJECT = /\.(pdf|docx?|xlsx?|pptx?|txt|msg|eml|png|jpe?g|tiff?|zip)\s*$/i;

/** A leading query number ("TQ-00012 -", "CFC 7:") before a file name: the row shows the number as its own tag. */
const LEADING_NUMBER = /^(?:TQ|CFC|IQ)\s*[-\u2013]?\s*\d+\s*[-\u2013:]?\s*/i;

/** A subject without the query's OWN number, which the row already shows (walk of 22 Dec 2026: rows read "TQ-80 / 10850-...-TQ-00080").
 *  SIMPLE BY DESIGN (review A of #2323, round 3: guessing a project prefix ate words twice): only the exact own-number token goes (its
 *  type, any letter series, any leading zeros: "TQ-00080" for TQ-80; never "TQ-800", "TQ-80A", or TQ-10 for TQ-1), with the ONE
 *  joining hyphen, bracket pair or separator next to it. Nothing before it is ever removed, whatever its case, so a project prefix
 *  stays ("90000-ABC-TQ-00080" shows "90000-ABC"). When no letter or digit would be left, the subject is kept whole. Stored text is
 *  not changed. */
export function withoutOwnNumber(subject: string, tag: string | null): string {
  const m = tag ? /^(TQ|CFC|IQ)(-[A-Z])?-(\d+)$/i.exec(tag) : null;
  if (!m) return subject;
  const n = String(Number(m[3]));
  const series = m[2] ? `[-\\s]?${m[2].slice(1)}` : "";
  const own = new RegExp(`${m[1]}${series}[-\\s]?0*${n}(?![0-9A-Za-z])`, "gi");
  let out = subject;
  for (const hit of [...subject.matchAll(own)].reverse()) {
    let start = hit.index!;
    let end = start + hit[0].length;
    const prev = subject[start - 1] ?? "";
    if (/[0-9A-Za-z]/.test(prev)) continue; // inside another word or number ("XTQ-80")
    let join = " ";
    if (/[([]/.test(prev) && /[)\]]/.test(subject[end] ?? "")) { start -= 1; end += 1; } // "(TQ-80)"
    else if (prev === "-" && subject[end] === "-") { end += 1; join = ""; } // between two parts: one hyphen stays ("Pump-TQ-80-Rev2" -> "Pump-Rev2")
    else if (prev === "-") start -= 1; // the one joining hyphen ("Seal-gas-TQ-80" -> "Seal-gas")
    else {
      const after = /^\s*[-–:](?=\s|$)/.exec(subject.slice(end)); // the one separator after ("TQ-80 - subject", "TQ-80: subject")
      if (after) end += after[0].length;
    }
    out = `${out.slice(0, start)}${join}${out.slice(end)}`;
  }
  out = out.replace(/\s+/g, " ").replace(/\s+([.,;:!?)\]])/g, "$1").trim();
  // never empty (rows must not be empty, owner 7 Dec 2026), whatever the case of the letters
  return /[0-9A-Za-z]/.test(out) ? out : subject;
}

/** What a list row shows as the query's subject: its own subject; a subject that is only a file name ("TQ-000NN - Hot_Oil_Pump_Rev2.pdf")
 *  shows the file name's WORDS (no number, no extension, separators as spaces), because for most imported queries it is the only
 *  description held (owner, 7 Dec 2026: rows must not be empty). "" when nothing is left: the row then shows the query number alone, or
 *  "No subject" with no number. Stored text is not changed. */
export function listSubject(q: { subject: string; title_short?: string | null; ref_type?: string | null; ref_number?: string | null; ref_display?: string | null; about?: string | null }): string {
  if (q.about) return q.about;
  const raw = (q.title_short ?? q.subject ?? "").trim();
  let words = FILE_NAME_SUBJECT.test(raw)
    ? raw.replace(FILE_NAME_SUBJECT, "").replace(LEADING_NUMBER, "").replace(/[_]+/g, " ").replace(/\s+/g, " ").trim()
    : raw;
  words = withoutOwnNumber(words, queryTag(q));
  words = slugWords(words);
  if (!words || !/[A-Za-z]{2,}/.test(words)) return queryTag(q) ? "" : "No subject";
  return words;
}

/** One status chip per row, in four plain words (and the closed ones), with its tone. */
export type ChipTone = "neutral" | "wait" | "done" | "problem";
export function statusChip(status: string, waitingOnPerson?: boolean | null): { words: string; tone: ChipTone } {
  if (needsPerson(status, waitingOnPerson)) return { words: NEEDS_PERSON, tone: "wait" };
  if (status === "awaiting_review") return { words: "Waiting for approval", tone: "wait" };
  if (status === "send_pending") return { words: "Approved", tone: "done" }; // approved and being sent: not yet "Sent"
  if (["approved", "sent", "awaiting_confirmation"].includes(status)) return { words: status === "approved" ? "Approved" : "Sent", tone: "done" };
  if (["resolved", "duplicate", "cancelled"].includes(status)) return { words: status === "resolved" ? "Closed" : status === "duplicate" ? "Duplicate" : "Cancelled", tone: "neutral" };
  if (status === "failed") return { words: "Stopped by an error", tone: "problem" };
  return { words: "In progress", tone: "neutral" };
}

/** A TQ, CFC or IQ number in a subject, in any form ("CFC-00007", "TQ 12", "IQ-A-3"). */
const SHORT_NUMBER = /\b(?:TQ|CFC|IQ(?:-[A-Za-z])?)\s*[-\u2013]?\s*\d+/i;

/** A source passage that starts with its page's header (a document number, "Page 7 of 84 Rev 06"): the header and the rest, so the page can
 *  show the header apart from the quote. Every word is kept, in order; null when the passage has no such header. */
export function pageHeaderSplit(text: string): { header: string; body: string } | null {
  const m = /^(.{0,120}?\bPage\s+\d+\s+of\s+\d+(?:\s+Rev(?:ision)?\.?\s*[A-Za-z0-9]{1,4})?)\s+(\S[\s\S]*)$/.exec(text ?? "");
  if (!m || m[1].split(/\s+/).length > 16) return null;
  return { header: m[1].trim(), body: m[2] };
}

/** The short amber chips of a row; the full sentence goes on hover (and inside the query). */
export function problemChips(q: { needs_person?: number | null; ref_type?: string | null; contractor_name?: string | null; contractor_code?: string | null; subject?: string | null }): Array<{ words: string; why: string }> {
  const out: Array<{ words: string; why: string }> = [];
  // a number IS in the subject but not in the full form: say that, never "no number" under a number the page shows (A's walk, 27 Nov 2026)
  if (q.needs_person || !q.ref_type) out.push(SHORT_NUMBER.test(q.subject ?? "")
    ? { words: "Query number not confirmed", why: "The subject has a number, but not a full TQ, CFC or IQ number. Check which query this is." }
    : { words: "No query number", why: "Check which query this is. The subject has no full TQ, CFC or IQ number." });
  // the code printed in the reference number, when there is one, is named (never a guessed contractor; lead-4, 26 Nov 2026)
  if (!q.contractor_name) out.push({ words: "No contractor", why: q.contractor_code
    ? `Under More, “Rules for who it goes to”, say which contractor the code ${q.contractor_code} is. Every query with this code then gets it.`
    : "Under More, “Rules for who it goes to”, add this contractor's code once. Every query with this code then gets it." });
  return out;
}

/** "4 min ago", "3 h ago", "on 25 Nov"; null when never checked. */
export function agoWords(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  const min = Math.max(0, Math.round((now - t) / 60000));
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  if (min < 24 * 60) return `${Math.round(min / 60)} h ago`;
  return `on ${new Date(t).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`;
}

/** A connected mailbox whose last check is older than this is shown as a problem: the poller checks every minute, every 15 at most. */
export const MAILBOX_STALE_MS = 2 * 60 * 60 * 1000;

/** The mailbox in one small chip: connected (with when it was last checked), importing, waiting for a label, not connected, or a problem. */
export function mailboxChip(
  mailboxes: Array<{ connection_state: string; last_checked_at?: string | null; import_job?: { state: string; kind: string; done: number; total: number; error?: string | null } | null }>,
  canManage: boolean, now = Date.now(),
): { words: string; tone: "ok" | "wait" | "problem" } | null {
  if (mailboxes.some((m) => m.connection_state === "error" || m.connection_state === "revoked")) return { words: "Mailbox problem", tone: "problem" };
  const active = mailboxes.find((m) => m.connection_state === "active");
  if (active) {
    const job = active.import_job;
    if (job && (job.state === "failed" || (job.state === "queued" && job.error))) return { words: "Mailbox problem", tone: "problem" };
    if (job && job.state === "running" && job.kind === "import") return { words: `Mailbox: importing, ${job.done} of ${job.total} read`, tone: "wait" };
    const ago = agoWords(active.last_checked_at, now);
    // The mailbox is checked every few minutes (every 15 at most while Google fails): a last check this old means the checks are
    // failing, so the chip says so instead of "connected" (walk of 6 Dec 2026: "checked on 3 Dec" read as fine for three days).
    const checkedAt = active.last_checked_at ? Date.parse(active.last_checked_at) : NaN;
    if (ago && !Number.isNaN(checkedAt) && now - checkedAt > MAILBOX_STALE_MS) return { words: `Mailbox problem · last checked ${ago}`, tone: "problem" };
    return { words: ago ? `Mailbox connected · checked ${ago}` : "Mailbox connected · not checked yet", tone: "ok" };
  }
  if (mailboxes.length) return { words: "Mailbox needs a label", tone: "wait" };
  return canManage ? { words: "No mailbox connected", tone: "wait" } : null;
}

/** The count line, which is also a filter: only the states that exist right now, each with its number. */
export type QuickView = "waiting" | "needs" | "progress" | "person" | "approved" | "sent" | "closed" | "stopped";
/** Each bucket holds exactly the rows whose status chip says its word (review of #1938: "2 approved" must never show a row chipped "Sent"). */
const BUCKET_WORDS: Record<Exclude<QuickView, "person">, string[]> = {
  waiting: ["Waiting for approval"], needs: [NEEDS_PERSON], progress: ["In progress"], approved: ["Approved"], sent: ["Sent"], closed: ["Closed", "Duplicate", "Cancelled"],
  stopped: ["Stopped by an error"],
};
/** Whether a count-line part is the bucket of the rows whose chip says `chipWords` ("7 need a person" is the bucket of "Needs a person"). */
export function partSays(view: QuickView, chipWords: string): boolean {
  return view !== "person" && BUCKET_WORDS[view].includes(chipWords);
}
export function quickMatch(view: QuickView, q: { status: string; needs_person?: number | null; ref_type?: string | null; waiting_on_person?: boolean | null }): boolean {
  if (view === "person") return Boolean(q.needs_person) || !q.ref_type;
  return BUCKET_WORDS[view].includes(statusChip(q.status, q.waiting_on_person).words);
}
/** The count line (owner's live walk, 27 Nov 2026: "34 queries: 16 waiting, 18 in progress, 1 needs a person" made 35). `parts` are the
 *  status buckets: every query is in exactly one, so they always add up to the total. `ofThem` is the queries among those that need a
 *  person (a problem, not a status): said apart, as "N of them", so it is never added to the status counts. */
export function countLine(items: Array<{ status: string; needs_person?: number | null; ref_type?: string | null; waiting_on_person?: boolean | null }>): {
  total: number; parts: Array<{ view: QuickView; n: number; words: string }>; ofThem: { view: QuickView; n: number; words: string } | null;
} {
  const n = (v: QuickView) => items.filter((q) => quickMatch(v, q)).length;
  const parts: Array<{ view: QuickView; n: number; words: string }> = [
    { view: "waiting", n: n("waiting"), words: "waiting for approval" },
    { view: "needs", n: n("needs"), words: n("needs") === 1 ? "needs a person" : "need a person" },
    { view: "progress", n: n("progress"), words: "in progress" },
    { view: "approved", n: n("approved"), words: "approved" },
    { view: "sent", n: n("sent"), words: "sent" },
    { view: "closed", n: n("closed"), words: "closed" },
    { view: "stopped", n: n("stopped"), words: "stopped by an error" },
  ];
  const person = n("person");
  return { total: items.length, parts: parts.filter((p) => p.n > 0), ofThem: person ? { view: "person", n: person, words: person === 1 ? "needs a query number" : "need a query number" } : null };
  // the owner's words (written order, 27 Nov 2026 10:59): these are the queries whose subject has no full TQ, CFC or IQ number; the line
  // is the one place it is said, and clicking it lists exactly them (the rows no longer carry a "No query number" chip)
}

/** A passage's match in plain words (owner's live walk, 27 Nov 2026 01:15: "8 of 22 key words" reads as machine talk); the counts stay
 *  one hover away, so nothing is hidden. Null when the passage carries no count. */
export function matchWords(e: { match_count?: number | null; match_terms?: number | null; match_ok?: number | null }): { words: string; counts: string } | null {
  if (!e.match_terms) return null;
  const counts = `${e.match_count ?? 0} of ${e.match_terms} of the question's key words`;
  const ok = e.match_ok ?? ((e.match_count ?? 0) * 2 >= e.match_terms ? 1 : 0);
  return { words: ok ? "Many words in common with the question" : "Few words in common with the question", counts };
}

/** While the sources or the reply are being prepared again, the reply on screen is the OLD one (owner's live walk, 27 Nov 2026 01:15);
 *  unless the server says the reply stays (a search for a query no longer being drafted writes no reply). */
export function replyBeingRewritten(ready: { evidence?: string; draft?: string; reply_stays?: boolean | null } | null | undefined): boolean {
  return !ready?.reply_stays && (ready?.evidence === "refreshing" || ready?.draft === "refreshing");
}

/** The sources grouped under the request they were found for (builder A's per-item search, 27 Nov 2026: `item_no`, 1-based into
 *  `ready.items`; null = found for the whole request). No items, or no source carries a number: one group with no heading, as before.
 *  A request with no source keeps its heading and says so; a number past the list joins "For the whole request". */
export interface SourceGroup<T> { title: string | null; rows: T[] }
export function groupByItem<T extends { item_no?: number | null }>(rows: T[], items: string[] | null | undefined): SourceGroup<T>[] {
  const list = items ?? [];
  if (!list.length || !rows.some((r) => typeof r.item_no === "number")) return [{ title: null, rows }];
  const groups: SourceGroup<T>[] = list.map((item, i) => ({ title: `${i + 1}. ${item}`, rows: rows.filter((r) => r.item_no === i + 1) }));
  const whole = rows.filter((r) => typeof r.item_no !== "number" || r.item_no < 1 || r.item_no > list.length);
  if (whole.length) groups.push({ title: "For the whole request", rows: whole });
  return groups;
}

// ---------------------------------------------------------------------- what is current, said honestly (WP007)

export interface DraftRow { id: string; answer: string; is_current?: boolean; replaced_by_newer?: boolean; for_earlier_wording?: boolean | null }

/** Only the newest draft is the current reply. Every older one is "earlier", with its plain label. */
export function splitDrafts<T extends DraftRow>(drafts: T[] | null | undefined): { current: T | null; earlier: Array<{ draft: T; label: string }> } {
  const all = drafts ?? [];
  if (!all.length) return { current: null, earlier: [] };
  const current = all[all.length - 1];
  const earlier = all.slice(0, -1).map((draft) => ({ draft, label: draft.for_earlier_wording ? "Written for an earlier wording of the question" : "Replaced by a newer reply" }));
  return { current, earlier: earlier.reverse() }; // the newest of the older ones first
}

/** "N of M request items have a kept source", only from the counts the server read from the stored sources; null when it counted none. */
export function itemSourcesLine(counts: { items: number; with_kept_source: number; with_found_source: number } | null | undefined): string | null {
  if (!counts || counts.items < 2) return null;
  const more = counts.with_found_source - counts.with_kept_source;
  const found = more > 0 ? `; ${more} more ha${more === 1 ? "s" : "ve"} a source found but not kept yet` : "";
  return `${counts.with_kept_source} of ${counts.items} request items have a kept source among the sources the search linked to each item${found} (sources added by hand are not counted here).`;
}

/** One plain sentence when the status says more than the saved reply supports (never the other way round); null when they agree. */
export function statusNote(q: { status: string; resolution_reason?: string | null; drafts?: Array<{ for_earlier_wording?: boolean | null }> | null; ready?: { draft_fresh?: boolean | null; draft_old?: boolean | null } | null }): string | null {
  const drafts = q.drafts ?? [];
  // an e-mail whose forms each have their own query now (`technical_query_files`)
  if (q.status === "resolved" && /^(This e-mail|The form this e-mail) brought/.test(q.resolution_reason ?? "")) return `${q.resolution_reason}${drafts.length ? " Do not use the reply below: it was written for the whole e-mail." : ""}`;
  const waiting = ["awaiting_review", "approved", "send_pending", "sent", "awaiting_confirmation"].includes(q.status);
  if (waiting && !drafts.length) return "The status says a reply is waiting, but no reply is saved on this query.";
  if (q.status === "awaiting_review" && drafts.length && drafts[drafts.length - 1].for_earlier_wording === true) return "The reply waiting for approval was written for an earlier wording of the question.";
  if (q.status === "awaiting_review" && q.ready?.draft_old) return "The reply waiting for approval is an older one that has not been written again.";
  return null;
}

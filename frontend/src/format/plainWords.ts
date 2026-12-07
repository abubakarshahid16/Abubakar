/**
 * Small shared helpers that turn stored text into what a manager reads (owner order "world-class user experience", 7 Dec 2026).
 * Nothing here changes stored data: it only changes what is drawn.
 */

/** A subject cleaned for reading: underscores become spaces, runs of spaces become one, ends trimmed. "" when empty. */
export function cleanSubject(raw: string | null | undefined): string {
  if (!raw) return "";
  return raw.replace(/_+/g, " ").replace(/\s+/g, " ").trim();
}

/** Letters a mirrored or upside-down scan produces (the same set the server's text-quality check uses). */
const MIRROR_GLYPHS = /[ɘɒƨɿʁƐƎᴎɈƖʜɟƚɔ]/g;
const WORD = /[A-Za-z]{2,}/g;
const ACRONYM = /^[A-Z]{2,6}[a-z]?$/;
const VOWEL = /[aeiouyAEIOUY]/;
const CONSONANT_RUN = /[b-df-hj-np-tv-xzB-DF-HJ-NP-TV-XZ]{5,}/;

/**
 * True when a line of text cannot be read as words: mirror letters, mostly foreign letters, mostly symbols, or words that
 * are noise. It follows the server's text-quality check (`requirement_quality.text_quality`), without its word list.
 * A short line with few words is judged by its characters only, so a plain title is never called unreadable.
 */
export function looksUnreadable(text: string | null | undefined): boolean {
  if (!text || !text.trim()) return false;
  if ((text.match(MIRROR_GLYPHS) ?? []).length >= 2) return true;
  const letters = [...text].filter((c) => /\p{L}/u.test(c));
  if (letters.length >= 8) {
    const foreign = letters.filter((c) => !/\p{Script=Latin}|\p{Script=Greek}/u.test(c)).length;
    if (foreign / letters.length > 0.3) return true;
  }
  const visible = [...text].filter((c) => !/\s/.test(c));
  if (visible.length >= 12) {
    const symbols = visible.filter((c) => !/[\p{L}\p{N}]/u.test(c) && !".,;:()-%/'\"°±<>=≤≥[]".includes(c)).length;
    if (symbols / visible.length > 0.3) return true;
  }
  // a title of abbreviations with numbers ("Rv 3 Pg 5 Tbl 7 Sch 80 Wldng") reads as a list of codes: short label, then its number, again
  const tokens = text.trim().split(/\s+/);
  const labelled = tokens.filter((t, i) => /^[A-Za-z]{1,6}$/.test(t) && /^[\dA-Za-z.\-/]*\d[\dA-Za-z.\-/]*$/.test(tokens[i + 1] ?? "")).length;
  if (labelled >= 2) return false;
  const words = (text.match(WORD) ?? []).filter((w) => !ACRONYM.test(w));
  if (words.length < 4) return false;
  const wordlike = words.filter((w) => VOWEL.test(w) && !CONSONANT_RUN.test(w)).length;
  return wordlike / words.length < 0.5;
}

export const SUBJECT_UNREADABLE = "Subject unreadable";

/** What to draw for a subject: its cleaned words, or `unreadable` when the scan text cannot be read as words. */
export function subjectView(raw: string | null | undefined): { text: string; unreadable: boolean } {
  const text = cleanSubject(raw);
  if (!text) return { text: "", unreadable: false };
  return looksUnreadable(text) ? { text: SUBJECT_UNREADABLE, unreadable: true } : { text, unreadable: false };
}

/** A title cut at a word boundary with a visible "…", never mid-word; short titles are returned whole. */
export function shortTitle(title: string | null | undefined, max = 44): string {
  const t = cleanSubject(title);
  if (t.length <= max) return t;
  const cut = t.slice(0, max);
  const at = cut.lastIndexOf(" ");
  return `${(at >= max * 0.5 ? cut.slice(0, at) : cut).replace(/[\s,;:.\-–]+$/, "")}…`;
}

const RESERVED_TEST_HOST = /(^|\.)(example\.(com|org|net)|test|invalid|localhost)$/i;
// A record is a test only when its name IS a test marker: "test", "Test user", "e2e", "demo 2", "[test] ..."; never when it merely starts
// with such a word ("Test Procedure for valves", "Testing of pumps", "Demo plant layout", "Dummy load calc", "Tester Ali").
const TEST_LABEL = /^\s*[[(]?\s*(test(ing)?|e2e|demo|dummy)(\s+(user|account|record|file|document))?\s*\d*\s*[\])]?\s*$|^\s*[[(]\s*test\s*[\])]|[[(]\s*test\s*[\])]/i;
const TRIVIAL_CHAT = /^\s*(hi+|hello|hey|test(ing)?|asdf+|ok(ay)?|\.+|\?+)\s*[.!?]*\s*$/i;

/**
 * Whether a record is test data, by what it is and never by one fixed name: an e-mail on a reserved test domain (RFC 2606),
 * or a name or title that is itself marked "test" ("Test user", "[test] ...", "e2e ..."), or (for a chat) a title that is
 * only a greeting or a test word. Normal views hide such records; an admin can show them with a filter.
 */
export function isTestRecord(rec: { email?: string | null; name?: string | null; title?: string | null; isChat?: boolean }): boolean {
  const host = (rec.email ?? "").split("@")[1] ?? "";
  if (host && RESERVED_TEST_HOST.test(host)) return true;
  if (rec.name && TEST_LABEL.test(rec.name)) return true;
  // a chat is titled by its first question, so "Test pressure for ..." is a real chat: only a bracketed tag or a bare greeting marks one
  if (rec.isChat && rec.title) return /[[(]\s*test\s*[\])]/i.test(rec.title) || TRIVIAL_CHAT.test(rec.title);
  if (rec.title && TEST_LABEL.test(rec.title)) return true;
  return false;
}

/**
 * A chat list for reading: test chats left out, the same chat title shown once (the newest), each title short. The list keeps its
 * order (newest first, as the server sends it). `keepId`: a chat the reader has open stays, whatever its title.
 */
export function tidyChats<T extends { id: string; title: string }>(list: readonly T[], opts: { max?: number; keepId?: string | null } = {}): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const c of list) {
    const key = cleanSubject(c.title).toLowerCase();
    if (c.id !== opts.keepId && (isTestRecord({ title: c.title, isChat: true }) || seen.has(key))) continue;
    seen.add(key);
    out.push(c);
    if (opts.max && out.length >= opts.max) break;
  }
  return out;
}

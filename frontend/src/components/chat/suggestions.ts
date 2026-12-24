/**
 * The chat's suggested questions: made from the reader's OWN recent documents and reviews (the same lists the Documents and Review
 * pages show, so only what the reader may open). Only when the reader has none does the chat offer the general examples.
 */
import { cleanSubject, isTestRecord, looksUnreadable, shortTitle } from "../../format/plainWords";

/** `show`: the words on the card, where they are shorter than what is asked (the question keeps the number, which finds the one paper meant). */
export interface Suggestion { ask: string; kind: string; show?: string }

export const GENERAL_STARTERS: readonly Suggestion[] = [
  { ask: "Does my latest submittal meet the standards it references?", kind: "Submittal check" },
  { ask: "Which standards apply to this datasheet?", kind: "Standards check" },
  { ask: "Summarise the hydrotest requirements in plain English", kind: "Understand a standard" },
  { ask: "What is the difference between barg and bara?", kind: "General question" },
];

/** Questions the app answers from its own records of the technical queries, by code (`chat_queries.py`). */
export const QUERY_STARTERS: readonly Suggestion[] = [
  { ask: "Which contractor questions are late?", kind: "Contractor questions" },
  { ask: "Which replies must an engineer check?", kind: "Contractor questions" },
  { ask: "What came in this week?", kind: "Contractor questions" },
];
/** The questions offered: the three about the contractor's questions first, where the app has them, and four in all. */
export const withQueries = (found: readonly Suggestion[], on: boolean): readonly Suggestion[] =>
  on && found.length > 0 ? [...QUERY_STARTERS, ...found].slice(0, 4) : found;

const bare = (name: string) => cleanSubject(name.replace(/\.(pdf|docx?|xlsx?)$/i, ""));
/** "90000-ABC-DEF-00012 Fire water pump": the number in front is for a file, not for a question. A name that is only a number stays. */
const withoutNumber = (n: string) => n.replace(/^(?=\S*\d)[A-Z0-9]+(?:[-_.][A-Z0-9]+){2,}[\s_:-]+(?=.*\p{L}{4})/u, "");
const usable = (name: string | null | undefined): string => {
  if (!name) return "";
  const n = bare(name);
  // a name that is only a document number or codes says nothing to the reader
  const words = n.split(/\s+/).filter((w) => !/\d/.test(w)).join(" ");
  return n && /\p{L}{4,}/u.test(words) && !looksUnreadable(n) && !isTestRecord({ name: n, title: n }) ? shortTitle(n, 48) : "";
};

const fold = (name: string) => name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
/** Two words one letter apart (a typo): both only letters, at least 5 long, not a plural ("pump" / "pumps"). */
function typoOf(a: string, b: string): boolean {
  if (!/^\p{L}{5,}$/u.test(a) || !/^\p{L}{5,}$/u.test(b) || Math.abs(a.length - b.length) > 1) return false;
  const [short, long] = a.length <= b.length ? [a, b] : [b, a];
  if (long === `${short}s`) return false;
  let i = 0;
  while (i < short.length && short[i] === long[i]) i++;
  return short.length === long.length ? short.slice(i + 1) === long.slice(i + 1) : short.slice(i) === long.slice(i + 1);
}
/** The same title once case, spacing and punctuation are folded away; or the same but for one typo inside one plain word of 5 or more
 *  letters. A code, a tag, a single letter or a number ("P-101A" / "P-101B", "Pump A" / "Pump B", "1A" / "1B") is a different paper. */
export function sameTitle(a: string, b: string): boolean {
  if (fold(a) === fold(b)) return true;
  const words = (t: string) => t.toLowerCase().replace(/_/g, " ").trim().split(/\s+/);
  const x = words(a), y = words(b);
  if (x.length !== y.length) return false;
  const diff = x.map((w, i) => [w, y[i]] as const).filter(([p, q]) => p !== q);
  return diff.length === 1 && typoOf(diff[0][0], diff[0][1]);
}
export function buildSuggestions(input: {
  documents?: readonly { filename: string; status?: string }[];
  reviews?: readonly { submittal_filename?: string | null; status?: string }[];
}): Suggestion[] {
  const out: Suggestion[] = [];
  const seen: { name: string; kind: string }[] = [];
  const add = (name: string, ask: string, kind: string) => {
    if (!name || seen.some((s) => s.kind === kind && sameTitle(s.name, name))) return;
    seen.push({ name, kind });
    const show = ask.replace(name, withoutNumber(name));
    out.push(show === ask ? { ask, kind } : { ask, kind, show });
  };
  for (const r of input.reviews ?? []) {
    if (r.status && r.status !== "completed") continue;
    const n = usable(r.submittal_filename);
    if (n) add(n, `What did the review find in ${n}?`, "Your recent review");
    if (out.length >= 2) break;
  }
  for (const d of input.documents ?? []) {
    if (d.status && d.status !== "ready" && d.status !== "partially_searchable") continue;
    const n = usable(d.filename);
    if (n) add(n, `Summarise ${n} in plain English`, "Your recent document");
    if (out.length >= 4) break;
  }
  return out.length ? out : [...GENERAL_STARTERS];
}

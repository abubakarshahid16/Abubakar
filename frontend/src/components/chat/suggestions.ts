/**
 * The chat's suggested questions: made from the reader's OWN recent documents and reviews (the same lists the Documents and Review
 * pages show, so only what the reader may open). Only when the reader has none does the chat offer the general examples.
 */
import { cleanSubject, isTestRecord, looksUnreadable, shortTitle } from "../../format/plainWords";

export interface Suggestion { ask: string; kind: string }

export const GENERAL_STARTERS: readonly Suggestion[] = [
  { ask: "Does my latest submittal meet the standards it references?", kind: "Submittal check" },
  { ask: "Which standards apply to this datasheet?", kind: "Standards check" },
  { ask: "Summarise the hydrotest requirements in plain English", kind: "Understand a standard" },
  { ask: "What is the difference between barg and bara?", kind: "General question" },
];

const bare = (name: string) => cleanSubject(name.replace(/\.(pdf|docx?|xlsx?)$/i, ""));
const usable = (name: string | null | undefined): string => {
  if (!name) return "";
  const n = bare(name);
  return n && !looksUnreadable(n) && !isTestRecord({ name: n, title: n }) ? shortTitle(n, 48) : "";
};

const fold = (name: string) => name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
/** The same title once case, spacing and punctuation are folded away, or one letter apart (a typo): offered once, the newer kept. */
export function sameTitle(a: string, b: string): boolean {
  const x = fold(a), y = fold(b);
  if (x === y) return true;
  if (Math.abs(x.length - y.length) > 1 || Math.min(x.length, y.length) < 4) return false;
  const [short, long] = x.length <= y.length ? [x, y] : [y, x];
  let i = 0;
  while (i < short.length && short[i] === long[i]) i++;
  // a revision letter or number at the end ("... A" / "... B", "2" / "3") is a different paper, not a typo
  if (i >= short.length - 1 && short.length === long.length) return false;
  if (/\d/.test(short[i] ?? "") || /\d/.test(long[i] ?? "")) return false;
  return short.length === long.length ? short.slice(i + 1) === long.slice(i + 1) : short.slice(i) === long.slice(i + 1);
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
    out.push({ ask, kind });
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

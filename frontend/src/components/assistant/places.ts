/** "Open the TQ and CFC feature": which page of the app is meant, however it is typed or heard. No request and no AI, and only ever an opening
 *  (owner, 25 Dec 2026: "if I say open the application TQ and CFC feature, will it open or not?"). */
import { LETTERS } from "../../routing";

export interface Place { name: string; address: string; /** opens for an administrator only */ admin?: true }

const QUERIES: Place = { name: "Technical Queries and CFCs", address: "/technicalQueries" };
const DOCUMENTS: Place = { name: "Documents", address: "/documents" };
const STANDARDS: Place = { name: "Standards Library", address: "/standards" };

/** Each page and the ways people name it, without the small words (`SMALL`). A name two pages share is asked back, never guessed. */
const NAMED: readonly [Place, readonly string[]][] = [
  [{ name: "Dashboard", address: "/dashboard" }, ["dashboard", "home"]],
  [{ name: "AI Submittal Review", address: "/review" }, ["review", "reviews", "submittal review", "submittal reviews", "ai submittal review", "submittals"]],
  [DOCUMENTS, ["document", "documents", "document library", "library", "papers"]],
  [STANDARDS, ["standard", "standards", "standards library", "library", "rule book", "rule books", "rulebooks"]],
  [{ name: "Analysis Hub", address: "/analysis" }, ["analysis", "analysis hub", "hub"]],
  [{ name: "Chat", address: "/chat" }, ["chat"]],
  [{ name: "CRS & Reports", address: "/reports" }, ["report", "reports", "crs", "crs reports", "comment sheets"]],
  [{ name: "Deliverables", address: "/deliverables" }, ["deliverable", "deliverables"]],
  [{ name: "Files being read", address: "/ingestion" }, ["files being read"]],
  [QUERIES, ["tq", "cfc", "tqs", "cfcs", "queries", "tq cfc", "cfc tq", "tqs cfcs", "cfcs tqs", "tq cfcs", "tqs cfc", "technical query", "technical queries", "technical queries cfc", "technical queries cfcs", "technical query cfc", "contractor questions"]],
  [{ name: "Letters", address: `/technicalQueries${LETTERS}` }, ["letter", "letters", "correspondence"]],
  [{ name: "Administration", address: "/admin", admin: true }, ["administration", "admin"]],
];

const SMALL = ["the", "th", "teh", "my", "our", "your", "a", "of", "in", "for", "me", "to", "please", "now", "app", "application", "system", "feature", "features", "section", "page", "pages", "screen", "menu", "tab", "module", "part"];
const VERB = ["open", "opn", "launch", "goto"];
const BEFORE = /^\W*(?:(?:please|pls|plz|can you|could you|i want to|i want you to|just|kindly|hey|hi)\s+)*/;
/** One question of ours, by its number: "TQ-30", "cfc 7". */
const ONE = /^(?:the\s+)?(tq|cfc)[\s-]*0*(\d{1,5})[\s.!?]*$/;

/** Letters to add, drop, change or swap with a neighbour to come from one word to the other. */
function slips(a: string, b: string): number {
  let before: number[] = [], last = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    for (let j = 1; j <= b.length; j++) {
      row[j] = Math.min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) row[j] = Math.min(row[j], before[j - 2] + 1);
    }
    before = last; last = row;
  }
  return last[b.length];
}

/** How far a typed word is from a known one; null: it is another word. A short word forgives only two swapped letters, a long one two slips. */
function far(typed: string, known: string): number | null {
  if (typed === known) return 0;
  if (typed === "latter") return null;
  if (known.length < 4 || typed.length < 4) return null;
  if (known.length < 5) return slips(typed, known) === 1 && [...typed].sort().join() === [...known].sort().join() ? 1 : null;
  const n = slips(typed, known);
  return typed[0] === known[0] && n <= (known.length >= 8 ? 2 : 1) ? n : null;
}

const isOne = (word: string, known: readonly string[]) => known.some((k) => far(word, k) !== null);
/** A small word is left out; a slip is forgiven in the long ones only ("pager" is no "page"). */
const isSmall = (word: string) => SMALL.includes(word) || isOne(word, SMALL.filter((k) => k.length > 5 || [...k].sort().join() === [...word].sort().join()));

/** What the person wants opened, in lower case and without "open"; null: they ask for no opening. */
function wanted(text: string): string | null {
  const said = text.toLowerCase().replace(/\bt\.?\s?q\b\.?/g, "tq").replace(/\bc\.?\s?f\.?\s?c\b\.?/g, "cfc").replace(BEFORE, "");
  const going = /^(?:go\s+to|take\s+me\s+to|bring\s+me\s+to)\s+(.+)$/.exec(said);
  if (going) return going[1];
  const [, verb, rest] = /^(\S+)\s+(.+)$/.exec(said) ?? [];
  return verb && isOne(verb, VERB) ? rest : null;
}

/** "tqs", "queries" alone: the ones still open, a list, and no page. */
const STILL_OPEN = /^(?:the\s+)?(?:tqs|cfcs|queries)[\s.!?]*$/;

function named(words: string[]): Place[] {
  let best = Infinity, places: Place[] = [];
  for (const [place, names] of NAMED) {
    for (const name of names) {
      const known = name.split(" ");
      if (known.length !== words.length) continue;
      const each = known.map((k, i) => far(words[i], k));
      if (each.includes(null)) continue;
      const n = each.reduce<number>((sum, x) => sum + (x ?? 0), 0);
      if (n < best) { best = n; places = []; }
      if (n === best && !places.includes(place)) places.push(place);
    }
  }
  return places;
}

/** The page or pages meant: one opens; several are shown as links; none: the words are a question like any other. */
export function placesMeant(text: string, technicalQueries = true): Place[] {
  const what = wanted(text);
  if (what === null || STILL_OPEN.test(what)) return [];
  const parts = what.replace(/[&+,/]/g, " and ").split(/\s+(?:and|or)\s+/).map((part) => part.replace(/[^a-z0-9\s-]/g, "").split(/[\s-]+/).filter((w) => w && !isSmall(w)));
  const whole = named(parts.flat());
  const each = parts.filter((p) => p.length > 0).map(named);
  const found = whole.length > 0 ? whole : each.every((p) => p.length > 0) ? [...new Set(each.flat())] : [];
  return technicalQueries ? found : found.filter((p) => !p.address.startsWith("/technicalQueries"));
}

/** "oepn tq 30", "show me CFC-7": the one question meant, written as the records know it; null: anything else. */
export function queryMeant(text: string): string | null {
  const said = ONE.exec(wanted(text) ?? /^(?:show\s+me|show|see)\s+(.+)$/.exec(text.toLowerCase().replace(BEFORE, ""))?.[1] ?? "");
  return said && `${said[1].toUpperCase()}-${said[2]}`;
}

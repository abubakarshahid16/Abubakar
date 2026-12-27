/**
 * Pure helpers for the Standards Library list: the name a person reads, the family a book belongs to, the search, the groups.
 * Nothing here is invented: a name comes from the stored number or title, then the file name; a family is read from the
 * words of those same strings and is "Other" when none matches. Counts are always counts of the rows given.
 */
import type { StandardSearch, StandardSummary } from "../types/api";

/** The families in the page's order: the company's own first, then the authorities', then the public ones. `about` says what a code stands
 *  for where the code alone says nothing to a manager. A family with more than one code, or none, is known by its words. */
const FAMILY_LIST = [
  { family: "SAES", about: "engineering standards" }, { family: "SAMSS", about: "materials specifications" },
  { family: "SAEP", about: "engineering procedures" }, { family: "SAIP", about: "inspection procedures" },
  { family: "KJO", about: "" }, { family: "TMD", about: "" }, { family: "CBD", about: "" }, { family: "Marine instructions", about: "", words: "marine[ _-]+instructions?" },
  { family: "HCIS", about: "safety and security directives", words: "hcis|saf[ _-]*\\d{2}|sec[-_]\\d{2}" },
  { family: "Environmental regulations", about: "", words: "executive[ _-]+regulations?|kepa|ncec" },
  { family: "API", about: "oil and gas equipment" }, { family: "ASME", about: "pressure vessels and piping" }, { family: "ASTM", about: "materials and their tests" }, { family: "ISO", about: "international standards" }, { family: "NACE", about: "corrosion" },
  { family: "AWS", about: "welding" }, { family: "IEC", about: "electrical equipment" }, { family: "IEEE", about: "electrical systems" }, { family: "NFPA", about: "fire safety" },
] as const;
/** Papers that come with the standards in their thousands and are no text to read: they stand after every standard. */
const SET_LIST = [
  { family: "Standard drawings", about: "how a detail is built" },
  { family: "Inspection and submittal forms", about: "what to inspect, or to send in, for one kind of equipment" },
] as const;
export type Family = (typeof FAMILY_LIST)[number]["family"] | (typeof SET_LIST)[number]["family"] | "Other";
const SETS: readonly Family[] = SET_LIST.map((f) => f.family);
export const FAMILIES: readonly Family[] = [...FAMILY_LIST.map((f) => f.family), "Other", ...SETS];
export const familyAbout = (family: Family): string => [...FAMILY_LIST, ...SET_LIST].find((f) => f.family === family)?.about ?? "";

const FAMILY_WORDS: ReadonlyArray<readonly [Family, RegExp]> = FAMILY_LIST.map((f) => [
  f.family, new RegExp(`(^|[^a-z])(${"words" in f ? f.words : f.family})([^a-z]|$)`, "i"),
]);

/** The family whose word stands EARLIEST in one text ("ISO 9001 (see API 610)" is ISO), or null. */
function familyIn(text: string): Family | null {
  let best: { family: Family; at: number } | null = null;
  for (const [family, pattern] of FAMILY_WORDS) {
    const m = pattern.exec(text);
    if (m && (best === null || m.index < best.at)) best = { family, at: m.index };
  }
  return best ? best.family : null;
}

/** The family of a standard: read from its stored NUMBER first, then its title, then its file name. "Other" when none says. */
export function familyOf(s: Pick<StandardSummary, "document_number" | "filename" | "title" | "set_kind">): Family {
  if (s.set_kind) return s.set_kind.endsWith("drawing") ? "Standard drawings" : "Inspection and submittal forms";
  for (const text of [s.document_number, s.title, s.filename]) {
    if (!text) continue;
    const family = familyIn(text);
    if (family) return family;
  }
  return "Other";
}

/** What the row is called: the stored number, else the stored title, else the file name. Never made up. */
export function displayName(s: Pick<StandardSummary, "document_number" | "filename" | "title">): string {
  // a file's name without its extension (H's audit 26: "x.pdf" was a book's title); the row still shows the file's own name under it
  return s.document_number?.trim() || s.title?.trim() || s.filename.replace(/\.(pdf|docx?|xlsx?)$/i, "");
}

/** Rows matching every word of the search, in the name, number, title, file name, family or discipline. */
export function searchStandards(rows: readonly StandardSummary[], query: string): StandardSummary[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...rows];
  return rows.filter((s) => {
    const hay = [
      s.document_number, s.title, s.shown_title, s.filename, familyOf(s), s.discipline_canonical, s.discipline, s.revision,
    ].filter(Boolean).join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** The rows a search finds, best match first: the server's word search (it reads the scope clause too), then what only the words of this
 *  list find (the discipline). Rows with every word win over the server's nearest ones. */
export function foundStandards(rows: readonly StandardSummary[], query: string, answer: StandardSearch | null): StandardSummary[] {
  const here = searchStandards(rows, query);
  if (!answer || query.trim() === "" || ((answer.partial_match || answer.read_as.length > 0) && here.length > 0)) return here;
  const byId = new Map(rows.map((r) => [r.id, r]));
  const there = answer.ids.flatMap((id) => byId.get(id) ?? []);
  const known = new Set(answer.ids);
  return [...there, ...here.filter((r) => !known.has(r.id))];
}

/** What the papers used as standards are, said once so that this page and the Documents page do not seem to disagree (980 here, 897 under
 *  "Standard" there). Nothing when they are all one kind or the server does not say. */
export function kindsLine(rows: readonly StandardSummary[]): string | null {
  const by = new Map<string, number>();
  for (const { kind } of rows) if (kind) by.set(kind, (by.get(kind) ?? 0) + 1);
  if (by.size < 2) return null;
  const parts = [...by].sort((a, b) => b[1] - a[1]).map(([kind, count]) => `${count.toLocaleString("en-US")} ${kind.toLowerCase()}`);
  return `On the Documents page they stand under: ${parts.join(", ")}.`;
}

export interface FamilyGroup { family: Family; rows: StandardSummary[] }

/** How many of these are standards to read, and how many drawings and forms ("1,204 standards, 3,310 drawings and forms"). */
export function setsLine(rows: readonly StandardSummary[]): string | null {
  const sets = rows.filter((r) => r.set_kind).length;
  return sets === 0 ? null : `${(rows.length - sets).toLocaleString("en-US")} standards, ${sets.toLocaleString("en-US")} drawings and forms`;
}

/** Groups in the fixed order of FAMILIES; empty groups are left out; rows sorted by name inside a group. `asGiven`: the rows stand best
 *  match first and stay so, and the family of the best one comes first, before papers of no known family. */
export function groupByFamily(rows: readonly StandardSummary[], asGiven = false): FamilyGroup[] {
  const by = new Map<Family, StandardSummary[]>();
  for (const row of rows) {
    const family = familyOf(row);
    by.set(family, [...(by.get(family) ?? []), row]);
  }
  // papers of no known family, then drawings and forms, come after the standards: a general guide never hides the standard on the subject
  const after = (f: Family) => (SETS.includes(f) ? 2 : f === "Other" ? 1 : 0);
  if (asGiven) return [...by].map(([family, found]) => ({ family, rows: found })).sort((a, b) => after(a.family) - after(b.family));
  return FAMILIES.filter((f) => by.has(f)).map((family) => ({
    family,
    rows: [...(by.get(family) ?? [])].sort((a, b) =>
      displayName(a).localeCompare(displayName(b), undefined, { numeric: true, sensitivity: "base" })),
  }));
}

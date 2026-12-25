/**
 * THE WORDS OF THE DOCUMENTS PAGE'S LISTS (owner, 24 Dec 2026: papers organised "like a document controller" does). Pure: every figure
 * is the server's (`needs` of `/api/register`), and a tile's figure is the number of rows its list holds.
 */
import type { RegisterFlag, RegisterNeed, RegisterNeedId, RegisterPage, RegisterRow, RegisterSort } from "../../api/register";

const n = (value: number) => value.toLocaleString("en-US");

/** What only a person can settle, and what the app reads from the papers by itself: the page never mixes the two (owner, 24 Dec 2026: a
 *  bare "1,074 papers have no revision" says neither what it means nor who mends it). */
export const TO_DECIDE: readonly RegisterNeedId[] = ["role", "same_number"];
export const READ_BY_APP: readonly RegisterNeedId[] = ["kind", "number", "title", "revision", "not_read_yet"];

/** `one`/`many` head the list; `about` says what it means, why it is so and what to do. */
export const NEED_WORDS: Record<RegisterNeedId, { one: string; many: string; of: string; about: string }> = {
  role: {
    one: "paper waits for a person to say what it is for", many: "papers wait for a person to say what they are for", of: "papers with no use chosen",
    about: "An administrator chooses one for each: the contract, a standard, or something to review. It tells the app whether to check other papers against this one, or to check this one.",
  },
  same_number: {
    one: "file uses a number that another file has too", many: "files use a number that another file has too", of: "files that share a document number",
    about: "Open them and compare. Plain copies, linked revisions and editions with a date of their own are not counted here. The app never says which file governs: a person decides.",
  },
  kind: {
    one: "paper whose type is unclear", many: "papers whose type is unclear", of: "papers whose type is unclear",
    about: "The app could not tell yet if these are a datasheet, a procedure, a drawing or something else. Some are still waiting to be read. If the type is plain to see, an administrator can set it on the paper\u2019s record.",
  },
  revision: {
    one: "paper with no revision and no issue date found", many: "papers with no revision and no issue date found", of: "papers with no revision and no issue date found",
    about: "The app looks in the file name, on the first pages and in the contract\u2019s document list. A paper that carries an issue date in place of a revision is not counted here. If the app missed one, an administrator can type it in on the paper\u2019s record. Letters and queries carry none and are left out.",
  },
  number: {
    one: "paper where no document number was found", many: "papers where no document number was found", of: "papers where no document number was found",
    about: "The app looks in the file name and on the first page. If it missed one, an administrator can type it in on the paper\u2019s record.",
  },
  title: {
    one: "paper where no title was found", many: "papers where no title was found", of: "papers where no title was found",
    about: "The app looks on the first pages and in the contract\u2019s document list. The paper can still be opened, and found by its number and file name. If the app missed a title, an administrator can type it in on the paper\u2019s record.",
  },
  not_read_yet: {
    one: "paper that is not read", many: "papers that are not read", of: "papers that are not read",
    about: "These wait for their turn, are being read now, or could not be read. Search and reviews cannot use them yet. A workbook kept on purpose without reading is left out.",
  },
  for_review: {
    one: "paper marked \u201cissued for review\u201d, not sent as a submittal", many: "papers marked \u201cissued for review\u201d, not sent as submittals", of: "papers marked \u201cissued for review\u201d",
    about: "The mark is printed on the paper itself. These papers are kept for reference, so nobody is asked to review them here. If one should be reviewed, an administrator says on its record that the contractor sent it for review.",
  },
};

/** A tile for a person: the figure is what there is to settle. Files are counted by their numbers, as on the Dashboard. */
export function decideTile(x: RegisterNeed): { count: number; what: string; words: string } {
  if (x.id === "same_number") {
    const numbers = x.numbers ?? 0;
    return { count: numbers, what: numbers === 1 ? "document number is used by more than one file" : "document numbers are used by more than one file",
      words: `${n(x.count)} files to compare` };
  }
  const offered = Math.min(x.suggested ?? 0, x.count);
  return { count: x.count, what: x.count === 1 ? NEED_WORDS[x.id].one : NEED_WORDS[x.id].many,
    words: offered === 0 ? "The contract, a standard, or something to review" : offered === x.count ? "The app has a suggestion for each; press yes or choose another" : `The app has a suggestion for ${n(offered)} of them` };
}

const READ_NAME: Partial<Record<RegisterNeedId, string>> = { kind: "Type of paper", number: "Document number", title: "Title", revision: "Revision or issue date", not_read_yet: "Reading of the papers" };
/** What the app read from the papers, said as how far it came, with the rest beside it. */
export function readTile(x: RegisterNeed): { what: string; words: string; rest: string } {
  const done = `${n(x.of - x.count)} of ${n(x.of)}`;
  return { what: READ_NAME[x.id] ?? x.id, words: x.id === "not_read_yet" ? `Finished for ${done}, workbooks left out. The Dashboard names any paper that cannot be searched` : x.id === "kind" ? `Clear for ${done}` : `Found on ${done}`,
    rest: x.count === 0 ? "" : `See the other ${n(x.count)}` };
}

const TYPE_UNCLEAR = "Type unclear";
/** The Type column: a paper that is not read yet says so, never a kind that sounds like an answer. */
export function kindWords(row: RegisterRow, typed: string | null): string {
  if (!row.needs?.includes("kind")) return typed?.replace(" (read from the paper)", "") ?? TYPE_UNCLEAR;
  return row.needs.includes("not_read_yet") ? "Not read yet" : TYPE_UNCLEAR;
}

/** The app saw something (two dates, two numbers) and did not take it: the server's reason says what, and it is never called "not found". */
export function unclear(flag: RegisterFlag | undefined): boolean {
  return Boolean(flag && (flag.seen || (flag.state === "not_read" && flag.why && flag.why !== flag.words && !/^no /i.test(flag.why))));
}

/** Why a value is empty: nobody looked for it yet, or the app looked where such a value stands and saw none. */
export function emptyWords(flag: RegisterFlag | undefined): string {
  if (flag?.state === "waiting") return "Not read yet";
  if (flag?.state === "not_applicable") return "Not used"; // a letter carries no revision
  if (flag?.state === "by_date") return "By its date";
  if (flag?.state === "piece") return "Part of a merged file";
  if (unclear(flag)) return "Not certain";
  return !flag || flag.state === "not_yet" ? "Not looked for yet" : "Not found";
}

const bare = (text: string) => text.toLowerCase().replace(/\.[a-z0-9]{2,5}$/, "").replace(/[^a-z0-9]+/g, "");
/** The words of a file name: without its ending, the number shown beside it and the marks between words. */
function nameWords(name: string, number: string | null): string {
  const stem = name.replace(/\.[A-Za-z0-9]{2,5}$/, "");
  const at = number ? stem.toLowerCase().indexOf(number.toLowerCase()) : -1;
  const rest = at < 0 ? stem : `${stem.slice(0, at)} ${stem.slice(at + number!.length)}`;
  const words = rest.replace(/_+/g, " ").replace(/\s+/g, " ").replace(/^[\s\-.,:]+|[\s\-.,:]+$/g, "");
  return /[A-Za-z]{3}/.test(words) ? words.charAt(0).toUpperCase() + words.slice(1) : name;
}
/** Whether the line `titleLine` shows was taken from the file name: said beside it, so nobody reads it as the paper's own title. */
export const fromFileName = (row: Pick<RegisterRow, "number" | "title" | "name" | "revision" | "needs">) =>
  !row.title && titleLine(row) !== "Not read yet" && titleLine(row) !== "Title not found";

/** What a paper is called: its title, or the words of its file name when they say more than the number and revision shown beside it. */
export function titleLine(row: Pick<RegisterRow, "number" | "title" | "name" | "revision" | "needs">): string {
  if (row.title) return row.title;
  const number = bare(row.number ?? ""), name = bare(row.name), rev = bare(row.revision ?? "");
  const repeats = number !== "" && [number, number + rev, `${number}rev${rev}`, `${number}r${rev}`].includes(name);
  return !repeats ? nameWords(row.name, row.number) : row.needs?.includes("not_read_yet") ? "Not read yet" : "Title not found";
}

/** How a list is best read: files sharing a number stand together; everything else, newest first. */
export interface Order { sort: RegisterSort; direction: "asc" | "desc" }
/** The contract stands in its own order: schedule by schedule, each with its attachments, the newest revision first. */
export const firstSort = (need: RegisterNeedId | null, button?: string): Order =>
  !need && button === "contract" ? { sort: "title", direction: "asc" } : need === "same_number" ? { sort: "number", direction: "asc" } : { sort: "uploaded_at", direction: "desc" };

/** While words are searched: the paper that fits them best stands first. */
export const BEST: Order = { sort: "best", direction: "asc" };

/** The line over the list: exactly which papers it holds ("12 contracts, of the 395 files that share a document number"). */
export function listWords(page: RegisterPage, button: string, need: RegisterNeedId | null, q: string, type?: string): string {
  const kind = type || (page.buttons.find((b) => b.id === button)?.label ?? "");
  const needed = need ? page.needs?.find((x) => x.id === need) : undefined;
  const found = q.trim() ? ` found for \u201c${q.trim()}\u201d` : "";
  const papers = page.total === 1 ? "paper" : "papers";
  if (needed && need) {
    return button === "all" ? `${n(page.total)} ${page.total === 1 ? NEED_WORDS[need].one : NEED_WORDS[need].many}${found}`
      : `${n(page.total)} under ${kind}, of the ${n(needed.count)} ${NEED_WORDS[need].of}${found}`;
  }
  return button === "all" && !type ? `${n(page.total)} ${papers}${found}` : `${n(page.total)} ${papers} under ${kind}${found}`;
}

/** What a search that found no paper with every word says: which word is missing, and from how many of the papers listed. */
export function missingWords(page: RegisterPage): string {
  const missing = page.missing_words ?? [];
  if (missing.length === 0) return "No paper has all of these words. These have all but one.";
  if (missing.length === 1) return `No paper has all of these words. In ${page.total === 1 ? "this one" : "all of these"}, "${missing[0]!.word}" is missing.`;
  return `No paper has all of these words. Missing: ${missing.map((m) => `"${m.word}" in ${n(m.papers)}`).join(", ")}.`;
}

/** The number in the second line; a part of the contract has none of its own, and nobody has to look for it. */
export const numberWords = (row: Pick<RegisterRow, "number" | "part">) => row.number ?? (row.part ? "Part of the contract" : "No number found");

/** A row's standing in one word or two, with the full sentence: what a person recorded first, then what still needs a person. */
export function standing(row: RegisterRow): { word: string; why: string } | null {
  const others = row.same_number?.length ?? 0;
  if (row.state === "superseded") return { word: "Superseded", why: row.state_words ?? "Superseded" };
  if (row.state === "current") return { word: "Current", why: "A person recorded that this paper replaces an earlier one" };
  if (row.older_than) return { word: "Older revision", why: `${row.older_than.revision ? `Revision ${row.older_than.revision}` : "A higher revision"} of ${row.part ?? "the same paper"} is in the library too` };
  if (row.needs?.includes("same_number")) return { word: "Shared number", why: `${others} other ${others === 1 ? "file has" : "files have"} the same document number` };
  if (row.duplicate_of.length > 0) return { word: "Same content", why: "Another file holds the same content" };
  if (row.also_held?.length) return { word: "Same part", why: `${row.also_held.length} other ${row.also_held.length === 1 ? "file is" : "files are"} also ${row.part ?? "this part"}, in the same revision` };
  if (row.needs?.includes("role")) return { word: "Say what it is for", why: "Nobody has said how this paper is used: the contract, a standard, or something to review" };
  return null;
}

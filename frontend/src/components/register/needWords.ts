/**
 * THE WORDS OF THE DOCUMENTS PAGE'S LISTS (owner, 24 Dec 2026: papers organised "like a document controller" does). Pure: every figure
 * is the server's (`needs` of `/api/register`), and a tile's figure is the number of rows its list holds.
 */
import type { RegisterNeed, RegisterNeedId, RegisterPage, RegisterRow, RegisterSort } from "../../api/register";

const n = (value: number) => value.toLocaleString("en-US");

/** The tile: what the papers lack, and how far that work has come. */
export const NEED_WORDS: Record<RegisterNeedId, { one: string; many: string; done: (x: RegisterNeed) => string; of: string; about: string }> = {
  role: {
    one: "paper has no role", many: "papers have no role", done: (x) => `${n(x.of - x.count)} of ${n(x.of)} have one`, of: "papers with no role",
    about: "A role says how a paper is used: as contract, as standard, or as something to review.",
  },
  same_number: {
    one: "file shares its number", many: "files share a number", done: (x) => `${n(x.numbers ?? 0)} ${x.numbers === 1 ? "number" : "numbers"} to look at`, of: "files that share a document number",
    about: "Two or more files carry the same document number. The app does not say which one governs: a person decides. Files whose revisions are already linked are left out.",
  },
  revision: {
    one: "paper has no revision", many: "papers have no revision", done: (x) => `${n(x.of - x.count)} of ${n(x.of)} have one`, of: "papers with no revision",
    about: "No revision was found in the file name or on the first page. Letters and queries have none and are not counted.",
  },
  number: {
    one: "paper has no number", many: "papers have no number", done: (x) => `${n(x.of - x.count)} of ${n(x.of)} have one`, of: "papers with no document number",
    about: "No document number was found in the file name or on the first page.",
  },
  title: {
    one: "paper has no title", many: "papers have no title", done: (x) => `${n(x.of - x.count)} of ${n(x.of)} have one`, of: "papers with no title",
    about: "No title was found on the first page, so the file name is shown instead.",
  },
  not_read_yet: {
    one: "paper is not read", many: "papers are not read", done: (x) => `${n(x.of - x.count)} of ${n(x.of)} are read`, of: "papers that are not read",
    about: "These are waiting, being read, or could not be read. A workbook kept on purpose without reading is left out. Search and reviews cannot use them yet.",
  },
};

/** How a list is best read: files sharing a number stand together; everything else, newest first. */
export const firstSort = (need: RegisterNeedId | null): { sort: RegisterSort; direction: "asc" | "desc" } =>
  need === "same_number" ? { sort: "number", direction: "asc" } : { sort: "uploaded_at", direction: "desc" };

/** The line over the list: exactly which papers it holds ("12 contracts, of the 395 files that share a document number"). */
export function listWords(page: RegisterPage, button: string, need: RegisterNeedId | null, q: string): string {
  const kind = page.buttons.find((b) => b.id === button)?.label ?? "";
  const needed = need ? page.needs?.find((x) => x.id === need) : undefined;
  const found = q.trim() ? ` with \u201c${q.trim()}\u201d in the number, title or file name` : "";
  const papers = page.total === 1 ? "paper" : "papers";
  if (needed && need) {
    return button === "all" ? `${n(page.total)} ${page.total === 1 ? NEED_WORDS[need].one : NEED_WORDS[need].many}${found}`
      : `${n(page.total)} under ${kind}, of the ${n(needed.count)} ${NEED_WORDS[need].of}${found}`;
  }
  return button === "all" ? `${n(page.total)} ${papers}${found}` : `${n(page.total)} ${papers} under ${kind}${found}`;
}

/** A row's standing in one word or two, with the full sentence: what a person recorded first, then what still needs a person. */
export function standing(row: RegisterRow): { word: string; why: string } | null {
  const others = row.same_number?.length ?? 0;
  if (row.state === "superseded") return { word: "Superseded", why: row.state_words ?? "Superseded" };
  if (row.state === "current") return { word: "Current", why: "A person recorded that this paper replaces an earlier one" };
  if (row.needs?.includes("same_number")) return { word: "Shared number", why: `${others} other ${others === 1 ? "file has" : "files have"} the same document number` };
  if (row.duplicate_of.length > 0) return { word: "Same content", why: "Another file holds the same content" };
  if (row.needs?.includes("role")) return { word: "No role", why: "Nobody has said how this paper is used" };
  return null;
}

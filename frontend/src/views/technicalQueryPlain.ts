/** Small text helpers for the technical-query page (22 Dec 2026 walk): one page number per source, no doubled "page page", no raw
 *  markdown in an OLD MODEL REPLY shown as plain text. A source quote is page text and is never changed here (rule 4). */

/** "page page 29" or "Page, page 29" -> "page 29" (the locator or label already said "page"). */
export function cleanPageWords(text: string): string {
  return text.replace(/\b(pages?)[\s,.:;]+(?=pages?\b)/gi, "").replace(/ {2,}/g, " ").trim();
}

/** The first page number a source label states ("page 5", "pages 5-6"); null when it states none. */
export function firstPageOf(label: string | null | undefined): number | null {
  const m = /\bpages?\s+(\d+)/i.exec(label ?? "");
  return m ? Number(m[1]) : null;
}

/** A locator that only repeats a page ("page 29") says nothing a source line does not already say. */
export function usefulLocator(locator: string | null | undefined): string | null {
  const text = (locator ?? "").trim();
  return text && !/^pages?\s+\d+(\s*-\s*\d+)?\.?$/i.test(text) ? text : null;
}

/** Raw markdown of an old model reply, shown as plain text: bold marks, heading hashes before a word, and "*" bullets as a dot.
 *  Never touches a digit's neighbours: "10**6", "+ 5 bar", "- 3 mm" and "# 4 bolts" stay as written. */
export function plainMarkdown(text: string): string {
  return text
    .replace(/(?<![\w*])\*\*(?=\S)([^*\n]*?\S)\*\*(?![\w*])/g, "$1")
    .replace(/(?<![\w_])__(?=\S)([^_\n]*?\S)__(?![\w_])/g, "$1")
    .replace(/^[ \t]{0,3}#{1,6}[ \t]+(?=[^\d\s#])/gm, "")
    .replace(/^([ \t]*)\*[ \t]+(?=[^\d\s])/gm, "$1• ")
    // a bold mark left with no partner on its line goes, its words stay; "10**6" and "a ** b" are signs the writer meant
    .replace(/(?<![\d*])\*{2,3}(?=[^\s*])|(?<=[^\s*])\*{2,3}(?![\d*])/g, "");
}

/** Small text helpers for the technical-query page (22 Dec 2026 walk): one page number per source, no doubled "page page", no stray
 *  quote marks, no raw markdown in a reply shown as plain text. Pure functions; nothing is hidden, only cleaned. */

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

/** A quote that ends in a closing quote mark and a full stop loses the full stop: the quote is the words, not a sentence of ours. */
export function cleanQuoteEnd(quote: string): string {
  return quote.replace(/([”"])\.\s*$/, "$1");
}

/** Raw markdown of a model reply, shown as plain text: bold marks, heading hashes, and "*" bullets as a dash. */
export function plainMarkdown(text: string): string {
  return text
    .replace(/\*\*([^*\n]+)\*\*/g, "$1")
    .replace(/__([^_\n]+)__/g, "$1")
    .replace(/^[ \t]{0,3}#{1,6}[ \t]+/gm, "")
    .replace(/^([ \t]*)[*+][ \t]+/gm, "$1– ")
    .replace(/\*\*/g, "");
}

/** A source quote as the page shows it: no raw ** emphasis marks and no stray full stop after its closing quote mark. */
export function shownQuote(quote: string): string {
  return cleanQuoteEnd(quote.replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/\*\*/g, ""));
}

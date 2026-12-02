/**
 * What each kind of page reference shows side by side (loaded with the viewer only, never on the first load): a general review's
 * comment, point or point to confirm (the paper's page with its quote, and the rule book's clause), a row of the page-by-page
 * list (the paper's page alone), a chat source (its page alone). Where no rule book page applies, the sentence says why.
 */
import type { GeneralLine } from "../../api/generalReview";
import type { AnswerPassage } from "../../types/api";
import type { PageSide, SideAsk, SideRefs } from "./sides";

export const NO_RULE_PAGE = "No rule book page applies here, so only the paper's page is shown.";

/** The quote a line holds for one page: that page's own quote first, then the line's quote when the line stands on that page. */
function quoteOn(line: GeneralLine, page: number): string | null {
  for (const place of line.applies_to ?? []) {
    for (const q of place.quotes ?? []) if (q.page === page && q.quote) return q.quote;
    if (place.page === page && place.quote) return place.quote;
  }
  return line.page === page && line.quote && !line.quote.includes(" | ") ? line.quote : null;
}

/** A general review's comment, point or point to confirm at one page: the paper's page with its quote, and the rule book's clause
 *  when the line rests on ONE rule book we hold and the reader may open (the server leaves the book's id out otherwise). */
export function lineSides(paperId: string, line: GeneralLine, page: number): SideRefs {
  const left: PageSide = { documentId: paperId, page, quote: quoteOn(line, page), label: `The paper, page ${page}` };
  const book = line.book_document_id ?? null;
  const clause = (line.clause ?? "").trim();
  if (!book) {
    return { left, why: line.source === "held standard"
      ? "This point's rule book is not one you may open here, so only the paper's page is shown."
      : "This point does not rest on a rule book we hold, so only the paper's page is shown." };
  }
  if (!clause || clause.includes(";")) {
    return { left, why: clause ? "This comment rests on more than one clause; open each point to see its clause beside the page."
      : "This point names no clause of its rule book, so only the paper's page is shown." };
  }
  return { left, right: { documentId: book, page: null, clause, label: `${line.standard || "Rule book"}, clause ${clause}` } };
}

/** A chat source: its page with the words the answer stood on (a checked quote, else the answering span), alone - a chat answer
 *  pairs no rule book clause with its source, and the right pane says so. */
export function passageSides(passage: AnswerPassage, quote?: string | null): SideRefs {
  const h = passage.highlight;
  const span = h && h[0] >= 0 && h[1] <= passage.text.length && h[0] < h[1] ? passage.text.slice(h[0], h[1]) : null;
  return {
    left: { documentId: passage.document_id, page: passage.page_start, quote: quote || span, label: `${passage.filename}, page ${passage.page_start}` },
    leftTitle: "The source",
    why: "A chat answer cites this page on its own; no rule book clause is paired with it, so only this page is shown.",
  };
}

/** Any ask, as the two sides to show. */
export function toRefs(ask: SideAsk): SideRefs {
  if ("refs" in ask) return ask.refs;
  if ("passage" in ask) return passageSides(ask.passage, ask.quote);
  if (ask.line) return lineSides(ask.paperId, ask.line, ask.page);
  return {
    left: { documentId: ask.paperId, page: ask.page, label: `The paper, page ${ask.page}` },
    why: "This line says how the page was read; no rule book applies to it, so only the paper's page is shown.",
  };
}

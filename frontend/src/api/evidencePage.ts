/**
 * R21 side by side from any page reference (`POST /documents/{id}/evidence-page`): the page, with `quote` boxed on it by the
 * server's own evidence code, or - with no page - the page of `clause` in that book with the clause boxed. The quote goes in the
 * BODY, never the URL. Loaded only with the side-by-side view (not part of the first load).
 *
 * `refused` says why there is no page: "hidden" (a document the reader may not open, or one that is not held: the server answers
 * both the same), "no_clause" (the clause is not in that book), "no_page" (no such page, or a Word file with no printed pages),
 * "failed" (no answer). The caller revokes `url`.
 */
import { BASE, markSession, pageRefusal, refusalMessage, signOutOn401 } from "./core";

export interface EvidencePageAsk { documentId: string; page: number | null; quote?: string | null; clause?: string | null;
  /** A reply's link: when the whole quote stands on another page than `page` (or no page is known), that page is shown and said. */
  findQuote?: boolean }
export interface EvidencePageAnswer {
  url: string | null;
  located: boolean | null;
  box: string | null;
  page: number | null;
  scanned: boolean;
  refused: "hidden" | "no_clause" | "no_page" | "failed" | null;
  /** A Word file: the server's plain note that the printed page may differ from the stored page (`X-Word-Page-Note`). */
  note?: string | null;
  /** A Word file's 404: why it could not be drawn, in the server's words (no converter, a time-out, out of range). */
  why?: string | null;
  /** Any refusal, in one plain sentence (`pageRefusal`). */
  reason?: string;
}

export async function fetchEvidencePage(ask: EvidencePageAsk): Promise<EvidencePageAnswer> {
  const none = (refused: EvidencePageAnswer["refused"]): EvidencePageAnswer => ({ url: null, located: null, box: null, page: null, scanned: false, refused });
  try {
    const headers = new Headers({ "Content-Type": "application/json" });
    markSession(headers);
    const body: Record<string, unknown> = {};
    if (ask.page != null) body.page = ask.page;
    if (ask.quote && ask.quote.trim()) body.quote = ask.quote.slice(0, 4000);
    if (ask.clause && ask.clause.trim()) body.clause = ask.clause.trim().slice(0, 80);
    if (ask.findQuote) body.find_quote = true;
    const response = await fetch(`${BASE}/documents/${encodeURIComponent(ask.documentId)}/evidence-page`, { method: "POST", headers, body: JSON.stringify(body) });
    if (!response.ok) {
      signOutOn401(response.status);
      const message = await refusalMessage(response);
      const reason = pageRefusal(response.status, message);
      if (response.status !== 404) return { ...none("failed"), reason };
      const refused = /clause was not found/.test(message) ? "no_clause" : /out of range|word|no printed pages|no longer on disk|as a PDF/i.test(message) ? "no_page" : "hidden";
      return { ...none(refused), why: refused !== "no_page" || (/out of range/.test(message) && !/word file/i.test(message)) ? null : /word file/i.test(message) ? message : reason, reason };
    }
    const located = response.headers.get("X-Answer-Located");
    const page = Number(response.headers.get("X-Evidence-Page"));
    const box = response.headers.get("X-Evidence-Box");
    return {
      url: URL.createObjectURL(await response.blob()),
      located: located === "1" ? true : located === "0" ? false : null,
      box: box && box !== "none" ? box : null,
      page: Number.isInteger(page) && page > 0 ? page : ask.page,
      scanned: response.headers.get("X-Evidence-Scanned") === "1",
      refused: null,
      note: response.headers.get("X-Word-Page-Note"),
    };
  } catch {
    return none("failed");
  }
}

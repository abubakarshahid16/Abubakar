/** EVERY REFERENCE OPENS ITS PAGE (owner, 23 Dec 2026): a source mark ("[S1]") or a cited document's own name, wherever the query page
 *  prints it, is a link to that document at the cited page. The links are the app's own (`AppFileLinks` opens them with the sign-in).
 *  A name is linked only when the reply cites that very document: never guessed, and the words themselves never change. */
import { createContext, useContext, type ReactNode } from "react";

import { firstPageOf } from "./technicalQueryPlain";
import { shortQuote } from "./technicalQueryQuestion";

export interface SourceRef { label?: string | null; name?: string | null; documentId: string; page: number | null; quote?: string | null }

/** The sources the shown reply cites; a sentence's own sources go before them. */
export const SourceRefs = createContext<SourceRef[]>([]);

export const LINK = "font-medium text-signal-300 underline decoration-1 underline-offset-2 hover:decoration-2";
/** A name shorter than this is too common a word to link. */
const NAME_MIN = 6;

export function pageHref(documentId: string, page?: number | null): string {
  return `/api/documents/${encodeURIComponent(documentId)}/original${page ? `#page=${page}` : ""}`;
}

/** The page a stored source states: a number, or words such as "pages 12-13". */
export function pageNumber(page: string | number | null | undefined): number | null {
  const n = typeof page === "number" ? page : firstPageOf(page) ?? parseInt(/^\s*(?:pp?\.\s*)?(\d+)/i.exec(page ?? "")?.[1] ?? "", 10);
  return Number.isInteger(n) && n > 0 ? n : null; // 0, "n/a" and an empty page are no page
}

/** "page 4" for a number, the stored words when they already say it. */
export function pageWords(page: string | number | null | undefined): string | null {
  if (page === null || page === undefined || page === "") return null;
  return /page/i.test(String(page)) ? String(page) : `page ${page}`;
}

/** A stored source's own words, a link when its document is known: from the source itself, else from the citation with the same mark. */
export function StoredSource({ source, children }: { source: { label?: string | null; document?: string | null; document_id?: string | null; page?: string | number | null; quote?: string | null }; children: ReactNode }) {
  const cited = useContext(SourceRefs).find((r) => r.label && r.label === source.label);
  const documentId = source.document_id ?? cited?.documentId;
  if (!documentId) return <>{children}</>;
  return <PageLink source={{ name: source.document ?? cited?.name, documentId, page: pageNumber(source.page) ?? cited?.page ?? null, quote: source.quote ?? cited?.quote }}>{children}</PageLink>;
}

export function PageLink({ source, children }: { source: SourceRef; children: ReactNode }) {
  return <a data-testid="source-link" className={LINK} href={pageHref(source.documentId, source.page)} data-quote={source.quote || undefined} target="_blank" rel="noreferrer"
    title={`Open ${source.name || "the source document"}${source.page ? `, page ${source.page}` : ""}`}>{children}</a>;
}

const escaped = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const plainName = (s: string | null | undefined) => (s ?? "").trim().replace(/\.(pdf|docx?|xlsx?)$/i, "").trim();

/** The text in pieces, each with the source it names (null: ordinary words). Joined again they are the text, unchanged. */
export function linkedPieces(text: string, refs: SourceRef[]): Array<{ text: string; source: SourceRef | null }> {
  const by = new Map<string, SourceRef>();
  // a name that two cited documents share opens neither: only their marks say which one is meant
  const shared = (name: string, ref: SourceRef) => refs.some((r) => r.documentId !== ref.documentId && plainName(r.name).toLowerCase() === name);
  for (const ref of refs) {
    const name = plainName(ref.name).toLowerCase();
    if (name.length >= NAME_MIN && !by.has(name) && !shared(name, ref)) by.set(name, ref);
    if (ref.label && !by.has(`[${ref.label}]`.toLowerCase())) by.set(`[${ref.label}]`.toLowerCase(), ref);
  }
  if (!by.size || !text) return [{ text, source: null }];
  const words = [...by.keys()].sort((a, b) => b.length - a.length).map(escaped).join("|");
  return text.split(new RegExp(`(?<![A-Za-z0-9])(${words})(?![A-Za-z0-9]|[-./\u2013](?!(?:pdf|docx?|xlsx?)(?![a-z0-9]))[A-Za-z0-9])`, "gi")).filter(Boolean).map((piece) => ({ text: piece, source: by.get(piece.toLowerCase()) ?? null }));
}

/** Text whose source marks and cited names open their pages. */
export function SourceText({ text, own = [] }: { text: string; own?: SourceRef[] }) {
  const refs = [...own, ...useContext(SourceRefs)];
  return <>{linkedPieces(text, refs).map((p, i) => (p.source ? <PageLink key={i} source={p.source}>{p.text}</PageLink> : <span key={i}>{p.text}</span>))}</>;
}

/** A source's quote in running text: short, the whole of it one press away. */
export function InlineQuote({ text }: { text: string }) {
  const { short, cut } = shortQuote(text, 160);
  if (!cut) return <>&ldquo;{text}&rdquo;</>;
  return <>&ldquo;{short}&nbsp;&hellip;&rdquo;<details className="mt-1"><summary className="cursor-pointer font-semibold text-signal-300">Show the whole quote</summary><p className="mt-1 whitespace-pre-wrap">&ldquo;{text}&rdquo;</p></details></>;
}

/**
 * Evidence boxes on a page picture, from ANY source: the citation, a text match, the drawing reader (P&ID). One shape:
 *
 *   { page, bbox: [x0, y0, x1, y1], label }  (x0,y0 the top left; x1,y1 the bottom right)
 *
 * `bbox` is in the page's own coordinates. The page's size comes from, in order: `pageWidth` / `pageHeight` when the source
 * gives them (the page's own units, points or pixels); else, when every number is between 0 and 1, the box is a share of the
 * page; else the picture's own pixel size. A box that cannot be placed is dropped (`toBox` is null): a wrong box is worse than none.
 */
export interface PageHighlight {
  page: number;
  bbox: [number, number, number, number];
  label: string;
  pageWidth?: number | null;
  pageHeight?: number | null;
}

/** A box as shares of the page, 0 to 1. */
export interface Box { left: number; top: number; width: number; height: number }

export const highlightsOnPage = (items: readonly PageHighlight[] | undefined, page: number): PageHighlight[] =>
  (items ?? []).filter((h) => h.page === page);

export function toBox(h: PageHighlight, natural: { w: number; h: number } | null): Box | null {
  const [x0, y0, x1, y1] = h.bbox;
  if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) return null;
  const shares = [x0, y0, x1, y1].every((n) => n >= 0 && n <= 1);
  const pw = h.pageWidth && h.pageWidth > 0 ? h.pageWidth : shares ? 1 : natural?.w ?? 0;
  const ph = h.pageHeight && h.pageHeight > 0 ? h.pageHeight : shares ? 1 : natural?.h ?? 0;
  if (!pw || !ph) return null;
  const left = Math.max(0, x0 / pw);
  const top = Math.max(0, y0 / ph);
  const right = Math.min(1, x1 / pw);
  const bottom = Math.min(1, y1 / ph);
  if (right <= left || bottom <= top) return null; // wholly off the page
  return { left, top, width: right - left, height: bottom - top };
}

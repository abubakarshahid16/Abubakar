/**
 * R21 side by side from EVERY page reference (owner, 2 Dec 2026): the one way a screen asks for the side-by-side view to open,
 * and the shapes it is asked with. Kept small on purpose: what each reference shows (`sideRefs`), the viewer and the view load
 * only when a reference is opened, so none of it is part of the first load.
 *
 * A screen inside a page that owns the viewer (the review page, the chat sources) reads `useOpenSides()`; with no viewer above it
 * (a part drawn on its own) it keeps its older page link. Nothing here fetches.
 */
import { createContext, lazy, Suspense, useCallback, useContext, useState, type ReactNode } from "react";

import type { GeneralLine } from "../../api/generalReview";
import type { AnswerPassage } from "../../types/api";

/** One page of one document, and the words to box on it. With no page, `clause` names the page to find in that rule book. */
export interface PageSide {
  documentId: string;
  page: number | null;
  quote?: string | null;
  clause?: string | null;
  /** What the reader calls this side ("Rule book, clause 6.2"): shown above its page. */
  label?: string | null;
}

/** What the view shows: the paper's page on the left, the rule book's page on the right - or, with no right side, the sentence
 *  saying why there is none (the right pane is never blank and never shows the left side's page). */
export interface SideRefs {
  left: PageSide;
  right?: PageSide | null;
  /** Why no rule book page is shown, when `right` is absent. */
  why?: string;
  leftTitle?: string;
  rightTitle?: string;
}

/** A reference as a screen holds it: the two sides themselves, a review line at one page, a page of the paper, or a chat source. */
export type SideAsk =
  | { refs: SideRefs }
  | { paperId: string; page: number; line?: GeneralLine }
  | { passage: AnswerPassage; quote?: string | null };

/** The opener a page provides; null where no viewer is above. */
export const OpenSides = createContext<{ paperId: string; open: (ask: SideAsk) => void } | null>(null);

export function useOpenSides() {
  return useContext(OpenSides);
}

const SideBySideViewer = lazy(() => import("./SideBySideViewer").then((m) => ({ default: m.SideBySideViewer })));

/** The opener and the open viewer, for a page that owns one (the review page, the chat sources). */
export function useSideBySide(): { open: (ask: SideAsk) => void; viewer: ReactNode } {
  const [ask, setAsk] = useState<SideAsk | null>(null);
  const open = useCallback((next: SideAsk) => setAsk(next), []);
  const close = useCallback(() => setAsk(null), []);
  return { open, viewer: ask ? <Suspense fallback={null}><SideBySideViewer ask={ask} onClose={close} /></Suspense> : null };
}

/** A line's page link: the side-by-side view where the page owns one, else the older page link (`onViewPage`). */
export function useViewLine(onViewPage: (page: number) => void): (line: GeneralLine, page: number) => void {
  const sides = useOpenSides();
  return (line, page) => (sides ? sides.open({ paperId: sides.paperId, line, page }) : onViewPage(page));
}

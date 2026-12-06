/**
 * R21 side by side for a page reference that is not an old-engine finding (owner, 2 Dec 2026): the paper's page with its quote
 * boxed on the left, the rule book's clause boxed on the right - or, with no rule book page, the paper alone and the right pane
 * saying why. Drawn by `SideBySideEvidence` when it is given `refs`; loaded only then (never on the first load).
 *
 * Each page is asked by document, page and quote (or a rule book's clause) from the server's own evidence code, and drawn by
 * `EvidenceFigure`, the same figure a finding's side uses: a box is either right or absent, and an unboxed page says so.
 */
import { useEffect, useState } from "react";

import { fetchEvidencePage, type EvidencePageAnswer, type EvidencePageAsk } from "../../api/evidencePage";
import { EvidenceFigure } from "./EvidencePageImage";
import { NO_RULE_PAGE } from "./sideRefs";
import type { PageSide, SideRefs } from "./sides";

/** Why a page reference has no page to show, in the pane's own words (a refused document is never named). */
const REFUSED: Record<NonNullable<EvidencePageAnswer["refused"]>, string> = {
  hidden: "This page is in a document you may not open here, or one that is not in the library, so it is not shown.",
  no_clause: "That clause was not found in this rule book, so there is no page to show.",
  no_page: "This page cannot be drawn here: the document has no such page, or it is a Word file with no printed pages.",
  failed: "The page could not be loaded from this screen.",
};
/** A page reference with no words to box (a page-by-page row): the page is shown as it is. */
const NOTHING_TO_BOX = "no words were given to box, so the page is shown as it is";
/** A page with no text layer: the quote cannot be searched for on it here. */
const SCANNED = "this page is a scanned picture with no text to search, so no box is drawn - read the page itself";

/** The page of one reference. The quote is posted, never put in a URL; the picture is let go when it is replaced. */
function useEvidencePage(ask: EvidencePageAsk): EvidencePageAnswer | null {
  const key = JSON.stringify([ask.documentId, ask.page, ask.quote ?? "", ask.clause ?? ""]);
  const [state, setState] = useState<{ key: string; answer: EvidencePageAnswer } | null>(null);
  useEffect(() => {
    let live = true;
    let made: string | null = null;
    void fetchEvidencePage(ask).then((answer) => {
      if (!live) { if (answer.url) URL.revokeObjectURL(answer.url); return; }
      made = answer.url;
      setState({ key, answer });
    });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
    // the ask is read through its key: a new object with the same values asks nothing again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state && state.key === key ? state.answer : null;
}

function RefPageImage({ at, alt }: { at: PageSide; alt: string }) {
  const got = useEvidencePage({ documentId: at.documentId, page: at.page, quote: at.quote ?? null, clause: at.clause ?? null });
  if (!got) return <p className="text-xs text-slateish-400">{at.page != null ? `Loading page ${at.page}…` : "Finding the clause's page…"}</p>;
  if (!got.url) {
    return <p role="alert" className="rounded-[var(--radius-sm)] border border-dashed border-ink-600 p-3 text-xs text-slateish-500">{got.why || REFUSED[got.refused ?? "failed"]}</p>;
  }
  const page = got.page ?? at.page ?? 0;
  return (
    <>
      <EvidenceFigure
        image={{ loading: false, failed: false, src: got.url, answerLocated: got.located }}
        page={page}
        box={got.box}
        reason={!at.quote && !at.clause ? NOTHING_TO_BOX : got.scanned ? SCANNED : null}
        alt={`${alt} page ${page}`}
      />
      {got.note ? <p data-testid="word-page-note" className="text-xs text-slateish-300">{got.note.charAt(0).toUpperCase() + got.note.slice(1)}.</p> : null}
    </>
  );
}

/** One side: its label, then the page boxed by the server, or WHY there is no page (never blank, never the other side's page). */
function RefPane({ title, at, missing }: { title: string; at: PageSide | null; missing: string }) {
  const usable = at !== null && (at.page != null || Boolean((at.clause ?? "").trim())) ? at : null;
  return (
    <div role="group" aria-label={title} className="flex min-w-0 flex-col gap-2">
      <div>
        <h5 className="text-xs uppercase tracking-wide text-slateish-400">{title}</h5>
        {at?.label ? <p className="text-sm text-slateish-200">{at.label}</p> : null}
        {at?.quote ? <p className="whitespace-pre-wrap text-sm text-slateish-100">“{at.quote}”</p> : null}
      </div>
      {usable ? <RefPageImage at={usable} alt={title} /> : (
        <p data-testid="side-missing" className="rounded-[var(--radius-sm)] border border-dashed border-ink-600 p-3 text-xs text-slateish-500">
          {missing}
        </p>
      )}
    </div>
  );
}

export default function SideBySideRefs({ refs }: { refs: SideRefs }) {
  const leftTitle = refs.leftTitle ?? "The paper";
  const rightTitle = refs.rightTitle ?? "The rule book";
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <RefPane title={leftTitle} at={refs.left} missing="No page is cited, so there is no page to show." />
      <RefPane title={rightTitle} at={refs.right ?? null} missing={refs.why ?? NO_RULE_PAGE} />
    </div>
  );
}

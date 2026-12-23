import { useEffect, useState } from "react";

import { technicalQueriesApi } from "../api/client";
import { reopenHappened, type ReopenOffer } from "../api/technicalQueries";
import { Button, Fold, Notice } from "../components/kit/Kit";

/**
 * "Reopen for review" (owner, 7 Dec 2026): queries (one entry per query number) the library treated as answered under an earlier rule (a contractor's approval was read as
 * COMPANY's signed reply). Shown only to a person who may reopen them and only while there are some; each one is reopened by a click, never
 * automatically.
 */
export function TechnicalQueryReopenNotice({ canReview, onReopened }: { canReview: boolean; onReopened?: () => void }) {
  const [offers, setOffers] = useState<ReopenOffer[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    if (!canReview) return; // only a reviewer may reopen: others never ask (no refusal to show)
    let live = true;
    // a person who may not reopen gets a refusal: the notice is simply not shown
    void Promise.resolve(technicalQueriesApi.reopenOffers()).then((result) => { if (live && result?.ok && Array.isArray(result.data?.items)) setOffers(result.data.items); });
    return () => { live = false; };
  }, [canReview]);

  if (offers.length === 0 && !error) return null;
  const reopen = (offer: ReopenOffer) => {
    setBusy(offer.document_id);
    setError(null);
    void technicalQueriesApi.reopenForReview(offer.document_id).then((result) => {
      setBusy(null);
      if (!result.ok) { setError(result.error.message || "That did not work. Please try again."); return; }
      setOffers((current) => current.filter((o) => o.document_id !== offer.document_id));
      onReopened?.();
    });
  };
  return (
    <div className="mt-4" data-testid="reopen-notice">
      {/* plain words, one query to a row, the button never broken over two lines (owner, 24 Dec 2026) */}
      {offers.length > 0 && <Fold title={`${offers.length} ${offers.length === 1 ? "query" : "queries"} may still need a reply: check ${offers.length === 1 ? "it" : "them"}`} testId="reopen-fold"><Notice tone="warn">
        <p>The app once marked {offers.length === 1 ? "this query" : "these queries"} as already answered. It sometimes mistook the contractor&rsquo;s own approval for COMPANY&rsquo;s reply.</p>
        <p className="mt-1" data-testid="reopen-what-to-do">If COMPANY has not replied, press &ldquo;Reopen for review&rdquo; and the query returns to your list. If COMPANY did reply, leave it.</p>
        <ul className="mt-3 divide-y divide-[var(--border,#d8dee6)]">
          {offers.map((offer) => <li key={offer.document_id} className="flex items-center justify-between gap-4 py-2" data-testid="reopen-row">
            <span className="min-w-0">
              <strong className="block break-words">{offer.reference}</strong>
              {offer.subject ? <span className="block break-words">{offer.subject}</span> : null}
              {offer.what_happened === "query_closed" ? <span className="block text-sm opacity-75">{reopenHappened(offer)}</span> : null}
            </span>
            <span className="shrink-0 whitespace-nowrap">
              <Button variant="secondary" size="sm" disabled={busy !== null} onClick={() => reopen(offer)}>Reopen for review</Button>
            </span>
          </li>)}
        </ul>
      </Notice></Fold>}
      {error && <Notice tone="problem">{error}</Notice>}
    </div>
  );
}

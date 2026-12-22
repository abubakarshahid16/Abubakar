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
      {/* plain words and what to do (walk of 22 Dec 2026: the title alone explained nothing) */}
      {offers.length > 0 && <Fold title={`${offers.length} ${offers.length === 1 ? "query" : "queries"} closed by an older rule: check ${offers.length === 1 ? "it" : "them"}`} testId="reopen-fold"><Notice tone="warn" title="Closed by an older rule">
        <p>{offers.length} {offers.length === 1 ? "query was" : "queries were"} treated as answered under an earlier rule (a contractor approval was read as COMPANY's signed reply). An engineer can reopen each.</p>
        <p className="mt-1" data-testid="reopen-what-to-do">What to do: if COMPANY has not really replied, press &ldquo;Reopen for review&rdquo;. The query comes back into the list as open. If COMPANY did reply, leave it.</p>
        <ul className="mt-2 space-y-2">
          {offers.map((offer) => <li key={offer.document_id} className="flex items-center justify-between gap-2" data-testid="reopen-row">
            <span><strong>{offer.reference}</strong>{offer.subject ? ` - ${offer.subject}` : ""}. {reopenHappened(offer)}</span>
            <Button variant="secondary" size="sm" disabled={busy !== null} onClick={() => reopen(offer)}>Reopen for review</Button>
          </li>)}
        </ul>
      </Notice></Fold>}
      {error && <Notice tone="problem">{error}</Notice>}
    </div>
  );
}

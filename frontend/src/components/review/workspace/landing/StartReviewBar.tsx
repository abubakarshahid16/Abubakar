/**
 * v2.1 L1: the "select bar" is back. A searchable list of every contractor
 * submittal and a "Start review" button that ALWAYS starts a fresh review
 * (never opens an old one). Before it starts it asks when the latest review
 * is signed, carries the engineer's final code, or the readiness check says
 * nothing changed since (`ReviewAgainButton`'s one confirm). The start
 * watches the run (`reviewAgain` -> `watchRun`), so the "ready" notice
 * appears wherever the reader goes (L6).
 */
import { useEffect, useId, useMemo, useState } from "react";

import { api } from "../../../../api/client";
import { roleSuggestionSwitch } from "../../../../api/roleSuggestion";

import type { DocumentRecord, ReviewRunSummary } from "../../../../types/api";
import { truncationNote } from "../../reviewFormat";
import { ReviewAgainButton } from "../ReviewAgainButton";
import { NO_ROLE_LINE, matchesName } from "./landingRows";

export function StartReviewBar({ documents, submittalsTotal, runs, onStarted }: {
  /** Every CONTRACTOR_SUBMITTAL document the page loaded. */
  documents: DocumentRecord[];
  submittalsTotal: number | null;
  runs: ReviewRunSummary[];
  onStarted: (runId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState("");
  const selectId = useId();
  // Papers the SERVER found for the typed words, across everything the caller may read (the page itself loaded only the newest
  // ones). The server applies the caller's access; shown name and automatic name are both searched there.
  const [found, setFound] = useState<DocumentRecord[]>([]);
  useEffect(() => {
    const text = query.trim();
    if (text.length < 2) {
      setFound([]);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      // the same roles the page lists (the general review takes every paper that is not a rule book)
      void roleSuggestionSwitch().then((listing) => {
        const exclude = listing.exclude_roles ?? [];
        return exclude.length > 0
          ? api.documents({ q: text, exclude_role: exclude, limit: 50 })
          : api.documents({ q: text, document_role: listing.review_roles, limit: 50 });
      }).then((result) => {
        if (!stale && result.ok) setFound(result.data);
      });
    }, 250);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [query]);
  const pool = useMemo(() => {
    const seen = new Set(documents.map((d) => d.id));
    return [...documents, ...found.filter((d) => !seen.has(d.id))];
  }, [documents, found]);
  const sorted = useMemo(
    () => [...pool].sort((a, b) => a.filename.localeCompare(b.filename)),
    [pool],
  );
  const foundIds = useMemo(() => new Set(found.map((d) => d.id)), [found]);
  const shown = sorted.filter(
    (d) => d.id === chosen || foundIds.has(d.id) || matchesName(d.filename, query) || matchesName(d.automatic_name ?? "", query),
  );
  const chosenDoc = pool.find((d) => d.id === chosen) ?? null;
  const boundary = truncationNote(documents.length, submittalsTotal, "papers");

  return (
    <div className="space-y-2" data-testid="start-review-bar">
      <label htmlFor={selectId} className="block text-sm font-medium text-slateish-200">Choose a paper</label>
      {documents.length === 0 ? (
        <p className="text-sm text-slateish-300">No documents to choose from yet. Drop a file below instead.</p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Type to find a file"
            aria-label="Find a document by file name"
            className="min-w-[12rem] flex-1 rounded-[var(--radius-sm)] border border-ink-600 bg-ink-900 px-3 py-1.5 text-sm text-slateish-100"
          />
          <select
            id={selectId}
            value={chosen}
            onChange={(e) => setChosen(e.target.value)}
            className="min-w-[12rem] flex-1 rounded-[var(--radius-sm)] border border-ink-600 bg-ink-900 px-3 py-1.5 text-sm text-slateish-100"
          >
            <option value="">
              {shown.length === 0 ? "No file name matches" : `Choose one of ${shown.length.toLocaleString("en-US")}`}
            </option>
            {shown.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}
          </select>
          <ReviewAgainButton
            documentId={chosen}
            filename={chosenDoc?.filename ?? null}
            runs={runs}
            label="Start review"
            primary
            disabled={!chosen}
            onStarted={onStarted}
          />
        </div>
      )}
      {chosenDoc && !chosenDoc.document_role && <p data-testid="start-no-role" className="text-xs text-slateish-300">{NO_ROLE_LINE}</p>}
      <p className="text-xs text-slateish-400">Start review always starts a fresh review. Earlier reviews stay as they are.</p>
      {boundary && <p className="text-xs text-slateish-400">{boundary}</p>}
    </div>
  );
}

/**
 * The documents a review would send to Claude, and the ones it will not (owner, 12 Nov 2026: "the screen lists every document
 * that will leave the Mac before the review starts"). Props only: the plan's `documents.leaving` and `not_sent`; no fetching,
 * so the review page and the older "Check it" panel show the same list. Titles are file names as the library shows them,
 * never internal ids; a document the reader may not open is counted, never named.
 */
import type { LeavingDocument, NotSentDocument, OfferedSchedule } from "../../../api/reviewPlan";

export function LeavingList({ leaving, notSent, notReadable, textLeaves, webSearch, offered, onTick }: {
  leaving: LeavingDocument[];
  notSent: NotSentDocument[];
  notReadable: number;
  /** Whether any text leaves at all under the chosen engine. False = Local only (or a part kept on this computer). */
  textLeaves: boolean;
  /** The plan's sentence about the online search for rule books not held (public names only); absent while it is off. */
  webSearch?: string | null;
  /** Held Schedules the paper cites that no record ties to it: unticked; ticking one puts it on the list (the screen asks the plan again). */
  offered?: OfferedSchedule[];
  onTick?: (id: string, on: boolean) => void;
}) {
  const nothing = !textLeaves || leaving.length === 0;
  return (
    <div className="space-y-2 text-sm" data-testid="leaving-list">
      {nothing ? (
        <p className="font-medium text-slateish-100">Nothing leaves this Mac.</p>
      ) : (
        <>
          <p className="font-medium text-slateish-100">These documents will be sent to Claude</p>
          <ul className="space-y-1">
            {leaving.map((d) => (
              <li key={d.id} className="text-slateish-200">
                <span className="font-medium">{d.title}</span>
                <span className="text-slateish-400"> - {d.kind}, {d.why}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-slateish-400">
            {leaving.length} document(s), of the documents you may read.
          </p>
          <p className="text-xs text-slateish-400">
            A rule book found only during the review is not sent; the result lists it.
          </p>
          {webSearch && (
            <p className="text-xs text-slateish-300" data-testid="leaving-web-search">{webSearch}</p>
          )}
        </>
      )}
      {textLeaves && offered && offered.length > 0 && onTick && (
        <div data-testid="leaving-offered" className="space-y-1">
          <p className="font-medium text-slateish-100">Parts of the contract this paper cites</p>
          <ul className="space-y-1">
            {offered.map((o) => (
              <li key={o.id} className="text-slateish-200">
                <label className="flex items-start gap-2">
                  <input type="checkbox" checked={o.ticked} onChange={(e) => onTick(o.id, e.target.checked)} aria-label={`Compare ${o.part}`} />
                  <span><span className="font-medium">{o.title}</span>
                    <span className={o.warn ? "text-pill-review-fg" : "text-slateish-400"} data-warn={o.warn ? "true" : undefined}> - {o.part}: {o.why}</span></span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      )}
      {notSent.length > 0 && (
        <>
          <p className="font-medium text-slateish-100">These will not be sent</p>
          <ul className="space-y-1">
            {notSent.map((d, i) => (
              <li key={d.id ?? `${d.name}-${i}`} className="text-slateish-300">
                <span className="font-medium">{d.title ?? d.name}</span>
                <span className="text-slateish-400"> - {d.reason}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {notReadable > 0 && (
        <p className="text-xs text-slateish-400">
          {notReadable} more document(s) cited are ones you may not read; they are not named and will not be sent.
        </p>
      )}
    </div>
  );
}

/**
 * W17: the contract and standards panel. Every line is from the run's stored lists: the documents shown before the start, the rule
 * books the finished run recorded as used (with its own reason), the books it could not find, and the ones that need a person's yes.
 * A source opens through the app's own document page, whose route checks who may read it; one the reader may not read is COUNTED here
 * and never named. Whether a book governs or is a reference is only what the stored reason says: nothing is decided here.
 */
import type { LiveCentre } from "../../../api/documents";
import { NavLink } from "../../NavLink";
import { NOT_YET } from "./liveWords";

export function LiveSources({ sources, finished }: { sources: LiveCentre["sources"]; finished: boolean }) {
  const shown = sources.shown;
  const used = sources.used ?? [];
  return (
    <div className="space-y-3 text-sm" data-testid="live-sources">
      <section aria-label="Documents shown before the start">
        <h3 className="font-semibold text-slateish-100">Documents shown before the start</h3>
        {!shown.recorded
          ? <p className="text-slateish-300" data-testid="live-shown-none">This review has no stored list of shown documents ({NOT_YET}).</p>
          : (
            <>
              <ul className="space-y-0.5">
                {shown.documents.map((d) => (
                  <li key={d.id}><NavLink view="documents" recordId={d.id} className="text-signal-300 underline-offset-2 hover:underline">{d.title}</NavLink></li>
                ))}
              </ul>
              {shown.not_readable > 0 && (
                <p className="text-slateish-300" data-testid="live-shown-hidden">
                  {shown.not_readable} more document{shown.not_readable === 1 ? "" : "s"} on the list you may not open.
                </p>
              )}
            </>
          )}
      </section>
      {!finished ? (
        <p className="text-slateish-300" data-testid="live-sources-later">
          The rule books used, the ones not held and the ones needing confirmation are stored when the review ends ({NOT_YET} yet).
        </p>
      ) : (
        <>
          <section aria-label="Rule books used">
            <h3 className="font-semibold text-slateish-100">Rule books used</h3>
            {used.length === 0 && !sources.used_not_readable
              ? <p className="text-slateish-300">No rule book is recorded as used.</p>
              : (
                <ul className="space-y-1">
                  {used.map((b) => (
                    <li key={b.id} data-testid="live-book">
                      <NavLink view="documents" recordId={b.id} className="text-signal-300 underline-offset-2 hover:underline">{b.title}</NavLink>
                      {b.why ? <span className="text-slateish-300"> · {b.why}</span> : null}
                    </li>
                  ))}
                </ul>
              )}
            {!!sources.used_not_readable && (
              <p className="text-slateish-300" data-testid="live-books-hidden">
                {sources.used_not_readable} more rule book{sources.used_not_readable === 1 ? "" : "s"} used that you may not open.
              </p>
            )}
          </section>
          {(sources.not_held ?? []).length > 0 && (
            <section aria-label="Rule books not held">
              <h3 className="font-semibold text-slateish-100">Rule books named but not held</h3>
              <ul className="list-disc ps-5 text-slateish-200">
                {(sources.not_held ?? []).map((b) => <li key={b.name} data-testid="live-not-held">{b.name}{b.why ? <span className="text-slateish-300"> · {b.why}</span> : null}</li>)}
              </ul>
            </section>
          )}
          {(sources.kept_out ?? []).length > 0 && (
            <section aria-label="Rule books not available to this review">
              <h3 className="font-semibold text-slateish-100">Rule books not available to this review</h3>
              <ul className="list-disc ps-5 text-slateish-200">
                {(sources.kept_out ?? []).map((b) => <li key={b.name} data-testid="live-kept-out">{b.name}{b.reason ? <span className="text-slateish-300"> · {b.reason}</span> : null}</li>)}
              </ul>
            </section>
          )}
          {(sources.needs_confirmation?.count ?? 0) > 0 && (
            <p className="text-warn-500" data-testid="live-needs-confirmation">{sources.needs_confirmation?.sentence}</p>
          )}
          {(sources.references ?? []).length > 0 && (
            <section aria-label="Reference papers">
              <h3 className="font-semibold text-slateish-100">Reference papers</h3>
              <ul className="space-y-0.5 text-slateish-200">
                {(sources.references ?? []).map((r, i) => (
                  <li key={`${r.part}-${i}`} data-testid="live-reference">{r.part}: {r.status}{r.reason ? <span className="text-slateish-300"> · {r.reason}</span> : null}</li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}

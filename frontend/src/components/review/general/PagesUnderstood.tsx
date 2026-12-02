/**
 * PAGE BY PAGE (owner objective 7): what this review understood of each page of the paper, what it did not, and why.
 * Every line is the server's own sentence ("Page 3: read from its text; 2 comments come from it"). Nothing is worked out here: a page
 * counts as read only when the server says text or a picture reading came back, and an unread page is never called empty.
 */
import { useEffect, useState } from "react";

import { pagesOf, type PagesUnderstood } from "../../../api/documents";
import { LinkButton, ShowMore } from "../../kit/Kit";
import { useOpenSides } from "../sides";

const STEP = 25;

export function PagesUnderstoodPanel({ runId }: { runId: string }) {
  const [data, setData] = useState<PagesUnderstood | null>(null);
  const [failed, setFailed] = useState(false);
  const [shown, setShown] = useState(STEP);
  const sides = useOpenSides(); // on the review page, a row opens its page in the side-by-side view
  useEffect(() => {
    let live = true;
    setData(null); setFailed(false);
    pagesOf(runId).then((r) => { if (!live) return; if (r.ok) setData(r.data); else setFailed(true); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [runId]);
  if (failed) return <p data-testid="pages-understood-failed" className="text-sm text-slateish-300">The page-by-page list could not be loaded.</p>;
  if (!data) return <p className="text-sm text-slateish-300">Loading the page-by-page list…</p>;
  const t = data.totals;
  return (
    <div data-testid="pages-understood" className="space-y-2 text-sm">
      <p data-testid="pages-understood-totals" className="text-slateish-100">
        {data.record === "not_recorded"
          ? `This review did not record which pages it read. The library holds text for ${t.read} of ${t.pages} page${t.pages === 1 ? "" : "s"}.`
          : `${t.read} of ${t.pages} page${t.pages === 1 ? "" : "s"} read; ${t.not_read} not read.`}
        {t.picture_part_not_read > 0 ? ` ${t.picture_part_not_read} page${t.picture_part_not_read === 1 ? "" : "s"} read on text only (a picture on it was not read).` : ""}
      </p>
      {data.record_words && <p data-testid="pages-understood-record" className="text-slateish-300">{data.record_words}</p>}
      <ul className="space-y-1">
        {data.pages.slice(0, shown).map((p) => (
          <li key={p.page} data-testid="pages-understood-row" className={p.how === "not read" ? "text-slateish-100 font-medium" : "text-slateish-200"}>
            {p.sentence}.
            {sides && (
              <>{" "}<LinkButton tone="action" aria-label={`page ${p.page}`} onClick={() => sides.open({ paperId: sides.paperId, page: p.page })}>See the page</LinkButton></>
            )}
          </li>
        ))}
      </ul>
      <ShowMore testId="pages-understood-more" shown={Math.min(shown, data.pages.length)} total={data.pages.length} step={STEP} onMore={() => setShown((n) => n + STEP)} />
      {data.other_parts_not_read.length > 0 && (
        <ul data-testid="pages-understood-other" className="list-disc ps-5 text-slateish-300">
          {data.other_parts_not_read.map((o) => <li key={o.where}>{o.sentence}</li>)}
        </ul>
      )}
    </div>
  );
}

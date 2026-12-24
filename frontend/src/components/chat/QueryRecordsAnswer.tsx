/**
 * The in-app assistant's answer to a question about the technical queries themselves ("which CFCs are overdue"): counted by code from
 * the TQ and CFC page's own rows (`chat_queries.py`). Each query named opens its page; the page's own filter is offered with the number
 * IT holds, so a different number there is explained before anyone clicks.
 */
import type { QueryRecords } from "../../types/api";
import { CHIPS } from "../../views/technicalQueryInbox";
import { SCROLL_START } from "../../layout/useFollowScroll";
import { Markdown } from "./Markdown";

const PAGE = "/technicalQueries";
const VIEW_WORDS: Record<string, string> = {
  ...Object.fromEntries(CHIPS.map((c) => [c.view, c.words])),
  confirm: "Deadline to confirm", progress: "In progress", draft: "Draft", stopped: "Failed", closed: "Closed", waiting: "Awaiting approval",
};
const LINK = "font-medium text-signal-300 underline decoration-signal-500/40 underline-offset-2";

export function QueryRecordsAnswer({ records }: { records: QueryRecords }) {
  const { summary, rows, more, view, view_count: held } = records;
  return (
    <section aria-label="Technical queries" {...{ [SCROLL_START]: "" }} className="surface-card rounded-[var(--radius-md)] border border-ink-700 p-4">
      <Markdown className="text-sm text-slateish-200" text={summary} />
      {rows.length > 0 && (
        <ul aria-label="Queries in this answer" className="mt-3 divide-y divide-ink-700 border-y border-ink-700">
          {rows.map((row) => (
            <li key={row.id} className="py-2 text-sm">
              <a href={`${PAGE}/${encodeURIComponent(row.id)}`} className={LINK}>{row.ref}</a>
              {row.title && <span className="text-slateish-200"> {row.title}</span>}
              <span className="block text-xs text-slateish-400">
                {row.status}
                {row.deadline && <> · <span className={row.late ? "font-medium text-danger-500" : undefined}>{row.deadline}</span></>}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-sm">
        <a href={view ? `${PAGE}?show=${view}` : PAGE} className={LINK}>
          {view ? `Open the ${VIEW_WORDS[view] ?? view} list` : "Open Technical Queries and CFCs"}
        </a>
        <span className="text-slateish-400">
          {view && held !== null ? ` (${held} in it, TQs and CFCs together)` : ""}
          {more > 0 ? `. ${more} more ${more === 1 ? "is" : "are"} not shown here.` : ""}
        </span>
      </p>
    </section>
  );
}

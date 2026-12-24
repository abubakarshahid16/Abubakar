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
  record: "Reply on record", confirm: "Deadline to confirm", progress: "In progress", draft: "Draft", stopped: "Failed", closed: "Closed", waiting: "Awaiting approval",
};
const LINK = "font-medium text-signal-300 underline decoration-signal-500/40 underline-offset-2";

type Row = QueryRecords["rows"][number];

function Rows({ rows, label }: { rows: Row[]; label: string }) {
  return (
    <ul aria-label={label} className="mt-3 divide-y divide-ink-700 border-y border-ink-700">
      {rows.map((row) => (
        <li key={row.id} className="py-2 text-sm">
          <a href={`${PAGE}/${encodeURIComponent(row.id)}`} className={LINK}>{row.ref}</a>
          {row.title && <span className="text-slateish-200"> {row.title}</span>}
          {row.why ? (
            <span className={`block text-xs ${row.late ? "font-medium text-danger-500" : "text-slateish-300"}`}>{row.why}</span>
          ) : (
            <span className="block text-xs text-slateish-400">
              {row.status}
              {row.deadline && <> · <span className={row.late ? "font-medium text-danger-500" : undefined}>{row.deadline}</span></>}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

export function QueryRecordsAnswer({ records }: { records: QueryRecords }) {
  const { summary, rows, more, view, view_count: held, start = 0 } = records;
  // a "what first" answer: how many, then where to begin; its notes come after the list
  const [headline, ...notes] = start > 0 ? summary.split("\n") : [summary];
  return (
    <section aria-label="Technical queries" {...{ [SCROLL_START]: "" }} className="surface-card rounded-[var(--radius-md)] border border-ink-700 p-4">
      <Markdown className="text-sm text-slateish-200" text={headline} />
      {start > 0 && <h3 className="mt-3 text-sm font-semibold text-slateish-100">Start with {start === 1 ? "this one" : `these ${start}`}</h3>}
      {rows.length > 0 && <Rows rows={start > 0 ? rows.slice(0, start) : rows} label={start > 0 ? "Start with" : "Queries in this answer"} />}
      {start > 0 && rows.length > start && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium text-signal-300">{more > 0 ? `Show the next ${rows.length - start} (${rows.length - start + more} are left)` : `Show ${rows.length - start} more`}</summary>
          <Rows rows={rows.slice(start)} label="The others" />
        </details>
      )}
      {notes.length > 0 && <Markdown className="mt-3 text-xs text-slateish-400" text={notes.join("\n")} />}
      <p className="mt-3 text-sm">
        <a href={view ? `${PAGE}?show=${view}` : PAGE} className={LINK}>
          {view ? `Open the ${VIEW_WORDS[view] ?? view} list` : "Open Technical Queries and CFCs"}
        </a>
        <span className="text-slateish-400">
          {view && held !== null ? ` (${held} in it, TQs and CFCs together)` : ""}
          {more > 0 ? `. ${more} more ${more === 1 ? "is" : "are"} only in that list.` : ""}
        </span>
      </p>
    </section>
  );
}

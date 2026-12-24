/**
 * The in-app assistant's answer to a question about the technical queries themselves ("which CFCs are overdue"): counted by code from
 * the TQ and CFC page's own rows (`chat_queries.py`). Each query named opens its page; the page's own filter is offered with the number
 * IT holds, so a different number there is explained before anyone clicks.
 */
import type { QueryRecords } from "../../types/api";
import { CHIPS, statusWords } from "../../views/technicalQueryInbox";
import { SCROLL_START } from "../../layout/useFollowScroll";
import { InsightBar } from "./InsightBar";
import { Markdown } from "./Markdown";
import "./insight.css";

const PAGE = "/technicalQueries";
const VIEW_WORDS: Record<string, string> = {
  ...Object.fromEntries(CHIPS.map((c) => [c.view, c.words])),
  record: "Reply on record", confirm: "Deadline to confirm", progress: "In progress", draft: "Draft", stopped: "Failed", closed: "Closed",
};

type Row = QueryRecords["rows"][number];
const KINDS: Record<string, string> = { TQ: "TQs", CFC: "CFCs", IQ: "IQs", Other: "without a number" };
/** So many stand as cards; the rest wait behind one press. */
const CARDS = 3;
/** The line that says over whose questions the count goes (`chat_queries._boundary`). */
const OVER = "Counted on ";
const address = (row: Row) => `${PAGE}/${encodeURIComponent(row.id)}`;

function Cards({ rows, label }: { rows: Row[]; label: string }) {
  return (
    <ul aria-label={label} className="insight__cards">
      {rows.map((row) => (
        <li key={row.id} className="insight__card" data-tone={row.late ? "risk" : row.deadline ? "info" : "quiet"}>
          <div className="insight__top">
            <h3 className="insight__title"><a href={address(row)} title={row.ref}>{row.short ?? row.ref}</a></h3>
            <span className="insight__pill" data-tone={row.late ? "risk" : row.deadline || row.why ? "info" : "quiet"}>{row.why ?? row.deadline ?? statusWords(row.status)}</span>
          </div>
          {row.title && <p className="insight__clamp" title={row.title}>{row.title}</p>}
          {(row.why || row.deadline) && <p className="insight__small">{statusWords(row.status)}</p>}
        </li>
      ))}
    </ul>
  );
}

function Rows({ rows, label }: { rows: Row[]; label: string }) {
  return (
    <ul aria-label={label} className="insight__list">
      {rows.map((row) => (
        <li key={row.id}>
          <a href={address(row)} title={row.ref}>{row.short ?? row.ref}</a>
          {row.title && <span> {row.title}</span>}
          <span className="insight__small"> &middot; {row.why ?? statusWords(row.status)}{!row.why && row.deadline && <> &middot; {row.late ? <strong>{row.deadline}</strong> : row.deadline}</>}</span>
        </li>
      ))}
    </ul>
  );
}

export function QueryRecordsAnswer({ records }: { records: QueryRecords }) {
  const { summary, rows, more, view, view_count: held, start = 0, caution = [], how = [], kinds = [] } = records;
  const [headline, ...said] = summary.split("\n").filter(Boolean);
  const list = rows.length > 1;
  const notes = said.filter((line) => !caution.includes(line) && !how.includes(line) && !(list && line.includes(OVER)));
  const over = list && said.find((line) => line.includes(OVER)); // whose questions were counted stays in view
  const open = start > 0 ? start : CARDS;
  const left = rows.length - Math.min(open, rows.length);
  const total = kinds.reduce((sum, k) => sum + k.count, 0);
  return (
    <section aria-label="Technical queries" {...{ [SCROLL_START]: "" }} className="insight">
      <Markdown className="insight__head" text={headline ?? ""} />
      {notes.length > 0 && <Markdown className="insight__text mt-3" text={notes.join("\n\n")} />}
      {kinds.length > 1 && total > CARDS && <InsightBar title="" parts={kinds.map((k) => ({ label: KINDS[k.kind] ?? k.kind, count: k.count }))} />}
      {start > 0 && <h3 className="insight__label">Start with {start === 1 ? "this one" : `these ${start}`}</h3>}
      {rows.length > 0 && <Cards rows={rows.slice(0, open)} label={start > 0 ? "Start with" : "Queries in this answer"} />}
      {left > 0 && (
        <details>
          <summary>{more > 0 ? `Show the next ${left} (${left + more} are left)` : `Show ${left} more`}</summary>
          <Rows rows={rows.slice(open)} label="The others" />
        </details>
      )}
      {caution.length > 0 && <Markdown className="insight__call" text={caution.join("\n\n")} />}
      {how.length > 0 && <details><summary>How this was counted</summary><Markdown className="insight__text" text={how.join("\n\n")} /></details>}
      <p className="insight__foot">
        <a href={view ? `${PAGE}?show=${view}` : PAGE}>{view === "waiting" ? "Open the list of replies for an engineer to check" : view ? `Open the ${VIEW_WORDS[view] ?? view} list` : "Open Technical Queries and CFCs"}</a>
        {view && held !== null ? ` (${held}, TQs and CFCs together)` : ""}
        {more > 0 ? `. ${more} of this answer ${more === 1 ? "is" : "are"} only shown there.` : ""}
        {over && <span className="insight__small">{more > 0 || view ? " " : ". "}{over}</span>}
      </p>
    </section>
  );
}

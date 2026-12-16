/**
 * The general review's comment CARDS (order 14, the planner's target design of 18 Nov 2026, owner: "not easy to read").
 *
 * One FLAT card per problem (owner's picture, 28 Nov 2026): a one-line title and a severity badge, then WE ASK first, PAPER SAYS, RULE SAYS, "Applies to" chips
 * (one per place, each opens that page), the quotes folded under "Show the source text", and the mark "AI, to be checked" with how the card was
 * proven. The severity is the server's (decided by code from the points, never from the wording); nothing is computed here. The summary
 * tiles filter the list; "Please confirm" cards are the confirmations, not sent, in their own closed part.
 *
 * Each card has Accept / Edit / Reject: the engineer's decision, stored append-only on the server (the latest one is shown; the earlier
 * ones stay). Edit needs the engineer's text, Reject a one-line reason. Only a signed-in user who may read the
 * paper can decide; the server's own sentence is shown when it refuses. No contractor copy follows from a decision here.
 */
import { useEffect, useMemo, useState } from "react";

import { type CommentDecision, type DecisionState, type GeneralLine, type GeneralReview, type Severity, generalReview } from "../../../api/generalReview";
import { joinedLines } from "./joined";
import { CardFlags } from "./CardFlags";
import { dayTimeWords } from "../workspace/landing/dateWords";
import { Button, LinkButton, ShowMore, Small, Tag, Tiles } from "../../kit/Kit";
import { useViewLine } from "../sides";

export const SEVERITIES: Severity[] = ["Must fix", "Check a value", "Missing information", "Clarification question", "Recommendation", "Please confirm"];

/** Text label always shown beside the colour (colour is never the only signal). */
const TONE: Record<Severity, { badge: string; edge: string }> = {
  "Must fix": { badge: "border-pill-fail-border bg-pill-fail-bg text-pill-fail-fg", edge: "border-l-pill-fail-border" },
  "Check a value": { badge: "border-pill-review-border bg-pill-review-bg text-pill-review-fg", edge: "border-l-pill-review-border" },
  "Missing information": { badge: "border-pill-cond-border bg-pill-cond-bg text-pill-cond-fg", edge: "border-l-pill-cond-border" },
  "Clarification question": { badge: "border-signal-400 bg-ink-700 text-slateish-100", edge: "border-l-signal-400" },
  "Recommendation": { badge: "border-dashed border-ink-500 bg-ink-950 text-slateish-200", edge: "border-l-ink-600" },
  "Please confirm": { badge: "border-ink-500 bg-ink-700 text-slateish-200", edge: "border-l-ink-500" },
};

export function hasCard(line: GeneralLine): boolean {
  return line.severity != null && !!line.title;
}

function pagesWords(line: GeneralLine): string {
  const pages = [...new Set((line.applies_to ?? []).map((a) => a.page).filter((p): p is number => p != null))].sort((a, b) => a - b);
  if (pages.length === 0) return "";
  return pages.length === 1 ? `page ${pages[0]}` : `pages ${pages.join(", ")}`;
}

/** One part of the flat card: its name, then its words, on one row (stacked on a narrow screen). No box inside the card. */
function Part({ label, children }: { label: string; children: string }) {
  if (!children) return null; // a part the card does not have renders as nothing
  return (
    <div className="grid gap-x-3 sm:grid-cols-[6.5rem_minmax(0,1fr)]">
      <dt className="text-sm text-slateish-300">{label}</dt>
      <dd className="whitespace-pre-line text-sm text-slateish-100">{children}</dd>
    </div>
  );
}

/** Said ONCE at the top of a signed review (owner, 28 Nov 2026); each button then carries only the short mark below. */
export const SIGNED_MARK = "This undoes the sign-off";

const CHIPS_SHOWN = 12;
const CHIP_VALUE = 36;
/** A long value is cut with a mark; the whole text is under "Show the source text" and in the chip's title. */
const clip = (v: string) => (v.length > CHIP_VALUE ? `${v.slice(0, CHIP_VALUE)}…` : v);
const MIN_REASON = 10;

export type DecideFn = (line: GeneralLine, state: DecisionState, text?: string, reason?: string) => Promise<string | null>;

/** The decision on a card: what the engineer decided (by whom, when), and the three buttons. Edit and Reject ask for what they need. */
function DecisionBar({ line, decision, onDecide, signed = false }: { line: GeneralLine; decision: CommentDecision | null | undefined; onDecide: DecideFn;
  /** The review is signed off: a click here changes a signed sheet, so each button carries the short mark. */
  signed?: boolean }) {
  const mark = signed ? <span aria-hidden="true" data-testid="card-signed-mark"> *</span> : null;
  const why = signed ? SIGNED_MARK : undefined;
  const [open, setOpen] = useState<"edit" | "reject" | null>(null);
  const [text, setText] = useState(line.we_ask ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function send(state: DecisionState) {
    setBusy(true);
    setProblem(null);
    const bad = await onDecide(line, state, state === "edit" ? text : undefined, state === "reject" ? reason : undefined);
    setBusy(false);
    if (bad) setProblem(bad);
    else setOpen(null);
  }

  const tone = decision?.state === "reject" ? "text-pill-fail-fg" : decision ? "text-pill-pass-fg" : "text-slateish-400";
  return (
    <div data-testid="card-decision" className="space-y-2 border-t border-ink-600 pt-3">
      <div className="flex flex-wrap items-center gap-2">
        {decision ? (
          <p data-testid="card-decision-state" className={`text-sm ${tone}`}>
            <strong>{decision.words}</strong> by {decision.by}, {dayTimeWords(decision.at)}
            {decision.state === "edit" && decision.text ? <span className="block text-slateish-200">Engineer's text: {decision.text}</span> : null}
            {decision.warning ? <span data-testid="card-edit-warning" className="block text-warn-500">{decision.warning}</span> : null}
            {decision.state === "reject" && decision.reason ? <span className="block text-slateish-200">Reason: {decision.reason}</span> : null}
            {decision.revisions > 1 ? <span className="ml-2 text-xs text-slateish-400">({decision.revisions} decisions on record; the latest counts)</span> : null}
          </p>
        ) : <p className="text-sm text-slateish-400">Not decided yet</p>}
        <span className="ml-auto flex gap-1.5">
          <Button variant={signed ? "secondary" : "primary"} size="sm" disabled={busy} title={why} onClick={() => void send("accept")}>Accept{mark}</Button>
          <Button variant="secondary" size="sm" disabled={busy} title={why} onClick={() => { setOpen(open === "edit" ? null : "edit"); setProblem(null); }}>Edit{mark}</Button>
          <Button variant="secondary" size="sm" disabled={busy} title={why} onClick={() => { setOpen(open === "reject" ? null : "reject"); setProblem(null); }}>Reject{mark}</Button>
        </span>
      </div>
      {open === "edit" && (
        <div className="space-y-1">
          <label className="block text-xs text-slateish-400" htmlFor={`edit-${line.n}`}>Your text for this comment</label>
          {line.edit_note ? <p data-testid="card-edit-note" className="text-xs text-slateish-200">{line.edit_note}</p> : null}
          <textarea id={`edit-${line.n}`} value={text} onChange={(e) => setText(e.target.value)} rows={3}
            className="w-full rounded-[var(--radius-sm)] border border-ink-500 bg-ink-850 p-2 text-sm text-slateish-100" />
          <div className="flex gap-2">
            <Button variant="primary" size="sm" disabled={busy || !text.trim()} onClick={() => void send("edit")}>Save my text</Button>
            <LinkButton tone="inherit" size="sm" onClick={() => setOpen(null)}>Cancel</LinkButton>
          </div>
        </div>
      )}
      {open === "reject" && (
        <div className="space-y-1">
          <label className="block text-xs text-slateish-400" htmlFor={`reject-${line.n}`}>One line: why this comment is rejected</label>
          <input id={`reject-${line.n}`} value={reason} onChange={(e) => setReason(e.target.value)}
            className="w-full rounded-[var(--radius-sm)] border border-ink-500 bg-ink-850 p-2 text-sm text-slateish-100" />
          <div className="flex gap-2">
            <Button variant="primary" size="sm" disabled={busy || reason.trim().length < MIN_REASON} onClick={() => void send("reject")}>Save rejection</Button>
            <LinkButton tone="inherit" size="sm" onClick={() => setOpen(null)}>Cancel</LinkButton>
          </div>
        </div>
      )}
      {problem && <p role="alert" data-testid="card-decision-problem" className="text-sm text-danger-500">{problem}</p>}
    </div>
  );
}

export function CommentCard({ line, mark, onViewPage, decision, onDecide, signed = false, joined = [] }: {
  line: GeneralLine; mark: string; onViewPage: (page: number) => void; decision?: CommentDecision | null; onDecide?: DecideFn; signed?: boolean;
  /** The points of a comment joined from several lines of one point (`joinedLines`): each listed with its page. */
  joined?: GeneralLine[];
}) {
  const view = useViewLine(onViewPage); // the side-by-side view where the page owns one
  const sev = (line.severity ?? "Check a value") as Severity;
  const tone = TONE[sev] ?? TONE["Check a value"];
  const places = line.applies_to ?? [];
  const [allChips, setAllChips] = useState(false);
  const shownPlaces = allChips ? places : places.slice(0, CHIPS_SHOWN);
  // every member's quote with ITS OWN page (older runs carry one quote on the place: it goes with the place's page)
  const quotes = places.flatMap((a) => (a.quotes && a.quotes.length > 0 ? a.quotes : a.quote ? [{ page: a.page ?? null, quote: a.quote }] : []));
  return (
    <li data-testid="general-row" data-severity={sev} className={`space-y-3 rounded-[var(--radius-md)] border border-ink-600 border-l-4 bg-ink-800 p-4 ${tone.edge}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs text-slateish-300">Comment {line.n}{pagesWords(line) || line.field ? ` · ${pagesWords(line) || line.field}` : ""}</p>
          <h3 data-testid="card-title" className="text-base font-semibold text-slateish-100">{line.title}</h3>
          {/* one issue of a grouped comment: shown with its group, decided on its own */}
          {line.issue_group && <p data-testid="card-group" className="text-xs text-slateish-300">Part {line.issue_group.index} of {line.issue_group.of} of one grouped comment. Each part is accepted or rejected on its own.</p>}
        </div>
        <span className="flex flex-wrap items-center gap-1.5">
          {/* how the finding is known, beside its class (null on a review signed before it: nothing is drawn) */}
          {line.basis && <Tag testId="card-basis">{line.basis}</Tag>}
          <span data-testid="card-severity" className={`rounded-full border px-3 py-0.5 text-xs font-semibold ${tone.badge}`}>{sev}</span>
        </span>
      </div>
      {/* the answer first: what we ask, then what the paper says and what the rule says (owner's picture, 28 Nov 2026) */}
      {/* a paper the COMPANY issued: its ask opens with "Contract gap for COMPANY", never "We ask" (no contractor answers it) */}
      {line.we_ask && <p data-testid="card-ask" className="text-sm font-semibold text-slateish-100">{line.audience !== "company" && <span>We ask: </span>}<span className="whitespace-pre-line">{line.we_ask}</span></p>}
      <dl className="space-y-1">
        <Part label="Paper says">{line.paper_says ?? ""}</Part>
        <Part label="Rule says">{line.rule_says ?? ""}</Part>
      </dl>
      {places.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <em className="mr-1 not-italic text-slateish-400">Applies to</em>
          {shownPlaces.map((a, i) => {
            const name = a.tag || a.field;
            const value = a.value ? clip(a.value) : "";
            const label = [name, value].filter(Boolean).join(" · ");
            const pages = a.pages && a.pages.length > 0 ? a.pages : a.page != null ? [a.page] : [];
            const title = (p: number) => `Open page ${p}${a.field ? `: ${a.field}` : ""}${a.value ? `: ${a.value}` : ""}`;
            const cls = "rounded-[var(--radius-sm)] border border-ink-500 px-2 py-0.5 text-slateish-200";
            if (pages.length === 1) {
              return <button key={i} type="button" aria-label={`page ${pages[0]}`} title={title(pages[0])} onClick={() => view(line, pages[0])}
                className={`${cls} hover:bg-ink-700`}>{[name, `p${pages[0]}`, value].filter(Boolean).join(" · ")}</button>;
            }
            if (pages.length === 0) return <span key={i} className={cls}>{label}</span>;
            // one chip per field: its name once, then a button per page
            return (
              <span key={i} className={`${cls} inline-flex flex-wrap items-center gap-1`} data-testid="chip-field">
                <span>{label}</span>
                {pages.map((p) => (
                  <Button variant="secondary" key={p} aria-label={`page ${p}`} title={title(p)} onClick={() => view(line, p)}>p{p}</Button>
                ))}
              </span>
            );
          })}
          {places.length > CHIPS_SHOWN && (
            <LinkButton tone="action" onClick={() => setAllChips((v) => !v)}>
              {allChips ? "show fewer" : `+${places.length - CHIPS_SHOWN} more`}
            </LinkButton>
          )}
        </div>
      )}
      {joined.length > 1 && (
        <div data-testid="card-joined" className="space-y-1 text-xs text-slateish-300">
          <p>The same point was raised on {joined.length} lines; this one comment covers all of them:</p>
          <ul className="flex flex-wrap gap-1.5">
            {joined.map((m) => (
              <li key={m.n} data-testid="card-joined-line">
                {m.page != null ? (
                  <Button variant="secondary" aria-label={`line ${m.n}, page ${m.page}`} onClick={() => view(line, m.page as number)}>
                    {[`Line ${m.n}`, m.field, `p${m.page}`].filter(Boolean).join(" · ")}
                  </Button>
                ) : (
                  <span className="kit-chip">{[`Line ${m.n}`, m.field, "no page"].filter(Boolean).join(" · ")}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(quotes.length > 0 || line.comment) && (
        <details data-testid="card-evidence" className="text-sm text-slateish-300">
          <summary className="cursor-pointer">Show the source text{quotes.length > 0 ? ` (${quotes.length} quote${quotes.length === 1 ? "" : "s"})` : ""}</summary>
          <div className="mt-2 space-y-2">
            {line.comment && <p data-testid="card-comment" className="whitespace-pre-line text-slateish-200">{line.comment}</p>}
            {quotes.map((a, i) => (
              <blockquote key={i} className="border-l-2 border-ink-500 pl-3 text-xs text-slateish-300" data-testid="card-quote">
                {a.page != null ? <span className="mr-2 text-slateish-400">page {a.page}</span> : null}{a.quote}
              </blockquote>
            ))}
            {line.quote_unverified && <p className="text-xs text-slateish-400">(code could not find this quote on the page)</p>}
          </div>
        </details>
      )}
      <div className="flex flex-wrap items-center gap-2 text-xs text-slateish-400">
        <span data-testid="card-mark" className="rounded-[var(--radius-sm)] border border-dashed border-ink-500 px-2 py-0.5">
          {mark}{line.proven && line.proven !== mark ? ` · ${line.proven}` : ""}
        </span>
        {line.shown_label && <span className="rounded-[var(--radius-sm)] border border-ink-600 px-2 py-0.5">{line.shown_label}</span>}
        {line.paired && (
          <span data-testid="card-paired" className="rounded-[var(--radius-sm)] border border-ink-600 px-2 py-0.5">Values paired by the AI; compared by code</span>
        )}
        {line.cut?.map((c, i) => (
          <span key={i} data-testid="card-cut" className="rounded-[var(--radius-sm)] border border-ink-600 px-2 py-0.5">Part answered on page {(c.pages ?? [c.page]).join(", ")} taken out. Before: {c.before}</span>
        ))}
        <CardFlags flags={line.flags} />
        {line.readers && (
          <span data-testid="card-readers" className="rounded-[var(--radius-sm)] border border-ink-600 px-2 py-0.5"
            title={[line.readers.first && `First reader: ${line.readers.first}`, line.readers.second && `Second reader: ${line.readers.second}`, line.readers.reason].filter(Boolean).join(". ")}>
            Two readers differ{line.readers.first || line.readers.second ? ` (${line.readers.first || "?"} / ${line.readers.second || "?"})` : ""}
          </span>
        )}
      </div>
      {onDecide && <DecisionBar line={line} decision={decision ?? line.decision} onDecide={onDecide} signed={signed} />}
    </li>
  );
}

/** The summary tiles, one per class. A class with no count in the answer (a review signed before the six classes) is left out (null
 *  renders as nothing), never 0. `boundary`: what was counted, said under the tiles (every count states its boundary). */
export function SeverityTiles({ counts, active, onPick, kinds = SEVERITIES, boundary, issued = false }: {
  counts: Partial<Record<Severity, number>> | undefined; active: Severity | null; onPick: (s: Severity | null) => void;
  /** The kinds drawn: the Comments tab leaves "Please confirm" out, because the points to confirm have their own tab. */
  kinds?: Severity[];
  boundary?: string;
  /** The review takes the one definition of issued (CRS output audit A9): a please-confirm question is issued, never "not sent". */
  issued?: boolean;
}) {
  if (!counts) return null;
  return (
    <>
    {/* one even row from the kit's tile grid (H's audit #58, 27 Nov 2026: each box was as wide as its own words) */}
    <Tiles label="How many comments of each kind of problem" testId="severity-tiles">
      {kinds.filter((s) => counts[s] != null).map((s) => (
        <button key={s} type="button" aria-pressed={active === s} onClick={() => onPick(active === s ? null : s)}
          className={`rounded-[var(--radius-md)] border px-3 py-2 text-left ${active === s ? "border-signal-400" : "border-ink-600"} bg-ink-800`}>
          <b className="block text-xl text-slateish-100">{counts[s]}</b>
          <span className="text-xs text-slateish-300">{s}{s === "Please confirm" && !issued ? " (not sent)" : ""}</span>
        </button>
      ))}
    </Tiles>
    {boundary && <div data-testid="severity-tiles-boundary"><Small>Counted over the comments of {boundary}.</Small></div>}
    </>
  );
}

/** Comment cards drawn at first, and added per press of "Show more" (H's audit #59, 27 Nov 2026: 57 cards made a 40,000 px page). */
export const COMMENTS_PAGE = 15;

/** The comments as cards, with the severity and page filters. Lines without a card (an older answer) keep the plain row. */
export function CommentCards({ review, mark, onViewPage, renderPlain, onDecided, part = "comments", signed = false }: {
  review: GeneralReview; mark: string; onViewPage: (page: number) => void; renderPlain: (l: GeneralLine) => React.ReactNode;
  /** Called after a decision was recorded (the sign-off bar re-reads what is still undecided). */
  onDecided?: () => void;
  /** Which tab this is: the comments that are sent, or the points to confirm that are not sent. */
  part?: "comments" | "confirmations";
  /** The review is signed off: every decision button carries the short mark. */
  signed?: boolean;
}) {
  const [severity, setSeverity] = useState<Severity | null>(null);
  const [page, setPage] = useState<number | null>(null);
  const [limit, setLimit] = useState(COMMENTS_PAGE);
  // a new filter starts again from the first cards
  useEffect(() => setLimit(COMMENTS_PAGE), [severity, page]);
  const [decided, setDecided] = useState<Record<string, CommentDecision>>({});
  /** Records one decision on the server; null when it was recorded, else the server's own sentence. The card then shows it. */
  const decide = (part: "comment" | "confirmation"): DecideFn => async (line, state, text, reason) => {
    const res = await generalReview.decide(review.paper_document_id, { run_id: review.run_id, comment: line.n, part, state, text, reason });
    if (!res.ok) return res.error.code === "unauthenticated" ? "Sign in to record a decision." : res.error.message;
    setDecided((was) => ({ ...was, [`${part}:${line.n}`]: res.data.decision }));
    onDecided?.();
    return null;
  };
  const pages = useMemo(() => [...new Set(review.comments.flatMap((c) => (c.applies_to ?? []).map((a) => a.page)).filter((p): p is number => p != null))].sort((a, b) => a - b), [review.comments]);
  const shown = review.comments.filter((c) => (severity == null || c.severity === severity) && (page == null || (c.applies_to ?? []).some((a) => a.page === page)));
  const confirmations = review.confirmations ?? [];
  const asked = review.audience_words?.asked ?? "the vendor";
  const anyCard = review.comments.some(hasCard);
  if (part === "confirmations") {
    return (
      <div className="space-y-3" data-testid="general-confirmations">
        <p className="text-sm text-slateish-200">
          {review.counts.issued
            ? `To confirm (${confirmations.length}): the value is stated and nothing is suspected; ${asked} is asked to confirm it in a please-confirm row. ${review.counts.issued.sentence}`
            : `Points to confirm, not sent (${confirmations.length}): the value is stated and nothing is suspected; ${asked} is only asked to confirm it.`}
        </p>
        {confirmations.length === 0 && <p className="text-sm text-slateish-300">This review has no points to confirm.</p>}
        <ul className="space-y-3">
          {confirmations.map((l) => hasCard(l)
            ? <CommentCard key={`c-${l.n}-${l.item_id}`} line={l} mark={mark} onViewPage={onViewPage} decision={decided[`confirmation:${l.n}`]} onDecide={decide("confirmation")} signed={signed} joined={joinedLines(review, l)} />
            : renderPlain(l))}
        </ul>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      {anyCard && <SeverityTiles counts={review.counts.by_severity} active={severity} onPick={setSeverity} kinds={SEVERITIES.filter((s) => s !== "Please confirm")} boundary={review.counts.boundary} issued={!!review.counts.issued} />}
      {anyCard && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span data-testid="card-filter-count" className="text-slateish-300">{shown.length === review.comments.length && severity == null && page == null ? `All ${shown.length}` : `${shown.length} of ${review.comments.length}`}</span>
          {pages.length > 1 && (
            <select aria-label="Show comments that apply to this page" value={page ?? ""} onChange={(e) => setPage(e.target.value === "" ? null : Number(e.target.value))}
              className="rounded-[var(--radius-sm)] border border-ink-500 bg-ink-850 px-2 py-1 text-sm text-slateish-100">
              <option value="">By page: all</option>
              {pages.map((p) => <option key={p} value={p}>page {p}</option>)}
            </select>
          )}
          {(severity != null || page != null) && <LinkButton tone="action" onClick={() => { setSeverity(null); setPage(null); }}>Clear filters</LinkButton>}
        </div>
      )}
      {shown.length === 0 && <p className="text-sm text-slateish-300">{review.comments.length === 0 ? "This review has no comments." : "No comment matches this filter."}</p>}
      <ul className="space-y-3">{shown.slice(0, limit).map((l) => hasCard(l) ? <CommentCard key={`${l.n}-${l.item_id}`} line={l} mark={mark} onViewPage={onViewPage} decision={decided[`comment:${l.n}`]} onDecide={decide("comment")} signed={signed} joined={joinedLines(review, l)} /> : renderPlain(l))}</ul>
      <ShowMore testId="comments-more" shown={Math.min(limit, shown.length)} total={shown.length} step={COMMENTS_PAGE} onMore={() => setLimit((n) => n + COMMENTS_PAGE)} />
    </div>
  );
}

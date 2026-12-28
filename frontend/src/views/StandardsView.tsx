/**
 * The Standards Library.
 *
 * A DEDICATED LIBRARY OVER THE SAME STORAGE AND THE SAME PERMISSIONS. Every
 * row here is a document in the one database, read under the caller's grants
 * through `GET /api/standards`. "Separate library" is a statement about what a
 * reader sees, never about where the bytes live - there is no second database
 * and no second retrieval path.
 *
 * WHAT IT REFUSES TO SAY:
 *  - A standard with no extracted requirements says **0 extracted**, never
 *    "none required" and never a readiness tick. Zero is a real answer about
 *    what has been read, not a statement about the standard.
 *  - A superseded standard is shown as superseded and stays openable. It is
 *    excluded from SELECTION for new reviews, which is a different question
 *    from whether it may be read - an engineer must still be able to open the
 *    revision a submittal was reviewed against last year.
 *  - Null renders as nothing. Most of these fields are null until someone
 *    records them.
 *
 * Applicability is Phase 3B and is deliberately absent - including from the
 * tab strip, because an empty tab reads as a broken feature rather than an
 * unbuilt one.
 */
import { NEW_LOOK } from "../look";
import { Button, Fold, LinkButton, ShowMore, Small, Stack, StatusChip, Tag } from "../components/kit/Kit";
import { Band, BandSearch, ListBar } from "../components/kit/KitInsight";
import { Doors } from "../components/kit/KitManager";
import { Waiting } from "../components/kit/KitWaiting";
import { PaperSign } from "../components/kit/PaperSign";
import { familyOf as signFamily } from "../components/register/typeFamily";
import { formatWhen } from "../format/when";
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import { DocumentPreview } from "../components/DocumentPreview";
import { ClauseCheckDrafts } from "../components/standards/ClauseCheckDrafts";
import { MissingStandards } from "../components/standards/MissingStandards";
import { StructuredReading } from "../components/standards/StructuredReading";
import { EmptyState, ErrorState, Spinner } from "../components/states";
import { displayName, familyAbout, foundStandards, groupByFamily, kindsLine, setsLine, type Family } from "./standardsLibrary";
import type {
  ApiError, DocumentRecord, StandardRequirement, StandardSearch, StandardSummary,
} from "../types/api";

type Load =
  | { state: "loading" }
  | { state: "error"; error: ApiError; disconnected: boolean }
  | { state: "ready"; standards: StandardSummary[] };

type Tab = "document" | "requirements" | "revisions" | "processing";

const TABS: ReadonlyArray<{ id: Tab; label: string }> = [
  { id: "document", label: "Original document" },
  { id: "requirements", label: "Requirements" },
  { id: "revisions", label: "Revisions" },
  { id: "processing", label: "Details" },
];

/** Rows more per family with each press of "Show more". */
const GROUP_PREVIEW = 25;
/** What stands of each family at first: all families in sight of each other (walk of 25 Dec 2026: 27 screens with 25 each). */
const GROUP_FIRST = 6;
/** With more families than this the page opens with one door a family, and lists only the one that is asked for. */
const FEW = 3;

export function StandardsView({ isAdmin = false, missingFirst = false }: { isAdmin?: boolean;
  /** `/standards?show=missing`: the standards we do not hold stand first, open. */
  missingFirst?: boolean }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [selected, setSelected] = useState<StandardSummary | null>(null);
  const [includeSuperseded, setIncludeSuperseded] = useState(true);
  const [query, setQuery] = useState("");
  // Rows shown per family; the rest wait behind "Show all" so 280 books are not drawn at once.
  // H's audit 27: a family of 272 drew all 272 at once after "Show all"; it now opens 25 more at a time
  const place = useRef<HTMLDivElement>(null);
  // the button that was pressed is gone after the press: the reader goes on at the heading of what came in its place
  const [moved, setMoved] = useState(0);
  useEffect(() => {
    if (moved === 0) return;
    const at = place.current?.querySelector<HTMLElement>("[data-family-title]") ?? place.current?.querySelector<HTMLElement>("#families-title");
    if (!at) return;
    at.tabIndex = -1; at.focus({ preventScroll: true }); at.scrollIntoView?.({ block: "nearest" });
  }, [moved]);
  const [family, setFamily] = useState<Family | null>(null); // the door that was opened; a search looks through all of them
  const [shownOf, setShownOf] = useState<ReadonlyMap<string, number>>(new Map());

  const refresh = useCallback(async () => {
    const result = await api.standards({ include_superseded: includeSuperseded });
    if (result.ok) setLoad({ state: "ready", standards: result.data });
    else setLoad({ state: "error", error: result.error, disconnected: result.disconnected });
  }, [includeSuperseded]);

  useEffect(() => { void refresh(); }, [refresh]);

  // the list answers at once from its own words; the server's word search, which also reads the scope clauses, follows
  const [searched, setSearched] = useState<{ q: string; answer: StandardSearch | null } | null>(null);
  useEffect(() => {
    const q = query.trim();
    if (q === "") return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void api.searchStandards(q.slice(0, 200)).then((r) => { if (!cancelled) setSearched({ q, answer: r.ok ? r.data : null }); });
    }, 200);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [query, load]);

  if (load.state === "loading") return <Waiting label="Loading the standards" shape="page" />;
  if (load.state === "error") {
    return <ErrorState error={load.error} onRetry={() => void refresh()} />;
  }

  // The row the reader opened is a snapshot; after a refresh the list holds
  // the server's current copy (e.g. a changed superseded_by), so prefer it.
  // Fall back to the snapshot when the row is filtered out of the list.
  const current = selected
    ? load.standards.find((s) => s.id === selected.id) ?? selected
    : null;

  const done = searched !== null && searched.q === query.trim();
  const answer = done ? searched.answer : null; // null when done: this server could not search, the list's own words answer alone
  const matches = foundStandards(load.standards, query, answer);
  const byServer = answer !== null && matches.length > 0 && matches[0].id === answer.ids.find((id) => load.standards.some((s) => s.id === id));
  const waiting = load.standards.filter((s) => s.held_for_confirmation).length;
  const waitingSets = load.standards.filter((s) => s.held_for_confirmation && s.set_kind).length;
  const all = groupByFamily(load.standards), asked = query.trim() !== "", doors = NEW_LOOK && all.length > FEW && !asked;
  const chosen = doors ? all.filter((g) => g.family === family) : [];
  const found = groupByFamily(matches, answer !== null), groups = doors ? chosen : found;
  const seen = new Set<string>(), twins = new Set<string>();
  for (const x of load.standards) { const w = sameWords(x); if (seen.has(w)) twins.add(w); seen.add(w); }
  const familyTotals = new Map(all.map((g) => [g.family, g.rows.length]));

  // it opens under the row that was pressed (walk of 24 Dec 2026: it opened below the whole library, so a press seemed to do nothing);
  // a row that a search has taken away leaves its standard open above the list
  const detail = current ? (
    <StandardDetail key={current.id} standard={current} isAdmin={isAdmin} onClose={() => setSelected(null)} onChanged={() => void refresh()} />
  ) : null;
  const limitOf = (group: { family: string; rows: readonly StandardSummary[] }) => (asked ? group.rows.length : (shownOf.get(group.family) ?? (doors ? GROUP_PREVIEW : GROUP_FIRST)));
  const inSight = current !== null && groups.some((group) => group.rows.slice(0, limitOf(group)).some((s) => s.id === current.id));

  // the list's own words answer at once, the whole answer follows: a part of it is never counted as if it were all
  const searching = asked && !done;
  const shownWords = searching ? "Searching" : matches.length === load.standards.length
    ? `${load.standards.length.toLocaleString()} in your library${setsLine(load.standards) ? `: ${setsLine(load.standards)}` : ""}`
    : `${matches.length.toLocaleString()} of ${load.standards.length.toLocaleString()} in your library match`;
  const toggle = <Button size="sm" aria-pressed={includeSuperseded} onClick={() => setIncludeSuperseded((v) => !v)}>Show superseded</Button>;
  const waitingWords = `${waiting.toLocaleString("en-US")} of these ${waiting === 1 ? "waits" : "wait"} for an administrator${waitingSets > 0 ? `, ${waitingSets === waiting ? "all" : waitingSets.toLocaleString("en-US")} of them drawings and forms` : ""}. Everyone can read and search them; a review uses one only after it is confirmed.`;
  const kinds = kindsLine(load.standards);
  const list = (
    <>
          {byServer && answer.read_as.length > 0 && (
            <p className="text-sm text-slateish-300">{answer.read_as.map((w) => `"${w.typed}" was read as "${w.read}".`).join(" ")}</p>
          )}
          {byServer && (answer.also ?? []).length > 0 && (
            <p className="text-sm text-slateish-300">Also looked for {(answer.also ?? []).map((w) => `"${w.read}"`).join(" and ")}: engineers use it for the same thing.</p>
          )}
          {byServer && answer.partial_match && (
            <p className="text-sm text-slateish-300">No standard has all of these words. These have all but one.</p>
          )}
          {query.trim() !== "" && done && answer === null && (
            <p className="text-sm text-slateish-300">Only numbers, titles and file names were searched. What each standard covers could not be searched now.</p>
          )}
          {!inSight && detail}
          {searching ? <p className="text-sm text-slateish-300">{matches.length === 0 ? "Searching." : "Still searching. More can follow, and the order can change."}</p>
            : matches.length === 0 ? <p className="text-sm text-slateish-300">No standard matches your search.</p> : null}
          {groups.map((group) => {
            const shown = group.rows.slice(0, limitOf(group));
            return (
              <section key={group.family} aria-label={`${group.family} standards`} className="flex flex-col gap-2">
                <h3 data-family-title className="text-sm font-medium opacity-80">
                  {group.family}{familyAbout(group.family) ? `, ${familyAbout(group.family)}` : ""}{" "}
                  {searching ? null : <span className="font-normal opacity-70">
                    ({query.trim() !== ""
                      ? `${group.rows.length.toLocaleString()} of ${(familyTotals.get(group.family) ?? group.rows.length).toLocaleString()} match`
                      : group.rows.length.toLocaleString()})
                  </span>}
                </h3>
                <ul className="flex flex-col gap-2">
                  {shown.map((standard) => (
                    <li key={standard.id}>
                      <StandardRow standard={standard} twin={twins.has(sameWords(standard))} open={current?.id === standard.id} onOpen={() => setSelected(current?.id === standard.id ? null : standard)} />
                      {current?.id === standard.id ? detail : null}
                    </li>
                  ))}
                </ul>
                {/* the kit's one "show more" part (A's ShowMore, 27 Nov 2026): the family is named by its section */}
                <ShowMore shown={shown.length} total={group.rows.length} step={GROUP_PREVIEW}
                  onMore={() => setShownOf(new Map(shownOf).set(group.family, shown.length + GROUP_PREVIEW))} />
              </section>
            );
          })}
    </>
  );
  const none = <EmptyState title="No standards yet" hint="Documents marked Company standard by an administrator appear here." />;

  if (NEW_LOOK) {
    return (
      <>
        <Band titleId="standards-title" title="Standards Library" lead={<span data-testid="standards-summary">Find a standard by its number or subject, then open it to read what it asks for.</span>}>
          {load.standards.length > 0 ? <BandSearch id="standards-find" label="Search the standards library" value={query} placeholder="For example: pressure vessels, coating, or a number" onChange={setQuery} /> : null}
        </Band>
        <div className="kit-manager">
          <div ref={place} className="flex flex-col gap-4">
            {missingFirst ? <MissingStandards open /> : null}
            {load.standards.length === 0 ? none : (
              <>
                <ListBar label="What the list holds" views={toggle}>
                  <span data-testid="standards-shown">{shownWords}{includeSuperseded ? "" : ". Superseded ones are left out"}</span>
                  {chosen.length > 0 ? <>{" "}<LinkButton tone="action" onClick={() => { setFamily(null); setSelected(null); setMoved((n) => n + 1); }}>All families</LinkButton></> : null}
                </ListBar>
                {doors && chosen.length === 0 ? (
                  <Doors id="families-title" title="Which standards do you look for?" doors={all.map((g) => ({ key: g.family, name: g.family === "Other" ? "Others" : g.family, value: g.rows.length,
                    sign: <PaperSign type="standard" family={signFamily("standard")} />, words: familyAbout(g.family) || undefined, onOpen: () => { setFamily(g.family); setSelected(null); setMoved((n) => n + 1); } }))} />
                ) : null}
                {list}
                {/* what is worth knowing once, not every time: under the list (walk of 25 Dec 2026: the top was full of notes for an administrator) */}
                <Fold title="What the marks in this list mean" testId="standards-notes">
                  <Stack gap={2}>
                    <Small><span data-testid="standards-in-force">Superseded: replaced by a newer one. Two rows with one number can be two editions; the app does not say which one governs.</span></Small>
                    <Small><span data-testid="standards-to-confirm-note">To confirm: not yet confirmed by an engineer.</span></Small>
                    {waiting > 0 ? <Small>Reviews do not use it yet: an administrator has not confirmed it as a standard. Everyone can read and search it.</Small> : null}
                    {kinds ? <Small><span data-testid="standards-kinds">{kinds}</span></Small> : null}
                    {waiting > 0 && !isAdmin ? <Small><span data-testid="standards-waiting">{waitingWords}</span></Small> : null}
                  </Stack>
                </Fold>
                {waiting > 0 && isAdmin ? (
                  <Fold title={`For the administrator: ${waiting.toLocaleString("en-US")} to confirm`} testId="standards-admin">
                    <Small><span data-testid="standards-waiting">{waitingWords}</span> <a className="kit-link kit-link--action" href="/admin">Open Administration to look at them</a></Small>
                  </Fold>
                ) : null}
              </>
            )}
            {missingFirst ? null : <MissingStandards />}
            <ClauseCheckDrafts isAdmin={isAdmin} />
          </div>
        </div>
      </>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-medium">Standards Library</h1>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={includeSuperseded} onChange={(e) => setIncludeSuperseded(e.target.checked)} />
          Show superseded
        </label>
      </header>
      {missingFirst ? <MissingStandards open /> : null}
      {load.standards.length === 0 ? none : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Any words: subject, title or number" aria-label="Search the standards library"
              className="w-full max-w-md rounded border border-white/10 bg-white/[0.02] px-3 py-1.5 text-sm" />
            <p className="text-xs opacity-70" data-testid="standards-shown">{shownWords}</p>
          </div>
          {list}
        </>
      )}
      {missingFirst ? null : <MissingStandards />}
      <ClauseCheckDrafts isAdmin={isAdmin} />
    </div>
  );
}

/** What a row says of a standard, to find two that read the same. */
const sameWords = (s: StandardSummary) => [displayName(s), s.title || s.shown_title, s.revision, s.effective_date].join("|");

/** One row of the library. */
function StandardRow({
  standard, twin = false, open, onOpen,
}: { standard: StandardSummary; /** Another row reads the same: only the file name tells them apart. */ twin?: boolean; open: boolean; onOpen: () => void }) {
  const said = standard.title || standard.shown_title, title = said && said !== displayName(standard) ? said : null;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-expanded={open}
      // the kit's full-width row in the new look (H's audit 73: boxed in dark, plain in light; the row keeps its own element)
      className={NEW_LOOK ? "kit-row-btn" : "w-full rounded border border-white/10 bg-white/[0.02] p-3 text-left"}
    >
      <div className="flex flex-wrap items-center gap-2">
        {/* The number is how an engineer names a standard. Falls back to the
            filename rather than rendering an empty heading. */}
        <span className="font-medium">{displayName(standard)}</span>
        {NEW_LOOK && title ? <span className="text-sm text-slateish-200">{title}</span> : null}
        {standard.revision && (
          NEW_LOOK ? <Tag>Rev {standard.revision}</Tag> : <span className="rounded bg-white/10 px-2 py-0.5 text-xs">Rev {standard.revision}</span>
        )}
        {/* SAID ONCE, NOT ON EVERY ROW (owner, 27 Nov 2026 10:25): "Active" was on all 272 rows; the list says once that a book is in
            force unless marked, and only a superseded book carries a chip */}
        {NEW_LOOK && standard.held_for_confirmation ? <Tag>Reviews do not use it yet</Tag> : null}
        {NEW_LOOK ? (standard.superseded ? <StatusChip word="Superseded" /> : null) : standard.superseded ? (
          <span className="rounded bg-warn-500/20 px-2 py-0.5 text-xs text-warn-500">
            Superseded
          </span>
        ) : (
          <span className="rounded bg-signal-500/20 px-2 py-0.5 text-xs text-signal-400">
            Active
          </span>
        )}
        {/* THE CANONICAL SPELLING, WITH THE DOCUMENT'S OWN IN THE TOOLTIP.
            "Non-metallic" and "Nonmetallic" are one discipline written two
            ways, and a library that lists both teaches a reader they are two.
            The raw value is still reachable, because it is what the cover
            page actually says - and the tooltip appears ONLY when the two
            differ, so an unmapped value carries no pointless hover. */}
        {!NEW_LOOK && (standard.discipline_canonical || standard.discipline) && (
          <span
            className="rounded bg-white/5 px-2 py-0.5 text-xs"
            title={
              standard.discipline
              && standard.discipline_canonical
              && standard.discipline !== standard.discipline_canonical
                ? `Discipline in the standard: ${standard.discipline}`
                : undefined
            }
          >
            {standard.discipline_canonical || standard.discipline}
          </span>
        )}
      </div>
      {!NEW_LOOK && title && <p className="mt-1 text-sm text-slateish-300">{title}</p>}
      {/* the file's name only when nothing else names the paper; it always stands under "Details". Before: only when it says more than the title above (C's walk: "File: x.pdf" under the title "x" on every row) */}
      {standard.filename.replace(/\.(pdf|docx?|xlsx?)$/i, "") !== displayName(standard) && (!NEW_LOOK || twin || !title) && (
        <p className="mt-1 text-sm text-slateish-300">File: {standard.filename}</p>
      )}
      <p className="mt-1 text-sm text-slateish-300">
        {/* H's audit 23: the committee always on this line, so rows never jump between "beside the name" and "below it" */}
        {NEW_LOOK && (standard.discipline_canonical || standard.discipline) && (
          <span title={standard.discipline && standard.discipline_canonical && standard.discipline !== standard.discipline_canonical ? `Discipline in the standard: ${standard.discipline}` : undefined}>
            {standard.discipline_canonical || standard.discipline} ·{" "}
          </span>
        )}
        {standard.effective_date && <>Effective {formatWhen(standard.effective_date)} · </>}
        {/* ZERO IS A REAL ANSWER and is worded as one. "0 requirements" would
            read as "this standard requires nothing". */}
        {standard.requirement_count === 0
          ? "No requirements read yet"
          : `${standard.requirement_count} requirement${standard.requirement_count === 1 ? "" : "s"}`}
        {/* the sentence is said ONCE at the top of the list (owner, 7 Dec 2026); each standard carries only a small badge */}
        {standard.awaiting_verification > 0 && (
          <span className="kit-chip kit-chip--check ms-2" title="Not yet confirmed by an engineer" data-testid="to-confirm-badge">
            {confirmWords(standard.requirement_count, standard.awaiting_verification)}
          </span>
        )}
      </p>
    </button>
  );
}

/** The badge beside a standard's requirement count, in a manager's words: how many an engineer has checked and how many wait.
 *  "1700 to confirm" next to "1709 requirements" read as "not usable" (walk 22 Dec 2026). */
export function confirmWords(total: number, waiting: number): string {
  const n = (v: number) => v.toLocaleString("en-US");
  if (total > 0 && waiting < total) return `${n(total - waiting)} checked, ${n(waiting)} awaiting an engineer`;
  return `${n(waiting)} awaiting an engineer's check`;
}

function StandardDetail({
  standard, isAdmin, onClose, onChanged,
}: {
  standard: StandardSummary;
  isAdmin: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [tab, setTab] = useState<Tab>("requirements");
  const top = useRef<HTMLElement>(null);
  useEffect(() => { top.current?.scrollIntoView?.({ block: "nearest" }); }, []);

  return (
    <section
      ref={top}
      aria-label={`Standard ${standard.document_number || standard.filename}`}
      className={NEW_LOOK ? "kit-card mt-2 scroll-mt-4" : "rounded border border-white/15 p-3"}
    >
      <header className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-medium">
          {standard.document_number || standard.filename}
        </h3>
        <button type="button" onClick={onClose} className="text-xs underline">
          Close
        </button>
      </header>

      <div role="tablist" aria-label="Standard detail" className="mt-2 flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`rounded px-2 py-1 text-xs ${tab === t.id ? "bg-white/15" : "bg-white/5"}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="mt-3">
        {tab === "document" && (
          <DocumentPreview doc={asDocument(standard)} />
        )}
        {tab === "requirements" && (
          <RequirementsTab standard={standard} isAdmin={isAdmin} onExtracted={onChanged} />
        )}
        {tab === "revisions" && <RevisionsTab standard={standard} isAdmin={isAdmin} onChanged={onChanged} />}
        {tab === "processing" && <ProcessingTab standard={standard} />}
      </div>
    </section>
  );
}

/** The library row carries only what the list needs; the preview wants a
 *  document. Built here rather than fetched again, and every field the preview
 *  does not read is left at its honest empty value. */
function asDocument(standard: StandardSummary): DocumentRecord {
  return {
    id: standard.id, filename: standard.filename, sha256: "", size_bytes: 0,
    page_count: standard.page_count, pages_done: 0, chunk_count: 0,
    chunk_count_total: 0, disciplines: [], embedded_count: 0,
    status: standard.status, needs_ocr_pages: 0, recognised_pages: 0,
    equation_pages: 0, error: null, uploaded_at: standard.uploaded_at,
    indexed_at: null, title: standard.title, revision: standard.revision,
    document_number: standard.document_number, document_role: "COMPANY_STANDARD",
    superseded_by: standard.superseded_by, superseded_by_unreadable: standard.superseded_by_unreadable,
  };
}

/** A tab whose list could not be loaded says so - to everyone who can see the
 *  tab, not only to admins - instead of spinning forever (audit 2026-09-30).
 *  A failed load is not an empty list. */
function TabLoadError({ what, message }: { what: string; message: string }) {
  return (
    <p role="alert" className="rounded border border-danger-500/40 bg-danger-500/10 p-2 text-xs text-danger-500">
      The {what} of this standard did not load: {message}. The list may not be
      empty. Close the standard and open it again.
    </p>
  );
}

function RequirementsTab({
  standard, isAdmin, onExtracted,
}: { standard: StandardSummary; isAdmin: boolean; onExtracted: () => void }) {
  const [rows, setRows] = useState<StandardRequirement[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const result = await api.standardRequirements(standard.id);
    if (result.ok) {
      setRows(result.data);
      setLoadError(null);
    } else {
      setLoadError(result.error.message);
    }
  }, [standard.id]);

  useEffect(() => { void load(); }, [load]);

  const extract = async () => {
    setBusy(true); setError(null);
    const result = await api.extractStandardRequirements(standard.id);
    setBusy(false);
    if (!result.ok) { setError(result.error.message); return; }
    await load();
    onExtracted();
  };

  if (rows === null) {
    return loadError !== null
      ? <TabLoadError what="requirements" message={loadError} />
      : <Spinner />;
  }

  return (
    <div className="flex flex-col gap-3">
      {loadError !== null && <TabLoadError what="requirements" message={loadError} />}
      {isAdmin && (
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => void extract()}
            disabled={busy}
            className="rounded bg-white/15 px-3 py-1 text-xs disabled:opacity-50"
          >
            {busy ? "Reading the standard…" : "Read the requirements"}
          </button>
          {error && <span role="alert" className="text-xs text-warn-500">{error}</span>}
        </div>
      )}

      {rows.length === 0 ? (
        // NOT "this standard has no requirements". It has not been read yet,
        // and those are completely different statements.
        <p className="text-xs opacity-70">
          The requirements of this standard have not been read yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {rows.map((row) => (
            <li key={row.id} className="rounded border border-white/10 p-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                {/* A clause the parser could not identify renders as exactly
                    that. Never a guessed number. */}
                <span className="font-mono">
                  {row.clause ?? "Clause number not found"}
                </span>
                {row.page != null && <span className="opacity-70">page {row.page}</span>}
                {row.needs_verification && (
                  <span className="kit-chip kit-chip--check" title="Waiting for an engineer to check">
                    To confirm
                  </span>
                )}
                {/* #597: WHY, when it is not simply a low confidence. The row
                    is kept and shown; it is only kept out of reviews. */}
                {row.needs_verification_reason === "text_quality" && (
                  <span className="rounded bg-warn-500/20 px-2 py-0.5 text-warn-500">
                    The text looks garbled or mirrored
                  </span>
                )}
                {/* #596: a definition is shown, never reviewed or counted. */}
                {row.requirement_type === "definition" && (
                  <span className="rounded bg-white/10 px-2 py-0.5 opacity-80">
                    Definition, not a requirement
                  </span>
                )}
                {row.extraction_method === "extracted" && !row.confirmed_by && !row.needs_verification && (
                  <span className="kit-chip kit-chip--check" title="Not yet confirmed by an engineer">
                    To confirm
                  </span>
                )}
                {!row.citation_resolves && (
                  <span role="alert" className="rounded bg-danger-500/20 px-2 py-0.5 text-danger-500">
                    The clause it points to has moved. Read the requirements again.
                  </span>
                )}
              </div>
              {/* The quoted clause stays the primary content; the structured
                  reading below it is secondary and labelled a machine guess. */}
              <p className="mt-1">{row.requirement_text}</p>
              <StructuredReading row={row} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RevisionsTab({
  standard, isAdmin, onChanged,
}: { standard: StandardSummary; isAdmin: boolean; onChanged: () => void }) {
  const [rows, setRows] = useState<StandardSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const result = await api.standardRevisions(standard.id);
    if (result.ok) {
      setRows(result.data);
      setLoadError(null);
    } else {
      setLoadError(result.error.message);
    }
  }, [standard.id]);

  useEffect(() => { void load(); }, [load]);

  const supersede = async (by: string | null) => {
    setError(null);
    const result = await api.supersedeStandard(standard.id, by);
    if (!result.ok) { setError(result.error.message); return; }
    await load();
    onChanged();
  };

  if (rows === null) {
    return loadError !== null
      ? <TabLoadError what="revisions" message={loadError} />
      : <Spinner />;
  }

  const others = rows.filter((r) => r.id !== standard.id);

  return (
    <div className="flex flex-col gap-3">
      {loadError !== null && <TabLoadError what="revisions" message={loadError} />}
      {rows.length <= 1 && (
        <p className="text-xs opacity-70">
          No other revisions of this standard number are in the library.
        </p>
      )}
      <ul className="flex flex-col gap-1">
        {rows.map((row) => (
          <li key={row.id} className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-mono">{row.revision ?? "revision not recorded"}</span>
            {row.effective_date && <span className="opacity-70">{formatWhen(row.effective_date)}</span>}
            {row.superseded ? (
              <span className="text-warn-500">superseded</span>
            ) : (
              <span className="text-signal-400">active</span>
            )}
            {row.id === standard.id && <span className="opacity-60">(this one)</span>}
          </li>
        ))}
      </ul>

      {isAdmin && (
        <div className="flex flex-col gap-2 border-t border-white/10 pt-2">
          {standard.superseded_by_unreadable ? (
            // rule 5: the replacement is one this person cannot open; shown, never offered to change or clear
            <p className="text-xs" data-testid="superseded-by-hidden">
              <span className="opacity-80">Superseded by: </span>a document you cannot open
            </p>
          ) : (
          <label className="flex flex-col gap-1 text-xs">
            <span className="opacity-80">Superseded by</span>
            <select
              aria-label="Superseded by"
              value={standard.superseded_by ?? ""}
              onChange={(e) => void supersede(e.target.value === "" ? null : e.target.value)}
              className="rounded border border-white/15 bg-transparent px-2 py-1"
            >
              <option value="">Not superseded</option>
              {others.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.document_number || row.filename}
                  {row.revision ? ` Rev ${row.revision}` : ""}
                </option>
              ))}
            </select>
          </label>
          )}
          <p className="text-xs opacity-70">
            New reviews do not use a superseded standard. You can still open it,
            and earlier comments still point to it.
          </p>
          {error && <span role="alert" className="text-xs text-warn-500">{error}</span>}
        </div>
      )}
    </div>
  );
}

/** A standard's stored status in plain words (H's read of #1986); the stored value stays under Technical detail on the tab. */
const STATUS_WORDS: Record<string, string> = {
  queued: "Waiting to be read", extracting: "Being read", chunking: "Being read", indexing_keyword: "Being read",
  partially_searchable: "Partly ready: some search still running", ready: "Ready", no_searchable_content: "No text could be read",
  failed: "Reading stopped with an error", split_into_parts: "Split into separate documents",
  stopped: "Reading stopped by a person",
};

function ProcessingTab({ standard }: { standard: StandardSummary }) {
  const [clauses, setClauses] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    void api.standardClauses(standard.id).then((result) => {
      if (!cancelled && result.ok) setClauses(result.data.length);
    });
    return () => { cancelled = true; };
  }, [standard.id]);

  return (
    <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
      <Field label="Status" value={STATUS_WORDS[standard.status] ?? "Not known"} />
      <Field label="File" value={standard.filename} />
      <Field label="Pages" value={standard.page_count} />
      <Field label="Clauses found" value={clauses} />
      <Field label="Requirements read" value={standard.requirement_count} />
      <Field label="Waiting for an engineer to check" value={standard.awaiting_verification} />
      <Field label="Uploaded" value={formatWhen(standard.uploaded_at)} />
      <div className="col-span-full">
        <details className="text-xs opacity-70">
          <summary className="cursor-pointer">Technical detail</summary>
          <span className="font-mono">{standard.status}</span>
        </details>
      </div>
    </dl>
  );
}

/** Null renders as nothing. A COUNT of 0 is shown, because on this tab zero
 *  clauses is a measurement of what the parser found and the reader needs to
 *  see it - unlike a null, which means nobody has looked. */
function Field({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="flex flex-col">
      <dt className="text-[11px] uppercase tracking-wide opacity-60">{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

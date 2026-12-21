/**
 * One document in the list.
 *
 * Three presentation rules that exist because the backend got them wrong:
 *  - never "ready" until embedding has finished
 *  - `no_searchable_content` is a warning with its reason, never a success
 *  - a low retrievable ratio is loud, with one click through to the excluded
 *    viewer, because a quality gate over-rejecting an unfamiliar layout is
 *    otherwise completely silent
 */
import { formatWhen } from "../format/when";
import { useDocumentReading } from "./useDocumentReading";
import { useState } from "react";

import type { ClassificationSource, DocumentClassification, DocumentKindOption, DocumentRecord } from "../types/api";
import { DocumentKindChip } from "./DocumentKindChip";
import { ROLE_OPTIONS } from "./classification/roleOptions";
import { NOT_IN_REGISTER_HINT, NOT_IN_REGISTER_LABEL } from "./classification/registerLabels";
import {
  LOW_RETRIEVABLE_THRESHOLD,
  embedProgress,
  excludedCount,
  hasLowRetrievableRatio,
  presentStatus,
  progressLine,
  plainProgressLine,
  retrievableRatio,
} from "./documentStatus";
import { mergedLine } from "./mergedStatus";
import { Button, LinkButton, MoreMenu } from "./kit/Kit";
import { NEW_LOOK } from "../look";

const TONE: Record<string, string> = {
  neutral: "bg-ink-700 text-slateish-300",
  progress: "bg-info-500/20 text-info-500",
  success: "bg-signal-500/20 text-signal-400",
  warning: "bg-warn-500/20 text-warn-500",
  danger: "bg-danger-500/20 text-danger-500",
};

const nf = new Intl.NumberFormat("en-GB");

/** One sentence for pages that are mostly equations (the plain-words audit of 17 Dec 2026 found two near-duplicates). */
const EQUATIONS_HINT = "Equations on these pages are not readable as text. Open the page picture.";

/** The words an engineer uses for a role, from the one place that defines
 *  them (`MetadataEditor.ROLE_OPTIONS`) - never a second list here that could
 *  drift from it. */
function roleLabel(role: string): string {
  return ROLE_OPTIONS.find((o) => o.value === role)?.label ?? role;
}

export interface DocumentActions {
  onInspect: (doc: DocumentRecord) => void;
  onExcluded: (doc: DocumentRecord) => void;
  onPages: (doc: DocumentRecord) => void;
  /** The ORIGINAL file - a PDF viewer, or a read-only workbook. */
  onPreview: (doc: DocumentRecord) => void;
  /** Metadata and processing information, in a drawer rather than on the card. */
  onDetails: (doc: DocumentRecord) => void;
  /** Walk finding W18: go to the review page with this document chosen (its plan step shows what will be sent before anything starts).
   *  Absent: no button. */
  onReview?: (doc: DocumentRecord) => void;
  onExtract: (doc: DocumentRecord) => void;
  onChunk: (doc: DocumentRecord) => void;
  onEmbed: (doc: DocumentRecord) => void;
  /** WP008: accept the offer to split a combined file into its documents. */
  onSplit?: (doc: DocumentRecord) => void;
  /** WP008: stop an accepted split that has not finished. */
  onWithdrawSplit?: (doc: DocumentRecord) => void;
  onDelete: (doc: DocumentRecord) => void;
  /** Owner, 16 Dec 2026: before a delete is confirmed, the server's sentence of what happens to the reviews ("N unsigned
   *  review(s) will be cleared, M signed review(s) sealed"). Absent or null: nothing is shown. */
  onDeletePreview?: (doc: DocumentRecord) => Promise<string | null>;
  /** "Stop reading this document" (owner order of 2 Dec 2026). Absent: the button is not shown. */
  onStopReading?: (doc: DocumentRecord) => void;
  /** Read a stopped document again, from where it stopped. */
  onReadAgain?: (doc: DocumentRecord) => void;
  busy: string | null;
}

/** The statuses in which a document is still being read, so its reading can be stopped (`states.STOPPABLE_STATES`). */
const BEING_READ = new Set(["queued", "extracting", "chunking", "indexing_keyword", "partially_searchable"]);

/** The stop and read-again buttons, on the row in both looks, because a long reading is what a person wants to stop. */
function ReadingButtons({ doc, actions, busy }: { doc: DocumentRecord; actions: DocumentActions; busy: boolean }) {
  // a partly searchable document that has finished everything has nothing left to stop
  const reading = BEING_READ.has(doc.status) && !(doc.status === "partially_searchable" && doc.indexed_at);
  if (reading && actions.onStopReading) {
    const stop = actions.onStopReading;
    return <Action label="Stop reading this document" onClick={() => stop(doc)} disabled={busy} />;
  }
  if (doc.status === "stopped" && actions.onReadAgain) {
    const again = actions.onReadAgain;
    return <Action label="Read this document again" onClick={() => again(doc)} disabled={busy} primary />;
  }
  return null;
}

export function DocumentCard({
  doc,
  actions,
  classification,
  types,
  isAdmin = false,
  onConfirmType,
  kinds,
  onConfirmKind,
  selected,
  onToggleSelected,
  sharedDiscipline,
}: {
  /** The one discipline every listed document has, said once above the list (owner, 27 Nov 2026): this card then skips that tag.
   *  An empty string: no listed document has any discipline (only an administrator can open them), also said once above. */
  sharedDiscipline?: string;
  doc: DocumentRecord;
  actions: DocumentActions;
  /** This document's classification. Absent (not `null`) while it has not
   *  answered yet - see `useDocumentClassifications`, which is the only
   *  thing that ever supplies this prop. */
  classification?: DocumentClassification;
  /** The register's type names, for the "change type" picker. Never a
   *  hardcoded list - see `TypeFilter.tsx` for why. */
  types?: string[];
  /** Whether the confirm control may appear at all. The control must never
   *  render for a caller who cannot use it: `classification.confirm` 404s a
   *  non-admin, and a button that always 404s is worse than no button. */
  isAdmin?: boolean;
  /** Confirms (or changes) this document's type. Absent classification or no
   *  admin means this is never called - see the render logic below. */
  onConfirmType?: (doc: DocumentRecord, docType: string) => void;
  /** The router's document kinds, and the admin's confirm of one (W5b-02). */
  kinds?: DocumentKindOption[];
  onConfirmKind?: (doc: DocumentRecord, kind: string) => void | Promise<string | null | void>;
  /** Whether this row is in the bulk selection. `undefined` means the page is
   *  not offering selection at all and NO checkbox renders - a non-admin must
   *  not be given a control whose only endpoint 404s them. */
  selected?: boolean;
  onToggleSelected?: (id: string) => void;
}) {
  const [confirmingDelete, setConfirmingDeleteState] = useState(false);
  const [deleteNote, setDeleteNote] = useState<string | null>(null);
  // asking to delete fetches what happens to the reviews; cancelling or confirming clears it
  const setConfirmingDelete = (on: boolean) => {
    setConfirmingDeleteState(on);
    setDeleteNote(null);
    if (on && actions.onDeletePreview) void actions.onDeletePreview(doc).then(setDeleteNote, () => setDeleteNote(null));
  };
  const [showStages, setShowStages] = useState(false);
  // WP008: a combined file split into its documents is kept as the original and never read in again; its documents are.
  const splitFile = doc.status === "split_into_parts";
  const [changingType, setChangingType] = useState(false);
  const reading = useDocumentReading()[doc.id];
  const status = presentStatus(reading ? { ...doc, reading } : doc);
  const ratio = retrievableRatio(doc);
  const excluded = excludedCount(doc);
  const progress = embedProgress(doc);
  const busy = actions.busy === doc.id;
  /** Pages left out of search on purpose, none with a numbered clause: routine, said quietly. */
  const routineExcluded = (doc.pages_excluded ?? 0) > 0 && (doc.pages_excluded_with_clause_headings ?? 0) === 0;

  return (
    <li className="card-3d surface-card rounded-[var(--radius-md)] border border-ink-700 bg-ink-850">
      <div className="flex flex-wrap items-start justify-between gap-3 p-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {/* the whole name, wrapped, never cut to "datasheet 1...." on a phone, and its tick box on the same line (owner, 22 Dec 2026) */}
            <div className={NEW_LOOK ? "flex min-w-0 max-w-full items-center gap-2" : "contents"}>
            {/* The accessible name is the FILENAME, not "select" - a screen
                reader listing forty checkboxes all called "select" describes a
                form nobody can use. */}
            {selected !== undefined && onToggleSelected && (
              <input
                type="checkbox"
                checked={selected}
                aria-label={`Select ${doc.filename}`}
                onChange={() => onToggleSelected(doc.id)}
                className="h-4 w-4 shrink-0 accent-signal-500"
              />
            )}
            <h3 className={NEW_LOOK ? "min-w-0 font-semibold text-slateish-100 [overflow-wrap:anywhere]" : "truncate font-medium text-slateish-200"}>{doc.filename}</h3>
            </div>
            <span className={`rounded-[var(--radius-xs)] px-2 py-0.5 text-xs ${TONE[status.tone]}`}>
              {status.label}
            </span>
            {/* THE REGISTER TYPE. NEUTRAL only when `confirmed` is true - a
                human has agreed with it. Everything else, including a
                document with no suggested type at all, is amber or muted:
                `confirmed: false` means a machine guessed and nobody has
                signed off, and that must be visible on the card itself, not
                buried in a drawer. Absent `classification` (still loading)
                renders nothing here rather than a placeholder chip. */}
            {classification &&
              (classification.doc_type === null ? (
                <span
                  data-testid="type-chip"
                  className="rounded-[var(--radius-xs)] border border-ink-600 px-2 py-0.5 text-xs text-slateish-400"
                  title={classification.document_role ? NOT_IN_REGISTER_HINT : undefined}
                >
                  {classification.document_role ? NOT_IN_REGISTER_LABEL : "Awaiting a type"}
                </span>
              ) : classification.confirmed ? (
                <span
                  data-testid="type-chip"
                  className="rounded-[var(--radius-xs)] bg-ink-700 px-2 py-0.5 text-xs text-slateish-300"
                >
                  {classification.doc_type}
                </span>
              ) : (
                <span
                  data-testid="type-chip"
                  className="rounded-[var(--radius-xs)] border border-warn-500/40 bg-warn-500/10 px-2 py-0.5 text-xs text-warn-500"
                  title={`Suggested by ${classification.suggested_by}, not yet confirmed.`}
                >
                  {`${classification.doc_type}? \u00b7 guessed from ${sourceLabel(classification.suggested_by)}`}
                </span>
              ))}
            <DocumentKindChip
              classification={classification}
              kinds={kinds}
              isAdmin={isAdmin}
              sameAs={NEW_LOOK && classification?.confirmed ? classification.doc_type : null}
              onConfirm={onConfirmKind ? (kind) => onConfirmKind(doc, kind) : undefined}
            />
            {/* THE ROLE. Absent until an administrator sets one in
                `MetadataEditor`, and the card said nothing about it (#925) -
                a reader scanning the list could not tell a contractor
                submittal from a company standard without opening each one.
                Unset renders nothing, not a placeholder: a role this system
                has not been told is not "none", it is unknown. */}
            {classification?.document_role && (
              <span
                data-testid="role-chip"
                className={NEW_LOOK ? "kit-tag" : "rounded-[var(--radius-xs)] border border-ink-600 px-2 py-0.5 text-xs text-slateish-300"}
              >
                {roleLabel(classification.document_role)}
              </span>
            )}
            {/* THE CATEGORY. It is the access grant - plan line 1010 makes
                discipline the grant rather than a tag - so this reads the
                grant tables through the API and never infers from the
                filename. An EMPTY list is a real state, not missing data: no
                discipline holds this document and only an administrator can
                read it. It is labelled as exactly that, never left blank and
                never given a placeholder. */}
            {(sharedDiscipline && doc.disciplines.length === 1 && doc.disciplines[0] === sharedDiscipline) || (sharedDiscipline === "" && doc.disciplines.length === 0) ? null : NEW_LOOK && doc.disciplines.length > 1 ? (
              // ONE TAG FOR SEVERAL (owner's 12:42 order, lead 4's choice (b), 27 Nov 2026): "3 disciplines" that OPENS to the names. The card
              // is the only place a document's disciplines (who may read it) are shown, so the names must be reachable by keyboard and
              // touch, not only on mouse hover (H's gate on #2002): a native disclosure, its summary drawn as the tag
              <details data-testid="discipline-count" className="kit-tag-fold">
                <summary className="kit-tag" title={doc.disciplines.join(", ")}>{`${doc.disciplines.length} disciplines`}</summary>
                <span data-testid="discipline-names" className="kit-tag-fold__names">{doc.disciplines.join(", ")}</span>
              </details>
            ) : doc.disciplines.length > 0 ? (
              doc.disciplines.map((d) => (
                <span
                  key={d}
                  data-testid="discipline"
                  className={NEW_LOOK ? "kit-tag" : "rounded-[var(--radius-xs)] border border-signal-500/40 bg-signal-500/10 px-2 py-0.5 text-xs text-signal-400"}
                >
                  {d}
                </span>
              ))
            ) : (
              <span
                data-testid="discipline"
                className={NEW_LOOK ? "kit-tag" : "rounded-[var(--radius-xs)] border border-ink-600 px-2 py-0.5 text-xs text-slateish-400"}
                title="No discipline has this document, so only an administrator can open it."
              >
                Admin only
              </span>
            )}
{/* Amber ONLY while pages are still unread. A document being partly
                OCR'd is a capability working, not a problem - once recognition
                has covered the scanned pages this badge disappears and the
                fact moves to the facts line below, where it belongs. The old
                tooltip said "OCR is not implemented", which stopped being true
                the day it shipped. */}
            {/* SAID ONCE (owner's 12:42 order: seven chips on a card; C's walk): when the status already says "finished, N pages waiting
                to be read as pictures", the same fact is not a second chip; in any other state this chip is the only place it is said */}
            {doc.needs_ocr_pages > doc.recognised_pages && !(NEW_LOOK && doc.status === "ready") && (
              <span
                className={NEW_LOOK ? "kit-chip kit-chip--check" : "rounded-[var(--radius-xs)] bg-warn-500/15 px-2 py-0.5 text-xs text-warn-500"}
                title="Scanned pages that have not been read yet."
              >
                {NEW_LOOK ? `${doc.needs_ocr_pages - doc.recognised_pages} waiting to be read` : `${doc.needs_ocr_pages - doc.recognised_pages} awaiting OCR`}
              </span>
            )}
            {doc.equation_pages > 0 && !NEW_LOOK && (
              <span
                className={NEW_LOOK ? "kit-chip kit-chip--info" : "rounded-[var(--radius-xs)] bg-info-500/15 px-2 py-0.5 text-xs text-info-500"}
                title={EQUATIONS_HINT}
              >
                {NEW_LOOK ? `${doc.equation_pages} page${doc.equation_pages === 1 ? "" : "s"} mostly equations` : `${doc.equation_pages} equation-heavy`}
              </span>
            )}
          </div>

          <p className={NEW_LOOK ? "mt-2 text-sm text-slateish-300" : "mt-1 font-mono text-xs text-slateish-400"}>{NEW_LOOK ? plainProgressLine(doc) : progressLine(doc)}
            {/* a fact, not a state: "mostly equations" sits in this line in the new look, not as one more chip */}
            {NEW_LOOK && doc.equation_pages > 0 && (
              <span data-testid="equation-pages" title={EQUATIONS_HINT}>
                {` · ${doc.equation_pages} page${doc.equation_pages === 1 ? "" : "s"} mostly equations`}
              </span>
            )}
          </p>

          {mergedLine(doc) && <p className={NEW_LOOK ? "mt-1 text-sm text-slateish-300" : "mt-1 text-xs text-slateish-400"} data-testid="merged-line">{mergedLine(doc)}</p>}
          {doc.split?.offer && doc.split.may_split && actions.onSplit && (
            <div className="mt-1">
              <Action label={`Split it into ${doc.split.parts_total} documents`} onClick={() => actions.onSplit?.(doc)} disabled={actions.busy !== null} />
            </div>
          )}
          {doc.split?.may_withdraw && actions.onWithdrawSplit && (
            <div className="mt-1">
              <Action label="Stop the split" onClick={() => actions.onWithdrawSplit?.(doc)} disabled={actions.busy !== null} />
            </div>
          )}

          {doc.chunk_count > 0 && doc.embedded_count < doc.chunk_count && (
            <div
              className="mt-2 h-1.5 w-full max-w-md overflow-hidden rounded-[var(--radius-xs)] bg-ink-700"
              role="progressbar"
              aria-label={`Embedding ${doc.filename}`}
              aria-valuenow={Math.round(progress * 100)}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <div
                className="h-full bg-info-500 motion-safe:transition-all"
                style={{ width: `${progress * 100}%` }}
              />
            </div>
          )}

          {NEW_LOOK ? (
            // the same facts in everyday words (H's gate on 3e053de0, audit 17): no "parts of pages", "excluded" or "OCR"
            <p className="mt-1 text-sm text-slateish-400">
              {nf.format(doc.chunk_count)} of {nf.format(doc.chunk_count_total)} parts can be searched
              {excluded > 0 && <>; {nf.format(excluded)} left out on purpose</>}
              {doc.recognised_pages > 0 && doc.page_count != null && (
                <>; {nf.format(doc.recognised_pages)} of {nf.format(doc.page_count)} pages were scanned and read as pictures</>
              )}
              {doc.indexed_at && <> · finished {formatWhen(doc.indexed_at)}</>}
            </p>
          ) : null}
          {/* ROUTINE PAGES LEFT OUT, one quiet line in the card (owner, 22 Dec 2026: a second boxed band on every card); a page with
              numbered clauses left out stays a red notice below */}
          {NEW_LOOK && routineExcluded && (
            <p role="status" className="mt-1 text-sm text-slateish-400">
              <span className="font-semibold text-slateish-200">
                {nf.format(doc.pages_excluded ?? 0)} page{(doc.pages_excluded ?? 0) === 1 ? "" : "s"} left out of search
              </span>
              {" "}on purpose: contents pages, front matter and the like. No numbered clause was among them.{" "}
              <LinkButton onClick={() => actions.onExcluded(doc)}>See which pages, and why</LinkButton>
            </p>
          )}
          {NEW_LOOK ? null : (
          <p className="mt-2 text-xs text-slateish-400">
            {nf.format(doc.chunk_count)} searchable of {nf.format(doc.chunk_count_total)} parts of pages
            {excluded > 0 && <> · {nf.format(excluded)} excluded</>}
            {/* A FACT, not a badge. "12 of 546 pages read by OCR" tells the
                reader what happened; an amber pill would tell them something
                is wrong, and nothing is. Stated as a fraction because a bare
                count invites reading a 546-page document as an OCR'd one. */}
            {doc.recognised_pages > 0 && doc.page_count != null && (
              <>
                {" "}
                · {nf.format(doc.recognised_pages)} of {nf.format(doc.page_count)} pages
                read from a scan
              </>
            )}
            {doc.indexed_at && <> · finished {formatWhen(doc.indexed_at)}</>}
          </p>
          )}
        </div>

        {NEW_LOOK ? (
          // TWO BUTTONS AND ONE MENU (owner, 27 Nov 2026 10:15-10:25: seven buttons on every row): Preview and Details on the row,
          // everything else under "More" in everyday words, Delete last inside it, still asking first.
          <div className="flex shrink-0 flex-wrap items-start gap-1.5">
            <ReadingButtons doc={doc} actions={actions} busy={busy} />
            <Action label="Preview" onClick={() => actions.onPreview(doc)} />
            {actions.onReview && <Action label="Review" onClick={() => actions.onReview?.(doc)} />}
            <Action label="Details" onClick={() => actions.onDetails(doc)} />
            <MoreMenu label="More" testId="document-more">
              <Action label="What was read" onClick={() => actions.onInspect(doc)} />
              <Action label="Left out" onClick={() => actions.onExcluded(doc)} />
              {doc.status !== "stored_not_indexed" && doc.status !== "split_into_parts" && <Action label="Pages as read" onClick={() => actions.onPages(doc)} />}
              {!splitFile && <Action label={showStages ? "Hide reading again" : "Read it again"} onClick={() => setShowStages((v) => !v)} expanded={showStages} />}
              {showStages && !splitFile && (
                <>
                  <Action label="Read the text again" onClick={() => actions.onExtract(doc)} disabled={busy} />
                  <Action label="Split into parts again" onClick={() => actions.onChunk(doc)} disabled={busy} />
                  <Action label="Prepare search by meaning" onClick={() => actions.onEmbed(doc)} disabled={busy} />
                </>
              )}
              {confirmingDelete ? (
                <>
                  {deleteNote && <p className="text-xs text-slateish-400" data-testid="delete-reviews-note">{deleteNote}</p>}
                  <Action label="Confirm delete" onClick={() => { setConfirmingDelete(false); actions.onDelete(doc); }} danger />
                  <Action label="Cancel" onClick={() => setConfirmingDelete(false)} />
                </>
              ) : (
                // the first step is neutral; the confirm is red (H's note on #1993: 100 red buttons with every menu open)
                <Action label="Delete" onClick={() => setConfirmingDelete(true)} />
              )}
            </MoreMenu>
          </div>
        ) : (
        <div className="flex shrink-0 flex-wrap gap-1.5">
          {/* "passages", the word the Dashboard defines. The same object was
              called sections, chunks and passages across three screens, and
              "inspect" and "stages" are developer vocabulary. */}
          <ReadingButtons doc={doc} actions={actions} busy={busy} />
          <Action label="Page parts" onClick={() => actions.onInspect(doc)} primary />
          <Action label="Excluded" onClick={() => actions.onExcluded(doc)} />
          <Action label="Preview" onClick={() => actions.onPreview(doc)} />
          {actions.onReview && <Action label="Review" onClick={() => actions.onReview?.(doc)} />}
          {/* "Pages" renders the EXTRACTED pages this system indexed;
              "Preview" shows the ORIGINAL file. Two different questions - what
              did the system read, and what did the contractor send - and
              collapsing them would hide every extraction defect this project
              exists to surface. A workbook has no rendered pages at all. */}
          {doc.status !== "stored_not_indexed" && doc.status !== "split_into_parts" && (
            <Action label="Pages" onClick={() => actions.onPages(doc)} />
          )}
          <Action label="Details" onClick={() => actions.onDetails(doc)} />
          {/* Re-running a stage is a maintenance operation, not a reading one.
              On a 1,400-page document each of these is minutes of compute, and
              they sat one keystroke apart from the reading controls where a
              stray Enter reached them. They stay available and stay honest -
              just not in the path of someone looking at their document. */}
          {!splitFile && (
            <Action
              label={showStages ? "Hide processing" : "Processing"}
              onClick={() => setShowStages((v) => !v)}
              expanded={showStages}
            />
          )}
          {showStages && !splitFile && (
            <>
              <Action label="Extract" onClick={() => actions.onExtract(doc)} disabled={busy} />
              <Action label="Split into parts" onClick={() => actions.onChunk(doc)} disabled={busy} />
              <Action label="Embed" onClick={() => actions.onEmbed(doc)} disabled={busy} />
            </>
          )}
          {confirmingDelete ? (
            <>
              {deleteNote && <p className="text-xs text-slateish-400" data-testid="delete-reviews-note">{deleteNote}</p>}
              <Action
                label="Confirm delete"
                onClick={() => {
                  setConfirmingDelete(false);
                  actions.onDelete(doc);
                }}
                danger
              />
              <Action label="Cancel" onClick={() => setConfirmingDelete(false)} />
            </>
          ) : (
            <Action label="Delete" onClick={() => setConfirmingDelete(true)} danger />
          )}
        </div>
        )}
      </div>

      {/* THE CONFIRM STRIP. Only for a classification that has not been
          confirmed - a plain neutral chip above needs no action here. The
          control itself only ever appears for an admin: `classification.
          confirm` answers a non-admin with a 404 that says nothing about
          whether the document exists, so a button that always fails is
          strictly worse than the sentence below it. */}
      {classification && !classification.confirmed && (
        // the new look: one line under the row, no tinted band (owner, 22 Dec 2026: a box inside every card)
        <div className={NEW_LOOK ? "border-t border-ink-700 px-4 py-3 text-sm" : "border-t border-warn-500/20 bg-warn-500/5 px-4 py-2.5 text-xs"}>
          {isAdmin ? (
            changingType || classification.doc_type === null ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className={NEW_LOOK ? "text-slateish-300" : "text-slateish-400"}>
                  {classification.doc_type === null ? "Set the type:" : "Change to:"}
                </span>
                {(types ?? []).map((t) => (
                  <Button variant="secondary" size="sm"
                    key={t}
                   
                    onClick={() => {
                      setChangingType(false);
                      onConfirmType?.(doc, t);
                    }}
                  >
                    {t}
                  </Button>
                ))}
                {classification.doc_type !== null && (
                  <Button variant="secondary"
                   
                    onClick={() => setChangingType(false)}
                  >
                    Cancel
                  </Button>
                )}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                {/* the two buttons say what they confirm (owner, 22 Dec 2026: "Confirm" alone, under the row, named nothing) */}
                {NEW_LOOK && <span data-testid="type-question" className="text-slateish-300">Is the type &ldquo;{classification.doc_type}&rdquo; right?</span>}
                <Action
                  label="Confirm"
                  onClick={() => onConfirmType?.(doc, classification.doc_type as string)}
                  primary
                />
                <Action label="Change" onClick={() => setChangingType(true)} />
              </div>
            )
          ) : (
            <p className={NEW_LOOK ? "text-slateish-300" : "text-slateish-400"}>Waiting for an administrator to confirm it.</p>
          )}
        </div>
      )}

      {status.tone === "warning" && doc.error && (
        <div role="alert" className={NEW_LOOK ? "kit-notice kit-notice--warn mx-4 mb-4" : "border-t border-warn-500/30 bg-warn-500/10 px-4 py-3 text-sm"}>
          <p className={NEW_LOOK ? "kit-notice__title" : "font-medium text-warn-500"}>Nothing on this document is searchable</p>
          <p className={NEW_LOOK ? undefined : "mt-1 text-slateish-300"}>{doc.error.message}</p>
        </div>
      )}

      {doc.status === "failed" && doc.error && (
        <div role="alert" className={NEW_LOOK ? "kit-notice kit-notice--problem mx-4 mb-4" : "border-t border-danger-500/30 bg-danger-500/10 px-4 py-3 text-sm"}>
          <p className={NEW_LOOK ? "kit-notice__title" : "font-medium text-danger-500"}>Processing failed</p>
          <p className={NEW_LOOK ? undefined : "mt-1 text-slateish-300"}>{doc.error.message}</p>
          <p className={NEW_LOOK ? "mt-1 text-xs" : "mt-1 font-mono text-xs text-slateish-400"}>code: {doc.error.code}</p>
        </div>
      )}

      {/* Excluded PAGES. A page search cannot see at all is a different and
          worse thing than an excluded chunk, and it was being reported as a
          quiet number beside the chunk count - "3 excluded" - which neither
          the operator nor the client looked at. On NORSOK that quiet number
          was an entire clause. */}
      {(doc.pages_excluded ?? 0) > 0 && !(NEW_LOOK && routineExcluded) && (
        <div
          role={(doc.pages_excluded_with_clause_headings ?? 0) > 0 ? "alert" : "status"}
          className={[
            "border-t px-4 py-3 text-sm",
            // COLOUR MEANS SOMETHING AGAIN. Twelve of thirteen cards were
            // wrapped in an amber block for the routine exclusion of front
            // matter and contents pages, so the one card with a dropped CLAUSE
            // - the thing this block exists to flag - looked exactly like the
            // rest. Routine is quiet; a dropped clause is the only coloured one.
            (doc.pages_excluded_with_clause_headings ?? 0) > 0
              ? "border-danger-500/40 bg-danger-500/10"
              : "border-ink-700 bg-transparent",
          ].join(" ")}
        >
          {(doc.pages_excluded_with_clause_headings ?? 0) > 0 ? (
            <>
              <p className="font-medium text-danger-500">
                {nf.format(doc.pages_excluded_with_clause_headings ?? 0)} excluded page
                {(doc.pages_excluded_with_clause_headings ?? 0) === 1 ? "" : "s"} contain
                numbered clause headings
              </p>
              <p className="mt-1 text-slateish-300">
                A page with numbered clauses and real prose is body text. Real
                content has almost certainly been dropped and will not be
                found by any question. Check this before relying on answers
                from this document.
              </p>
            </>
          ) : (
            <>
              <p className="text-slateish-300">
                <span className="font-medium text-slateish-200">
                  {nf.format(doc.pages_excluded ?? 0)} page
                  {(doc.pages_excluded ?? 0) === 1 ? "" : "s"} left out of search
                </span>
                <span className="text-slateish-400">
                  {" "}&mdash; contents pages, front matter and the like, excluded on purpose.
                  No numbered clause was among them.
                </span>
              </p>
            </>
          )}
          <Button size="sm" variant={(doc.pages_excluded_with_clause_headings ?? 0) > 0 ? "danger" : "secondary"} onClick={() => actions.onExcluded(doc)}>
            See which pages, and why
          </Button>
        </div>
      )}

      {hasLowRetrievableRatio(doc) && ratio !== null && (
        <div
          role="alert"
          className={NEW_LOOK ? "kit-notice kit-notice--warn mx-4 mb-4" : "border-t border-warn-500/30 bg-warn-500/10 px-4 py-3 text-sm"}
        >
          <p className={NEW_LOOK ? "kit-notice__title" : "font-medium text-warn-500"}>
            Only {Math.round(ratio * 100)}% of this document is searchable
          </p>
          {NEW_LOOK ? (
            // everyday words (H's audit 17/20): what was left out, not the gate's own terms
            <p>{nf.format(excluded)} of {nf.format(doc.chunk_count_total)} parts of pages could not be read well enough to search. Check them before relying on a search of this document.</p>
          ) : (
          <p className="mt-1 text-slateish-300">
            {nf.format(excluded)} of {nf.format(doc.chunk_count_total)} parts of pages were left out —
            below the {Math.round(LOW_RETRIEVABLE_THRESHOLD * 100)}% threshold. If this layout is
            unfamiliar, the quality gate may be over-rejecting it.
          </p>
          )}
          <Button variant="secondary" size="sm"
           
            onClick={() => actions.onExcluded(doc)}
          >
            See what was excluded
          </Button>
        </div>
      )}
    </li>
  );
}

/** What a machine-suggested classification is guessed FROM, in the reader's
 *  words rather than the wire value. `register` never reaches here - it is
 *  the one client-authoritative tier and is confirmed on arrival. Exhaustive
 *  over `ClassificationSource` so a rename on the backend (`pattern` was
 *  `filename`/`content` on the wire until the contract was corrected to match
 *  it) fails the build here instead of silently falling through to the raw
 *  wire word. */
function sourceLabel(source: ClassificationSource): string {
  switch (source) {
    case "pattern":
      return "the filename and content";
    case "register":
      return "the register";
    case "none":
      return "nothing";
  }
}

function Action({
  label,
  onClick,
  disabled,
  primary,
  danger,
  expanded,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  primary?: boolean;
  danger?: boolean;
  expanded?: boolean;
}) {
  return (
    // the shared kit's small button: danger for a removing action, secondary for the rest (a card is never a wall of filled buttons)
    <Button size="sm" variant={danger ? "danger" : "secondary"} onClick={onClick} disabled={disabled} aria-expanded={expanded} data-primary={primary ? "true" : undefined}>
      {label}
    </Button>
  );
}

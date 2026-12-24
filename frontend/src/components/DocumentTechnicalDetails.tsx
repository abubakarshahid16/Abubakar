/**
 * Technical metadata and processing information for one document.
 *
 * Master-plan section 7: chunks, passages, excluded pages, embeddings and the
 * internal processing detail move OFF the card and into an expandable drawer,
 * so the card can carry what an engineer reads (role, number, revision,
 * status) and this can carry what an operator reads.
 *
 * NULL RENDERS AS NOTHING. `Field` returns null for an unset value rather than
 * "Unknown", "-" or 0. Most of these fields are unset on every document
 * classified before the submittal-review workflow existed, and a dash in a
 * table is indistinguishable from a recorded one.
 *
 * COUNTS STATE THEIR BOUNDARY. `chunk_count` is retrievable chunks and
 * `chunk_count_total` is every chunk row; publishing one alone is how "19% of
 * pages vanished" stayed invisible, so they are always shown together.
 *
 * READABILITY (owner, 22 Dec 2026): what an engineer reads first (the record and its review), the warnings in sight, and the
 * reading counts one click away under "How it was read" (folded, never removed).
 */
import { formatDay, formatWhen } from "../format/when";
import type { DocumentRecord, DocumentReviewStatus } from "../types/api";
import { ROLE_OPTIONS } from "./classification/roleOptions";

/** The words for a derived review status. `not_reviewed` is a real answer and
 *  says so plainly - it is not an absence to be rendered as nothing. */
const REVIEW_STATUS_LABEL: Record<DocumentReviewStatus, string> = {
  not_reviewed: "Not reviewed",
  pending: "Review queued",
  queued: "Review queued",
  running: "Review running",
  cancelled: "Review cancelled",
  completed: "Review complete",
  failed: "Review failed",
  stopped: "Review stopped early",
};

/** A reading status in everyday words; a status not listed keeps its own words. */
const STATUS_WORDS: Record<string, string> = {
  ready: "Finished",
  queued: "Waiting to be read",
  extracting: "Reading the pages",
  chunking: "Splitting into parts",
  indexing_keyword: "Preparing search",
  partially_searchable: "Searchable by words; search by meaning still being prepared",
  failed: "Reading failed",
  stopped: "Reading stopped",
  stored_not_indexed: "Stored for preview only",
  split_into_parts: "Split into its documents",
};

function roleLabel(value: string | null | undefined): string | null {
  if (!value) return null;
  return ROLE_OPTIONS.find((r) => r.value === value)?.label ?? value;
}

/** One labelled value, or NOTHING AT ALL when it is not recorded. The label a readable 14px in the secondary colour (never faded by
 *  opacity, never small capitals), the value 16px in the body colour. */
function Field({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="flex min-w-0 flex-col">
      <dt className="text-sm text-slateish-400">{label}</dt>
      <dd className="text-base text-slateish-100 [overflow-wrap:anywhere]">{value}</dd>
    </div>
  );
}

export function DocumentTechnicalDetails({ doc }: { doc: DocumentRecord }) {
  const recorded = [
    doc.document_role, doc.document_number, doc.title, doc.revision,
    doc.equipment_type, doc.project,
  ].some((v) => v !== null && v !== undefined && v !== "");
  const clausePages = doc.pages_excluded_with_clause_headings ?? 0;

  return (
    <div className="flex flex-col gap-6">
      <section aria-label="Document details">
        <h4 className="mb-3 text-base font-semibold text-slateish-100">Document details</h4>
        {!recorded && (
          <p className="mb-3 text-sm text-slateish-300">
            Nothing is recorded for this document yet.
          </p>
        )}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-4 sm:gap-x-6">
          <Field label="Used as" value={roleLabel(doc.document_role)} />
          <Field label="Document number" value={doc.document_number} />
          <Field label="Title" value={doc.title} />
          <Field label="Revision" value={doc.revision} />
          <Field label="Equipment type" value={doc.equipment_type} />
          <Field label="Project" value={doc.project} />
          <Field label="Review" value={REVIEW_STATUS_LABEL[doc.review_status ?? "not_reviewed"]} />
          {/* P8: a review that stopped early is not the paper's review; the last complete one is named beside it */}
          {doc.review_status === "stopped" && (
            <Field label="Last complete review" value={formatDay(doc.last_complete_review_at) || "none yet"} />
          )}
        </dl>
        {(doc.superseded_by || doc.superseded_by_unreadable) && (
          // An alert, not a field: quoting a superseded revision is the
          // mistake this whole product exists to prevent.
          <p role="status" className="mt-3 text-sm font-semibold text-warn-500">
            {doc.superseded_by
              ? "Superseded by another document. Check before quoting it."
              : "Superseded by a document you cannot open. Check before quoting it."}
          </p>
        )}
        {/* the warnings about the reading stay in sight; only the counts behind them are folded below */}
        {doc.status === "stored_not_indexed" && (
          <p className="mt-3 text-sm text-slateish-300">
            Stored and previewable. This file is not searchable: a template is a
            form to be filled, not a source to quote from.
          </p>
        )}
        {clausePages > 0 && (
          <p role="alert" className="mt-3 text-sm font-semibold text-warn-500">
            {clausePages} page{clausePages === 1 ? "" : "s"} left out of search had numbered clause headings. Real content
            was probably dropped.
          </p>
        )}
      </section>

      <details aria-label="How it was read" className="border-t border-ink-700 pt-4">
        <summary className="cursor-pointer text-base font-semibold text-slateish-100">How it was read</summary>
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-4 sm:gap-x-6">
          <Field label="Reading" value={STATUS_WORDS[doc.status] ?? doc.status.replace(/_/g, " ")} />
          <Field label="Pages" value={doc.page_count} />
          {/* Always together - one without the other changes its meaning. */}
          <Field label="Parts of the text that can be searched" value={`${doc.chunk_count} of ${doc.chunk_count_total}`} />
          <Field label="Parts ready for search by meaning" value={doc.embedded_count} />
          <Field label="Scanned pages to read as pictures" value={doc.needs_ocr_pages} />
          {/* A COUNT, never a badge: 12 of 546 is not "OCR'd". */}
          {doc.recognised_pages > 0 && doc.page_count ? (
            <Field label="Pages read as pictures" value={`${doc.recognised_pages} of ${doc.page_count} pages`} />
          ) : null}
          <Field label="Pages mostly equations (not readable as text)" value={doc.equation_pages || null} />
          <Field label="Pages left out of search" value={doc.pages_excluded || null} />
          <Field label="Uploaded" value={formatWhen(doc.uploaded_at)} />
          <Field label="Finished reading" value={formatWhen(doc.indexed_at)} />
        </dl>
      </details>
    </div>
  );
}

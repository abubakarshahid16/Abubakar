"""W1: the registry of everything that points at a document, and what a delete does.

`DELETE /api/documents/{id}` used to rely on whoever wrote each table having
remembered it. Tables added later (reports, deliverables, field names, chat
filing, acquisitions) each made their own choice, and nothing checked that a
choice had been made. A new table with a `document_id` column was invisible to
the delete route.

This module is the one list. Every column that names a document, and every
column known to hold text taken from a document, has a row here with a
disposition and a reason. `tests/test_w1_document_refs_registry.py` builds the
full schema, finds every such column, and fails if one is missing from this
list or if a declared foreign-key action no longer matches the database.

Dispositions:

  fk_cascade           The foreign key deletes the row with the document.
  deleted_by_route     No foreign key exists (a virtual table), so the delete
                       route removes the rows itself.
  fk_set_null          The row stays, its document link becomes NULL. Access
                       code must not read NULL as "visible to everyone"
                       (`deliverables.org_wide` is the explicit flag for that).
  kept_by_design      The row stays on purpose. Holds ids or counts only, and
                       the reason says why it must outlive the document.
  erased_on_delete     The row stays and its text taken from the document
                       (a passage, an answer quoting it, a filename) is
                       replaced by `ERASED` inside the delete's transaction
                       (`erase_document_text`, #436; owner decision 8 Oct).
  holds_document_text  The row stays and still holds text taken from the
                       document. Listed so it is not forgotten; each one names
                       the issue that decides it.
  sealed_on_delete     The row stays BYTE FOR BYTE as part of a sealed review
                       record (owner, 16 Dec 2026): a signed or issued general
                       review, or a review resting on a deleted rule book. Its
                       text is read only through `sealed_access.may_read`;
                       a seal row (`record_seals`) is written inside the
                       delete's transaction.
  fk_restrict          The foreign key REFUSES the delete while such a row
                       exists: `DELETE FROM documents` raises, the delete's
                       transaction rolls back and the document and its rows
                       stay. (The route answers with an error, not a 409; files
                       it removes BEFORE that transaction, the report files,
                       are already gone.)

Nothing here deletes a row. `erase_document_text` rewrites text in place.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

FK_CASCADE = "fk_cascade"
FK_SET_NULL = "fk_set_null"
FK_RESTRICT = "fk_restrict"
DELETED_BY_ROUTE = "deleted_by_route"
KEPT = "kept_by_design"
HOLDS_TEXT = "holds_document_text"
ERASED_ON_DELETE = "erased_on_delete"
SEALED_ON_DELETE = "sealed_on_delete"

DISPOSITIONS = frozenset(
    {
        FK_CASCADE,
        FK_SET_NULL,
        FK_RESTRICT,
        DELETED_BY_ROUTE,
        KEPT,
        HOLDS_TEXT,
        ERASED_ON_DELETE,
        SEALED_ON_DELETE,
    }
)

#: What erased text reads as. Says what happened, names nothing.
ERASED = "[removed: the document was deleted]"

#: (table, column) -> (disposition, reason)
REGISTRY: dict[tuple[str, str], tuple[str, str]] = {
    # ---- removed with the document by the foreign key -------------------
    ("chunk_vectors", "document_id"): (FK_CASCADE, "derived from the document's chunks"),
    ("chunks", "document_id"): (FK_CASCADE, "the document's own text"),
    ("company_standard_confirmations", "document_id"): (
        FK_CASCADE,
        "an administrator's confirmation of this Company standard (#620)",
    ),
    ("clause_review_batches", "document_id"): (
        FK_CASCADE,
        "a clause review waiting on a Claude batch: ids and counts, never text",
    ),
    ("clause_review_cache", "document_id"): (
        FK_CASCADE,
        "stored AI answers about this submittal (#1477)",
    ),
    ("document_classification", "document_id"): (FK_CASCADE, "metadata about this document"),
    ("document_copies", "document_id"): (FK_CASCADE, "this paper is set aside as the copy of another (`document_copies`)"),
    ("document_copies", "kept_id"): (FK_CASCADE, "the paper kept for a copy; without it the copy is in use again (`document_copies`)"),
    ("paper_covers", "document_id"): (FK_CASCADE, "the paper's own scope line and its page (`paper_covers`)"),
    ("paper_governs", "document_id"): (FK_CASCADE, "the paper's scope clause, its table titles and the papers it sends requests to (`paper_governs`)"),
    ("paper_refers", "document_id"): (FK_CASCADE, "the numbers the paper names, as printed, with the page (`paper_covers`)"),
    ("paper_citations", "document_id"): (FK_CASCADE, "the standards the paper names, as printed (`standards_inventory`)"),
    ("letter_files", "document_id"): (FK_CASCADE, "what the app read from a letter file: number, date, subject, kind (`letters`)"),
    ("letter_asks", "document_id"): (FK_CASCADE, "the AI's two lines on this letter, with the words they rest on (`letter_asks`)"),
    ("letter_replies", "document_id"): (FK_CASCADE, "the reply the app wrote to this letter, or its check of it (`letter_reply`)"),
    ("letter_reply_papers", "document_id"): (KEPT, "the consent record of the papers a letter's reply was written from: ids only (`letter_reply`)"),
    ("document_kinds", "document_id"): (FK_CASCADE, "the document-type router's suggestion or a person's confirmed kind"),
    ("document_role_access", "document_id"): (FK_CASCADE, "grants on a document that is gone"),
    ("document_subjects", "document_id"): (FK_CASCADE, "metadata about this document"),
    ("library_classify_passes", "document_id"): (FK_CASCADE, "the classification backfill's pass record: ids, states and field names"),
    ("exclusions", "document_id"): (FK_CASCADE, "records of this document's dropped text"),
    ("intake_blocks", "document_id"): (
        FK_CASCADE,
        "this file's blocks and their hashes (#525)",
    ),
    ("intake_reasons", "document_id"): (
        FK_CASCADE,
        "what intake left out of this file, and why (#525)",
    ),
    ("jobs", "document_id"): (FK_CASCADE, "processing state of this document"),
    ("merged_pdf_plans", "document_id"): (
        FK_CASCADE,
        "WP008: whether this PDF was found merged, and how; counts only",
    ),
    ("page_ledger", "document_id"): (FK_CASCADE, "per-page account of this document"),
    ("page_ocr", "document_id"): (FK_CASCADE, "OCR text of this document"),
    ("pages", "document_id"): (FK_CASCADE, "the document's own pages"),
    ("review_runs", "submittal_document_id"): (
        FK_CASCADE, "reviews of this submittal; the delete is refused by "
                    "orphan_guard unless the caller acknowledges the loss"),
    ("submittal_facts", "submittal_document_id"): (
        FK_CASCADE, "facts read from this submittal"),
    ("review_findings", "document_id"): (
        FK_CASCADE, "findings about this submittal; guarded by "
                    "orphan_guard.check_submittal_delete"),
    ("standard_requirements", "standard_document_id"): (
        FK_CASCADE, "requirements of this standard; guarded by orphan_guard.check"),
    ("standard_scope_records", "standard_document_id"): (
        FK_CASCADE, "scope reading of this standard"),
    ("ai_requirement_chunk_reads", "standard_document_id"): (
        FK_CASCADE,
        "which chunks of this standard the local model has read (#645 slice 4)",
    ),
    ("review_applicable_standards", "standard_document_id"): (
        FK_CASCADE, "applicability choice naming this standard"),
    ("applicability_scope_decision_cache", "standard_document_id"): (
        FK_CASCADE, "cache of decisions about this standard"),

    # ---- removed by the delete route itself ------------------------------
    ("chunks_fts", "document_id"): (
        DELETED_BY_ROUTE, "keyword index rows; a virtual table has no foreign key"),
    ("keyword_index_documents", "document_id"): (
        DELETED_BY_ROUTE, "how many keyword rows this document has; removed with them (`fts_index.delete_document_rows`)"),
    ("keyword_index_rows", "owner_document_id"): (
        DELETED_BY_ROUTE, "which keyword rows are this document's; removed with them (`fts_index.delete_document_rows`)"),
    ("chunks_fts_labelled", "document_id"): (
        DELETED_BY_ROUTE, "keyword rows of labelled passages (contents pages, fragments); a virtual table has no foreign key"),

    # ---- row stays, link becomes NULL -----------------------------------
    ("conversations", "document_id"): (
        FK_SET_NULL, "a chat is not deleted because a document was"),
    ("deliverables", "document_id"): (
        FK_SET_NULL, "the register entry outlives the file; org_wide stays 0, "
                     "so the row is not shown to everyone"),
    ("review_findings", "baseline_document_id"): (
        FK_SET_NULL, "a finding keeps existing if its comparison baseline goes"),

    # ---- kept on purpose, ids or counts only ----------------------------
    ("query_drafts", "earlier_rulings_json"): (
        KEPT, "ids only (earlier query ids and the document ids their replies cite), never text: what a technical-query "
              "draft rested on; a viewer who may not read a listed document (a deleted one included) is not shown the draft"),
    ("query_drafts", "direction_json"): (
        KEPT, "fixed words only (who asks whom: direction, query type, asking party in general words, how it was decided; "
              "`technical_query_direction.stored` keeps only the known words), never a document id or text"),
    ("review_findings", "standard_document_id"): (
        KEPT, "id of the standard a finding cited; the finding is the CRS record"),
    ("chat_filed_comments", "document_id"): (
        KEPT, "id only; record that a chat answer was filed as a comment"),
    ("crs_comment_numbers", "first_document_id"): (
        KEPT, "id only; comment numbers are never reused (CRS rule)"),
    ("deliverable_expectations", "source_document_id"): (
        KEPT, "id only; where an expectation was inferred from"),
    ("document_provenance", "document_id"): (
        KEPT, "record of where a standard was obtained; no document text"),
    ("reports", "scope_document_ids"): (
        KEPT, "ids only; the record that a report was issued must survive"),
    ("report_documents", "document_id"): (
        KEPT, "id only; the record of which documents a report covered"),
    ("risks", "document_id"): (
        KEPT, "id only; hidden from non-admin lists because the document is "
              "in nobody's scope any more"),
    ("project_facts", "basis_document_id"): (
        KEPT, "id only; a person-confirmed project fact keeps its basis id, never "
              "deleted (W19); the basis is shown only to a reader who may open it"),
    ("stage_runs", "document_id"): (KEPT, "id and timing only; a speed log"),
    ("query_picture_passes", "attachment_document_ids"): (
        KEPT, "ids only (a JSON list); which query attachments the last picture pass read to the end, "
              "no text; a deleted id is simply read again if it ever comes back"),
    ("standard_acquisitions", "obtained_document_id"): (
        KEPT, "id only; the record that a standard was obtained"),
    ("vector_generation", "document_id"): (
        KEPT, "a random cache token; triggers rewrite it, holds no content"),
    ("watch_events", "document_id"): (
        KEPT, "id only; the intake log row stays"),
    ("crs_document_scope", "document_id"): (
        KEPT, "id and a scope key; numbering scopes must not be reused. "
              "NOT CHECKED: whether its `label` can carry a document name"),

    # ---- technical queries (technical_queries._ensure_schema) -----------
    ("query_attachments", "document_id"): (
        FK_SET_NULL,
        "the e-mail's record of an attachment stays (its file name is the e-mail's own); its link to the "
        "document read from it becomes NULL and the material counts it as not read",
    ),
    ("query_form_deadlines", "document_id"): (FK_CASCADE, "the deadline read from this form; read again from the file whenever it is held"),
    # ---- the foreign key refuses the delete -------------------------------
    ("query_evidence", "document_id"): (
        FK_RESTRICT,
        "a passage quoted as evidence for a technical query (exact_quote); ON DELETE RESTRICT, so the "
        "document cannot be deleted while a query's evidence quotes it, and the quote never outlives it",
    ),

    # ---- text taken from a document, erased by the delete (#436) ---------
    ("messages", "text"): (
        ERASED_ON_DELETE, "an answer citing the document is replaced; its filename "
                          "is removed from every other message"),
    ("messages", "payload"): (
        ERASED_ON_DELETE, "every passage or citation of the document loses its text "
                          "and filename; ids and page numbers stay"),
    ("reports", "snapshot_json"): (
        ERASED_ON_DELETE, "the snapshot is redacted the same way and its hash "
                          "recomputed; an audit row holds the old and new hash"),
    ("report_documents", "filename"): (
        ERASED_ON_DELETE, "the filename copied at report time; the row stays as the "
                          "record of what the report covered"),
    ("watch_events", "filename"): (
        ERASED_ON_DELETE, "the filename seen by the folder watcher; the intake row stays"),

    # ---- rows that still hold text taken from a document -----------------
    ("crs_comment_numbers", "document_name"): (
        HOLDS_TEXT, "a document name copied beside the comment number; CRS output "
                    "is the review path, left to s2 (#436 lane note)"),
    # WP011: an append-only audit record (who renamed, when, old and new shown name); the owner's rule is that it is never updated or
    # deleted, so a deleted document's shown names stay in it (a person's chosen names, not the document's text)
    ("document_name_history", "document_id"): (
        HOLDS_TEXT, "the audit history of a document's shown name; append-only by design, so it outlives the document"),
    # The document register (2 Dec 2026): the same kind of append-only record for the register's fields (number, title, revision,
    # type, discipline, originator, status, date, revision link): old and new value, who, when; it generalises the rename history
    ("document_field_history", "document_id"): (
        HOLDS_TEXT, "the history of a document's register fields; append-only by design, like the rename history"),
    # The general review (`aim_review_store`), owner decision of 16 Dec 2026 (DOCUMENT-DELETION-RETENTION-DESIGN): a signed or
    # issued review is SEALED, never erased; an unsigned review of a deleted paper has its text ERASED in place (ids, counts and
    # dates stay); a review resting on a deleted rule book is sealed. Every column of these tables is filed in `AIM_COLUMNS` below.
    ("aim_runs", "paper_document_id"): (
        SEALED_ON_DELETE, "the paper a general review ran on; a signed run is sealed with it, an unsigned run keeps the id only"),
    ("aim_lines", "book_document_id"): (
        SEALED_ON_DELETE, "the rule book a review line rests on; deleting that book seals the run (`sealed_access`)"),
    ("aim_comment_decisions", "paper_document_id"): (
        SEALED_ON_DELETE, "an engineer's decision on a comment, append-only; sealed with a signed run, its words erased in a draft"),
    ("aim_signoffs", "paper_document_id"): (
        SEALED_ON_DELETE, "an engineer's sign-off of a review, append-only; its record must outlive the paper it signed (sealed)"),
    ("aim_issues", "source_document_id"): (
        SEALED_ON_DELETE, "the paper an issue was found on; sealed with a signed run, its action words erased in a draft"),
    ("aim_issues", "book_document_id"): (
        SEALED_ON_DELETE, "the rule book an issue's requirement key names; deleting that book seals the run"),
    ("aim_issued_copies", "content"): (
        SEALED_ON_DELETE, "the contractor copy issued at a sign-off, byte for byte; never touched, so its sha256 still proves it"),
    ("aim_issued_copies", "filename"): (
        SEALED_ON_DELETE, "the issued copy's file name; kept with the sealed copy"),
    # Text taken from the paper, in a run NOT signed and NOT issued: erased in place when the paper is deleted
    # (`sealed_delete.clear_unsigned`); in a signed or issued run the same columns are sealed instead. Added below from
    # `AIM_COLUMNS` (its ERASED_ON_DELETE columns), so the two lists cannot disagree.
    ("aim_round2_runs", "earlier_document_id"): (
        SEALED_ON_DELETE, "the earlier revision whose comments a Round 2 run carried; deleting it erases those copies in an "
                          "unsigned run and seals a signed one (`sealed_access`)"),
    # The older tables that hold a document's text without a foreign key (owner, 16 Dec 2026; `document_derived`).
    **dict.fromkeys(
        (
            ("ocr_box", "document_id"),
            ("ocr_box", "text"),
            ("ocr_box_page", "document_id"),
            ("pid_drawing_readings", "document_id"),
            ("pid_drawing_readings", "reading"),
            ("page_picture_reads", "document_id"),
            ("agent_review_answer", "submittal_document_id"),
            ("agent_review_answer", "answer_json"),
            ("compile_runs", "standard_document_id"),
        ),
        (DELETED_BY_ROUTE,
         "derived from the document (its OCR boxes, drawing and picture readings, cached model"
         " answers about it): the delete route removes the rows (`document_derived`)"),
    ),
    ("compiled_rules", "standard_document_id"): (
        DELETED_BY_ROUTE, "a rule compiled from the rule book: deleted with it while held; a rule a person decided on is retired "
                          "and its quote erased (`document_derived.forget`)"),
    ("compiled_rules", "quote"): (
        ERASED_ON_DELETE, "the rule book's sentence: gone with a held rule, erased in place in a retired one (`document_derived`)"),
    **dict.fromkeys(
        (
            ("agent_review_rule", "standard_document_id"),
            ("agent_review_rule", "quote"),
            ("review_point_decision", "paper_document_id"),
            ("review_point_decision", "text"),
            ("review_point_decision", "original"),
            ("review_point_decision", "reason"),
            ("review_point_added", "paper_document_id"),
            ("review_point_added", "text"),
        ),
        (ERASED_ON_DELETE,
         "older review text written from the document: erased in place when it is deleted, kept"
         " as the signed record when that review was issued (`document_derived.forget`)"),
    ),
    ("review_point_undo", "paper_document_id"): (
        KEPT, "ids and dates only: an undo of a point decision names the paper, never its text"),
    ("agent_review_role_read", "document_id"): (
        KEPT, "ids, page numbers, counts and a checksum of what a review step read; never the text itself"),
    **{(table, "standard_document_id"): (
        KEPT, "the append-only approved rule book (never updated or deleted, by trigger): the delete of a rule book it cites is "
              "refused, nothing removed (`document_derived.refusal`)") for table in ("rulebook_provenance", "rulebook_snapshot")},
    ("rulebook_provenance", "quote"): (
        KEPT, "the approved rule book's sentence; its rule book cannot be deleted while it is cited (`document_derived.refusal`)"),
    # The seal record itself (`record_seals`): ids and dates only, never text.
    ("record_seals", "cause_document_id"): (
        KEPT, "id only: the deleted document that sealed a review run; the seal record outlives it by design"),
    # #437: removed by the delete route (`field_naming.forget_document`), so a
    # quote no longer outlives its document. Its own section because it is a
    # side table with no foreign key, like the keyword rows.
    ("canonical_field_names", "quote"): (
        DELETED_BY_ROUTE, "a quote from the document that justified a field name;"
        " the delete route removes the rows drawn from the document (#437)"),
    # W19 section reader: reading notes (points with quotes) per document version, no foreign key.
    ("contract_reading_notes", "document_id"): (
        DELETED_BY_ROUTE, "reading notes quote the document; the delete route removes them (`forget_reading_notes`)"),
    ("document_reading", "document_id"): (
        FK_CASCADE,
        "what was read of the document, in counts and places (`reading_state`)",
    ),
    # Goal 11 (16 Dec 2026): a drawing's tags, its sheet pages and its line readings are derived index rows of ONE document (no
    # row is shared by documents, none holds a sign-off or an audit record); no foreign key, so the delete route removes them
    # (`forget_drawing_rows`). The tags and nodes hold tag text read from the document.
    ("drawing_tags", "document_id"): (DELETED_BY_ROUTE, "the tags read from the document's drawing pages (`forget_drawing_rows`)"),
    ("drawing_tag_reads", "document_id"): (DELETED_BY_ROUTE, "counts and state of the document's tag reading (`forget_drawing_rows`)"),
    ("drawing_sheet_pages", "document_id"): (
        DELETED_BY_ROUTE, "page numbers and reason codes of the document's drawing sheets (`forget_drawing_rows`)"),
    ("pid_graph_reads", "document_id"): (DELETED_BY_ROUTE, "state of the document's line reading (`forget_drawing_rows`)"),
    ("pid_graph_pages", "document_id"): (DELETED_BY_ROUTE, "per-page state of the document's line reading (`forget_drawing_rows`)"),
    ("pid_graph_pages", "words_from"): (
        DELETED_BY_ROUTE, "a code word (text layer or OCR), no document text; goes with its page row (`forget_drawing_rows`)"),
    ("pid_graph_nodes", "document_id"): (DELETED_BY_ROUTE, "symbols with tag text read from the document (`forget_drawing_rows`)"),
    ("pid_graph_links", "document_id"): (DELETED_BY_ROUTE, "connections with line numbers read from the document (`forget_drawing_rows`)"),
    # OCR text of a Word file's pictures, keyed by file hash with no foreign key.
    # The picture, table and formula readings of a document (`document_parts`), no foreign key: removed by the delete route
    # (`forget_document_parts`). Keyed by document id, so a second document holding the same file keeps its own rows.
    ("document_parts", "document_id"): (
        DELETED_BY_ROUTE, "picture, table and formula readings of the document; the delete route removes them (`forget_document_parts`)"),
    ("document_parts", "text"): (
        DELETED_BY_ROUTE, "text read from the document's pictures and tables; goes with its row (`forget_document_parts`)"),
    ("word_picture_readings", "text"): (
        DELETED_BY_ROUTE,
        "OCR text from the document's pictures; `erase_document_text`"
        " removes it when no other document holds the same file (PR 1581)",
    ),
}

#: Columns that name a document. The test finds these by name in the full
#: schema; anything it finds that is not in REGISTRY fails the build.
REFERENCE_COLUMN_PATTERN = r"(^|_)document_ids?$"

#: Tables that are the document itself, not a reference to it.
NOT_REFERENCES = frozenset({"documents"})

#: EVERY column of the general review's tables, filed by what a delete of its paper (or of a rule book it rests on) does to it
#: (owner, 16 Dec 2026). `tests/test_o14_sealed_records.py` builds the schema and fails on an `aim_` column filed nowhere or twice,
#: so a column added later is decided before it ships.
#:   ERASED_ON_DELETE  text written from the paper: erased in place in a run that is not signed or issued (paper deleted);
#:                     sealed with a signed or issued run.
#:   SEALED_ON_DELETE  kept byte for byte; in a sealed run read only through `sealed_access.may_read`.
#:   KEPT              ids, counts, dates, fixed words, checksums and money: no document text.
AIM_COLUMNS: dict[str, dict[str, tuple[str, ...]]] = {
    "aim_runs": {
        ERASED_ON_DELETE: ("identity_json", "answered_json", "editor_json", "derived_json"),
        SEALED_ON_DELETE: ("paper_document_id", "books_json", "not_held_json", "unlisted_json", "references_json",
                           "listed_papers_json"),
        KEPT: ("run_id", "status", "method_version", "checklist_key", "checklist_sha256", "checklist_reused", "usd", "seconds",
               "calls_json", "completeness_json", "stop_reason", "created_at", "finished_at", "grouping_version",
               "issue_record_version"),
    },
    "aim_lines": {
        ERASED_ON_DELETE: ("field", "quote", "quote_unverified", "comment", "ask", "action", "subject_tag", "code_note",
                           "numbers_json", "code_compare_json"),
        SEALED_ON_DELETE: ("label", "standard", "book_document_id", "clause", "source", "topic", "named_books_json"),
        KEPT: ("run_id", "line_no", "item_id", "shown_label", "page", "deferred", "requirement_item_id", "producer"),
    },
    "aim_checklists": {
        # written from the rule books only, never from a paper: retired (current = 0, retired_at) when a book it names is deleted
        SEALED_ON_DELETE: ("body_json", "books_json"),
        KEPT: ("key", "sha256", "current", "kind", "equipment_type", "subject_key", "built_from", "items", "made_at", "made_by_run",
               "usd", "retired_at"),
    },
    "aim_comment_decisions": {
        ERASED_ON_DELETE: ("text", "original", "reason"),
        SEALED_ON_DELETE: ("paper_document_id",),
        KEPT: ("id", "run_id", "comment_key", "part", "state", "decided_by", "decided_at", "issue_id"),
    },
    "aim_signoffs": {
        SEALED_ON_DELETE: ("paper_document_id", "statement"),
        KEPT: ("id", "run_id", "signed_by", "signed_at", "review_code", "counts_json", "decisions_digest", "team_sha256"),
    },
    "aim_issued_copies": {
        SEALED_ON_DELETE: ("content", "filename"),
        KEPT: ("id", "run_id", "signoff_id", "sha256", "issued_by", "issued_at"),
    },
    "aim_issues": {
        ERASED_ON_DELETE: ("action", "subject_tag"),
        SEALED_ON_DELETE: ("book_document_id", "clause", "source_document_id", "source_revision"),
        KEPT: ("run_id", "issue_id", "requirement_item_id", "page", "deviation", "evidence_lines_json", "applicability", "status",
               "decision_key", "made_by", "made_at"),
    },
    "aim_issue_links": {
        KEPT: ("run_id", "line_no", "issue_id", "relation", "made_by", "reason", "made_at"),
    },
    # CRS Round 2 (`aim_round2_store`): the earlier revision's comments copied into a later run. Erased in place with an unsigned
    # run when its paper OR the earlier revision is deleted; sealed with a signed run (`sealed_delete.plan`).
    "aim_round2_runs": {
        SEALED_ON_DELETE: ("earlier_document_id",),
        KEPT: ("run_id", "earlier_run_id", "earlier_revision", "how", "signed", "comments", "removed"),
    },
    "aim_round2_rows": {
        ERASED_ON_DELETE: ("field", "title", "comment", "we_ask", "paper_says", "standard", "clause", "books_json", "numbers_json",
                           "quote", "reason", "compared", "code_limit_json"),
        KEPT: ("run_id", "n", "earlier_n", "earlier_page", "earlier_status", "status", "page"),
    },
}


def aim_erased_columns(table: str) -> tuple[str, ...]:
    """The columns of `table` erased in place in a review that is not signed when its paper is deleted."""
    return AIM_COLUMNS.get(table, {}).get(ERASED_ON_DELETE, ())


REGISTRY.update({
    (table, column): (ERASED_ON_DELETE, "text written from the paper in a review that is not signed: erased in place when the "
                                        "paper is deleted (`sealed_delete.clear_unsigned`); in a signed run it is sealed instead")
    for table in AIM_COLUMNS for column in aim_erased_columns(table)
})

#: Files, not rows. `reports.on_document_deleted` unlinks report files and
#: the page-image cache and stored PDF are removed by the route. The review
#: PDFs under `<data_dir>/review_reports` are removed by the route too (#437,
#: `review.remove_report_files`) - those rendered since the file name carries
#: the document id; older files cannot be tied to a document and stay until
#: the owner clears them. A deleted STANDARD also takes the review PDFs of the
#: submittals whose findings cite it (#1053, `review.submittals_citing`): they
#: print its requirement wording. `canonical_field_names.quote` rows drawn from the
#: document go with it (`field_naming.forget_document`).


def _scrub(value, document_id: str, filename: str):
    """`value` with the document's text gone: in every object whose
    `document_id` is this document, every string except the ids becomes
    `ERASED` (numbers such as page numbers stay); anywhere else, the
    filename is cut out of strings."""
    if isinstance(value, dict):
        if value.get("document_id") == document_id:
            return {k: (v if k in ("document_id", "chunk_id")
                        else _erase_all(v)) for k, v in value.items()}
        return {k: _scrub(v, document_id, filename) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, document_id, filename) for v in value]
    if isinstance(value, str) and filename and filename in value:
        return value.replace(filename, ERASED)
    return value


def _erase_all(value):
    if isinstance(value, str):
        return ERASED
    if isinstance(value, dict):
        return {k: _erase_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_erase_all(v) for v in value]
    return value


def _cites(value, document_id: str) -> bool:
    if isinstance(value, dict):
        return value.get("document_id") == document_id or any(
            _cites(v, document_id) for v in value.values())
    if isinstance(value, list):
        return any(_cites(v, document_id) for v in value)
    return False


def erase_document_text(conn: sqlite3.Connection, document_id: str, filename: str, *,
                        actor: dict | None = None) -> dict[str, int]:
    """#436 (owner decision 8 Oct): erase the document's text and filename
    from the rows that outlive it. Inside the delete's transaction, so the
    document and its copies go together or not at all.

    * a chat answer whose payload cites the document is replaced by `ERASED`,
      and so is every passage of it in the payload (ids and pages stay);
    * the filename is cut out of every other message, question, conversation
      title and watched-file path;
    * each report snapshot covering it is redacted the same way, its
      `snapshot_sha256` recomputed, and one `report.redacted` audit row
      records the old and new hash; the report row stays;
    * `report_documents.filename` and `watch_events.filename` become `ERASED`.

    Returns counts per kind of row changed.
    """
    import json

    from . import reports  # the snapshot's canonical form and hash have one home

    counts = {"erased_messages": 0, "erased_reports": 0, "erased_filenames": 0}
    like = f"%{document_id}%"
    for row in conn.execute(
            "SELECT id, text, payload FROM messages WHERE payload LIKE ?", (like,)).fetchall():
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        if not _cites(payload, document_id):
            continue
        conn.execute("UPDATE messages SET text = ?, payload = ? WHERE id = ?",
                     (ERASED if row["text"] is not None else None,
                      json.dumps(_scrub(payload, document_id, filename)), row["id"]))
        counts["erased_messages"] += 1
    if filename:
        # A filename typed into a question, a conversation title made from
        # it, or a watched file's full path: cut out wherever it appears.
        for table, column, key in (("messages", "text", "erased_messages"),
                                   ("messages", "resolved_question", "erased_messages"),
                                   ("conversations", "title", "erased_filenames"),
                                   ("watch_events", "source_path", "erased_filenames")):
            cur = conn.execute(
                f"UPDATE {table} SET {column} = replace({column}, ?, ?)"
                f" WHERE instr({column}, ?) > 0", (filename, ERASED, filename))
            counts[key] += cur.rowcount

    report_ids = [r[0] for r in conn.execute(
        "SELECT report_id FROM report_documents WHERE document_id = ?", (document_id,))]
    now = datetime.now(UTC).isoformat(timespec="seconds")
    for report_id in report_ids:
        row = conn.execute("SELECT snapshot_json, snapshot_sha256, question,"
                           " resolved_question FROM reports WHERE id = ?",
                           (report_id,)).fetchone()
        if row is None or not row["snapshot_json"]:
            continue
        snapshot = _scrub(json.loads(row["snapshot_json"]), document_id, filename)
        snapshot["answer"] = ERASED
        body = reports._canonical(snapshot)
        new_sha = reports._sha(body)
        conn.execute(
            "UPDATE reports SET snapshot_json = ?, snapshot_sha256 = ?,"
            " question = ?, resolved_question = ? WHERE id = ?",
            (body.decode("utf-8"), new_sha,
             _scrub(row["question"], document_id, filename),
             _scrub(row["resolved_question"], document_id, filename), report_id))
        conn.execute(
            """INSERT INTO audit_events
                   (at, actor_user_id, actor_username, action,
                    resource_type, resource_id, outcome, detail)
               VALUES (?, ?, ?, 'report.redacted', 'report', ?, 'ok', ?)""",
            (now, (actor or {}).get("id"),
             ((actor or {}).get("email") or "unauthenticated")[:200], report_id,
             f"document {document_id} deleted; snapshot_sha256 "
             f"old={row['snapshot_sha256']} new={new_sha}"))
        counts["erased_reports"] += 1

    for table in ("report_documents", "watch_events"):
        cur = conn.execute(f"UPDATE {table} SET filename = ? WHERE document_id = ?",
                           (ERASED, document_id))
        counts["erased_filenames"] += cur.rowcount
    return counts | forget_picture_readings(conn, document_id)


def forget_picture_readings(
    conn: sqlite3.Connection, document_id: str
) -> dict[str, int]:
    """A Word file's OCR text (`word_pictures`) is keyed by file hash, so no foreign
    key removes it: it goes with the last document holding those bytes. No table
    (the switch was never on): nothing to say."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'word_picture_readings'"
    ).fetchone()
    row = conn.execute(
        "SELECT sha256 FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if not exists or row is None:
        return {}
    shared = conn.execute(
        "SELECT 1 FROM documents WHERE sha256 = ? AND id <> ?", (row[0], document_id)
    ).fetchone()
    if shared:
        return {"word_picture_readings": 0}
    cur = conn.execute(
        "DELETE FROM word_picture_readings WHERE file_sha256 = ?", (row[0],)
    )
    return {"word_picture_readings": cur.rowcount}


def record_document_deleted(conn: sqlite3.Connection, document_id: str,
                            rows_removed: dict[str, int], *,
                            actor: dict | None = None) -> int:
    """One audit row for a delete, written inside the delete's transaction.

    The row and the delete commit together or not at all, so a deleted document
    always has a record and a record never describes a delete that did not
    happen. Ids and counts only: never a filename, never document text,
    because the audit table is the one most likely to be exported.
    """
    counts = " ".join(f"{t}={n}" for t, n in sorted(rows_removed.items()))
    cur = conn.execute(
        """INSERT INTO audit_events
               (at, actor_user_id, actor_username, action,
                resource_type, resource_id, outcome, detail)
           VALUES (?, ?, ?, 'document.deleted', 'document', ?, 'ok', ?)""",
        (datetime.now(UTC).isoformat(timespec="seconds"),
         (actor or {}).get("id"),
         ((actor or {}).get("email") or "unauthenticated")[:200],
         document_id, f"rows_removed: {counts}"))
    return int(cur.lastrowid)  # the seal rows of this delete name it (`sealed_delete.seal`)


def forget_quotes(conn: sqlite3.Connection, document_id: str) -> int:
    """#437: the `canonical_field_names.quote` rows drawn from this document
    go with it (the registry files the column as DELETED_BY_ROUTE; it was the
    one text column a delete left behind). Inside the delete's transaction;
    returns the rows removed. The stored Claude answers quote it too: they go as well."""
    from . import claude_answer_cache, clause_review_claude
    from .field_naming import forget_document

    claude_answer_cache.forget_documents([document_id])
    clause_review_claude.forget_documents(conn, [document_id])
    return forget_document(conn, document_id)


#: The drawing tables `forget_drawing_rows` clears (each made lazily by `drawing_tags` / `pid_graph_store`).
DRAWING_TABLES = ("drawing_tags", "drawing_tag_reads", "drawing_sheet_pages", "pid_graph_links", "pid_graph_nodes",
                  "pid_graph_pages", "pid_graph_reads")


def forget_drawing_rows(conn: sqlite3.Connection, document_id: str) -> int:
    """Goal 11: the document's drawing tags, sheet pages and line readings go with it (no foreign key; inside the delete's
    transaction). A table not made yet is passed over. Returns the rows removed."""
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return sum(max(conn.execute(f"DELETE FROM {t} WHERE document_id = ?", (document_id,)).rowcount, 0)
               for t in DRAWING_TABLES if t in have)


def forget_document_parts(conn: sqlite3.Connection, document_id: str) -> int:
    """The document's picture, table and formula readings (`document_parts`) go with it: no foreign key, inside the delete's
    transaction. Rows are keyed by document id, so another document holding the same file keeps its own readings. A table not made
    yet is passed over. Returns the rows removed."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'document_parts'").fetchone() is None:
        return 0
    return max(conn.execute("DELETE FROM document_parts WHERE document_id = ?", (document_id,)).rowcount, 0)


def forget_reading_notes(conn: sqlite3.Connection, document_id: str) -> int:
    """W19: the section reader's stored notes (points quoting the document) go with it; no foreign key, so the
    delete route removes them inside its transaction. Returns the rows removed."""
    return max(conn.execute("DELETE FROM contract_reading_notes WHERE document_id = ?", (document_id,)).rowcount, 0)


def submittals_citing(standard_document_id: str) -> list[str]:
    """#1053: the submittals whose findings cite this standard. Their review
    PDFs print the standard's requirement wording (`review.render_report`), so
    when the standard is deleted those files go too - the quote must not
    outlive the document. Read BEFORE the delete: the cascade nulls the
    citation. A library that never ran a review has no findings table yet; it
    cites nothing, and the delete must not fail on it."""
    from . import review
    from .db import connect
    review.ensure_schema()
    return [r[0] for r in connect().execute(
        "SELECT DISTINCT document_id FROM review_findings"
        " WHERE standard_document_id = ? AND document_id != ? ORDER BY document_id",
        (standard_document_id, standard_document_id))]


def citing_report_files(standard_document_id: str) -> list:
    """#1053: the review PDFs of every submittal that cites this standard (read only, BEFORE the cascade nulls the citation);
    the delete route removes them only after its transaction commits."""
    from . import review
    return [path for s in submittals_citing(standard_document_id) for path in review.report_files_for(s)]

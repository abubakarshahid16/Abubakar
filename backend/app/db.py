"""SQLite storage. WAL mode, foreign keys on, one connection per thread."""

import contextlib
import functools
import json
import sqlite3
import threading
import time
from pathlib import Path

from . import live_guard
from .config import settings

_local = threading.local()

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS documents (
    id                TEXT PRIMARY KEY,
    filename          TEXT NOT NULL,
    sha256            TEXT NOT NULL UNIQUE,
    size_bytes        INTEGER NOT NULL,
    stored_path       TEXT NOT NULL,
    page_count        INTEGER,
    pages_done        INTEGER NOT NULL DEFAULT 0,
    chunk_count       INTEGER NOT NULL DEFAULT 0,
    chunk_count_total INTEGER NOT NULL DEFAULT 0,
    chunk_signature   TEXT,
    status            TEXT NOT NULL DEFAULT 'queued',
    needs_ocr_pages   INTEGER NOT NULL DEFAULT 0,
    equation_pages    INTEGER NOT NULL DEFAULT 0,
    error_code        TEXT,
    error_message     TEXT,
    uploaded_at       TEXT NOT NULL,
    indexed_at        TEXT,
    -- #177. Also added by `_migrate` for databases written before it.
    priority          INTEGER NOT NULL DEFAULT 0,
    claimed_by        TEXT,
    claimed_at        TEXT,
    -- 'flow' for a Word document (no fixed pages: its "pages" are reading
    -- units and a citation uses chunks.locator); NULL or 'fixed' for a PDF.
    pagination        TEXT,
    -- WP011: the name a person chose to show; NULL = the automatic `filename`. Display only, never identity.
    display_name      TEXT
);
-- WP011: every rename of a document's shown name. Append-only (the triggers refuse an update or a delete); no foreign key,
-- so the history outlives anything done to the document row.
CREATE TABLE IF NOT EXISTS document_name_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL,
    old_name    TEXT NOT NULL,
    new_name    TEXT NOT NULL,
    renamed_by  TEXT,
    renamed_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_document_name_history_doc ON document_name_history(document_id, id);
CREATE TRIGGER IF NOT EXISTS document_name_history_no_update BEFORE UPDATE ON document_name_history
BEGIN SELECT RAISE(ABORT, 'document name history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS document_name_history_no_delete BEFORE DELETE ON document_name_history
BEGIN SELECT RAISE(ABORT, 'document name history is append-only'); END;
-- The document register (owner, 2 Dec 2026): every change of a register field (number, title, revision, type, discipline,
-- originator, status, date, and the revision link `superseded_by`): the old value, the new value, who or what changed it, when.
-- `source` is 'person' (changed_by = the user) or 'register_reader'. Append-only, no foreign key (it outlives the document row).
CREATE TABLE IF NOT EXISTS document_field_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL,
    field       TEXT NOT NULL,
    old_value   TEXT,
    new_value   TEXT,
    source      TEXT NOT NULL,
    changed_by  TEXT,
    changed_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_document_field_history_doc ON document_field_history(document_id, field, id);
CREATE TRIGGER IF NOT EXISTS document_field_history_no_update BEFORE UPDATE ON document_field_history
BEGIN SELECT RAISE(ABORT, 'document field history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS document_field_history_no_delete BEFORE DELETE ON document_field_history
BEGIN SELECT RAISE(ABORT, 'document field history is append-only'); END;
CREATE TABLE IF NOT EXISTS intake_blocks (document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE, page_no INTEGER NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, rows_json TEXT, block_hash TEXT, reason TEXT, PRIMARY KEY (document_id, page_no, seq));
CREATE TABLE IF NOT EXISTS intake_reasons (document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE, page_no INTEGER NOT NULL, code TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY (document_id, page_no, code));
-- W5b-02 (#526): what SORT of document this is (datasheet, procedure, study,
-- report, FEED, letter). `kind` is NULL when the router could not decide and an
-- engineer has been asked (state 'needs_engineer'); a kind is a SUGGESTION until
-- a person confirms it. Classification, never access control (rule 5).
CREATE TABLE IF NOT EXISTS document_kinds (
    document_id    TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    kind           TEXT,
    state          TEXT NOT NULL,
    evidence       TEXT,
    router_version TEXT,
    routed_at      TEXT NOT NULL,
    confirmed_by   TEXT REFERENCES users(id) ON DELETE SET NULL,
    confirmed_at   TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id                    TEXT PRIMARY KEY,
    document_id           TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    stage                 TEXT NOT NULL DEFAULT 'extract',
    state                 TEXT NOT NULL DEFAULT 'running',
    pages_total           INTEGER,
    pages_done            INTEGER NOT NULL DEFAULT 0,
    last_completed_batch  INTEGER,
    retries               INTEGER NOT NULL DEFAULT 0,
    error_code            TEXT,
    error_message         TEXT,
    started_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL,
    -- #177. Also added by `_migrate` for databases written before it.
    priority              INTEGER NOT NULL DEFAULT 0,
    claimed_by            TEXT,
    claimed_at            TEXT,
    next_attempt_at       TEXT
);

CREATE TABLE IF NOT EXISTS pages (
    document_id   TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no       INTEGER NOT NULL,
    text          TEXT NOT NULL,
    char_count    INTEGER NOT NULL,
    needs_ocr     INTEGER NOT NULL DEFAULT 0,
    equation_heavy INTEGER NOT NULL DEFAULT 0,
    batch_no      INTEGER NOT NULL,
    -- Ruled tables read by geometry at extraction (extract.page_tables):
    -- rows plus the indices of the `text` lines they cover. NULL = none found
    -- or extracted before the table reader existed.
    tables_json   TEXT,
    -- Why this page was or was not routed to recognition (`ocr.route_page`,
    -- audit F6): a code and the measurements, never page text. NULL on a page
    -- decided before routing was recorded - `ocr_route_version` NULL or older
    -- than `ocr.OCR_ROUTE_VERSION` marks the decision stale, and
    -- `scripts/reroute_ocr.py` re-decides it without re-extracting.
    ocr_route     TEXT,
    ocr_route_version TEXT,
    PRIMARY KEY (document_id, page_no)
);

-- Recognised text. A SEPARATE TABLE, deliberately, and this is the whole
-- point of it: extract.py writes `pages` with INSERT OR REPLACE, which deletes
-- the row and inserts a new one. Any column on `pages` - a provenance flag and
-- the recognised text alike - is therefore destroyed by a re-extraction, and
-- states.py explicitly permits re-extraction from both no_searchable_content
-- and failed. Twenty minutes of recognition would be silently overwritten by
-- the empty extraction that triggered it. Extraction cannot reach this table (ADR-0006).
CREATE TABLE IF NOT EXISTS page_ocr (
    document_id   TEXT    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no       INTEGER NOT NULL,
    text          TEXT    NOT NULL,      -- already through normalise_text
    char_count    INTEGER NOT NULL,
    -- Provenance: a result states what it ran against, so a number is never
    -- orphaned from its conditions.
    engine        TEXT    NOT NULL,      -- 'rapidocr-3.9.2'
    model         TEXT    NOT NULL,      -- 'PP-OCRv6_det_tiny+PP-OCRv6_rec_tiny'
    dpi           INTEGER NOT NULL,
    -- Confidence is data, not a knob. Stored so a threshold can be set from
    -- measurement later; NULL when the page produced no boxes at all.
    mean_conf     REAL,
    min_conf      REAL,
    box_count     INTEGER NOT NULL,
    -- How many of THIS page's individual word boxes scored below
    -- `settings.ocr_low_conf_threshold`. mean_conf/min_conf are one number
    -- for the whole page; a page with one bad word among 200 and a page with
    -- fifty bad words can show the same min_conf. This is the count the
    -- other two cannot give (`ocr.recognise_batch`).
    low_conf_boxes INTEGER NOT NULL DEFAULT 0,
    -- Characters outside the document's expected script. Non-zero means the
    -- recogniser emitted something it should not be able to - under a
    -- Latin-only recogniser this should never fire, which makes it a guard on
    -- the guard.
    alphabet_violations INTEGER NOT NULL DEFAULT 0,
    alphabet_sample     TEXT,
    seconds       REAL    NOT NULL,
    recognised_at TEXT    NOT NULL,
    batch_no      INTEGER NOT NULL,
    -- Set when recognition FAILED on this page (audit F7): the row still
    -- exists, with empty text, so the page counts as consumed and one bad
    -- page cannot hold the whole document out of search. NULL on success.
    error         TEXT,
    PRIMARY KEY (document_id, page_no)
);

CREATE TABLE IF NOT EXISTS chunks (
    id             TEXT PRIMARY KEY,
    document_id    TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    filename       TEXT NOT NULL,
    ordinal        INTEGER NOT NULL,
    page_start     INTEGER NOT NULL,
    page_end       INTEGER NOT NULL,
    section        TEXT,
    -- The parent block this chunk came out of. Retrieval works on the small
    -- chunk; the reader is shown the surrounding block, because a clause cut
    -- between its table and its notes answers with the notes and leaves the
    -- figure behind. See expand_passage.
    parent_id      TEXT,
    kind           TEXT NOT NULL DEFAULT 'prose',
    text           TEXT NOT NULL,
    token_count    INTEGER NOT NULL,
    content_hash   TEXT NOT NULL,
    retrievable    INTEGER NOT NULL DEFAULT 1,
    quality_flags  TEXT,
    -- 'extracted' | 'recognised'. If ANY page a chunk spans was recognised,
    -- the whole chunk is 'recognised': a reader cannot tell which sentence
    -- came from where, so the label makes the weaker claim. A third 'mixed'
    -- state was considered and rejected - it pushes an unresolvable hedge onto
    -- the reader. Carried here rather than joined back to pages so retrieval
    -- and the UI see it without a join.
    text_source    TEXT NOT NULL DEFAULT 'extracted',
    -- Minimum confidence over the chunk's recognised pages: the weakest
    -- evidence governs. NULL unless text_source = 'recognised'.
    ocr_min_conf   REAL,
    -- Characters in this chunk the document's script cannot contain. PROOF of
    -- a substitution rather than an opinion about one: two chunks can both sit
    -- at 0.95 confidence and one of them contains a CJK ideograph.
    ocr_alphabet_violations INTEGER NOT NULL DEFAULT 0,
    ocr_alphabet_sample     TEXT,
    -- Where the chunk sits: its heading chain ("4 Piping > 4.2 Pipes larger
    -- than 2 inch > 4.2.1"). INDEX-ONLY - keyword and embedding input, never
    -- quoted. NULL for chunks made before CHUNKER_VERSION 8, and for a
    -- section two different chains set (chunker.segment_document).
    context                 TEXT,
    -- Where the chunk sits in a document with no fixed pages ("4.2 > para 3").
    -- NULL for a PDF chunk, which is cited by page.
    locator                 TEXT
);

CREATE TABLE IF NOT EXISTS chunk_vectors (
    chunk_id     TEXT PRIMARY KEY,
    document_id  TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    dim          INTEGER NOT NULL,
    vector       BLOB NOT NULL,
    model        TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vectors_document ON chunk_vectors(document_id);

CREATE TABLE IF NOT EXISTS exclusions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id   TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    scope         TEXT NOT NULL,          -- 'page' | 'chunk'
    page_start    INTEGER,
    page_end      INTEGER,
    chunk_id      TEXT,
    rule          TEXT NOT NULL,          -- which rule excluded it
    reason        TEXT,                   -- the detail behind the rule
    text_sample   TEXT NOT NULL,          -- what was dropped
    text_length   INTEGER NOT NULL,
    -- Non-zero means the dropped text carried numbered clause headings AND
    -- real prose. That combination is body text, so an exclusion carrying it
    -- almost certainly threw away real content - which is exactly what
    -- happened to NORSOK page 11 and its entire Clause 8. Surfaced in the UI
    -- as an ALERT rather than a count, and it doubles as a regression
    -- detector: the classifier gate should keep this at zero.
    clause_headings INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

-- PERMANENT CRS COMMENT NUMBERS (2026-09-29). Industry practice for a
-- Comment Resolution Sheet: every comment carries an ID that is "permanent and
-- never reused" and follows the comment to the next revision. The sheet used
-- to print Item No 1..N (renumbered on every export) plus a digest reference
-- that changed with every review run - neither survives a resubmittal.
--
-- `scope_key` is the submittal's own number (so a revision uploaded as a new
-- document but carrying the same submittal number continues ONE sequence and
-- never reuses a number), or the document id when the submittal carried none.
-- `row_key` is what the comment is ABOUT (`crs_mapping.comment_key`), not
-- where it landed or which run produced it, so the same comment keeps its
-- number across re-exports, re-runs and an unchanged resubmittal.
--
-- DELIBERATELY NO FOREIGN KEY AND NO CASCADE: deleting a document must not
-- free its numbers for reuse. Numbers are minted only by write routes
-- (`main._mint_crs_numbers`), never by the export or preview, which stay
-- read-only. `status` is the Final Resolution column: 'Open' when minted,
-- 'Closed' only by an authenticated reviewer, who is recorded.
CREATE TABLE IF NOT EXISTS crs_comment_numbers (
    scope_key       TEXT    NOT NULL,
    row_key         TEXT    NOT NULL,
    seq             INTEGER NOT NULL,
    label           TEXT    NOT NULL,
    first_document_id TEXT,
    first_review_run_id TEXT,
    assigned_at     TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'Open',
    status_by       TEXT,
    status_at       TEXT,
    -- The reviewer's closing note ("verified on Rev 1 p.4"), optional.
    status_note     TEXT,
    -- THE CONTRACTOR'S REPLY: one of `crs_numbers.RESPONSE_CODES`, or NULL when
    -- their reply stated none (never guessed), plus their words. Who entered
    -- it and how: an imported returned sheet, or recorded by an engineer.
    response_code   TEXT,
    response_text   TEXT,
    response_by     TEXT,
    response_at     TEXT,
    response_source TEXT,
    -- WHAT THE COMMENT SAID when last seen on a sheet, so an Open comment can
    -- be carried forward onto a later run or revision that no longer produces
    -- it, until a reviewer closes it. Local, like the findings it came from.
    document_name   TEXT,
    page_section    TEXT,
    comment         TEXT,
    comment_by      TEXT,
    standard_reference TEXT,
    last_review_run_id TEXT,
    -- R15 (#779): 1 when an engineer made the comment theirs (it is ISSUED:
    -- carried forward, printed as confirmed); 0 for a machine draft that was
    -- numbered when its review finished. A number is never reused either way.
    issued          INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (scope_key, row_key),
    UNIQUE (scope_key, seq)
);

-- WHICH SEQUENCE A DOCUMENT'S COMMENTS ARE NUMBERED IN, fixed the first time
-- one of its comments is numbered (`crs_numbers.assign`). The sequence is the
-- document NUMBER's (stable across revisions), but a document number can be
-- edited later; without this, an edit would silently move every existing
-- comment of the document to a new sequence and a contractor quoting
-- CRS-X-004 would find nothing. No foreign key, deliberately, like the
-- numbers themselves.
CREATE TABLE IF NOT EXISTS crs_document_scope (
    document_id     TEXT    PRIMARY KEY,
    scope_key       TEXT    NOT NULL,
    label           TEXT    NOT NULL,
    fixed_at        TEXT    NOT NULL
);

-- One line per thing that happened to a numbered comment: numbered, a reply
-- recorded or imported, opened or closed. Who and when, never inferred.
CREATE TABLE IF NOT EXISTS crs_comment_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_key       TEXT    NOT NULL,
    seq             INTEGER NOT NULL,
    at              TEXT    NOT NULL,
    by              TEXT,
    event           TEXT    NOT NULL,
    detail          TEXT
);
CREATE INDEX IF NOT EXISTS idx_crs_comment_events ON crs_comment_events(scope_key, seq);

-- THE PAGE LEDGER (master order B3). One row per page of every document, so a
-- page never disappears silently: what its native text was, whether OCR was
-- needed and ran, whether any retrievable chunk covers it (and if not, which
-- rule excluded it), and - for a contractor submittal - whether fields were
-- read from it and, if not, WHY. Before this the per-page parse outcome of
-- `datasheets.extract_facts` was returned to its caller and thrown away, and
-- a review wrote "the submittal states no value" about requirements whose
-- value could sit on a page nobody had read into fields.
--
-- Rebuilt from `pages`, `page_ocr`, `chunks` and `exclusions` by
-- `page_ledger.refresh` (idempotent); the `facts_*` columns are written by
-- fact extraction itself (`facts_recorded_by = 'extraction'`) and otherwise
-- DERIVED from the stored facts with the reason stated as not recorded.
-- Rebuildable, so it holds no evidence of its own: deleting it loses nothing.
CREATE TABLE IF NOT EXISTS page_ledger (
    document_id     TEXT    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no         INTEGER NOT NULL,
    file_sha256     TEXT,
    -- 'text' | 'empty' | 'needs_ocr' | 'not_extracted'
    native_status   TEXT    NOT NULL DEFAULT 'unknown',
    native_chars    INTEGER,
    -- 'not_required' | 'pending' | 'done'
    ocr_status      TEXT    NOT NULL DEFAULT 'unknown',
    -- the routing reason (pages.ocr_route) or, when recognition failed, why
    ocr_reason      TEXT,
    ocr_engine      TEXT,
    ocr_mean_conf   REAL,
    ocr_low_conf_boxes INTEGER,
    ocr_seconds     REAL,
    -- 'retrievable' | 'excluded' | 'not_retrievable' | 'no_chunk' | 'not_chunked'
    index_status    TEXT    NOT NULL DEFAULT 'unknown',
    index_reason    TEXT,
    -- No layout/table-reconstruction stage exists yet (B4, #180). The vision
    -- tier DOES now exist (B7, `datasheets.vision_route`) - `vision_status`/
    -- `vision_reason` hold its REAL per-page decision when `vision_recorded_by
    -- = 'extraction'` (2026-09-27); otherwise `page_ledger.refresh` fills an
    -- honest fallback (the reader is off, or this page has not been read
    -- since the fix that started recording it) rather than the placeholder
    -- every page used to get regardless of what actually happened.
    layout_status   TEXT    NOT NULL DEFAULT 'no_layout_stage',
    vision_status   TEXT    NOT NULL DEFAULT 'not_attempted',
    vision_reason   TEXT,
    vision_recorded_by TEXT,
    -- 'not_applicable' | 'facts' | 'no_facts' | 'no_fields' | 'unreadable' | 'not_reached' | 'not_run'
    facts_status    TEXT    NOT NULL DEFAULT 'unknown',
    facts_count     INTEGER,
    facts_reason    TEXT,
    -- 'extraction' (written by extract_facts) | 'derived' (inferred from rows)
    facts_recorded_by TEXT,
    extractor_version TEXT,
    updated_at      TEXT    NOT NULL,
    PRIMARY KEY (document_id, page_no)
);

-- ---------------------------------------------------------------- access
-- Entirely new ground: before this there was no user, tenant, grant, project
-- or role table anywhere in the schema. Additive and idempotent, matching the
-- existing style - CREATE TABLE IF NOT EXISTS here, PRAGMA table_info in
-- _migrate for columns on tables that already exist. No version table, because
-- this schema has never had one and inventing one for five tables would be a
-- second convention rather than a followed one.
--
-- ROLE GRANTS ONLY. The plan also specifies per-user allow/deny on documents;
-- that is deliberately NOT built here. Its primary key cannot represent both a
-- narrower allow and a deny for the same (user, document, permission), so the
-- semantics are ambiguous before the first row is written. Roles that work now,
-- a deny model when it is specified.

-- Reports: a frozen snapshot of one answer and the documents it cited, and
-- the PDF rendered from that snapshot alone. Additive, no version table.
--
-- message_id and conversation_id are ON DELETE SET NULL: deleting a
-- conversation must not delete the record that a report was issued - the same
-- reasoning audit_events uses for its actor. owner_username is denormalised
-- for the same reason.
CREATE TABLE IF NOT EXISTS reports (
    id                  TEXT PRIMARY KEY,
    created_at          TEXT NOT NULL,
    message_id          TEXT REFERENCES messages(id) ON DELETE SET NULL,
    conversation_id     TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    owner_user_id       TEXT,
    owner_username      TEXT,
    auth_mode           TEXT NOT NULL,
    -- the authorisation decision, frozen
    scope_unrestricted  INTEGER NOT NULL DEFAULT 0,
    scope_document_ids  TEXT NOT NULL,
    question            TEXT,
    resolved_question   TEXT,
    snapshot_json       TEXT NOT NULL,
    snapshot_sha256     TEXT NOT NULL,
    config_version      TEXT NOT NULL,
    renderer            TEXT NOT NULL,
    template_version    TEXT NOT NULL,
    -- NEVER serialised to a client. NULL once a cited document is deleted.
    stored_path         TEXT,
    suppressed_reason   TEXT,
    report_sha256       TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    page_count          INTEGER NOT NULL
);

-- One row per cited document with its state FROZEN at generation. document_id
-- is deliberately NOT a foreign key: a deleted document must not erase the
-- record that it was cited. revision and approval_status are NULL because no
-- such columns exist on documents - rendered as "not recorded", never invented.
CREATE TABLE IF NOT EXISTS report_documents (
    report_id        TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    document_id      TEXT NOT NULL,
    filename         TEXT NOT NULL,
    sha256           TEXT NOT NULL,
    page_count       INTEGER,
    chunk_signature  TEXT,
    indexed_at       TEXT,
    revision         TEXT,
    approval_status  TEXT,
    passages_cited   INTEGER NOT NULL DEFAULT 0,
    text_source      TEXT,
    PRIMARY KEY (report_id, document_id)
);

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    -- Hash only. There is no column a password could be stored in, which is a
    -- cheaper guarantee than a rule saying not to.
    password_hash TEXT NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    token_epoch   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS roles (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    -- 'discipline' | 'capability'. The ONE thing this column exists to say:
    -- `admin` is a CAPABILITY, not a fifth discipline. An administrator also
    -- works somewhere - an IT administrator is IT *and* admin - so admin is
    -- orthogonal to the four disciplines (Civil Engineering, Mechanical,
    -- Chemical-Process, IT) rather than a member of them. Modelling it as a
    -- discipline forces a false choice and leaves an admin unable to see their
    -- own documents. See docs/design-admin-screen.md.
    --
    -- Why a column here rather than a boolean on `users` or a separate
    -- capability table: user_roles is ALREADY many-to-many, so a person
    -- holding IT and admin at once needs no new table and no new join - the
    -- storage was always capable of it. What was missing was any way to tell
    -- the two kinds APART, and without that the admin screen's `disciplines[]`
    -- and `is_admin` cannot be derived from the database at all; the split
    -- would live in a Python constant in one script that every other caller
    -- would have to import. A boolean on `users` would fix is_admin alone and
    -- leave a second capability needing a second column.
    --
    -- Defaulting to 'discipline' keeps every row written by existing code -
    -- all of which inserts (id, name, description, created_at) - meaningful
    -- rather than NULL.
    kind        TEXT NOT NULL DEFAULT 'discipline',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_roles (
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id    TEXT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    -- NOT NULL AND NO DEFAULT, deliberately: a role grant with no recorded
    -- time is an audit record that cannot answer "when did this person get
    -- this access", which is the first question asked after an incident.
    --
    -- Stated here because it is not obvious from any calling code and costs
    -- twenty minutes to rediscover: a hand-written INSERT that omits this
    -- column fails with `NOT NULL constraint failed: user_roles.granted_at`,
    -- and every insert in the repository supplies it, so nothing demonstrates
    -- the requirement. Use `scripts/seed_access.py` rather than raw SQL.
    granted_at TEXT NOT NULL,
    granted_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, role_id)
);

-- Which ROLES may see which documents. There is no row meaning "everyone", and
-- no wildcard document id: absence of a row is the only way to express "no
-- access", so deny-by-default is a property of the schema rather than of the
-- code that reads it.
CREATE TABLE IF NOT EXISTS document_role_access (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    role_id     TEXT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission  TEXT NOT NULL DEFAULT 'read',
    granted_at  TEXT NOT NULL,
    granted_by  TEXT REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (document_id, role_id, permission)
);

CREATE INDEX IF NOT EXISTS idx_dra_role ON document_role_access(role_id, permission);

-- WP008 (owner, 2 Dec 2026): a MERGED PDF (several documents combined into one file) is split into its parts
-- by the ingest worker (`merged_split`). One plan per stored PDF, decided once: 'single' (read in as before),
-- 'merged' or 'kept_whole' (a technical-query attachment). Counts and methods only, never page text.
CREATE TABLE IF NOT EXISTS merged_pdf_plans (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    outcome     TEXT NOT NULL,
    method      TEXT,
    parts_total INTEGER NOT NULL DEFAULT 0,
    facts_json  TEXT,
    checked_at  TEXT NOT NULL,
    finished_at TEXT,
    -- a person accepted the split (an offer, or a plan left unfinished on a file read in meanwhile): who and when
    accepted_at TEXT,
    accepted_by TEXT,
    -- why the last split stopped (an error's kind and counts, never document text); the plan is an offer again
    error       TEXT
);
-- One row per part of a merged PDF. Pages are 1-based and inclusive IN THE PARENT: a child's page n is the
-- parent's page first_page + n - 1. state: 'planned' -> 'written' (child_id set) or 'duplicate' (already held:
-- duplicate_of, or duplicate_of_part for an earlier part of the same file). The parent file is never rewritten.
CREATE TABLE IF NOT EXISTS merged_pdf_parts (
    parent_id         TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    part_no           INTEGER NOT NULL,
    first_page        INTEGER NOT NULL,
    last_page         INTEGER NOT NULL,
    method            TEXT NOT NULL,
    title             TEXT NOT NULL,
    incomplete_note   TEXT,
    state             TEXT NOT NULL DEFAULT 'planned',
    child_sha256      TEXT,
    child_id          TEXT REFERENCES documents(id) ON DELETE SET NULL,
    duplicate_of      TEXT REFERENCES documents(id) ON DELETE SET NULL,
    duplicate_of_part INTEGER,
    duplicate_note    TEXT,
    -- a held document this part may be a new revision of (at least half its pages the same; read in all the same)
    revision_of       TEXT REFERENCES documents(id) ON DELETE SET NULL,
    -- 1: the same file is held where a reader of the merged file may not read it: counted, never named or widened
    held_other_access INTEGER NOT NULL DEFAULT 0,
    -- the document role this part was given FROM its parent; a role a person set on the part differs and is kept
    role_inherited    TEXT,
    -- why this part could not be made on the last try (an error's kind only); it is tried again on the next accept
    error             TEXT,
    done_at           TEXT,
    PRIMARY KEY (parent_id, part_no)
);
CREATE INDEX IF NOT EXISTS idx_merged_parts_child ON merged_pdf_parts(child_id);
-- A part of a merged PDF reads EXACTLY like the file it came from (rule 5), whatever path writes or removes a grant.
-- `trg_merged_part_grants`: a grant written on the merged file after its parts exist (the upload route grants right
-- after the upload; the split may already have run) reaches its parts. `trg_merged_part_revokes`: a grant removed from
-- the merged file is removed from its parts too. Only parts this file wrote (state 'written', child_id), never a held
-- document it duplicates. Two levels (a part's own parts, when a part was split again), spelled out because SQLite
-- allows no WITH inside a trigger and `recursive_triggers` is off here (a trigger's own writes do not fire it again;
-- with it on, the same rows are reached twice and INSERT OR IGNORE / DELETE make that harmless).
-- DELETING THE MERGED FILE ITSELF: its grant rows go by the cascade while its documents row is already gone, so the
-- revoke trigger's WHEN does not hold and the parts KEEP their grants; they stay readable by the same roles.
CREATE TRIGGER IF NOT EXISTS trg_merged_part_grants AFTER INSERT ON document_role_access
BEGIN
    INSERT OR IGNORE INTO document_role_access (document_id, role_id, permission, granted_at, granted_by)
    SELECT kid, NEW.role_id, NEW.permission, NEW.granted_at, NEW.granted_by FROM (
        SELECT p.child_id AS kid FROM merged_pdf_parts p
        WHERE p.parent_id = NEW.document_id AND p.state = 'written' AND p.child_id IS NOT NULL
        UNION SELECT q.child_id FROM merged_pdf_parts p JOIN merged_pdf_parts q ON q.parent_id = p.child_id
        WHERE p.parent_id = NEW.document_id AND p.state = 'written' AND q.state = 'written'
          AND q.child_id IS NOT NULL);
END;
CREATE TRIGGER IF NOT EXISTS trg_merged_part_revokes AFTER DELETE ON document_role_access
WHEN EXISTS (SELECT 1 FROM documents WHERE id = OLD.document_id)
BEGIN
    DELETE FROM document_role_access
    WHERE role_id = OLD.role_id AND permission = OLD.permission AND document_id IN (
        SELECT p.child_id FROM merged_pdf_parts p
        WHERE p.parent_id = OLD.document_id AND p.state = 'written' AND p.child_id IS NOT NULL
        UNION SELECT q.child_id FROM merged_pdf_parts p JOIN merged_pdf_parts q ON q.parent_id = p.child_id
        WHERE p.parent_id = OLD.document_id AND p.state = 'written' AND q.state = 'written'
          AND q.child_id IS NOT NULL);
END;

-- #620: an administrator's confirmation that a Company standard uploaded by a
-- non-admin may be used by reviews (`company_standard_confirm`). One row per
-- document; the confirmer's name is kept as at the time, like audit_events.
CREATE TABLE IF NOT EXISTS company_standard_confirmations (
    document_id       TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    confirmed_by      TEXT REFERENCES users(id) ON DELETE SET NULL,
    confirmed_by_name TEXT,
    confirmed_at      TEXT NOT NULL
);

-- The same paper held twice: `document_id` is set aside as the copy of `kept_id` (`document_copies`). Nothing is deleted.
CREATE TABLE IF NOT EXISTS document_copies (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    kept_id     TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    difference  TEXT NOT NULL DEFAULT '',
    set_by_name TEXT NOT NULL,
    set_at      TEXT NOT NULL,
    CHECK (document_id <> kept_id)
);
CREATE INDEX IF NOT EXISTS idx_document_copies_kept ON document_copies(kept_id);
CREATE INDEX IF NOT EXISTS idx_user_roles_user ON user_roles(user_id);

-- Append-only record of who did what. `actor_user_id` is nullable and
-- ON DELETE SET NULL on purpose: deleting a user must not delete the evidence
-- that they acted, and an audit row that vanishes with its subject is not an
-- audit row.
CREATE TABLE IF NOT EXISTS audit_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    at            TEXT NOT NULL,
    -- TWO FIELDS FOR THE ACTOR, ON PURPOSE, answering two different
    -- questions. The nullable FK answers "does this account still exist" and
    -- goes NULL when the user is deleted, so the row survives. The denormalised
    -- name answers "who did this", which is the question an audit trail exists
    -- for, and it is written at event time so deletion cannot take it away.
    --
    -- The two CAN disagree - after a rename, actor_username holds the name in
    -- force when the action happened while the FK resolves to the current one.
    -- That is intended: an audit record states what was true at the time, not
    -- what is true now. Reconstructing history from the live users table would
    -- be re-writing it.
    actor_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    actor_username TEXT NOT NULL,
    action        TEXT NOT NULL,
    resource_type TEXT,
    resource_id   TEXT,
    -- Response-safe detail only. Never a document title, chunk, question or
    -- answer: the audit log is the one table most likely to be exported.
    detail        TEXT,
    outcome       TEXT NOT NULL DEFAULT 'ok'
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_events(at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_events(actor_user_id, at DESC);

-- SEALED REVIEW RECORDS (owner, 16 Dec 2026: signed review records are never erased automatically; `sealed_access`). One row per
-- review run sealed by a document delete: which run, which deleted document caused it (its paper, a rule book it rests on,
-- or the earlier revision whose comments its Round 2 carried),
-- when, and the delete's own audit row. Ids and dates only. APPEND-ONLY: a row is never deleted, and the one change ever
-- allowed is `purged_at` going from NULL to a date (a purge needs the owner's approved list; it is not built).
CREATE TABLE IF NOT EXISTS record_seals (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id            TEXT NOT NULL,
    cause_document_id TEXT NOT NULL,
    cause             TEXT NOT NULL CHECK (cause IN ('paper', 'book', 'earlier')),
    sealed_at         TEXT NOT NULL,
    delete_audit_id   INTEGER,
    purged_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_record_seals_run ON record_seals(run_id);
CREATE TRIGGER IF NOT EXISTS record_seals_never_replaced BEFORE INSERT ON record_seals
WHEN NEW.id IS NOT NULL AND EXISTS (SELECT 1 FROM record_seals WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'record_seals is append-only');
END;
CREATE TRIGGER IF NOT EXISTS record_seals_never_deleted BEFORE DELETE ON record_seals
BEGIN
    SELECT RAISE(ABORT, 'record_seals is append-only');
END;
CREATE TRIGGER IF NOT EXISTS record_seals_never_rewritten BEFORE UPDATE ON record_seals
WHEN NOT (OLD.purged_at IS NULL AND NEW.purged_at IS NOT NULL AND NEW.id = OLD.id AND NEW.run_id = OLD.run_id
          AND NEW.cause_document_id = OLD.cause_document_id AND NEW.cause = OLD.cause AND NEW.sealed_at = OLD.sealed_at
          AND NEW.delete_audit_id IS OLD.delete_audit_id)
BEGIN
    SELECT RAISE(ABORT, 'record_seals is append-only');
END;

-- PROJECT FACTS (owner order W19 section 9): dates and notes a PERSON confirmed (owner, provisional or engineer), kept APART from
-- what a contract paper says. scope_id is the id of the contract document that anchors the collection (the app has no separate
-- project table); who may read a fact is who may read that document (intersection, never union). Rows are never updated except
-- to mark them superseded, and never deleted: a change inserts a new row and points the old one at it.
CREATE TABLE IF NOT EXISTS project_facts (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_id          TEXT NOT NULL,
    kind              TEXT NOT NULL CHECK (kind IN ('effective_date', 'work_commencement_date', 'notice_to_proceed',
                          'contract_award_date', 'bid_date', 'baseline_date', 'actual_date', 'other')),
    value             TEXT NOT NULL,
    basis             TEXT NOT NULL CHECK (basis IN ('owner-provided provisional', 'engineer-confirmed', 'from document')),
    basis_document_id TEXT,
    basis_page        INTEGER,
    note              TEXT,
    entered_by        TEXT NOT NULL,
    entered_at        TEXT NOT NULL,
    superseded_by     INTEGER REFERENCES project_facts(id)
);
CREATE INDEX IF NOT EXISTS idx_project_facts_scope ON project_facts(scope_id, kind);

CREATE TABLE IF NOT EXISTS stage_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    stage        TEXT NOT NULL,
    document_id  TEXT,
    items        INTEGER NOT NULL,
    seconds      REAL NOT NULL,
    -- NULL when the interval was too short to measure. A rate divided by an
    -- almost-zero elapsed time is how the dashboard once reported
    -- 1021658887.25 pages/sec.
    rate         REAL,
    at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stage_runs_stage ON stage_runs(stage, id DESC);

-- What the watched drop folder actually did, one row per file per decision.
--
-- The folder is the only ingestion path with NO HUMAN AT THE OTHER END. A
-- manual upload reports its outcome to the person who pressed the button; a
-- file dropped into a share reports to nobody, so a document that was seen and
-- refused is indistinguishable from one that was never dropped unless the
-- refusal is written down. That is what this table is for, and it is why
-- 'duplicate' and 'failed' are recorded as loudly as 'ingested'.
--
-- `outcome` is CHECKed rather than left free text: the three values are the
-- whole vocabulary, and a fourth spelling invented at a call site would be a
-- status the status endpoint cannot count.
--
-- `document_id` is nullable and carries NO FOREIGN KEY, for two reasons that
-- point the same way. A 'failed' or 'duplicate'-of-nothing event has no
-- document to reference, and an event whose document is later deleted must
-- survive that deletion - a record of what arrived that disappears with what
-- arrived is not a record. `detail` is response-safe text only, the same rule
-- audit_events keeps: never document content.
CREATE TABLE IF NOT EXISTS watch_events (
    id          INTEGER PRIMARY KEY,
    filename    TEXT NOT NULL,
    source_path TEXT NOT NULL,
    -- The hash the decision was made on. EMPTY STRING means the file could not
    -- be read far enough to hash it - the one case where NOT NULL and "we do
    -- not know" collide, and it is spelled out in `detail` on every such row
    -- rather than left for a reader to infer from a blank column.
    sha256      TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    outcome     TEXT NOT NULL CHECK(outcome IN ('ingested','duplicate','failed')),
    document_id TEXT NULL,
    detail      TEXT
);

CREATE INDEX IF NOT EXISTS idx_watch_events_observed ON watch_events(observed_at DESC);

CREATE TABLE IF NOT EXISTS conversations (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    document_id   TEXT REFERENCES documents(id) ON DELETE SET NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id                TEXT PRIMARY KEY,
    conversation_id   TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    ordinal           INTEGER NOT NULL,
    role              TEXT NOT NULL,      -- 'user' | 'assistant'
    text              TEXT,               -- question, or answer; null on a refusal
    -- user rows only: what retrieval actually ran, after follow-up resolution,
    -- and which terms were carried in. Stored so the UI can show the reader
    -- what was assumed rather than silently reinterpreting the question.
    resolved_question TEXT,
    carried_terms     TEXT,               -- JSON array
    -- assistant rows only
    answer_type       TEXT,
    reason            TEXT,
    explains_id       TEXT REFERENCES messages(id) ON DELETE SET NULL,
    payload           TEXT,               -- JSON: passages, citations, timings
    created_at        TEXT NOT NULL,
    UNIQUE (conversation_id, ordinal)
);

-- Chat redesign PR 5 (owner order 2026-09-26). Both additive; neither holds
-- document text.
--
-- "Was this right?" - one answer per reader per assistant turn, replaced when
-- they change their mind. Local only: it is never sent anywhere.
CREATE TABLE IF NOT EXISTS chat_feedback (
    message_id  TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    user_key    TEXT NOT NULL,          -- the reader's id, or '' with auth off
    helpful     INTEGER NOT NULL CHECK(helpful IN (0, 1)),
    note        TEXT,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (message_id, user_key)
);

-- "Add to comment sheet": which review finding a drafted comment became. NO
-- foreign key to review_findings, the report_documents precedent: the link is
-- the record that the engineer filed it, even if an Undo later withdraws it.
CREATE TABLE IF NOT EXISTS chat_filed_comments (
    message_id   TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    finding_id   TEXT NOT NULL,
    document_id  TEXT NOT NULL,
    filed_by     TEXT,
    filed_at     TEXT NOT NULL,
    withdrawn_at TEXT,
    PRIMARY KEY (message_id, finding_id)
);

-- ==================================================== classification
--
-- WHAT A DOCUMENT IS. Not who may read it.
--
-- THE SEPARATION IS THE POINT AND IT IS STRUCTURAL. `disciplines` and
-- `document_role_access` decide WHO MAY READ a document, and nothing in this
-- section touches them: no foreign key into them, no column added to them, no
-- shared row. A classification says what a document is ABOUT; an access grant
-- says who is allowed to see it. They answer different questions and a
-- filter built on this may only ever NARROW what a caller already may read -
-- intersection, never union.
--
-- The reason to be this explicit is that the two look similar in a schema
-- diagram. `document_classification.discipline` and a discipline ROLE carry
-- the same 24 strings, and the temptation to make one a foreign key to the
-- other is real. It would be wrong: the register's "Process (AXENS)" is a
-- fact about a deliverable, and the Process role is a permission held by
-- people. Joining them would mean reclassifying a document silently
-- regranted it.
--
-- WHY subject IS THE COMPARISON AXIS, measured against the client's register:
-- subject terms cover 82% of 1,354 titles, and a subject spans 5.5
-- disciplines on average with 18 of 22 systems spanning three or more. A
-- discipline says who WROTE a document; a subject says what it is ABOUT, and
-- comparison happens along subject.

-- The client's deliverables register, as imported. THE OFFICIAL
-- LIST, and authoritative for type and discipline: when a title matches a row
-- here, the classification is the client's own rather than this system's
-- guess.
--
-- Kept per revision rather than replaced, so a re-issued register does not
-- silently rewrite what earlier documents were classified against.
CREATE TABLE IF NOT EXISTS deliverables_register (
    id                TEXT PRIMARY KEY,
    -- 'Document' | 'Drawing' | 'LicensorFinalBEP'. Not a CHECK constraint:
    -- the importer refuses a fourth value outright, with a message naming it,
    -- which is a better error than a constraint violation - and a future
    -- register revision that legitimately adds a type should fail in the
    -- importer where a human reads the output, not in SQLite.
    doc_type          TEXT NOT NULL,
    -- THE VENDOR STAYS INSIDE THE LABEL, exactly as the register writes it:
    -- "Process (AXENS)". Measured decision: vendor is not its own axis
    -- because it is already inside the discipline string, and splitting it
    -- would create two sources of truth for one field.
    discipline        TEXT NOT NULL,
    -- Extracted from the label for display only, never for filtering. NULL
    -- for the majority of rows, which name no vendor.
    vendor            TEXT,
    title             TEXT NOT NULL,
    register_revision TEXT NOT NULL,
    imported_at       TEXT NOT NULL,
    UNIQUE (register_revision, doc_type, discipline, title)
);

-- The subject vocabulary, DERIVED from the register titles rather than
-- invented. ~25 systems, 6 facilities, plus one explicit 'project_wide'.
--
-- 'project_wide' is a KIND, not a system that happens to be named
-- "Project-wide". 18% of the register is philosophies, design criteria and
-- overall block diagrams that apply to everything, and those are exactly the
-- documents gap analysis should hold as baselines - so the kind is queryable
-- rather than being a string a caller has to know to match.
CREATE TABLE IF NOT EXISTS subjects (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    kind              TEXT NOT NULL CHECK (kind IN ('system', 'facility', 'project_wide')),
    register_revision TEXT NOT NULL,
    UNIQUE (register_revision, name)
);

-- One row per classified document. EVERY CLASSIFICATION FIELD IS NULLABLE and
-- the NULLs are real answers:
--
--   * doc_type / discipline NULL -> nothing matched and nothing was guessed.
--     A discipline inferred from one word in a filename is worse than no
--     discipline, because it routes searches confidently to the wrong place.
--   * register_id NULL -> this document is not in the register (an uploaded
--     working document, a vendor drawing that never made the list).
--   * confirmed_by NULL -> SUGGESTED, NOT CONFIRMED. This is the state the
--     needs-classification queue is built from, so it has its own index: the
--     UI asks "what still needs a human" on every load.
--
-- `suggested_by` is 'register' | 'pattern' | 'none' - WHICH TIER produced the
-- value, kept per row so a reader can tell a client-authoritative
-- classification from a filename pattern match. A confirmed row keeps it:
-- knowing an admin confirmed something the register already said is
-- different from knowing they confirmed a guess.
CREATE TABLE IF NOT EXISTS document_classification (
    document_id   TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    doc_type      TEXT,
    -- WHAT THE COVER PAGE SAYS. Evidence, never rewritten - see disciplines.py.
    discipline    TEXT,
    -- The editorial canonical spelling, derived from `discipline` at every
    -- write. It lives HERE, in the table's own definition, because
    -- classification.py writes it: a column that existed only after an
    -- optional startup step was a write path depending on a migration it did
    -- not call, and every caller of `init_db` without that step - 29 test
    -- setups among them - failed with "no column named discipline_canonical".
    discipline_canonical TEXT,
    -- P&ID, DATASHEET, SLD, PHILOSOPHY... A CHIP ONLY. Measured: 88%
    -- derivable and nobody searches by it, so it is recorded and displayed
    -- and is deliberately NOT a filter axis.
    doc_class     TEXT,
    register_id   TEXT REFERENCES deliverables_register(id) ON DELETE SET NULL,
    suggested_by  TEXT NOT NULL,
    confirmed_by  TEXT REFERENCES users(id) ON DELETE SET NULL,
    confirmed_at  TEXT,
    -- ------------------------------------------- AI submittal review, phase 1
    -- The submittal-review vocabulary. Every column NULLABLE and every NULL an
    -- answer: this row already exists for every classified document written by
    -- an earlier build, and none of them can know what they are in a workflow
    -- that did not exist when they were written. NULL means NOT RECORDED, and
    -- is rendered as nothing - never as a default role and never as 0.
    --
    -- CLASSIFICATION IS STILL NOT ACCESS CONTROL (rule 5). `document_role`
    -- says what part a document plays in a review; it grants nothing. The
    -- grant tables decide who may read it, and a role filter may only narrow
    -- what a caller already holds.
    --
    -- PLAIN TEXT, NO CHECK CONSTRAINT. This schema carries exactly one CHECK
    -- (roles.kind) and adding a second here would be permanent: SQLite cannot
    -- ALTER-ADD a CHECK, so the next column migration on this table would
    -- force a full table rebuild. The five legal roles are enforced in
    -- Pydantic (`schemas.DocumentRole`), where a bad value is rejected at the
    -- boundary with a message instead of aborting a write deep in a migration.
    document_role      TEXT,
    document_number    TEXT,
    -- The HUMAN title, which is not the filename. `documents.filename` is the
    -- name of the file on disk and is authoritative for identity; a title is
    -- descriptive metadata about the same document and belongs here with the
    -- rest of it, not on the core table whose columns decide lifecycle.
    -- NULL means no title was recorded, and the UI falls back to the filename
    -- rather than inventing one. (Master-plan section 6 metadata mapping.)
    title              TEXT,
    revision           TEXT,
    effective_date     TEXT,
    project            TEXT,
    contractor_vendor  TEXT,
    equipment_type     TEXT,
    -- A JSON OBJECT as TEXT, the same "acceptable because nothing joins on
    -- it" reasoning as `equipment_tags` below. Holds what B9's automated
    -- classifier (`classification.classify_equipment_type_for_submittal`)
    -- matched `equipment_type` on: page, exact quote, method, confidence,
    -- classifier version. NULL when `equipment_type` was set by an admin
    -- through `confirm()` instead - a human's decision carries no classifier
    -- evidence to record.
    equipment_type_evidence TEXT,
    -- #176: ONE JSON OBJECT for every other automatically classified field,
    -- keyed by column name - {"revision": {value, page, quote, pages, method,
    -- confidence, classifier_version, classified_at, superseded: [...]}}.
    -- One map rather than a column per field: six more *_evidence columns
    -- would be six more places for rule 8's "fixed in one of two places" to
    -- happen, and nothing joins or filters on provenance. A field ABSENT from
    -- the map was not written by the classifier (NULL, or set by a person or
    -- the register) and the classifier will not overwrite it.
    -- `superseded` is where a replaced free-text value is kept, because the
    -- audit log may not carry document text (audit_events.detail comment).
    field_evidence TEXT,
    -- A JSON array as TEXT. Acceptable here because it is a flat list of tags
    -- nothing joins on, filters by, or audits. The applicable-standards
    -- relation is a TABLE for exactly the opposite reason.
    equipment_tags     TEXT,
    service            TEXT,
    transmittal_number TEXT,
    -- A document id, and DELIBERATELY NOT A FOREIGN KEY - the report_documents
    -- precedent (db.py:212-215). Deleting the superseding document must not
    -- erase the record that this one was superseded; that record is the reason
    -- an engineer does not quote a revision that was replaced.
    superseded_by      TEXT,
    -- The document register (owner, 2 Dec 2026; `document_register_store`): the type id (a client group, a kind of the kind
    -- list, or a fixed type), originator, issue status (IFR, IFA ...), the document's date (ISO), and a JSON map of where the
    -- register reader read each field or why it could not. NULL = not read yet.
    register_kind      TEXT,
    originator         TEXT,
    issue_status       TEXT,
    document_date      TEXT,
    register_evidence  TEXT
);

-- MANY-TO-MANY ON PURPOSE. A firewater layout for the substation has two
-- subjects, and forcing a single one would lose the link that makes
-- comparison work: the document would appear under firewater OR under
-- substation, and a reader comparing either would be handed an incomplete
-- set without being told.
CREATE TABLE IF NOT EXISTS document_subjects (
    document_id  TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    subject_id   TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    suggested_by TEXT NOT NULL,
    confirmed_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (document_id, subject_id)
);

-- The needs-classification queue, which the UI reads on every load, so it is
-- an index rather than a scan of the whole table.
CREATE INDEX IF NOT EXISTS idx_classification_unconfirmed
    ON document_classification(confirmed_by, document_id);
CREATE INDEX IF NOT EXISTS idx_classification_discipline
    ON document_classification(discipline);
CREATE INDEX IF NOT EXISTS idx_classification_type
    ON document_classification(doc_type);
CREATE INDEX IF NOT EXISTS idx_document_subjects_subject
    ON document_subjects(subject_id, document_id);
CREATE INDEX IF NOT EXISTS idx_register_revision
    ON deliverables_register(register_revision, discipline);
CREATE INDEX IF NOT EXISTS idx_subjects_revision
    ON subjects(register_revision, kind);

-- W19 P4: the section reader's notes of a contract document, per document VERSION (the sha256 of its pages' text) and reading plan
-- (`contract_reader`). Holds document excerpts (quotes): local database only, never logged, never sent anywhere but the gated
-- requests that read them; a changed document's notes are marked stale, never deleted. Additive.
CREATE TABLE IF NOT EXISTS contract_reading_notes (
    document_id   TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    plan_key      TEXT NOT NULL,
    window_index  INTEGER NOT NULL,
    window_count  INTEGER NOT NULL,
    page_from     INTEGER NOT NULL,
    page_to       INTEGER NOT NULL,
    pages_json    TEXT NOT NULL,
    cut_pages_json TEXT NOT NULL DEFAULT '[]',
    state         TEXT NOT NULL CHECK(state IN ('done', 'failed')),
    why           TEXT,
    items_json    TEXT NOT NULL DEFAULT '[]',
    verified      INTEGER NOT NULL DEFAULT 0,
    unverified    INTEGER NOT NULL DEFAULT 0,
    lane          TEXT NOT NULL,
    seconds       REAL,
    stale         INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (document_id, content_hash, plan_key, window_index)
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_exclusions_document ON exclusions(document_id, scope);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_pages_ocr ON pages(document_id, needs_ocr);
CREATE INDEX IF NOT EXISTS idx_jobs_document ON jobs(document_id);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_report_documents_document ON report_documents(document_id);
"""


class SchemaRetryConnection(sqlite3.Connection):
    """A connection whose `execute` survives a concurrent schema change.

    WHY AT THE CONNECTION, AND NOT PER STATEMENT (issue #325, 2026-09-29).
    Every earlier fix wrapped the one statement a failure had been seen on -
    the ALTER, `PRAGMA schema_version`, `PRAGMA table_info`, then (PR #332) the
    migrators themselves, serialised by a lock. The next failure was a READER:
    a plain `SELECT` in `access.scope_for_user` (access.py:147), told
    "database schema has changed" while another request thread ran a
    first-time migration (about 40 CREATE/ALTER statements on a fresh
    database). The lock cannot help there - a reader takes no migration lock,
    and must not. So the answer SQLite asks for is given once, for every
    statement: re-prepare and run it again.

    SAFE TO RETRY because SQLITE_SCHEMA is returned before the statement
    executes: nothing was read or written, and an enclosing transaction is
    untouched. Only `execute` is retried - an `executemany` can fail after
    some rows are in, so re-running it could write them twice. Bounded: past
    the limit the error is raised, never swallowed.

    THE WORD INDEX SAYS IT DIFFERENTLY (25 Dec 2026): a keyword table opened
    while another connection adds a table answers "vtable constructor failed",
    because its own inner read was told that the schema changed. That too
    comes before the statement runs. Reading the list of tables first makes
    the connection take the new schema; without it every retry meets the old.
    """

    def execute(self, sql, parameters=(), /):
        for _attempt in range(_SCHEMA_CHANGED_RETRIES - 1):
            try:
                return super().execute(sql, parameters)
            except sqlite3.OperationalError as exc:
                if "vtable constructor failed" in str(exc).lower():
                    with contextlib.suppress(sqlite3.OperationalError):
                        super().execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                    continue
                if "schema has changed" not in str(exc).lower():
                    raise
        return super().execute(sql, parameters)


def connect() -> sqlite3.Connection:
    """Thread-local connection. WAL lets one writer and many readers coexist."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        # THE LIVE-WRITE GUARD (owner decision after the B3 incident): a live
        # database is opened only by the server or by a process that passed
        # live_guard.prepare_live_write (verified backup + restore drill).
        live_guard.check_connect(settings.db_path)
        settings.ensure_dirs()
        conn = sqlite3.connect(settings.db_path, timeout=30.0,
                               factory=SchemaRetryConnection)
        conn.row_factory = sqlite3.Row
        _enable_wal(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        # DURABILITY, STATED HONESTLY. SQLite's default `synchronous=FULL`
        # fsyncs the WAL on EVERY commit; measured 4.8 s of fsync for the
        # 1,355 per-finding commits of one review run (perf audit item 1).
        # Under WAL, NORMAL fsyncs only at checkpoints. It is still safe
        # against an APPLICATION crash (a killed server loses nothing
        # committed) and the file cannot corrupt, but a POWER CUT or OS crash
        # can roll back the last few transactions committed before it.
        # `SQLITE_SYNCHRONOUS=FULL` in backend/.env restores the old behaviour.
        conn.execute(f"PRAGMA synchronous = {sqlite_synchronous()}")
        conn.execute(f"PRAGMA journal_size_limit = {WAL_KEPT_BYTES}")
        _local.conn = conn
    return conn


#: #554: how long a first connection keeps asking for WAL while another
#: process is switching the same fresh file to it.
_WAL_SWITCH_WAIT_S = 10.0


def _enable_wal(conn: sqlite3.Connection) -> None:
    """`PRAGMA journal_mode = WAL`, waiting out another process doing the same.

    On a FRESH file the switch to WAL needs an exclusive lock, and SQLite
    answers a second process "database is locked" at once - the busy timeout
    is not consulted for it. Two or three processes starting on a new database
    (#554) therefore failed on their very first statement. Retried, bounded;
    any other error, or still locked after the wait, is raised.
    """
    deadline = time.monotonic() + _WAL_SWITCH_WAIT_S
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


#: A write-ahead file that grew while a long read held it (a copy of a big database) is cut back to this when it starts over. Without a
#: limit SQLite keeps the largest size it ever had: 5.8 GB on the live app after a night of unfinished copies (25 Dec 2026). Nothing is
#: lost: SQLite cuts it only after everything in it stands in the database.
WAL_KEPT_BYTES = 256 * 1024 * 1024

#: The two values `settings.sqlite_synchronous` may take. Anything else would
#: be interpolated into a PRAGMA, so it is refused rather than passed through.
SYNCHRONOUS_MODES = ("FULL", "NORMAL")


def sqlite_synchronous() -> str:
    """The configured `PRAGMA synchronous` level, validated."""
    mode = str(settings.sqlite_synchronous).strip().upper()
    if mode not in SYNCHRONOUS_MODES:
        raise ValueError(
            f"SQLITE_SYNCHRONOUS must be one of {', '.join(SYNCHRONOUS_MODES)}, "
            f"not {settings.sqlite_synchronous!r}")
    return mode


# --------------------------------------------------------- schema memo
#
# EVERY `ensure_schema` RAN ON EVERY CALL. They are called from read paths -
# deliberately, so a module's tables exist before its first query - and each
# one is ~150 `PRAGMA table_info` / `CREATE ... IF NOT EXISTS` statements.
# Measured (perf audit items 1 and 9): 3.6 ms per call, 392 of the 397 SQL
# statements behind `/api/reviews/runs/{id}/standards`, and one call per
# finding written by a review run.
#
# KEYED ON `PRAGMA schema_version`, NOT ON "already ran once". The schema
# version is SQLite's own counter, bumped by every CREATE, ALTER and DROP from
# ANY connection or process. So the memo is exact rather than hopeful: after a
# test drops a table, a migration adds a column, or `settings.db_path` points
# at a new file, the version differs and the full check runs again. What the
# memo saves is re-proving, 150 statements at a time, a schema nothing has
# touched since the last proof. One PRAGMA per call remains.
_schema_memo: dict[tuple[str, str], int] = {}

#: ONE MIGRATOR AT A TIME IN THIS PROCESS (issue #325). Each retry above
#: (`add_column_if_missing`, `_schema_version`, `columns_of`) patched the ONE
#: statement a failure had been seen on, and the race moved to the next
#: statement: on 2026-09-29 it was a plain `CREATE TABLE IF NOT EXISTS` in
#: `review.ensure_schema`, 1-2 calls in 24 in CI. Any statement in any
#: `ensure_schema` can be told "database schema has changed" while another
#: connection's DDL lands. This lock stops two MIGRATORS overlapping: inside
#: the one server process only one thread migrates. It does NOT protect a
#: READER from a migration landing mid-statement - that is what
#: `SchemaRetryConnection` is for (honesty audit entry 80: PR #332 claimed
#: the lock closed the race; a plain SELECT failed on main an hour later).
#: Reentrant because `ensure_schema`s call each other (`submittal_review` ->
#: `review`). The unlocked fast path - memo hit, one PRAGMA - is unchanged,
#: so reads never wait on this.
_migration_lock = threading.RLock()


def _schema_version(conn: sqlite3.Connection) -> int:
    """`PRAGMA schema_version`, safe against a concurrent migrator.

    THE SAME RACE `add_column_if_missing` ALREADY HANDLES, at a call site
    that one's retry does not cover (found 2026-09-28,
    test_migration_race + test_access_routes both failing on
    'database schema has changed' after `schema_once` started reading this
    around every migration). A plain read of this PRAGMA can itself be told
    the schema changed while another connection's ALTER is mid-flight - the
    fix is the one this codebase already uses for that exact SQLite answer:
    re-read, bounded, never swallowed past the limit.
    """
    for _attempt in range(_SCHEMA_CHANGED_RETRIES):
        try:
            return conn.execute("PRAGMA schema_version").fetchone()[0]
        except sqlite3.OperationalError as exc:
            if "schema has changed" not in str(exc).lower():
                raise
    raise sqlite3.OperationalError(
        "database schema kept changing while reading schema_version")


def _run_migration(fn, name: str, args, kwargs):
    """Run one `ensure_schema`, re-running the WHOLE function when SQLite
    says another connection changed the schema under it.

    The lock serialises migrators inside this process; a second PROCESS (a
    script beside the server) can still land DDL mid-migration. Every
    `ensure_schema` is idempotent by construction - `IF NOT EXISTS`,
    `add_column_if_missing`, backfills written to be re-run, because they
    ran on every read path before `schema_once` existed - so the answer to
    "schema has changed" from ANY of its statements is to run it again, not
    to find and wrap each statement. Bounded, and never swallowed: past the
    limit it raises, naming the migration."""
    for _attempt in range(_SCHEMA_CHANGED_RETRIES):
        try:
            return fn(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            if "schema has changed" not in str(exc).lower():
                raise
            last = exc
    raise sqlite3.OperationalError(
        f"database schema kept changing while running {name}") from last


def schema_once(fn):
    """Decorate an `ensure_schema`: skip it while the schema is unchanged.

    `fts_index.ensure_schema` takes an optional connection. Passed THIS thread's
    own connection (what every caller in the app passes) it is memoised like
    the rest; passed any other connection it simply runs, because the memo
    describes the database behind `connect()` and nothing else.
    """
    name = f"{fn.__module__}.{fn.__qualname__}"

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        given = args[0] if args else kwargs.get("conn")
        if len(args) > 1 or set(kwargs) - {"conn"} or (
                given is not None and given is not getattr(_local, "conn", None)):
            return fn(*args, **kwargs)
        conn = connect()
        key = (name, str(settings.db_path))
        if _schema_memo.get(key) == _schema_version(conn):
            return None
        with _migration_lock:
            # Re-checked under the lock: the thread that held it may have
            # just done this exact migration.
            if _schema_memo.get(key) == _schema_version(conn):
                return None
            result = _run_migration(fn, name, args, kwargs)
            # Recorded AFTER the function, so its own DDL is part of the
            # proven state. A function that raised records nothing and runs
            # again.
            _schema_memo[key] = _schema_version(conn)
            return result

    wrapper.uncached = fn
    return wrapper


def reset_schema_memo() -> None:
    """Forget every proven schema, so the next `ensure_schema` runs in full."""
    _schema_memo.clear()


def columns_of(conn: sqlite3.Connection, table: str) -> set[str]:
    """The column names of `table`, empty when there is no such table.

    Retried the same way `_schema_version` is: this is `add_column_if_
    missing`'s OWN loop-top check, called again on every retry attempt, and
    it is a raw `PRAGMA table_info` read - unprotected until 2026-09-28,
    when `schema_once` widened the concurrent-migration race window enough
    for SQLite to answer 'database schema has changed' here specifically,
    not just on the ALTER the loop below already retries (confirmed with a
    real two-thread race, not guessed: `test_two_threads_can_migrate_the_
    same_database[submittal_review-ensure_schema]`, 1 failure in 24 calls,
    traceback rooted exactly at this line)."""
    for _attempt in range(_SCHEMA_CHANGED_RETRIES):
        try:
            return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        except sqlite3.OperationalError as exc:
            if "schema has changed" not in str(exc).lower():
                raise
    raise sqlite3.OperationalError(
        f"database schema kept changing while reading columns of {table}")


def add_column_if_missing(conn: sqlite3.Connection, table: str, column: str,
                          definition: str) -> bool:
    """`ALTER TABLE ... ADD COLUMN`, safe when two threads do it at once.

    CHECK-THEN-ALTER IS A RACE AND IT FIRED IN PRODUCTION CODE. Every
    `ensure_schema` is called from ordinary read paths, so two requests can
    reach the same migration together: both read `PRAGMA table_info`, both see
    the column missing, both issue the ALTER, and the loser dies with
    `sqlite3.OperationalError: duplicate column name`. Measured on
    `tests/test_access_routes.py`, which failed 3 runs in 10 on that error
    while the tree was otherwise green.

    NO LOCK, BECAUSE THE DATABASE ALREADY HAS ONE. SQLite serialises the two
    ALTERs itself; the only thing missing was an answer for the thread that
    arrives second, and "the column is already there" is that answer. A
    migration lock table would be a second thing to get wrong, and
    `busy_timeout` does not help - this is not a busy database, it is a
    duplicate statement.

    Returns True when THIS call added the column. False means it was already
    present, whoever put it there, which is all any caller needs.

    THE DUPLICATE ERROR IS THE ONLY ONE SWALLOWED, and even then the column is
    re-read before the failure is accepted as benign. A swallowed ALTER that
    did not actually happen would leave the schema short of a column while
    every caller believed it present - a worse failure than the crash, because
    it is silent.
    """
    # THE SAME RACE, ARRIVING A MOMENT EARLIER. When the other connection's
    # ALTER lands between this statement's prepare and its step, SQLite
    # answers "database schema has changed" instead of "duplicate column"
    # (seen once in CI, 2026-09-26, test_migration_race). The answer is the
    # same: re-read the columns and, if ours is still missing, try again - a
    # bounded number of times, and never swallowed without the re-read.
    for _attempt in range(_SCHEMA_CHANGED_RETRIES):
        existing = columns_of(conn, table)
        if not existing or column in existing:
            # No such table - whoever creates it owns its shape - or the
            # column is already there and there is nothing to do.
            return False
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if "schema has changed" in message:
                continue
            if "duplicate column" not in message:
                raise
            if column not in columns_of(conn, table):
                raise
            return False
        return True
    raise sqlite3.OperationalError(
        f"database schema kept changing while adding {table}.{column}")


#: How many times a migration re-reads and retries after SQLite reports that
#: another connection changed the schema underneath it.
_SCHEMA_CHANGED_RETRIES = 5


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive column migrations for databases created by an earlier build."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(chunks)")}
    roles = {r["name"] for r in conn.execute("PRAGMA table_info(roles)")}
    user_columns = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if user_columns and "token_epoch" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN token_epoch INTEGER NOT NULL DEFAULT 0")
    if roles and "kind" not in roles:
        conn.execute(
            "ALTER TABLE roles ADD COLUMN kind TEXT NOT NULL DEFAULT 'discipline'"
        )
    if have and "retrievable" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN retrievable INTEGER NOT NULL DEFAULT 1")
    if have and "quality_flags" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN quality_flags TEXT")
    if have and "parent_id" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN parent_id TEXT")
    exc = {r["name"] for r in conn.execute("PRAGMA table_info(exclusions)")}
    if exc and "clause_headings" not in exc:
        conn.execute(
            "ALTER TABLE exclusions ADD COLUMN clause_headings INTEGER NOT NULL DEFAULT 0")
    pg = {r["name"] for r in conn.execute("PRAGMA table_info(pages)")}
    if pg and "equation_heavy" not in pg:
        conn.execute("ALTER TABLE pages ADD COLUMN equation_heavy INTEGER NOT NULL DEFAULT 0")
    if pg and "tables_json" not in pg:
        add_column_if_missing(conn, "pages", "tables_json", "TEXT")
    docs = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
    if docs and "chunk_count_total" not in docs:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN chunk_count_total INTEGER NOT NULL DEFAULT 0")
    if docs and "chunk_signature" not in docs:
        conn.execute("ALTER TABLE documents ADD COLUMN chunk_signature TEXT")
    if docs and "equation_pages" not in docs:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN equation_pages INTEGER NOT NULL DEFAULT 0")
    if docs and "embedded_count" not in docs:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN embedded_count INTEGER NOT NULL DEFAULT 0")
    # ------------------------------------------------------------------ OCR
    # Every existing chunk resolves to 'extracted', and that is a FACT rather
    # than a convenient default: OCR has never run in any build of this system,
    # so no recognised text can exist in any database this migration will meet.
    if have and "text_source" not in have:
        conn.execute(
            "ALTER TABLE chunks ADD COLUMN text_source TEXT NOT NULL DEFAULT 'extracted'")
    if have and "ocr_min_conf" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN ocr_min_conf REAL")
    if have and "ocr_alphabet_violations" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN ocr_alphabet_violations"
                     " INTEGER NOT NULL DEFAULT 0")
    if have and "ocr_alphabet_sample" not in have:
        conn.execute("ALTER TABLE chunks ADD COLUMN ocr_alphabet_sample TEXT")
    if have and "context" not in have:
        add_column_if_missing(conn, "chunks", "context", "TEXT")
    if have and "locator" not in have:
        add_column_if_missing(conn, "chunks", "locator", "TEXT")
    if docs and "pagination" not in docs:
        add_column_if_missing(conn, "documents", "pagination", "TEXT")
    if docs and "recognised_pages" not in docs:
        # A count, not a boolean, matching needs_ocr_pages and equation_pages.
        # A 546-page document with 12 recognised pages must never read as
        # "OCR'd"; the UI states the fraction.
        conn.execute(
            "ALTER TABLE documents ADD COLUMN recognised_pages INTEGER NOT NULL DEFAULT 0")
    if docs and "display_name" not in docs:
        add_column_if_missing(conn, "documents", "display_name", "TEXT")
    if docs and "stop_requested_at" not in docs:
        # "Stop reading this document" (owner order of 2 Dec 2026, `reading_control`): when a person asked.
        # NULL for every existing row: nobody has asked.
        add_column_if_missing(conn, "documents", "stop_requested_at", "TEXT")
    # The old rule name asserted a property of the SYSTEM - "OCR is not
    # implemented" - which goes false the day OCR ships, leaving rows carrying
    # a name that no longer describes reality. The new name asserts a property
    # of the PAGE, which was true when the row was written and stays true.
    # Chunking regenerates exclusions per document, so this only matters for
    # documents that are never re-chunked - which is why it is done here too.
    conn.execute(
        "UPDATE exclusions SET rule = 'ocr_not_run',"
        " reason = 'scanned page with no extractable text; recognition has not run'"
        " WHERE rule = 'needs_ocr_not_implemented'"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_page_ocr_document ON page_ocr(document_id)"
    )
    # OCR routing reason and per-page recognition failure (audit F6/F7).
    # Nullable, no back-fill: a page routed before this build has no recorded
    # reason, and NULL `ocr_route_version` is exactly what marks it stale.
    if pg and "ocr_route" not in pg:
        add_column_if_missing(conn, "pages", "ocr_route", "TEXT")
    if pg and "ocr_route_version" not in pg:
        add_column_if_missing(conn, "pages", "ocr_route_version", "TEXT")
    add_column_if_missing(conn, "page_ocr", "error", "TEXT")
    add_column_if_missing(conn, "page_ocr", "tables_json", "TEXT")  # #525 slice 3
    add_column_if_missing(conn, "page_ledger", "ocr_reason", "TEXT")
    # Per-box low-confidence count (2026-09-29): a row recognised before this counter
    # defaults to 0 rather than NULL, the same choice as box_count/alphabet_violations
    # on this table, not a claim that the page truly had zero low-confidence boxes.
    add_column_if_missing(conn, "page_ocr", "low_conf_boxes", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "page_ledger", "ocr_low_conf_boxes", "INTEGER")
    # --------------------------------------------- AI submittal review, phase 1
    # The submittal-review vocabulary on an existing classification row. Every
    # column is nullable with no default, so an existing row keeps every value
    # it had and gains NULLs that mean NOT RECORDED. Nothing is back-filled and
    # nothing is guessed: a document classified before this workflow existed
    # cannot know its role, and inventing one would route a review confidently
    # to the wrong baseline.
    #
    # `r["name"]` and not `row[1]` on purpose - it is the idiom this file
    # already uses. review.py reads `row[1]` for the same PRAGMA and the two
    # are deliberately left disagreeing rather than unified in this phase.
    classification_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(document_classification)")
    }
    if classification_cols:
        for _column in (
            "document_role", "document_number", "title", "revision",
            "effective_date", "project", "contractor_vendor", "equipment_type",
            "equipment_tags", "service", "transmittal_number", "superseded_by",
            # Phase 8's overlay, added where every other column of this table
            # is migrated. `disciplines.backfill` fills it for old rows.
            "discipline_canonical",
            # B9's automated equipment-type classifier. Additive and nullable,
            # like every column in this loop: an existing row keeps its
            # `equipment_type` untouched and gains NULL evidence until the
            # classifier next runs over it.
            "equipment_type_evidence",
            # #176's per-field evidence map. Additive and nullable: an
            # existing row gains NULL, meaning no classifier wrote any of
            # its fields - which is true of every row written before it.
            "field_evidence",
            # The document register (owner, 2 Dec 2026): the type (a group or kind id), originator, issue status, date, and where
            # the register reader read each field (`document_register_store`). Additive and nullable: NULL is "not read yet".
            "register_kind", "originator", "issue_status", "document_date", "register_evidence",
        ):
            if _column not in classification_cols:
                conn.execute(
                    f"ALTER TABLE document_classification ADD COLUMN {_column} TEXT")
    # ------------------------------------------------------------- access
    # `roles` predates the distinction between a discipline and a capability:
    # every role in a database written before this column was, by construction,
    # undifferentiated. 'discipline' is the right default for all of them -
    # they were seeded to carry document grants - with exactly one exception,
    # corrected by name below.
    role_cols = {r["name"] for r in conn.execute("PRAGMA table_info(roles)")}
    if role_cols and "kind" not in role_cols:
        conn.execute(
            "ALTER TABLE roles ADD COLUMN kind TEXT NOT NULL DEFAULT 'discipline'")
    # Idempotent and by NAME, not by id: `admin` is a capability in every
    # database, including one seeded by an earlier build that had no idea the
    # two kinds differed. Re-asserted on every init for the same reason the
    # exclusions rule rename above is - a database that is never re-seeded
    # would otherwise keep the wrong answer forever.
    conn.execute("UPDATE roles SET kind = 'capability' WHERE name = 'admin'")
    # Created HERE and not in SCHEMA, for the reason the retrievable and
    # parent indexes below are: executescript(SCHEMA) runs BEFORE _migrate, so
    # an index over `kind` in SCHEMA fails outright on a database whose roles
    # table predates the column. Measured, not reasoned about - it raised
    # "no such column: kind" on a legacy database.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_roles_kind ON roles(kind, name)")
    # conversations predate ownership. NULL means "written before there were
    # users", and it must read as INACCESSIBLE rather than as unowned-and-
    # therefore-public. Deliberately no DEFAULT: there is no user to attribute
    # a legacy conversation to, and inventing one would be a false record.
    convs = {r["name"] for r in conn.execute("PRAGMA table_info(conversations)")}
    if convs and "owner_user_id" not in convs:
        conn.execute("ALTER TABLE conversations ADD COLUMN owner_user_id TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_owner"
        " ON conversations(owner_user_id, updated_at DESC)"
    )
    # ------------------------------------------------ job claiming (#177)
    # ADDITIVE ONLY, AND NO HISTORICAL ROW IS REWRITTEN. `ADD COLUMN ...
    # DEFAULT 0` changes no stored row - SQLite answers the default for rows
    # that predate the column - and every other new column is NULL, meaning
    # "not claimed / no retry scheduled". Priority 0 is BACKFILL, which is the
    # honest reading of a row nobody marked urgent (`job_queue.PRIORITY_*`).
    # An old 'failed' job stays 'failed': nothing here resurrects work an
    # earlier build gave up on.
    for _table, _column, _definition in (
        ("documents", "priority", "INTEGER NOT NULL DEFAULT 0"),
        ("documents", "claimed_by", "TEXT"),
        ("documents", "claimed_at", "TEXT"),
        ("jobs", "priority", "INTEGER NOT NULL DEFAULT 0"),
        ("jobs", "claimed_by", "TEXT"),
        ("jobs", "claimed_at", "TEXT"),
        ("jobs", "next_attempt_at", "TEXT"),
        # B11: who asked, which code and settings produced the output, and
        # a cancellation the worker honours.
        ("jobs", "created_by", "TEXT"),
        ("jobs", "code_version", "TEXT"),
        ("jobs", "config_version", "TEXT"),
        # P3: a review run as a job - its run, named progress, cooperative cancel.
        ("jobs", "review_run_id", "TEXT"),
        ("jobs", "progress_done", "INTEGER"),
        ("jobs", "progress_total", "INTEGER"),
        ("jobs", "progress_label", "TEXT"),
        ("jobs", "cancel_requested", "INTEGER NOT NULL DEFAULT 0"),
        # 2026-09-27, page-reading fix: which pages' vision_status/vision_reason
        # are a REAL `vision_route` decision (`= 'extraction'`) rather than
        # `page_ledger.refresh`'s honest fallback. A database from before this
        # column lacks it, so every existing row reads as "not recorded" -
        # correct, since none of them ever held a real decision either.
        ("page_ledger", "vision_recorded_by", "TEXT"),
        # R15 (#779): every number minted before this column was an
        # engineer's, so the default 1 is the honest value for existing rows.
        ("crs_comment_numbers", "issued", "INTEGER NOT NULL DEFAULT 1"),
    ):
        add_column_if_missing(conn, _table, _column, _definition)
    # created after the migration so none can reference a missing column; order 109
    # added a run's newest job, asked once per row of the review list
    for _index in (
        "idx_jobs_claim ON jobs(stage, state, priority)",
        "idx_jobs_review_run ON jobs(review_run_id, started_at)",
        "idx_chunks_retrievable ON chunks(retrievable)",
        # one paper's searchable text, asked by the start, the reading of papers and chat: with the two single indexes only, SQLite walked every
        # searchable piece of the library for each paper (24 Dec 2026: over three minutes at a start with 1,382 papers)
        # "retrievable" first on purpose: a read by paper alone keeps its own index, and with it the reading order of the rows
        "idx_chunks_retrievable_document ON chunks(retrievable, document_id)",
        "idx_chunks_parent ON chunks(parent_id, ordinal)",
        # what search leaves out, added up by rule for the Dashboard, Documents and Ingestion: without it every opening read all of it
        # with its text samples (24 Dec 2026: 775,591 rows, about a second)
        "idx_exclusions_totals ON exclusions(scope, rule, document_id, text_length, clause_headings)",
    ):
        conn.execute("CREATE INDEX IF NOT EXISTS " + _index)
    for statement in VECTOR_GENERATION_SQL:
        conn.execute(statement)
    conn.commit()


def _vector_generation_triggers() -> tuple[str, ...]:
    """One trigger per write that can change what dense search may return."""
    bump = ("INSERT INTO vector_generation (document_id, token) VALUES ({doc}, random())"
            " ON CONFLICT(document_id) DO UPDATE SET token = excluded.token;")
    corpus = bump.format(doc="''")
    out = []
    for table, event, rows in (
        ("chunk_vectors", "INSERT", ("NEW",)),
        ("chunk_vectors", "DELETE", ("OLD",)),
        ("chunk_vectors", "UPDATE", ("OLD", "NEW")),
        ("chunks", "INSERT", ("NEW",)),
        ("chunks", "DELETE", ("OLD",)),
        ("chunks", "UPDATE OF retrievable, id, document_id", ("OLD", "NEW")),
    ):
        name = f"vecgen_{table}_{event.split()[0].lower()}"
        body = " ".join(bump.format(doc=f"{r}.document_id") for r in rows)
        out.append(f"CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON {table}"
                   f" BEGIN {body} {corpus} END")
    return tuple(out)


#: VECTOR GENERATION TOKENS, read by `vector_store` (the dense-search index).
#:
#: A RANDOM token per document, and one for the whole corpus under the id '',
#: replaced by a trigger on every write that can change what dense search may
#: return: a vector added, replaced or deleted, a chunk added or deleted (a
#: vector whose chunk is gone is an orphan), a chunk's `retrievable` flipped.
#: The vector index compares tokens instead of recomputing a signature, so a
#: query costs one indexed read instead of the aggregate scans of `chunks` the
#: retrieval audit measured at 98% of the dense stage (2.3, finding L3).
#:
#: TRIGGERS, NOT CALLS, because every writer is covered - ingestion, the
#: chunker, exclusion edits, a cascade from deleting a document, a script, a
#: test's raw SQL - and a writer that forgets cannot exist.
#:
#: RANDOM, NOT A COUNTER, because a counter repeats: restore an older backup
#: and write once, and the counter reaches a value the index has already seen
#: for different content. A random 64-bit token never matches by accident.
#: The seed rows give a database that predates the triggers a token for every
#: document it already holds, so the first index build covers all of them.
VECTOR_GENERATION_SQL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS vector_generation (
        document_id TEXT PRIMARY KEY,   -- '' is the whole corpus
        token       INTEGER NOT NULL
    )""",
    "INSERT OR IGNORE INTO vector_generation (document_id, token) VALUES ('', random())",
    "INSERT OR IGNORE INTO vector_generation (document_id, token)"
    " SELECT document_id, random() FROM"
    " (SELECT DISTINCT document_id FROM chunk_vectors)",
    *_vector_generation_triggers(),
)


def init_db(path: Path | None = None) -> None:
    if path is not None:
        settings.db_path = path
    conn = connect()
    # #554: another process's "schema has changed": SCHEMA can run again. The write lock below serialises the rest.
    for attempt in range(1, _SCHEMA_CHANGED_RETRIES + 1):
        try:
            conn.executescript(SCHEMA)
            break
        except sqlite3.OperationalError as exc:
            changed = "schema has changed" in str(exc).lower()
            if not changed or attempt == _SCHEMA_CHANGED_RETRIES:
                raise
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        _migrate(conn)
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def rows_at_once(conn, sql: str, params=()) -> list[list]:
    """The rows of `sql` (text, whole numbers and empty values only), fetched as ONE row, in the order of `sql`.

    FOR EVERY LIST THAT GROWS WITH THE LIBRARY. Python hands its turn to another thread at each row it fetches and gets it back up to 5 ms
    later, so with one busy thread beside it a list of 6,600 papers took half a minute instead of 0.03 s, and three questions at once
    stood still for minutes (live, 25 Dec 2026)."""
    return _at_once(conn, sql, params)[1]


def dicts_at_once(conn, sql: str, params=()) -> list[dict]:
    """`rows_at_once`, each row by its columns' names."""
    names, rows = _at_once(conn, sql, params)
    return [dict(zip(names, r, strict=True)) for r in rows]


def _at_once(conn, sql: str, params) -> tuple[list[str], list[list]]:
    names = [c[0] for c in conn.execute(f"SELECT * FROM ({sql}) LIMIT 0", params).description]
    columns = ", ".join('"' + n.replace('"', '""') + '"' for n in names)
    return names, json.loads(conn.execute(f"SELECT json_group_array(json_array({columns})) FROM ({sql})", params).fetchone()[0])


def close_thread_connection() -> None:
    """Close THIS thread's connection, if it has one. The schema memo is kept:
    closing a connection changes nothing about the database's shape."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


def reset_connection() -> None:
    """Test helper - drop the thread-local connection."""
    reset_schema_memo()
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None

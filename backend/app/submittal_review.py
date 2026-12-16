"""Schema and scoped read paths for the AI submittal review workflow.

PHASE 1 IS FOUNDATION ONLY. This module owns four tables and the queries that
read them under a caller's grants. It contains no extraction, no applicability
decision, no comparison and no export - those are later phases, and a table
existing here is not a claim that anything fills it yet.

WHY EVERY READ PATH TAKES `allowed_document_ids` KEYWORD-ONLY WITH NO DEFAULT

The same reason `search.search` and `fts_index.search` do, recorded as entry 11
of the honesty audit: a default is a filter that can be forgotten. A caller
that omits the argument here raises TypeError at the call site, which a test
catches and a reviewer sees. A caller that omits a defaulted argument reads the
whole corpus and returns rows that look correct.

`deliverables.list_items` is the counter-example this module deliberately does
NOT copy. Its filter reads

    WHERE document_id IS NULL OR document_id IN (...)

which makes every NULL-document row readable by everyone. A review run always
has a submittal document, so there is no legitimate NULL here and NULL must
never mean world-readable. The filter below therefore has no NULL branch, and
an empty grant set resolves to `WHERE 1 = 0` - the caller is granted nothing,
so it sees nothing, which is not the same as being granted everything.

FILTERED IN THE QUERY, NEVER IN PYTHON AFTER IT. `metrics._where` carries the
rule and the reason: post-filtering happens to work while there is no LIMIT and
"silently becomes a leak the day someone adds one".
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from . import claude_auto_approve, presence_check, review, rule_trust, run_finishing
from . import readable_refs
from .db import add_column_if_missing, connect, schema_once


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")



def _scope_clause(
    allowed_document_ids: frozenset[str], column: str
) -> tuple[str, list[str]]:
    """A WHERE fragment restricting `column` to the caller's grants.

    Shaped after `metrics._where`, with one deliberate difference: there is no
    `None` meaning corpus-wide. Every table in this module is keyed to a
    submittal document, so "no restriction" is not a state a caller of this
    module may express. An admin's breadth arrives as a wide id set from
    `access.scope_for_user`, through the same parameter as everyone else's.

    An EMPTY set is not "everything". It means the caller holds no grants, and
    `1 = 0` is the honest translation of that.
    """
    if not allowed_document_ids:
        return " WHERE 1 = 0", []
    marks = ",".join("?" for _ in allowed_document_ids)
    return f" WHERE {column} IN ({marks})", sorted(allowed_document_ids)


@schema_once
def ensure_schema() -> None:
    """Create this module's tables. Idempotent, and safe to call repeatedly.

    Module-local rather than in `db.SCHEMA`, following review.py: the workflow
    tables are created by the code that owns them, so a database that never
    runs a review never grows them.
    """
    # ORDERING, NOT POLITENESS. `review_runs.template_id` references
    # `review_templates` and `list_run_findings` reads `review_findings.
    # review_run_id`; both are created by review.ensure_schema(), and this
    # module's tables are unusable until they exist. With PRAGMA foreign_keys
    # ON, an INSERT against a table whose parent is missing fails at write
    # time rather than at create time - so a missing call here would surface
    # as a confusing runtime error in phase 2, not here.
    review.ensure_schema()
    # The proof and audit tables of the trusted-rule path (#947), additive and
    # unused while `rule_auto_use_enabled` is off.
    rule_trust.ensure_schema()
    conn = connect()
    with conn:
        # ---------------------------------------------------- standards side
        # One extracted requirement from a company standard. `standard_document_id`
        # IS a foreign key here, unlike on a finding: a requirement is OWNED by
        # the standard it was extracted from and is meaningless once that
        # document is gone, so it cascades. A FINDING that cited the standard
        # is not owned by it and must outlive it - that is the distinction, and
        # it is why the two columns of the same name behave differently.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS standard_requirements (
                id TEXT PRIMARY KEY,
                standard_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                clause TEXT,
                page INTEGER,
                -- THE RESOLVING CITATION. A requirement is a claim about a
                -- document, and this project's first honesty invariant is that
                -- no claim exists without a citation that resolves. The chunk
                -- is what makes `clause` and `page` checkable: a reader can
                -- open the exact passage the sentence was read from.
                --
                -- It points into the EXISTING chunks - the same rows retrieval
                -- already searches, already in chunks_fts, already embedded in
                -- chunk_vectors. A second exact-text or vector store would
                -- duplicate retrieval and, worse, bypass the
                -- allowed_document_ids masking that only the existing path
                -- enforces.
                --
                -- ON DELETE CASCADE: re-chunking a document replaces its
                -- chunks, and a requirement whose chunk is gone cannot be
                -- resolved any more. Keeping it would leave a claim pointing
                -- at nothing, which is the state this column exists to
                -- prevent. Re-extraction rebuilds them.
                chunk_id TEXT REFERENCES chunks(id) ON DELETE CASCADE,
                requirement_text TEXT NOT NULL,
                -- The verbatim span this requirement was read from. Kept
                -- beside the paraphrase so a claim can always be resolved to
                -- the document - no claim without a resolving citation.
                source_text TEXT,
                category TEXT,
                equipment_type TEXT,
                service TEXT,
                -- 'extracted' | 'human' - a guess stays labelled a guess until
                -- a human confirms it. NULL means no tier recorded.
                extraction_method TEXT,
                confidence REAL,
                confirmed_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                confirmed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        # Phase 3A added `chunk_id` to a table Phase 1 created and never wrote
        # to. The ALTER is still required: a database created by the phase 1 or
        # phase 2 build has the table without the column, and `CREATE TABLE IF
        # NOT EXISTS` above is a no-op there. `row[1]` is review.py's PRAGMA
        # idiom, which this module follows.
        requirement_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(standard_requirements)")
        }
        # Phase 3B: the structured shape of a requirement. Added by ALTER for
        # the same reason chunk_id was - a phase 1/2/3A database has the table
        # without them.
        #
        # PLAIN TEXT AND REAL, NO CHECK CONSTRAINTS, as everywhere else in this
        # schema: SQLite cannot ALTER-ADD a CHECK, and the vocabularies are
        # enforced in Pydantic where a bad value is refused with a message.
        #
        # `value` is REAL and NULLABLE, and the nullability is load-bearing: an
        # unknown unit or an unparseable number leaves it NULL, never 0. A 0
        # here would read as a limit of zero, which is a real and very
        # different requirement.
        for _column, _type in (
            ("requirement_type", "TEXT"),
            ("field", "TEXT"),
            ("operator", "TEXT"),
            ("value", "REAL"),
            ("unit", "TEXT"),
            # The raw spellings exactly as the document wrote them, kept beside
            # the normalised pair. `claims.Measurement` preserves both for the
            # same reason: a value that could not be normalised must still be
            # quotable, and a reader checking a citation reads the document's
            # own words, not this system's canonical form.
            ("raw_value", "TEXT"),
            ("raw_unit", "TEXT"),
            ("condition", "TEXT"),
            # A JSON array. Acceptable here for the reason equipment_tags is:
            # an exception list is an immutable snapshot of what one clause
            # said, nothing joins on it, and nothing filters by it. If 3C ever
            # needs to query exceptions, it becomes a table then.
            ("exceptions", "TEXT"),
            ("discipline", "TEXT"),
            # Provenance for a value read out of a table rather than a
            # sentence: which parsed table row it came from.
            ("table_row", "INTEGER"),
            # WHAT THE CLAUSE IS TALKING ABOUT, in the document's own words -
            # the noun phrase before the comparator, with articles, modal
            # verbs and page-footer text removed.
            #
            # DESCRIPTIVE ONLY, AND DELIBERATELY NOT `field`. `field` is the
            # join key the comparison engine looks up against a datasheet's
            # normalised label, and it is exact equality (A13/#927:
            # `comparison._match_fact` itself was dead code, removed; this
            # is still the column's contract). Measured over the
            # corpus, the noun phrase before the operator produces things like
            # "the material stress in the bottom parts of the vessel" - true
            # descriptions of the clause, and never a datasheet caption. Put in
            # `field` they would make the column read as populated while
            # matching nothing, hiding the fact that no requirement is
            # comparable yet. So they live here, where a human can read them
            # and no join can consume them.
            ("subject", "TEXT"),
            # WHAT DOCUMENT SATISFIES THIS CLAUSE, in a fixed vocabulary
            # ("certificate", "drawing", "data_sheet", "calculation",
            # "report", "procedure", "record", "plan"), populated only when
            # `requirements_3b.required_evidence_type` found a submission
            # verb AND a named document noun in the requirement's own text.
            # NULL is the honest default - most clauses state a property,
            # not a document to hand over, and this is never guessed.
            ("required_evidence_type", "TEXT"),
            # #177 PROVENANCE: which extractor code wrote this row and from
            # what input - see `provenance.py`. NULL on every row written
            # before the columns existed, which is the truth: nobody recorded
            # it then, and nothing here back-fills a guess.
            ("extractor_version", "TEXT"),
            ("input_hash", "TEXT"),
            # OWNER ORDER 2a: a table or formula rule, parsed ONCE into the
            # structured form `rule_eval` evaluates, and HOW it was parsed:
            # 'code' (rule_eval.parse_rule) or 'model_parsed_verified' (the
            # model's parse, accepted only because every number in it is on
            # the clause's page). NULL: not a rule, or not parseable - it
            # stays with an engineer. Additive; NULL on every existing row.
            ("rule_json", "TEXT"),
            ("rule_source", "TEXT"),
            # #594 STABLE IDENTITY of a table cell: standard + table + row key +
            # column (+ the cell's written value). NULL on every row that is
            # not a table cell and on rows written before this column existed
            # (nothing back-fills it; re-extraction is #599 and needs the
            # owner's go). Not UNIQUE on purpose: an existing database holds
            # duplicates, so the upsert lives in `standards.create_requirement`.
            ("identity_key", "TEXT"),
            # #617 A RANGE CELL ("5-10", "5 to 10 mm"): the low and high bound,
            # each parsed by numparse; `raw_value` keeps the cell as written.
            # NULL on every other row, and on an AMBIGUOUS range ("5 -10":
            # five to ten, or five and minus ten?), which goes to an engineer.
            ("value_low", "REAL"),
            ("value_high", "REAL"),
            # #594 EVERY page a repeated table cell was read from, a JSON list
            # of {"page", "chunk_id"}. `page`/`chunk_id` stay the first one.
            ("evidence_pages", "TEXT"),
            # #595 where the unit came from: 'column_header' when the cell
            # carried none and the table's header did. NULL otherwise.
            ("unit_from", "TEXT"),
            # #597 why a row is held for a human beyond its confidence:
            # 'text_quality' (garbled or mirrored text). NULL otherwise.
            ("quality_reason", "TEXT"),
            # #640 SUPERSESSION, as #179 did for facts. A re-extraction used
            # to DELETE every unconfirmed requirement of the standard, and
            # `review_findings.requirement_id` (no foreign key) was left
            # pointing at nothing. Now a row the new run no longer produces
            # STAYS and carries when and by which run it was replaced. NULL =
            # an ACTIVE requirement. Every reader of current requirements
            # filters on it; a by-id lookup (a finding resolving the row it
            # cited) does not. A CONFIRMED row is never superseded.
            ("superseded_at", "TEXT"),
            ("superseded_by_run", "TEXT"),
            # The extraction run that wrote (or last re-produced) the row.
            # NULL on rows written before the column existed - not guessed.
            ("extraction_run_id", "TEXT"),
        ):
            # RACE-SAFE, because this runs on read paths. See
            # `db.add_column_if_missing`.
            add_column_if_missing(conn, "standard_requirements", _column, _type)
        if requirement_columns and "chunk_id" not in requirement_columns:
            # No REFERENCES clause on the ALTER: SQLite cannot add a column
            # with a foreign key to an existing table. The constraint is
            # therefore present on a freshly created table and absent on a
            # migrated one - so `standards.create_requirement` enforces the
            # resolving citation in code, where it holds either way.
            add_column_if_missing(
                conn, "standard_requirements", "chunk_id", "TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_standard_requirements_document "
            "ON standard_requirements(standard_document_id, created_at DESC)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_standard_requirements_chunk "
            "ON standard_requirements(chunk_id)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_standard_requirements_identity "
            "ON standard_requirements(standard_document_id, identity_key)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_standard_requirements_unconfirmed "
            "ON standard_requirements(confirmed_by, standard_document_id)")

        # ------------------------------------------------------- the run
        # `submittal_document_id` is NOT NULL and cascades: a run is about one
        # submittal and has no meaning without it. NOT NULL is also what makes
        # the scope filter safe - see the module docstring on NULL rows.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS review_runs (
                id TEXT PRIMARY KEY,
                submittal_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                template_id TEXT REFERENCES review_templates(id) ON DELETE SET NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                -- Legacy: the run's outcome moved to `outcome_json` (order 117).
                refusal_reason TEXT,
                model_name TEXT,
                -- config.config_version() at the time of the run: the hash of
                -- the settings that could change the answer, the same stamp
                -- reports.py freezes onto a delivered claim.
                config_version TEXT,
                started_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                started_at TEXT,
                completed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        # SECTION 15: the AI recommends, the engineer decides, and both are kept.
        # The recommendation lives in `outcome_json`; the DECISION gets columns of
        # its own, because "which reviews are waiting for an engineer" is a
        # question a dashboard asks in SQL and cannot ask of a JSON blob.
        for _column, _type in (
            ("outcome_json", "TEXT"),  # why the run ended: code and reason, or error
            # One of the four codes in section 15. NULL until an engineer
            # decides, which is the state "awaiting engineer decision".
            ("engineer_final_code", "TEXT"),
            # REQUIRED when the final code differs from the recommendation,
            # optional when it agrees. Enforced in `record_engineer_code`.
            ("override_reason", "TEXT"),
            ("decided_by", "TEXT REFERENCES users(id) ON DELETE SET NULL"),
            ("decided_at", "TEXT"),
            # 2026-09-27: the AI engineering check's own outcome, JSON like
            # `outcome_json`; NULL when it never ran. A truncated reply shows on the run.
            ("ai_check_status", "TEXT"),
            # #633: the web standards check's own outcome, stored the same way.
            ("web_check_status", "TEXT"),
            # #725 F7: the two transmittal numbers the CRS header names, as an
            # engineer ENTERED them (`set_crs_transmittals`). NULL = nobody
            # entered one, and the sheet prints nothing - never a placeholder.
            ("crs_company_transmittal", "TEXT"),
            ("crs_contractor_transmittal", "TEXT"),
        ):
            added = add_column_if_missing(conn, "review_runs", _column, _type)
            if added and _column == "outcome_json":  # order 117: a pre-move db
                conn.execute(  # copied once, never over a newer outcome (#1137)
                    "UPDATE review_runs SET outcome_json = refusal_reason"
                    " WHERE outcome_json IS NULL"
                )
        for _index in (
            "idx_review_runs_submittal ON review_runs(submittal_document_id, status, created_at DESC)",
            "idx_review_runs_created ON review_runs(created_at)",  # order 109: the list's order
        ):
            conn.execute("CREATE INDEX IF NOT EXISTS " + _index)
        # ------------------------------------------------- the submittal side
        conn.execute(
            """CREATE TABLE IF NOT EXISTS submittal_facts (
                id TEXT PRIMARY KEY,
                -- #890: NULLABLE from the first CREATE, the same shape
                -- `migrate_facts_to_per_document` gives an old database. A
                -- fresh database used to get NOT NULL here and only the
                -- server's startup migration relaxed it, so any process that
                -- never ran startup (loaders, tests) failed every upload-time
                -- read of a sheet's values.
                review_run_id TEXT
                    REFERENCES review_runs(id) ON DELETE SET NULL,
                submittal_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                field_name TEXT NOT NULL,
                field_value TEXT,
                unit TEXT,
                page INTEGER,
                section TEXT,
                -- The span the value was read from. Without it a fact is an
                -- assertion; with it a reader can go and check.
                source_text TEXT,
                extraction_method TEXT,
                confidence REAL,
                confirmed_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                confirmed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        # Phase 4 made facts PER DOCUMENT by making `review_run_id`
        # nullable. That needed a table rebuild, and the rebuild does NOT
        # live here - see `migrate_facts_to_per_document`, which runs once
        # at startup. A conditional DROP/CREATE inside a function called on
        # every read makes the table's shape a function of execution
        # history: an old shape with a leftover row skips it, an old shape
        # with an empty table fires it, and either way it happens at a
        # moment no caller chose. Read paths assume the schema; they do not
        # repair it.
        # The resolving citation, same reasoning as standard_requirements in
        # 3A: a fact without a chunk is an assertion. Plus the normalised
        # shape a comparison engine will read in phase 5.
        facts_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(submittal_facts)")
        }
        for _column, _type in (
            ("chunk_id", "TEXT"),
            ("raw_value", "TEXT"),
            ("raw_unit", "TEXT"),
            ("normalized_value", "REAL"),
            ("normalized_unit", "TEXT"),
            # TRUE when the datasheet leaves the field for the contractor to
            # fill and it is still empty. MISSING_INFORMATION, never
            # NON_COMPLIANT and never a zero.
            ("is_blank", "INTEGER"),
            ("blank_marker", "TEXT"),
            # #725 F3: the "not provided" phrase printed BESIDE a value
            # ("315 psig (By Contractor)"): the value is real, this is its note.
            ("value_note", "TEXT"),
            ("field_label", "TEXT"),
            ("bbox", "TEXT"),
            # A PAIRING AN ENGINEER HAS REJECTED. See
            # `review_pair_rejections` below.
            # 'gauge', 'absolute', or NULL when the sheet did not say.
            #
            # A PRESSURE WITHOUT ITS REFERENCE IS NOT A NUMBER ANYONE CAN
            # COMPARE. `3.5 bar (ga)` and `3.5 bar` differ by an atmosphere,
            # and the difference runs in the direction that makes a vessel look
            # compliant. The reference is split off the unit so `bar` reaches
            # the conversion table, and kept here so the distinction survives.
            # Nothing converts between the two unless the answer is the same at
            # any atmospheric pressure (`claims.compare_across_units`).
            ("unit_reference", "TEXT"),
            # A RANGE HAS TWO NUMBERS AND NEITHER IS "THE" VALUE. `-7 to 55 C`
            # is an ambient band; averaging it invents a number the sheet does
            # not state, and picking one silently answers a question nobody
            # asked. Both ends are kept and `comparison.compare` chooses the
            # end the RULE asks about - the maximum for "shall not exceed",
            # the minimum for "shall be at least".
            #
            # NULL on an ordinary single value, where `raw_value` carries it.
            ("value_min", "REAL"),
            ("value_max", "REAL"),
            # WHICH EQUIPMENT THE FACT DESCRIBES, verbatim from the sheet's
            # own tag row - `9900-99-V-0101A/B`, `PSV-9901 A/B (for XC-71, 72 &
            # 73)`. NULL when the document does not say, which on a multi-tag
            # sheet is the honest answer for a page with no tag row.
            ("equipment_tag", "TEXT"),
            # The section heading this row actually sits under, or NULL. See
            # `datasheets._section_for`: it was previously filled with whatever
            # heading the CHUNK carried, which on a two-column form is another
            # column's text.
            ("section_heading", "TEXT"),
            # #175: NULL means "no validation state recorded" (every fact
            # written before this column existed, and every confident fact
            # written after it). 'needs_engineer_review' means the evidence
            # behind this fact was low-confidence (OCR or vision fallback,
            # see datasheets.LOW_CONFIDENCE_THRESHOLD) and must not be read
            # as a confirmed value until a human looks at it - additive and
            # nullable, set only by datasheets.create_fact.
            ("validation_state", "TEXT"),
            # #177 PROVENANCE, as on standard_requirements: extractor code
            # version and input hash (`provenance.py`). NULL on older rows.
            ("extractor_version", "TEXT"),
            ("input_hash", "TEXT"),
            # #179 SUPERSESSION. `extract_facts(replace=True)` used to DELETE
            # the document's unconfirmed facts, and `review_findings.fact_id`
            # (no foreign key) was left pointing at nothing. Now the old rows
            # stay and carry the time they were replaced. NULL = a CURRENT
            # fact. Every reader of current facts filters on this column;
            # by-id lookups (a finding resolving the fact it cited) do not.
            ("superseded_at", "TEXT"),
            # B4: the grid column a value was printed under ("Rated",
            # "Normal", ...), read from its position. NULL when the fact is not
            # from a grid OR its position was not decisive - never guessed.
            ("value_column", "TEXT"),
        ):
            add_column_if_missing(conn, "submittal_facts", _column, _type)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_submittal_facts_run "
            "ON submittal_facts(review_run_id, field_name, created_at DESC)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_submittal_facts_document "
            "ON submittal_facts(submittal_document_id, created_at DESC)")

        # ------------------------------------------ pairings a human refused
        #
        # WHY THIS IS A TABLE AND NOT A FLAG ON THE FINDING. A finding is the
        # OUTPUT of one run and `replace=True` clears it; the judgement "this
        # requirement is not about this field" is about the PAIR, is true
        # whatever run observed it, and must outlive every re-extraction. Put
        # on the finding it would be destroyed by the next maintenance action
        # and the same wrong pairing proposed again - so the engineer rejects
        # it once and the matcher never offers it again.
        #
        # NO CASCADE FROM EITHER SIDE. Re-extracting a standard replaces its
        # requirement rows with new ids, and a cascade would quietly forget
        # every rejection at exactly the moment the pairings are recomputed.
        # The rows are matched by id and a stale one is harmless; a forgotten
        # one asks a person the same question twice.
        # KEYED ON WHAT THE ROWS ARE, NOT ON THEIR ROW IDS.
        #
        # `standard_requirements.id` and `submittal_facts.id` are uuid4,
        # regenerated on every `replace=True` extraction - and re-extraction is
        # how every fix to the extractors reaches the corpus. A rejection keyed
        # on those ids would match nothing after the next re-run: it would stop
        # applying SILENTLY, the same wrong pairing would be proposed again,
        # and the engineer would have no way to tell that their correction had
        # been forgotten rather than ignored.
        #
        # So the key is the IDENTITY of the pair: which standard, which clause
        # and what the requirement says; which submittal and which field. Those
        # survive re-extraction because they are what was extracted. The row
        # ids are kept beside them as informational columns - useful for
        # tracing the rejection back to the run that produced it, never used to
        # decide whether a rejection applies.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS review_pair_rejections (
                requirement_key TEXT NOT NULL,
                fact_key TEXT NOT NULL,
                -- Informational only. NULL is acceptable: a rejection recorded
                -- against rows that have since been replaced is still valid.
                requirement_id TEXT,
                fact_id TEXT,
                rejected_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                rejected_at TEXT NOT NULL,
                -- WHY, in the engineer's words. A rejection with no reason is
                -- indistinguishable from a misclick six months later, and this
                -- is the record that stops the machine re-proposing a pairing.
                reason TEXT,
                PRIMARY KEY (requirement_key, fact_key)
            )""")

        # ------------------------------------- which standards applied, and why
        # A NORMALISED RELATION, not a JSON column on review_runs, and the
        # reason is the three things this data has to do:
        #   * it is JOINED - "which runs used this standard" is a question the
        #     Standards Library will ask, and JSON cannot answer it with an
        #     index.
        #   * it is PERMISSION FILTERED - a standard the caller cannot read
        #     must not be listed, which needs the id in a column.
        #   * it is AUDITED - `included` flipping to 0 with an
        #     `exclusion_reason` is a decision someone must be able to review.
        # JSON stays acceptable for immutable snapshots and exception lists,
        # which none of these three are.
        #
        # `standard_document_id` cascades: the row records that a standard was
        # CONSIDERED for a run, which is a statement about a document that now
        # exists. The FINDING that cited it is the record that outlives it.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS review_applicable_standards (
                id TEXT PRIMARY KEY,
                review_run_id TEXT NOT NULL
                    REFERENCES review_runs(id) ON DELETE CASCADE,
                standard_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                selection_reason TEXT,
                -- 'rule' | 'model' | 'human' - WHICH TIER chose it, kept per
                -- row for the reason document_classification.suggested_by is:
                -- a standard a rule selected and a standard a model guessed
                -- are different facts and must not read alike.
                selection_method TEXT,
                confidence REAL,
                -- 1 = applied to this run, 0 = considered and ruled out. A
                -- ruled-out standard stays as a ROW rather than being deleted,
                -- because "we looked at this and decided it did not apply" is
                -- the answer to the question an engineer actually asks.
                included INTEGER NOT NULL DEFAULT 1,
                exclusion_reason TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(review_run_id, standard_document_id)
            )"""
        )
        # B5 (2026-09-25): THE EVIDENCE FOR A SELECTION, not only its reason: the
        # page and line cited, or the scope clause that decided it, and the scope
        # decision (applicability_v2). NULL when there is none - no placeholder.
        for _column, _type in (("evidence_page", "INTEGER"),
                               ("evidence_quote", "TEXT"),
                               ("scope_decision", "TEXT")):
            add_column_if_missing(conn, "review_applicable_standards", _column, _type)
        add_column_if_missing(
            conn, "review_applicable_standards", "held_reason", "TEXT"
        )
        # B5: a standard's SCOPE RECORD (tools/scope_records.py), stored once so the
        # live review can use it without calling a model; written only by an
        # explicit reading step. `not_applicable_confirmed` is 1 only when the
        # reader's three re-reads agreed (scope_records.decide_with_confirmation);
        # without it a NOT_APPLICABLE is UNKNOWN and excludes nothing.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS standard_scope_records (
                standard_document_id TEXT PRIMARY KEY
                    REFERENCES documents(id) ON DELETE CASCADE,
                record_json TEXT NOT NULL,
                prompt_version TEXT,
                not_applicable_confirmed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )""")
        # B5 cost fix (owner request 2026-09-28, `docs/code-review/`
        # applicability-reasoning-cost finding). Before this table,
        # `applicability.scope_decisions_by_reasoning` asked the reasoning
        # model "does this standard apply to a Pump" FRESH on every single
        # review - once per standard in the WHOLE library that has a scope
        # record (hundreds), even though the same standard/equipment-type
        # pair had already been answered on a previous review. That made a
        # review's cost and latency scale with library size, not with how
        # many standards the submittal actually cites, and blocked the
        # server's other background work (ingestion) while it ran.
        #
        # This is the answer, memoised. `record_hash` ties a cached answer to
        # the EXACT scope-record content it was computed from - if a standard
        # is re-read (`generate_scope_records.py` run again) and its record
        # changes, the hash changes, the old row simply never matches, and a
        # fresh decision is computed and stored. Likewise `prompt_version`:
        # ship a new reasoning prompt and every old row stops matching. A row
        # is never edited to "fix" a stale answer - it is only ever replaced
        # by a fresh (hash, prompt_version) pair that matches what is asked
        # now. So this can never serve a stale answer silently; it can only
        # ever skip asking again when nothing has changed.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS applicability_scope_decision_cache (
                standard_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                equipment_type TEXT NOT NULL,
                record_hash TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                decision_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (standard_document_id, equipment_type)
            )""")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_review_applicable_standards_run "
            "ON review_applicable_standards(review_run_id, included, created_at DESC)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_review_applicable_standards_standard "
            "ON review_applicable_standards(standard_document_id, included)")


def create_review_run(
    *, submittal_document_id: str, allowed_document_ids: frozenset[str],
    started_by: str | None = None, template_id: str | None = None,
) -> str:
    """Open a review run over one submittal. Returns its id.

    SCOPED LIKE EVERY OTHER PATH: a caller who may not read the submittal may
    not start a review of it, and gets the same "no such document" a missing
    one gives rather than a 403 that confirms it exists.

    The run opens as `running` and `comparison._store_run_outcome` moves it to
    `completed`. That is not bookkeeping: a process that dies mid-review
    leaves the row saying `running`, which stops a second review of the same
    document and is the honest description of what happened.
    """
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "id")
    readable = connect().execute(
        "SELECT id FROM documents" + where + " AND id = ?",
        [*args, submittal_document_id]).fetchone()
    if readable is None:
        raise ValueError("no submittal with that id")
    from . import job_queue
    run_id = str(uuid.uuid4())
    now = _now()
    conn = connect()
    # B11: ONE RUNNING REVIEW PER SUBMITTAL, decided under the write lock. The
    # route's own check ran before this insert in a separate read, so two
    # clicks together could both pass it and start two reviews.
    with job_queue.immediate(conn):
        running = conn.execute(
            "SELECT id FROM review_runs WHERE submittal_document_id = ?"
            " AND status IN ('queued', 'running') LIMIT 1", (submittal_document_id,)).fetchone()
        if running is not None:
            raise ReviewAlreadyRunning(running["id"])
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, template_id,"
            " status, started_by, started_at, created_at, updated_at)"
            " VALUES (?,?,?,'running',?,?,?,?)",
            (run_id, submittal_document_id, template_id, started_by, now,
             now, now))
    claude_auto_approve.on_review_start(run_id)  # #1584: before the read below
    _extract_facts_if_none(run_id, submittal_document_id, allowed_document_ids)
    return run_id


class ReviewAlreadyRunning(RuntimeError):
    """A review of this submittal is already running; `args[0]` is its id."""


class FactExtractionFailed(RuntimeError):
    """The datasheet could not be read into facts; the run is marked failed."""


def ensure_facts_extracted(document_id: str, allowed_document_ids: frozenset[str],
                           *, review_run_id: str | None = None) -> dict | None:
    """B19's guard, factored out so it has exactly ONE home.

    GUARDED ON "HAS NO FACTS". Facts are per document and reused across runs
    (master plan section 24), so a second call over the same sheet extracts
    nothing and cannot duplicate them. Any existing fact - confirmed by an
    engineer or not - means the sheet has been read; re-reading it is the
    explicit re-extraction route's job, with ONE exception (F-b, planner
    2026-10-10): when the current rule-read facts were written by another
    reader version (`datasheets.facts_reader_stale`), the sheet is read again
    with `replace=True` (supersede, never delete; confirmed facts survive), so
    a fix to the reader reaches the next review instead of never.

    Returns `extract_facts`'s result dict, or None when nothing ran because
    facts already existed. Raises whatever `extract_facts` raises; callers
    decide what "failed" means for them - a review run is marked `failed`,
    ingestion records the failure and leaves the document READY (see
    `ingest._extract_facts_if_contractor_submittal`).

    `review_run_id` is nullable and may be None: facts read outside any
    review run (ingestion) are not attributed to one, which is exactly what
    the per-document rebuild of `submittal_facts` made nullable for.

    TWO CALLERS, ONE GUARD. This used to be duplicated the moment a second
    caller needed it - a duplicated guard is exactly the "fixed in one of two
    places" defect CLAUDE.md rule 8 names, so both `_extract_facts_if_none`
    (review runs) and `ingest._extract_facts_if_contractor_submittal`
    (ingestion) call this instead of re-checking `submittal_facts`
    themselves.
    """
    from . import datasheets  # datasheets imports this module

    # CURRENT facts only (#179): a sheet whose every fact was superseded has
    # nothing a review can read and must be read again.
    has_facts = connect().execute(
        "SELECT 1 FROM submittal_facts WHERE submittal_document_id = ?"
        " AND superseded_at IS NULL LIMIT 1",
        (document_id,)).fetchone()
    if has_facts is not None:
        # F-b (planner 2026-10-10): the facts were read by an OLDER reader -
        # read the sheet again (replace=True supersedes, never deletes; an
        # engineer-confirmed fact survives), so a reader fix reaches reviews.
        if datasheets.facts_reader_stale(document_id):
            return datasheets.extract_facts(
                document_id, allowed_document_ids=allowed_document_ids,
                review_run_id=review_run_id, replace=True)
        return
    return datasheets.extract_facts(
        document_id, allowed_document_ids=allowed_document_ids,
        review_run_id=review_run_id, replace=False)


def _extract_facts_if_none(run_id: str, submittal_document_id: str,
                           allowed_document_ids: frozenset[str]) -> None:
    """B19: read the datasheet into facts, ONCE, before anything compares it.

    `datasheets.extract_facts` had no caller in the app, so a newly uploaded
    datasheet was reviewed against ZERO facts and every requirement came back
    MISSING_INFORMATION - the submittal was never read.

    The guard itself lives in `ensure_facts_extracted`; this wrapper is the
    review-run-specific half - marking the run failed WITH the reason rather
    than left `running`. extract_facts writes the whole sheet in ONE
    transaction, so a failure leaves no partial set for the guard to mistake
    for a finished one.
    """
    try:
        ensure_facts_extracted(
            submittal_document_id, allowed_document_ids,
            review_run_id=run_id)
    except Exception as exc:  # recorded on the run, then raised
        conn = connect()
        with conn:
            conn.execute(
                "UPDATE review_runs SET status = 'failed', outcome_json = ?,"
                " updated_at = ? WHERE id = ?",
                (json.dumps({"error": f"fact extraction failed: {exc}"}),
                 _now(), run_id))
        raise FactExtractionFailed(f"fact extraction failed: {exc}") from exc


#: What an orphaned run's failure says. One wording, so a reader who meets it
#: twice recognises it, and so the test can assert the sentence rather than a
#: paraphrase of it.
ORPHANED_RUN_REASON = (
    "orphaned: no process was running it when the server started")


def fail_orphaned_review_runs() -> int:
    """Mark every run still `running` at startup as failed. Returns the count.

    A CRASHED RUN IS HISTORY, NOT GARBAGE. It is not deleted: somebody started
    it, findings may have been written before it died, and removing the row
    would erase the only record that it ever happened. It is marked failed,
    with the reason, so the screen says what became of it.

    WHY STARTUP IS WHERE THIS IS SAFE, and it is the same fact
    `standards.recover_stale_extraction_jobs` relies on: this process has just
    begun, so it owns no run, and `run_comparison` is synchronous inside a
    request - there is no queue and no worker that could be carrying one. A
    run still marked `running` therefore belongs to a process that is gone.

    Without it the row is worse than a failure: it CLAIMS TO BE BUSY. The
    review endpoint refuses to start a second run while one is running for the
    same document, so a single crashed run locks that submittal out of the
    product permanently, and nothing on screen explains why.
    """
    ensure_schema()
    conn = connect()
    with conn:
        cur = conn.execute(
            "UPDATE review_runs SET status = 'failed', outcome_json = ?,"
            " updated_at = ? WHERE status = 'running'"
            # P3: a run whose review job is still active belongs to the queue,
            # which re-queues it (`review_jobs.recover_stale`) - not to this.
            " AND id NOT IN (SELECT review_run_id FROM jobs WHERE review_run_id IS NOT NULL"
            " AND state IN ('queued', 'running', 'retrying'))",
            (json.dumps({"error": ORPHANED_RUN_REASON}), _now()))
        return cur.rowcount


# ------------------------------------------------------------- read paths
#
# Each takes `allowed_document_ids` keyword-only with NO DEFAULT. Deleting the
# scope clause from any one of them must make a permission test fail; that is
# the mutation the tests assert.


#: Every run, with the NAME of whoever signed it - resolved in the join, not
#: by a lookup per row. `decided_by` is a user id because it is a foreign key;
#: an id is not what a reader recognises, and a screen that printed it was
#: asking an engineer to know their own primary key. LEFT JOIN because the
#: column is `ON DELETE SET NULL`: a run signed by a since-deleted user keeps
#: its decision and simply has no name to show.
#:
#: EVERY COLUMN THE CALLERS ADD IS QUALIFIED `r.`, and that is not style.
#: `users` also has `id` and `created_at`, so the unqualified `AND id = ?` and
#: `ORDER BY created_at DESC, id DESC` these callers already carried became
#: `ambiguous column name` the moment a second table entered the FROM - eleven
#: scope tests said so. `submittal_document_id` is unambiguous and is left as
#: `_scope_clause` writes it, since that helper serves other tables too.
_RUN_SELECT = (
    "SELECT r.*, u.display_name AS decided_by_name"
    f"{run_finishing.COLUMN} FROM review_runs r LEFT JOIN users u ON u.id = r.decided_by"
)


def list_review_runs(
    *, allowed_document_ids: frozenset[str],
    submittal_document_id: str | None = None,
) -> list[dict]:
    """Review runs over submittals the caller may read."""
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    sql = _RUN_SELECT + where
    if submittal_document_id is not None:
        # AND, never OR: a caller narrowing to one document may only narrow.
        sql += " AND submittal_document_id = ?"
        args = [*args, submittal_document_id]
    # A TIEBREAKER, because `_now()` is second-granularity: two runs
    # created in the same second have no defined order without one, and a
    # caller comparing this list to an expected sequence gets whichever
    # order SQLite happened to produce. `review_status_for` below already
    # orders this way and picks the first row per document, so the two
    # must agree or "the latest run" means two different things in one
    # module.
    from . import aim_review_store

    # order 14: a general review run is listed by its own history route
    sql += aim_review_store.exclude(connect())
    sql += " ORDER BY r.created_at DESC, r.id DESC"
    # rule 5: a rule book outside the caller's grants is counted, never named (`readable_refs.run_row`)
    return [
        readable_refs.run_row(run_finishing.shown(r), allowed_document_ids)
        for r in connect().execute(sql, args)
    ]


def get_review_run(run_id: str, *, allowed_document_ids: frozenset[str]) -> dict | None:
    """One run, or None when it does not exist OR the caller may not read its
    submittal. The two are deliberately indistinguishable, the same reason
    `api_utils.require_document` collapses forbidden into not-found: a 403
    confirms the row exists."""
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    row = connect().execute(
        _RUN_SELECT + where + " AND r.id = ?", [*args, run_id]
    ).fetchone()
    if row is None:
        return None
    return readable_refs.run_row(run_finishing.shown(row), allowed_document_ids)


def list_submittal_facts(
    *, allowed_document_ids: frozenset[str], review_run_id: str | None = None,
) -> list[dict]:
    """Extracted submittal facts, restricted to readable submittals.

    Scoped on `submittal_facts.submittal_document_id` directly rather than by
    joining through `review_runs`: one column on the row being filtered is one
    place to get it wrong, and the denormalised id is on the table precisely so
    this filter never needs a join to be correct.
    """
    ensure_schema()
    # Current facts only (#179): a superseded row is kept for the findings
    # that cite it, not for the next review to read twice.
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    sql = "SELECT * FROM submittal_facts" + where + " AND superseded_at IS NULL"
    if review_run_id is not None:
        sql += " AND review_run_id = ?"
        args = [*args, review_run_id]
    sql += " ORDER BY created_at DESC, field_name"
    return [dict(row) for row in connect().execute(sql, args).fetchall()]


class FactNotCurrent(ValueError):
    """The fact exists but was superseded by a re-read: confirming it would
    bless a value the review no longer uses."""


def confirm_fact(fact_id: str, *, allowed_document_ids: frozenset[str],
                 confirmed_by: str) -> dict | None:
    """#473 (audit D04): an engineer confirms one value the reader read.

    THE ONLY WRITER of `submittal_facts.confirmed_by`. The column had readers
    from the start (`comparison` treats a confirmed fact as human-verified
    and skips the AI-quote proof; the facts reader never supersedes a
    confirmed row) and no writer, so no fact could ever reach that state.

    Named states, never a silent pass: None when there is no fact with that
    id the caller may read (the route's 404, the same answer for both);
    `FactNotCurrent` for a superseded row. The actor is required - a
    confirmation nobody signed is a suggestion, and the column stays NULL.
    Confirming twice is one state: the first name and time are kept.
    """
    if not confirmed_by:
        raise ValueError("a confirmation must name the engineer")
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    conn = connect()
    with conn:
        row = conn.execute("SELECT * FROM submittal_facts" + where + " AND id = ?",
                           (*args, fact_id)).fetchone()
        if row is None:
            return None
        if row["superseded_at"] is not None:
            raise FactNotCurrent(fact_id)
        if row["confirmed_by"] is None:
            now = _now()
            conn.execute(
                "UPDATE submittal_facts SET confirmed_by = ?, confirmed_at = ?, updated_at = ?"
                " WHERE id = ? AND confirmed_by IS NULL",
                (confirmed_by, now, now, fact_id))
            # Ids only (rule 1): the value and its source text stay off the trail.
            conn.execute(
                """INSERT INTO audit_events
                       (at, actor_user_id, actor_username, action,
                        resource_type, resource_id, outcome, detail)
                   VALUES (?, ?, ?, 'fact.confirmed', 'review', ?, 'ok', ?)""",
                (now, confirmed_by, confirmed_by[:200], fact_id,
                 f"document={row['submittal_document_id']}"))
        row = conn.execute("SELECT * FROM submittal_facts WHERE id = ?", (fact_id,)).fetchone()
    return dict(row)


def list_page_facts(
    submittal_document_id: str, page: int, *, allowed_document_ids: frozenset[str]
) -> list[dict]:
    """Order 164.1: the CURRENT values the program read on one page of a
    submittal the caller may read (a superseded row is the review's past, not a
    value to confirm); blanks are not values. Newest reading first per field."""
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    rows = (
        connect()
        .execute(
            "SELECT * FROM submittal_facts"
            + where
            + " AND submittal_document_id = ? AND page = ? AND superseded_at IS NULL"
            " AND COALESCE(is_blank, 0) = 0 ORDER BY field_name, created_at DESC",
            (*args, submittal_document_id, page),
        )
        .fetchall()
    )
    return [dict(r) for r in rows]


class FactsNotConfirmable(ValueError):
    """`confirm_facts` refused the whole batch: `missing` ids the caller may not
    read, or that are on another submittal (the same answer for both);
    `stale` ids a re-read superseded; `conflicts` ids of values two readers read
    differently, which are confirmed one at a time (order 164.1), never in a
    batch of several."""

    def __init__(
        self,
        missing: list[str],
        stale: list[str],
        conflicts: list[str] | None = None,
    ):
        super().__init__("not confirmable")
        self.missing, self.stale = missing, stale
        self.conflicts = conflicts or []


def confirm_facts(
    fact_ids: list[str],
    *,
    submittal_document_id: str,
    allowed_document_ids: frozenset[str],
    confirmed_by: str,
) -> dict:
    """Order 161 A: an engineer confirms several values of ONE submittal at once.

    ALL OR NONE, in one transaction: every id must be a current fact of this
    submittal the caller may read, else `FactsNotConfirmable` and nothing is
    written. The per-value rules of `confirm_fact` hold for each: the actor is
    required, a value already confirmed keeps its first name and time, one
    audit row per newly confirmed value carries ids only (rule 1). Returns
    `{"confirmed": [new ids], "already": [ids]}`."""
    if not confirmed_by:
        raise ValueError("a confirmation must name the engineer")
    ids = list(dict.fromkeys(fact_ids))
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "submittal_document_id")
    conn = connect()
    with conn:
        rows = {}
        for fact_id in ids:
            row = conn.execute(
                "SELECT * FROM submittal_facts"
                + where
                + " AND id = ? AND submittal_document_id = ?",
                (*args, fact_id, submittal_document_id),
            ).fetchone()
            if row is not None:
                rows[fact_id] = row
        missing = [i for i in ids if i not in rows]
        stale = [i for i, r in rows.items() if r["superseded_at"] is not None]
        # A value two readers read differently is confirmed on its own: in a
        # batch of several it would be blessed with the ones beside it.
        conflicts = [
            i
            for i, r in rows.items()
            if len(ids) > 1
            and (r["validation_state"] or "").strip().lower() == "conflict"
        ]
        if missing or stale or conflicts:
            raise FactsNotConfirmable(missing, stale, conflicts)
        now = _now()
        confirmed, already = [], []
        for fact_id, row in rows.items():
            if row["confirmed_by"] is not None:
                already.append(fact_id)
                continue
            conn.execute(
                "UPDATE submittal_facts SET confirmed_by = ?, confirmed_at = ?, updated_at = ?"
                " WHERE id = ? AND confirmed_by IS NULL",
                (confirmed_by, now, now, fact_id),
            )
            conn.execute(
                """INSERT INTO audit_events
                       (at, actor_user_id, actor_username, action,
                        resource_type, resource_id, outcome, detail)
                   VALUES (?, ?, ?, 'fact.confirmed', 'review', ?, 'ok', ?)""",
                (
                    now,
                    confirmed_by,
                    confirmed_by[:200],
                    fact_id,
                    f"document={submittal_document_id}",
                ),
            )
            confirmed.append(fact_id)
    return {"confirmed": confirmed, "already": already}


def list_applicable_standards(
    review_run_id: str, *, allowed_document_ids: frozenset[str],
    include_excluded: bool = True,
) -> list[dict]:
    """Standards considered for a run, filtered TWICE and on purpose.

    The run's submittal must be readable, AND each standard row is restricted
    to standards the caller may read. Both, because they are two different
    documents: a caller granted the submittal is not thereby granted every
    standard it was compared against, and listing a standard's id would
    disclose a document they hold no grant for.

    The result is an INTERSECTION with the caller's grants in both directions -
    never a union. A caller who may read the submittal but not a given standard
    sees the run without that row, which is narrower, not wider.
    """
    ensure_schema()
    if get_review_run(review_run_id, allowed_document_ids=allowed_document_ids) is None:
        # Not readable or not there. Same answer for both.
        return []
    where, args = _scope_clause(allowed_document_ids, "standard_document_id")
    sql = "SELECT * FROM review_applicable_standards" + where + " AND review_run_id = ?"
    args = [*args, review_run_id]
    if not include_excluded:
        sql += " AND included = 1"
    sql += " ORDER BY included DESC, created_at DESC"
    return [dict(row) for row in connect().execute(sql, args).fetchall()]


def list_standard_requirements(
    *, allowed_document_ids: frozenset[str], standard_document_id: str | None = None,
) -> list[dict]:
    """ACTIVE requirements from standards the caller may read (#640: a row a
    re-extraction superseded is kept for the findings that cite it, by id,
    and is not listed)."""
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "standard_document_id")
    sql = "SELECT * FROM standard_requirements" + where + " AND superseded_at IS NULL"
    if standard_document_id is not None:
        sql += " AND standard_document_id = ?"
        args = [*args, standard_document_id]
    # Same reason as list_review_runs: second-granularity timestamps make
    # a bare created_at ordering unstable for rows written together, and a
    # bulk extraction writes many requirements inside one second.
    sql += " ORDER BY created_at DESC, id DESC"
    return [dict(row) for row in connect().execute(sql, args).fetchall()]


def review_status_for(
    document_ids: list[str], *, allowed_document_ids: frozenset[str],
) -> dict[str, str]:
    """`{document_id: review status}` for documents the caller may read.

    THE MASTER-PLAN "review status" FIELD, DERIVED AND NEVER STORED. The
    authority is the latest `review_runs` row for that submittal; a document
    with no run is `not_reviewed`, which is a real answer rather than a null.
    A `review_status` column would be a second home for a fact `review_runs`
    already owns, and the two would disagree the first time a run was
    retried - CLAUDE.md rule 8.

    Documents the caller may not read are simply absent from the result. That
    is not the same as `not_reviewed`, and a caller must not render a missing
    key as "no review": it means "not yours to know".
    """
    ensure_schema()
    visible = [d for d in document_ids if d in allowed_document_ids]
    if not visible:
        return {}
    marks = ",".join("?" for _ in visible)
    # One row per document: the most recent run wins. Ordered by created_at
    # and then id so the choice is deterministic when two runs share a second -
    # the timestamps are second-resolution, so ties are real.
    rows = connect().execute(
        f"""SELECT r.submittal_document_id AS doc, {run_finishing.STATUS} AS status, r.outcome_json AS outcome
            FROM review_runs r WHERE r.submittal_document_id IN ({marks})
            ORDER BY created_at DESC, id DESC""",
        visible,
    ).fetchall()
    # First row per document wins, because the query is ordered newest-first.
    #
    # NOT `GROUP BY ... MAX(created_at), MAX(id)`: those two maxima are taken
    # INDEPENDENTLY, so the pair can describe a row that does not exist - which
    # is exactly what the first version of this function did, and it silently
    # reported every reviewed document as `not_reviewed`. The permission filter
    # is still in the query (`visible`); only the newest-per-document choice is
    # made here, where it is plainly correct.
    latest: dict[str, str] = {}
    for row in rows:
        # H's one-real-file pass (P8, 27 Nov 2026): a general review that STOPPED early ends its job as `completed` and keeps
        # `partial` in its outcome; "Review complete" for it is a false claim, so it reads `stopped`
        status = "stopped" if row["status"] == "completed" and _partial(row["outcome"]) else row["status"]
        latest.setdefault(row["doc"], status)
    return {doc: latest.get(doc, "not_reviewed") for doc in visible}


def _partial(outcome: str | None) -> bool:
    """True when a run's outcome says it ended early (`partial`, set by the general review for a stopped run)."""
    try:
        return bool((json.loads(outcome) if outcome else {}).get("partial"))
    except (ValueError, TypeError, AttributeError):
        return False


def last_complete_review_for(
    document_ids: list[str], *, allowed_document_ids: frozenset[str],
) -> dict[str, str]:
    """`{document_id: when its newest COMPLETE review finished}` (a completed run that did not stop early), for the documents the
    caller may read; a document with none is absent. Read only. Rule 5: the same intersection as `review_status_for`."""
    ensure_schema()
    visible = [d for d in document_ids if d in allowed_document_ids]
    if not visible:
        return {}
    marks = ",".join("?" for _ in visible)
    rows = connect().execute(
        f"""SELECT r.submittal_document_id AS doc, r.outcome_json AS outcome, COALESCE(r.completed_at, r.updated_at) AS at
            FROM review_runs r WHERE r.submittal_document_id IN ({marks}) AND r.status = 'completed'
            ORDER BY created_at DESC, id DESC""",
        visible,
    ).fetchall()
    out: dict[str, str] = {}
    for row in rows:
        if row["at"] and not _partial(row["outcome"]):
            out.setdefault(row["doc"], row["at"])
    return out


def list_run_findings(
    review_run_id: str, *, allowed_document_ids: frozenset[str],
) -> list[dict]:
    """Findings belonging to a run, restricted to readable submittals.

    Scoped on `review_findings.document_id` - the submittal - and not on
    `standard_document_id`, which has no foreign key and may name a document
    that has since been deleted. A finding is the record that a citation was
    made; it is readable with the submittal it is about.
    """
    ensure_schema()
    if get_review_run(review_run_id, allowed_document_ids=allowed_document_ids) is None:
        return []
    where, args = _scope_clause(allowed_document_ids, "document_id")
    rows = connect().execute(
        "SELECT * FROM review_findings" + where + " AND review_run_id = ?"
        " ORDER BY updated_at DESC", [*args, review_run_id]
    ).fetchall()
    # r2 S2: a submittal grant is not a grant on the standard it was compared with.
    return review.withhold_unreadable_standards(
        [_finding_item(row) for row in rows], allowed_document_ids)


def _finding_item(row) -> dict:
    """One finding row as the API hands it on: the three list columns decoded,
    an unreadable one read as empty. THE ONE decoder for findings rows."""
    item = presence_check.marked(dict(row))
    for field in ("citation_ids", "governing_sources", "unresolved_evidence"):
        try:
            item[field] = json.loads(item.get(field) or "[]")
        except (TypeError, ValueError):
            item[field] = []
    return item


def list_rejected_findings(
    submittal_document_id: str, *, allowed_document_ids: frozenset[str],
) -> list[dict]:
    """Every finding an engineer REJECTED on any run of this submittal, under
    the caller's grants (#1066).

    The same rows `list_run_findings` gives, run by run, kept where
    `approval_status = 'rejected'` - but selected in SQL, in one query over the
    submittal's runs. The CRS composition asked for every finding of every
    run of the submittal (41 runs, 61,500 rows on an invented copy; 88% of the
    issue gate's time) to keep the few rejected ones. Scoped the same way:
    on the finding's submittal, with the standard-withholding of r2 S2.
    """
    ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "f.document_id")
    rows = connect().execute(
        "SELECT f.* FROM review_findings f"
        " JOIN review_runs r ON r.id = f.review_run_id" + where +
        " AND r.submittal_document_id = ? AND f.approval_status = 'rejected'"
        " ORDER BY f.updated_at DESC", [*args, submittal_document_id]
    ).fetchall()
    return review.withhold_unreadable_standards(
        [_finding_item(row) for row in rows], allowed_document_ids)


def migrate_pair_rejections_to_stable_keys() -> None:
    """Rebuild `review_pair_rejections` onto identity keys. ONCE, AT STARTUP.

    The first shape keyed on `requirement_id` and `fact_id`, which are uuid4
    and are regenerated by every `replace=True` extraction - so a rejection
    would have stopped applying at the next re-run, silently.

    AT STARTUP, NOT IN `ensure_schema`. A conditional DROP/CREATE in a function
    every read path calls is what caused the intermittent failures recorded as
    honesty-audit entry 18: DDL on one SQLite connection blocks readers on the
    others, and the table's shape becomes a function of execution history.

    The rebuild DROPS rather than migrates, and that is safe only because the
    old shape carried no way to recompute the new keys - the rows it held
    pointed at ids that no longer exist. Any rejections recorded against it
    were already dead. This is CHECKED rather than assumed: the rebuild runs
    only when the new column is absent.
    """
    conn = connect()
    columns = {row[1] for row in conn.execute(
        "PRAGMA table_info(review_pair_rejections)")}
    if not columns or "requirement_key" in columns:
        return
    with conn:
        conn.execute("DROP TABLE review_pair_rejections")
    ensure_schema()


def migrate_facts_to_per_document() -> None:
    """Make `submittal_facts.review_run_id` nullable. ONCE, AT STARTUP.

    THE DECISION, MADE EXPLICITLY RATHER THAN INHERITED. Phase 1 declared the
    column NOT NULL, which makes a fact unable to exist outside a run and
    forces a full re-extraction of a datasheet every time a review starts.
    Master plan section 24 asks the opposite on a 16 GB machine: "reuse cached
    extraction and embeddings for duplicate documents". A datasheet's facts are
    a property of the datasheet.

    SQLite cannot drop a NOT NULL, so this is a rebuild. It is safe only
    because the table has never been written to in any build - and that is
    CHECKED here rather than assumed: if any row exists the rebuild is skipped
    and the old shape is kept. Data is never dropped to satisfy a schema
    preference.

    IT LIVES HERE, NOT IN `ensure_schema`, and the distinction is the point. A
    structural migration is a one-time event with a defined moment; a schema
    guarantee is something every read may assert. Putting a DROP/CREATE in the
    function every read calls makes the table's shape depend on execution
    history and fires it at a moment no caller chose. Called from
    `main.lifespan` beside the other `ensure_schema()` calls.
    """
    ensure_schema()
    conn = connect()
    columns = {
        row[1]: row for row in conn.execute("PRAGMA table_info(submittal_facts)")
    }
    run_column = columns.get("review_run_id")
    if run_column is None or run_column[3] != 1:        # notnull flag
        return                                          # already nullable
    if conn.execute("SELECT COUNT(*) FROM submittal_facts").fetchone()[0]:
        # Rows exist. The old shape is kept and the decision is deferred to
        # whoever is willing to migrate real data.
        return
    with conn:
        conn.execute("DROP TABLE submittal_facts")
        conn.execute(
            """CREATE TABLE submittal_facts (
                id TEXT PRIMARY KEY,
                -- NULLABLE now. Which run first produced this fact, or
                -- NULL when it was extracted outside any run.
                review_run_id TEXT REFERENCES review_runs(id) ON DELETE SET NULL,
                submittal_document_id TEXT NOT NULL
                    REFERENCES documents(id) ON DELETE CASCADE,
                field_name TEXT NOT NULL,
                field_value TEXT,
                unit TEXT,
                page INTEGER,
                section TEXT,
                source_text TEXT,
                extraction_method TEXT,
                confidence REAL,
                confirmed_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                confirmed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
    # The added columns are re-applied by ensure_schema, which is additive and
    # safe to call again.
    ensure_schema()


def set_crs_transmittals(review_run_id: str, *, company: str | None, contractor: str | None,
                         allowed_document_ids: frozenset[str]) -> dict | None:
    """#725 F7: record the CRS header's two transmittal numbers for a run the
    caller may read (None when it cannot, the caller's 404). An empty string
    clears a number. Returns {"company_transmittal", "contractor_transmittal"}."""
    run = get_review_run(review_run_id, allowed_document_ids=allowed_document_ids)
    if run is None:
        return None
    clean = lambda v: (" ".join(v.split()) or None) if isinstance(v, str) else None  # noqa: E731
    conn = connect()
    with conn:
        conn.execute("UPDATE review_runs SET crs_company_transmittal = ?, crs_contractor_transmittal = ?"
                     " WHERE id = ?", (clean(company), clean(contractor), review_run_id))
    row = conn.execute("SELECT crs_company_transmittal, crs_contractor_transmittal FROM review_runs"
                       " WHERE id = ?", (review_run_id,)).fetchone()
    return {"company_transmittal": row["crs_company_transmittal"] or "",
            "contractor_transmittal": row["crs_contractor_transmittal"] or ""}

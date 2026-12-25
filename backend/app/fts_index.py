"""SQLite FTS5 keyword index.

Built immediately after chunking and BEFORE any embedding, because keyword
search needs no vectors. A 1,200-page specification is therefore answerable
seconds after upload, while embedding continues in the background and upgrades
retrieval from keyword-only to hybrid.

Tokenisation matters more here than it looks. Petroleum specifications are full
of identifiers - `API 610`, clause `5.3.2`, `ASTM A216 WCB`, `P-101A` - and the
default unicode61 tokenizer splits on `.` and `-`, turning `5.3.2` into three
separate tokens and destroying exactly the lookups lexical search exists to get
right. Those characters are kept inside tokens instead.

...but ONLY inside them. With `tokenchars '.-/_'` alone, the full stop that
ends a sentence was glued onto its last word as well: "comply with NACE
MR0175." was stored as the token `mr0175.`, a query for MR0175 matched nothing,
and the lexical gate then told the reader "MR0175 does not appear anywhere in
the indexed documents" - a false "not mentioned" (audit R1/R2/F3). So the text
is NORMALISED before it is indexed (`index_text`), and every query term goes
through the same normaliser (`strip_edge_punctuation`, applied in `_escape`):
a `.`, `-`, `/` or `_` survives only BETWEEN two letters or digits. What the
index writes is versioned by INDEX_VERSION; `migrate_index` rebuilds an index
written by an older version, at startup.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import sqlite3
from collections import Counter
from functools import lru_cache
from pathlib import Path

from .db import connect, rows_at_once, schema_once
from .rates import Timer, rate
from . import acronyms, states

log = logging.getLogger("uvicorn.error")

#: Keep `.`, `-`, `/` and `_` inside tokens so identifiers survive intact.
#: The tokenizer cannot say "only between two alphanumerics", which is why
#: `index_text` strips the edge ones before the text reaches it.
TOKENIZER = "unicode61 remove_diacritics 2 tokenchars '.-/_'"

#: WHAT THE INDEX CONTAINS, VERSIONED. Bump whenever TOKENIZER or `index_text`
#: changes what is written into chunks_fts, so an index built by older code is
#: detected as stale (`index_is_stale`) and rebuilt from `chunks` by
#: `migrate_index` - at server startup, never in a read path. The FTS index is
#: derived data only: rebuilding it re-chunks nothing and re-embeds nothing.
#:   (none) raw chunk text, trailing sentence punctuation glued onto tokens
#:   "2"    `index_text`: edge punctuation stripped, identifier / thousands /
#:          compound-word aliases appended (2026-09-27, audit R1/R3/R4, F3)
#:   "3"    the section column carries the chunk's heading CHAIN
#:          (`chunks.context`) when it has one, else its section as before
#:          (2026-09-30, context notes). A chunk made before CHUNKER_VERSION 8
#:          has no context, so its row is identical to version 2's.
INDEX_VERSION = "3"

META_SCHEMA = """
CREATE TABLE IF NOT EXISTS keyword_index_documents (
    document_id TEXT PRIMARY KEY,
    passages    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS keyword_index_rows (
    row_id            INTEGER PRIMARY KEY,
    owner_document_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_keyword_index_rows_owner ON keyword_index_rows (owner_document_id);
CREATE TABLE IF NOT EXISTS keyword_index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

#: The keyword table of SEARCHABLE, LABELLED passages (`chunks.retrievable = 2`,
#: `chunker.LABELLED`: a contents page, a header, a short fragment...). Its OWN
#: table, not rows in `chunks_fts`, so the body index - its rows, its term
#: statistics and therefore every bm25 score a review or an answer reads - is
#: exactly what it was; only a caller that asks (`search(..., labelled=True)`)
#: reads this one, and it shows the hits apart, each with its label (owner C.3).
LABELLED_TABLE = "chunks_fts_labelled"
#: Every keyword table a document has rows in: a delete or a re-chunk clears all.
TABLES = ("chunks_fts", LABELLED_TABLE)

SCHEMA = "".join(f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING fts5(
    text,
    section,
    filename,
    chunk_id UNINDEXED,
    document_id UNINDEXED,
    tokenize = "{TOKENIZER}"
);
""" for table in TABLES)

#: An engineering identifier, in the shapes that actually occur in petroleum
#: standards. Written as explicit alternatives rather than one clever pattern,
#: because each shape is a real convention and a missed one is a lookup that
#: silently fails:
#:
#:   API 610        standard body + number
#:   ISO 13709      standard body + number
#:   ASTM A216      standard body + lettered grade
#:   NORSOK L-001   standard body + lettered series
#:   AISI 4140      material standard + number
#:   CA6NM          material grade
#:   P-101A         equipment tag
#:   5.3.2 / 7.1    clause number
IDENTIFIER = re.compile(
    r"""\b(?:
          [A-Z]{2,}[-\s][A-Z]-?\d+[A-Za-z0-9.\-]*   # ASTM A216, NORSOK L-001
        | [A-Z]{2,}[-\s]?\d+[A-Za-z0-9.\-]*         # API 610, ISO 13709, AISI 4140
        | [A-Z]{1,3}-\d+[A-Za-z0-9\-]*              # P-101A, L-001
        | [A-Z]{2}\d[A-Z0-9]{2,}                    # CA6NM
        | \d+(?:\.\d+){1,3}                         # 5.3.2, 7.1
    )\b""",
    re.VERBOSE,
)

#: A designator: a noun followed by a number or alphanumeric suffix.
#:   "coating system no. 1", "system 3B", "type 2", "class 300", "grade B"
#: These are NOT code-shaped, so the pattern above misses them entirely - and
#: missing one is worse than missing a code, because the retrieved passage is
#: about a DIFFERENT system and reads perfectly plausible. On a coating
#: specification that means reporting system 4's film thickness as system 1's.
DESIGNATOR_WORDS = (
    "system", "type", "class", "grade", "category", "level", "group",
    "table", "figure", "annex", "clause", "section", "revision", "rev",
)
DESIGNATOR = re.compile(
    r"\b(" + "|".join(DESIGNATOR_WORDS) + r")\b"
    r"(?:\s+(?:no\.?|number|nr\.?))?"
    r"\s*[:.]?\s*"
    # The WHOLE number: "clause 5.3.2" is clause 5.3.2, not clause 5. The
    # truncated capture made every clause/section/table X.Y question require
    # the phrase "clause 5" - which no chunk contains - so the keyword side
    # returned nothing (audit R3).
    r"(\d+(?:\.\d+)*[A-Za-z]?)\b",
    re.IGNORECASE,
)


#: Designators that name a place in the document's STRUCTURE. Their number
#: lives in the heading (the `section` column) far more often than the body
#: prints "clause 5.3.2", so requiring the noun phrase excluded the very chunk
#: that IS clause 5.3.2. A dotted number is distinctive on its own and is
#: accepted bare; a bare integer ("section 4") is too common to require and is
#: only preferred.
STRUCTURAL_DESIGNATORS = frozenset({"clause", "section"})


def find_designators(text: str) -> list[str]:
    """Normalised designators, e.g. "system 1", "type 2", "class 300"."""
    return [f"{m.group(1).lower()} {m.group(2).upper()}" for m in DESIGNATOR.finditer(text)]


def designator_variants(designator: str) -> list[str]:
    """The spellings a document might use for one designator.

    "system 1" appears as "system no. 1", "system No. 1", "system 1" - all of
    which must match, or requiring the designator would exclude the very
    passage that answers the question.
    """
    word, _, value = designator.partition(" ")
    return [
        f"{word} {value}",
        f"{word} no. {value}",
        f"{word} no {value}",
        f"{word} number {value}",
    ]


# ------------------------------------------------------- index normalisation

#: A run of the characters TOKENIZER keeps inside tokens.
_JOINER_RUN = re.compile(r"[.\-/_]+")

#: Digit groups joined by commas: 3,300 / 12,500 / 1,000,000 - and 0,030.
_COMMA_GROUPS = re.compile(r"\d{1,3}(?:,\d{3})+")

#: A number written with thousands separators. #622: A LONE LEADING ZERO IS
#: NOT A THOUSANDS GROUP - `(?!0,)`, the one rule `numparse._THOUSANDS` and
#: `claims` already use (#616, #619; rule 8: the three spellings must agree,
#: `test_622_decimal_comma_not_thousands` pins them together). "0,030" is a
#: decimal comma after a leading zero (0.030 mm); it used to be aliased as
#: "0030", a number the sheet never states. Its tokens ("0", "030") still
#: reach the index as the tokenizer splits them. The index that holds the old
#: alias is rebuilt at the next planned reindex (INDEX_VERSION bump with
#: #770), not by this change.
_THOUSANDS = re.compile(r"(?<![\d,.])(?!0,)\d{1,3}(?:,\d{3})+(?![\d,])")

#: A hyphen/slash compound of ordinary words: carbon-steel, hot-dip, ASME/ANSI.
#: Letters only - an identifier such as P-101A or A-106 is never split, so its
#: number cannot be found on its own.
_COMPOUND = re.compile(r"(?<![\w\-/])[^\W\d_]{2,}(?:[-/][^\W\d_]{2,})+(?![\w\-/])")


def strip_edge_punctuation(text: str) -> str:
    """`.`, `-`, `/` and `_` kept only BETWEEN two letters or digits.

    "comply with NACE MR0175." -> "comply with NACE MR0175 "; "5.3.2.",
    "A-106", "10.9", "mm/s", "Sa 2½" keep their inner characters. The ONE
    normaliser for both sides of the index: `index_text` applies it to what is
    stored, `_escape` to every term a query sends. If they ever differ, a term
    is stored in one spelling and asked for in another, and matches nothing.
    """
    def keep_inner(m: re.Match[str]) -> str:
        start, end = m.start(), m.end()
        if (start > 0 and end < len(text)
                and text[start - 1].isalnum() and text[end].isalnum()):
            return m.group(0)
        return " "
    return _JOINER_RUN.sub(keep_inner, text)


def _joined(identifier: str) -> str:
    """API 610 / API-610 / API610 -> "api610": one spelling for all three."""
    return re.sub(r"[\s\-]+", "", identifier).lower()


#: Prefixes an identifier may be written with or without - see the file.
PREFIX_PATH = Path(__file__).parent / "reference" / "identifier_prefixes.json"

#: What may remain once a prefix is dropped: a code holding a letter AND a
#: digit, at least four characters. "N06625", "A216", "MR0175" - never "610".
_UNPREFIXED_CODE = re.compile(r"(?=[\w.\-]*[A-Za-z])(?=[\w.\-]*\d)[A-Za-z0-9][\w.\-]{3,}")


@lru_cache(maxsize=1)
def optional_prefixes() -> frozenset[str]:
    """The editable list, upper-cased, read once."""
    data = json.loads(PREFIX_PATH.read_text(encoding="utf-8"))
    return frozenset(p.strip().upper() for p in data.get("prefixes") or [] if p.strip())


# TEST HOOK (#661): called by the tests to start from a clean state; the app does not call it.
def reload_prefixes() -> None:
    optional_prefixes.cache_clear()


def unprefixed_forms(identifier: str) -> list[str]:
    """The identifier without an optional prefix, when that is still a code.

    "UNS N06625" -> ["N06625"]: a materials table prints the bare code under
    its "UNS" column, and the question that writes the prefix refused
    "UNS N06625 does not appear" against the very table that answers it.
    "API 610" -> []: API is not an optional prefix, and "610" alone is not a
    code. Empty when nothing can be dropped.
    """
    m = re.fullmatch(r"([A-Za-z]{2,})[\s\-]+(.+)", identifier.strip())
    if not m or m.group(1).upper() not in optional_prefixes():
        return []
    rest = m.group(2).strip()
    return [rest] if _UNPREFIXED_CODE.fullmatch(rest) else []


def identifier_forms(identifier: str) -> list[str]:
    """Every spelling of one identifier worth asking the index for.

    "API 610", "API-610" and "API610" are the same standard; documents use all
    three. The joined form is what `index_text` appends for every identifier
    it sees, so it matches whichever spelling the document used. The spaced
    and hyphenated forms still match an index built before that alias existed.
    Only the identifier AS A WHOLE is ever asked for - never "610" alone -
    or, for an optional prefix in `reference/identifier_prefixes.json`, the
    code that remains without it ("UNS N06625" also asks for "N06625").
    """
    ident = identifier.strip()
    parts = [p for p in re.split(r"[\s\-]+", ident) if p]
    if len(parts) == 1:
        # API610 -> API + 610, so the spaced spelling is asked for too
        m = re.fullmatch(r"([A-Za-z]{2,})(\d[\w.]*)", ident)
        if m:
            parts = [m.group(1), m.group(2)]
    forms = [ident]
    if len(parts) > 1:
        forms += [" ".join(parts), "-".join(parts)]
    forms.append(_joined(ident))
    # ...and without an optional prefix (#610 follow-up): "UNS N06625" is the
    # same alloy as the "N06625" a table prints. Still never a bare number.
    forms.extend(unprefixed_forms(ident))
    out: list[str] = []
    seen: set[str] = set()
    for form in forms:
        if form.lower() not in seen:
            seen.add(form.lower())
            out.append(form)
    return out


def index_text(text: str | None) -> str:
    """What chunks_fts stores for one column of one chunk.

    The text with edge punctuation stripped (see `strip_edge_punctuation`),
    followed by ALIASES - extra tokens, never replacements, so every original
    token stays findable:

      * the joined spelling of each identifier: "API 610" adds `api610`,
        "NACE MR0175" adds `nacemr0175`, "A-106" adds `a106`;
      * a thousands-separated number without its commas: "3,300" adds `3300`
        (the tokenizer already splits it into `3` and `300`);
      * the halves of a hyphen/slash compound of words: "carbon-steel" adds
        `carbon steel`, so "steel" finds it.

    This column is never shown to anyone - search returns chunk ids and the
    text is read from `chunks` - so aliases cost only index size.
    """
    body = strip_edge_punctuation(text or "")
    aliases: list[str] = []
    for m in IDENTIFIER.finditer(body):
        joined = _joined(m.group(0))
        if joined != m.group(0).lower():
            aliases.append(joined)
    for m in _THOUSANDS.finditer(body):
        aliases.append(m.group(0).replace(",", ""))
    for m in _COMPOUND.finditer(body):
        aliases.append(" ".join(re.split(r"[-/]", m.group(0))))
    unique = list(dict.fromkeys(a for a in aliases if a))
    if not unique:
        return body
    return body + "\n" + " ".join(unique)


@schema_once
def ensure_schema(conn: sqlite3.Connection | None = None) -> None:
    conn = conn or connect()
    conn.executescript(SCHEMA)
    conn.executescript(META_SCHEMA)
    conn.commit()


def index_version(conn: sqlite3.Connection | None = None) -> str | None:
    """The INDEX_VERSION that built this database's chunks_fts, or None for
    an index written before versioning existed."""
    conn = conn or connect()
    ensure_schema(conn)
    row = conn.execute(
        "SELECT value FROM keyword_index_meta WHERE key = 'index_version'"
    ).fetchone()
    return row[0] if row else None


def index_is_stale(conn: sqlite3.Connection | None = None) -> bool:
    """True when chunks_fts was written by different indexing code and still
    holds rows written that way. An empty index is never stale."""
    conn = conn or connect()
    if index_version(conn) == INDEX_VERSION:
        return False
    return conn.execute("SELECT 1 FROM chunks_fts LIMIT 1").fetchone() is not None


def delete_document_rows(conn: sqlite3.Connection, document_id: str) -> None:
    """Remove one document's rows from EVERY keyword table (`TABLES`). The caller owns the transaction."""
    ensure_schema(conn)
    for table in TABLES:
        _delete_rows(conn, document_id, table)
    _note_count(conn, document_id, 0)


def _delete_rows(conn: sqlite3.Connection, document_id: str, table: str) -> None:
    """One document's rows of one keyword table, and who they belong to. The caller owns the transaction."""
    if table == "chunks_fts":
        mine = "SELECT row_id FROM keyword_index_rows WHERE owner_document_id = ?"
        # its own rows only, when each of them says so itself: the index cannot find a document's rows without reading all of them
        if _owners_known(conn) and not conn.execute(
            f"SELECT 1 FROM ({mine}) CROSS JOIN chunks_fts ON chunks_fts.rowid = row_id WHERE document_id IS NOT ? LIMIT 1",
            (document_id, document_id)).fetchone():  # fmt: skip
            conn.execute(f"DELETE FROM chunks_fts WHERE rowid IN ({mine})", (document_id,))
            conn.execute("DELETE FROM keyword_index_rows WHERE owner_document_id = ?", (document_id,))
            return
        conn.execute("DELETE FROM keyword_index_rows WHERE owner_document_id = ?", (document_id,))
    conn.execute(f"DELETE FROM {table} WHERE document_id = ?", (document_id,))


#: Set while the comparison at the start failed: an older version's changes may be unseen, so nothing written down is believed. In the
#: environment, so the helper processes (one of them writes the index) know it too.
NOT_COMPARED_ENV = "RAG_KEYWORD_OWNERS_NOT_COMPARED"


def _owners_known(conn: sqlite3.Connection) -> bool:
    """Does `keyword_index_rows` say of EVERY row of `chunks_fts` whose it is? It is written with the rows, in one transaction, and
    compared row by row at the server's start (`recount_documents`). Not so (an index from before it): the index itself is asked.
    Remembered on the connection until anything in the database changes: a question asks this for each of its words."""
    if os.environ.get(NOT_COMPARED_ENV):
        return False
    state = None if conn.in_transaction else (conn.execute("PRAGMA data_version").fetchone()[0], conn.total_changes)
    kept = getattr(conn, "_keyword_owners", None)
    if state is not None and kept is not None and kept[0] == state:
        return kept[1]
    try:
        rows, newest = conn.execute(
            "SELECT (SELECT COUNT(*) FROM keyword_index_rows), (SELECT COALESCE(MAX(row_id), 0) FROM keyword_index_rows)").fetchone()
        known = (int(rows), int(newest)) == _index_state(conn)
    except sqlite3.OperationalError:  # a database this code has not opened for indexing yet: no such table
        return False
    if state is not None and hasattr(conn, "__dict__"):
        conn._keyword_owners = (state, known)
    return known


#: `chunks_fts` with each row's document beside it: the scope is checked there, without opening the stored text of every match.
_WITH_OWNERS = "chunks_fts CROSS JOIN keyword_index_rows ON keyword_index_rows.row_id = chunks_fts.rowid"


def _write_table(conn: sqlite3.Connection, document_id: str, table: str, value: int) -> int:
    """(Re)write one document's rows of one keyword table from its chunks whose
    `retrievable` is `value`. The caller owns the transaction."""
    rows = conn.execute(
        """SELECT id, text, section, context, filename FROM chunks
           WHERE document_id = ? AND retrievable = ? ORDER BY ordinal""",
        (document_id, value),
    ).fetchall()
    _delete_rows(conn, document_id, table)
    first = 1 + conn.execute(f"SELECT COALESCE(MAX(rowid), 0) FROM {table}").fetchone()[0]
    # The heading chain ends with the section itself, so it replaces the
    # section in this column rather than repeating it. Index-only: search
    # returns chunk ids and the quoted text is read from `chunks`.
    conn.executemany(
        f"""INSERT INTO {table} (rowid, text, section, filename, chunk_id, document_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [(n, index_text(r["text"]), index_text(r["context"] or r["section"] or ""),
          index_text(r["filename"]), r["id"], document_id) for n, r in enumerate(rows, first)],
    )
    if table == "chunks_fts":
        conn.executemany("INSERT OR REPLACE INTO keyword_index_rows (row_id, owner_document_id) VALUES (?, ?)",
                         [(n, document_id) for n in range(first, first + len(rows))])  # fmt: skip
        _note_count(conn, document_id, len(rows))
    return len(rows)


def _index_rows(conn: sqlite3.Connection, document_id: str) -> int:
    """(Re)write one document's rows. The caller owns the transaction.

    Body text (`retrievable = 1`) goes to `chunks_fts`, exactly as before, and a
    searchable, labelled passage (`retrievable = 2`) to `LABELLED_TABLE`. Returns
    the BODY count, what it always returned."""
    _write_table(conn, document_id, LABELLED_TABLE, 2)
    return _write_table(conn, document_id, "chunks_fts", 1)


def index_labelled(conn: sqlite3.Connection | None = None,
                   document_ids: list[str] | None = None) -> int:
    """(Re)write the labelled keyword rows of these documents (default: every
    document with a labelled passage, or a stale labelled row) and nothing else:
    `chunks_fts` is not touched. For a library chunked before labelled passages
    existed, after `scripts/label_searchable_passages.py` set them. Idempotent;
    one transaction."""
    conn = conn or connect()
    ensure_schema(conn)
    if document_ids is None:
        document_ids = [r[0] for r in conn.execute(
            "SELECT DISTINCT document_id FROM chunks WHERE retrievable = 2 UNION "
            f"SELECT DISTINCT document_id FROM {LABELLED_TABLE}")]
    with conn:
        written = sum(_write_table(conn, d, LABELLED_TABLE, 2) for d in document_ids)
    return written


def migrate_index() -> dict:
    """Rebuild chunks_fts if older indexing code wrote it. Idempotent.

    Called ONCE, at server startup (main.lifespan), for the reason the
    submittal-facts migration gives: a rebuild never belongs in a function
    every read path calls. Only the documents ALREADY in the index are
    rebuilt, each from its current retrievable chunks - exactly what
    `index_document` would write - so a document still waiting for its
    keyword stage is not indexed early. One transaction: a failure leaves the
    old index, and the old version stamp, in place.
    """
    timer = Timer()
    conn = connect()
    ensure_schema(conn)
    before = index_version(conn)
    if before == INDEX_VERSION:
        return {"rebuilt": False, "from_version": before,
                "version": INDEX_VERSION, "documents": 0, "seconds": 0.0}
    document_ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT document_id FROM chunks_fts")]
    chunks = 0
    with conn:
        for document_id in document_ids:
            chunks += _index_rows(conn, document_id)
        conn.execute(
            "INSERT INTO keyword_index_meta (key, value) VALUES ('index_version', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (INDEX_VERSION,),
        )
    reset_vocabulary_cache()
    return {"rebuilt": True, "from_version": before, "version": INDEX_VERSION,
            "documents": len(document_ids), "chunks": chunks,
            "seconds": timer.seconds()}


def index_document(
    document_id: str,
    advance_to: str | None = None,
    expect_status: str | None = None,
) -> dict:
    """(Re)build the keyword index for one document.

    Only retrievable chunks are indexed, so search can never return a chunk
    the quality gate or classifier excluded - the exclusion is enforced at
    index time rather than relying on every query remembering to filter.

    `advance_to` moves the document's status IN THE SAME TRANSACTION as the
    index write. Doing the work and advancing the state used to be two
    separate steps, which left a document with a fully built, searchable
    index still sitting at `indexing_keyword` - so embedding never started
    and the document was stranded. Either both happen or neither does.
    """
    timer = Timer()
    conn = connect()
    ensure_schema(conn)

    with conn:
        indexed = _index_rows(conn, document_id)
        if advance_to is not None:
            # compare-and-set, so a concurrent change cannot be overwritten
            if expect_status is None:
                conn.execute(
                    "UPDATE documents SET status = ? WHERE id = ?",
                    (advance_to, document_id),
                )
            else:
                conn.execute(
                    "UPDATE documents SET status = ? WHERE id = ? AND status = ?",
                    (advance_to, document_id, expect_status),
                )
    # A re-index can leave the index's row count and newest row as they were (the last document indexed again, same passage count),
    # so the term list and its spelling candidates are read again after every index write (review of #2083).
    reset_vocabulary_cache()

    elapsed = timer.seconds()
    return {
        "document_id": document_id,
        "indexed": indexed,
        "seconds": elapsed,
        "chunks_per_sec": rate(indexed, elapsed),
    }


def _scope_predicate(
    allowed_document_ids: frozenset[str], column: str = "document_id",
) -> tuple[str, list[object]]:
    """` AND document_id IN (...)`, and the ids to bind.

    Same construction as `search` above, for the same reason: the restriction
    goes INSIDE the SQL. Ids are bound as parameters, never concatenated.
    """
    marks = ",".join("?" * len(allowed_document_ids))
    return f" AND {column} IN ({marks})", sorted(allowed_document_ids)


def indexed_count(
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> int:
    """How many indexed chunks the caller may read.

    `allowed_document_ids` is REQUIRED and keyword-only, and has no default -
    the same discipline as `search`, and for the same reason. This count is
    the denominator the lexical gate judges commonness against and the switch
    that decides whether the gate runs at all, so an unscoped value let a
    caller's answerability verdict be decided by documents they cannot read.
    """
    conn = connect()
    ensure_schema(conn)
    if not allowed_document_ids:
        # A real answer: this caller may read nothing, so nothing is indexed
        # for them. The gate treats 0 as "abstain", which is the safe
        # direction - it never becomes a claim that a term is absent.
        return 0
    counts = counts_by_document(conn)
    if document_id is not None:
        return counts.get(document_id, 0) if document_id in allowed_document_ids else 0
    return sum(n for d, n in counts.items() if d in allowed_document_ids)


def counts_by_document(conn: sqlite3.Connection) -> dict[str, int]:
    """How many passages of each document the keyword index holds. Internal: a caller filters by the scope it was given.

    The index table has no index on the document, so a count read ALL of it (seconds on a large library, at every Dashboard and at
    every question; 24 Dec 2026). The number is written beside the rows, in the same transaction (`_write_table`,
    `delete_document_rows`), and all of them once at the server's start (`recount_documents`). When the numbers do not add up to the
    index's own rows, everything is counted for this answer; a read never writes."""
    try:
        counts = dict(rows_at_once(conn, "SELECT document_id, passages FROM keyword_index_documents"))
    except sqlite3.OperationalError:  # a database this code has not opened for indexing yet: no such table
        counts = {}
    return counts if sum(counts.values()) == _index_state(conn)[0] else _count_every_row(conn)


def recount_documents() -> int:
    """Count every document's passages and write the numbers down: once at the server's start, before the worker. An index from
    before the table existed gets its numbers, and changes made by an older version of the app (which does not keep them) are seen
    even when the total stayed the same. One transaction: nobody writes the index between the counting and the writing down."""
    conn = connect()
    ensure_schema(conn)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            counts = _write_owners(conn)
            conn.execute("DELETE FROM keyword_index_documents")
            conn.executemany("INSERT INTO keyword_index_documents (document_id, passages) VALUES (?, ?)", counts.items())
    except sqlite3.Error as exc:  # the app opens all the same: `counts_by_document` counts by itself when the sum is off
        log.warning("keyword index: the passages per paper were not counted at the start; word search reads the index itself until the next start (%s)", exc)
        os.environ[NOT_COMPARED_ENV] = "1"
        return 0
    os.environ.pop(NOT_COMPARED_ENV, None)
    return len(counts)


def _write_owners(conn: sqlite3.Connection) -> dict[str, int]:
    """Whose every row of the index is, compared with what is written down and written anew when anything differs; the count per
    document. The caller owns the transaction."""
    counts: Counter[str] = Counter()
    same = True
    kept = conn.execute("SELECT row_id, owner_document_id FROM keyword_index_rows ORDER BY row_id")
    for row in conn.execute("SELECT rowid, document_id FROM chunks_fts ORDER BY rowid"):
        counts[row[1]] += 1
        if same:
            beside = kept.fetchone()
            same = beside is not None and tuple(beside) == tuple(row)
    if not same or kept.fetchone() is not None:
        kept.close()
        conn.execute("DELETE FROM keyword_index_rows")
        conn.execute("INSERT INTO keyword_index_rows (row_id, owner_document_id) SELECT rowid, document_id FROM chunks_fts")
    return dict(counts)


def _count_every_row(conn: sqlite3.Connection) -> dict[str, int]:
    return {r[0]: r[1] for r in conn.execute("SELECT document_id, COUNT(*) FROM chunks_fts GROUP BY document_id")}


def _note_count(conn: sqlite3.Connection, document_id: str, passages: int) -> None:
    """The document's number in `keyword_index_documents`, in the transaction that writes its rows."""
    conn.execute("DELETE FROM keyword_index_documents WHERE document_id = ?", (document_id,))
    if passages:
        conn.execute("INSERT INTO keyword_index_documents (document_id, passages) VALUES (?, ?)", (document_id, passages))


# ------------------------------------------------------------------ querying


#: Punctuation that carries no meaning in a question. `.`, `-`, `/` and `_`
#: are DELIBERATELY kept: they live inside the identifiers this index exists to
#: get right, and stripping them turns `5.3.2` into `532` and `P-101A` into
#: `P101A`, neither of which is in the index.
_QUERY_PUNCTUATION = re.compile(r"[^\w\s./\-]+")


def _drop_punctuation(m: re.Match[str]) -> str:
    """A lone comma between two digits is a thousands separator ("3,300")
    and is kept; any other punctuation becomes a space."""
    text, start, end = m.string, m.start(), m.end()
    if (m.group(0) == "," and start > 0 and end < len(text)
            and text[start - 1].isdigit() and text[end].isdigit()):
        return ","
    return " "


def normalise_query(question: str) -> str:
    """The question as the FTS query builder should see it.

    Punctuation removed, whitespace collapsed. CASE IS DELIBERATELY LEFT
    ALONE: FTS5 matching is already case-insensitive, so folding buys nothing
    here, and IDENTIFIER and DESIGNATOR both key off capitalisation - lower
    casing the question stops `API 610` being recognised as an identifier and
    silently turns a required term into an optional one.
    """
    cleaned = _QUERY_PUNCTUATION.sub(_drop_punctuation, question)
    # The same edge stripping the index applies, so "HRC." asks for `hrc`.
    return " ".join(strip_edge_punctuation(cleaned).split())


# ------------------------------------------------------- typo tolerance
#
# Issue #85: a misspelled query went to FTS exactly as typed, matched nothing,
# and the answer layer refused - because lexical.assess saw every distinctive
# term as absent from the corpus. Real users type badly and the product must
# degrade, never refuse.
#
# The correction is drawn from the INDEX ITSELF - the fts5vocab table is the
# exact set of terms that could ever match - so no dictionary, no model and no
# new dependency is involved. difflib is stdlib.

#: Below this similarity two words are different words, not a typo. 0.82 keeps
#: "strctural"->"structural" (0.947) and "sumbittal"->"submittal" (0.889) and
#: rejects "steel"/"steal" (0.8) and "class"/"clause" (0.727) - see
#: tests/test_typo_tolerance.py, which asserts both directions.
FUZZY_CUTOFF = 0.82

#: Shorter words are not corrected. At three characters a single edit is a
#: different word far more often than it is a typo.
FUZZY_MIN_WORD = 5

#: A query returning fewer than this many rows is treated as a miss worth
#: retrying. Not just zero: one weak hit on a common word is the same failure
#: as no hit, and it is what "sumbittal requirements" produces.
FUZZY_MIN_HITS = 3

#: Vocabulary is rebuilt when the index changes (its row count or its newest row). The term list is CORPUS-WIDE (fts5vocab cannot be
#: filtered), so the key is the whole index's state, never a document or a scope: keyed by document before, a search run once per
#: contract re-read the whole term list for every contract (2 Dec 2026: about three quarters of a technical query's evidence time).
_vocab_cache: dict[tuple[int, int], list[str]] = {}
#: The spelling candidates `difflib` finds for a word in the CURRENT vocabulary, best first: {(vocabulary key, word): candidates}. They
#: depend on the corpus-wide term list only; each candidate is still checked against the caller's scope before it is offered (B12).
#: Emptied whenever the vocabulary is rebuilt; at most CLOSE_CACHE_MAX words.
_close_cache: dict[tuple[tuple[int, int], str], list[str]] = {}
CLOSE_CACHE_MAX = 5000


def vocabulary(
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[str]:
    """Every term the keyword index actually contains.

    Read from fts5vocab, which is the index's own term list, so a correction
    can only ever be a word that is really there. Returns [] if the SQLite
    build has no fts5vocab - typo tolerance then simply does not happen, which
    is the same graceful degradation the reranker gets.

    CORPUS-WIDE, BY NECESSITY: fts5vocab holds one term list for the whole
    index and cannot be filtered by document, whatever scope is passed. So
    this list is CANDIDATES ONLY and must never be shown to anyone as it is.
    `fuzzy_corpus_match` checks each candidate against the caller's scope
    with `term_occurrences` before offering it (B12, fixed 2026-09-22 - before
    that, a correction could name a word occurring only in a document the
    caller may not read).
    """
    del document_id, allowed_document_ids  # the term list is corpus-wide whatever the scope (above); the callers' arguments are kept
    conn = connect()
    ensure_schema(conn)
    key = _index_state(conn)
    cached = _vocab_cache.get(key)
    if cached is not None:
        return cached
    try:
        conn.executescript(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vocab "
            "USING fts5vocab(chunks_fts, 'row');"
        )
        terms = [
            r[0] for r in conn.execute(
                "SELECT term FROM chunks_vocab WHERE length(term) >= ?",
                (FUZZY_MIN_WORD - 2,),
            )
        ]
    except sqlite3.OperationalError:
        terms = []
    _vocab_cache.clear()          # one corpus state at a time; keep it small
    _close_cache.clear()
    _vocab_cache[key] = terms
    return terms


def _index_state(conn) -> tuple[int, int]:
    """(rows, newest row id) of the WHOLE keyword index: what the corpus-wide term list depends on. Read from the index's own row-size
    table (one row per indexed passage; milliseconds), else from the index itself (a full scan, about half a second on the live size)."""
    try:
        rows, newest = conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM chunks_fts_docsize").fetchone()
    except sqlite3.OperationalError:
        rows, newest = conn.execute("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM chunks_fts").fetchone()
    return int(rows), int(newest)


def _close_matches(lowered: str, terms: list[str]) -> list[str]:
    """`difflib`'s spelling candidates for `lowered` among `terms` (the current vocabulary), best first; remembered per vocabulary."""
    vocab = next((k for k, v in list(_vocab_cache.items()) if v is terms), None)  # None: not the cached list, so nothing is kept
    key = (vocab, lowered)
    hit = _close_cache.get(key) if vocab is not None else None
    if hit is not None:
        return hit
    # A candidate more than three characters different in length cannot reach
    # the cutoff; skipping them keeps this linear-but-cheap on a large corpus.
    near = [t for t in terms if abs(len(t) - len(lowered)) <= 3]
    # No word close enough in length: none. `difflib.get_close_matches` raises on n=0, and it did: a question whose word had no
    # length-neighbour in the vocabulary crashed the search instead of simply having no correction.
    if not near:
        found: list[str] = []
    else:
        found = difflib.get_close_matches(lowered, near, n=len(near), cutoff=FUZZY_CUTOFF)
    if vocab is not None:
        if len(_close_cache) >= CLOSE_CACHE_MAX:
            _close_cache.clear()
        _close_cache[key] = found
    return found


def reset_vocabulary_cache() -> None:
    _vocab_cache.clear()
    _close_cache.clear()


def _correctable(word: str) -> bool:
    """Is this a word a typo correction may touch at all?

    NOT identifiers and NOT anything containing a digit. `API 610` and
    `API 611` are one edit apart and are different standards; "correcting" one
    to the other would answer a question nobody asked, which is far worse than
    returning nothing. Only ordinary alphabetic words are eligible.
    """
    if len(word) < FUZZY_MIN_WORD:
        return False
    if not word.isalpha():
        return False
    return not IDENTIFIER.fullmatch(word)


def fuzzy_corpus_match(
    word: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> str | None:
    """The corpus term this word is probably a misspelling of, or None.

    A word that IS in the corpus is never corrected - the reader's spelling
    wins whenever it matches something.

    SCOPED, AND THE SCOPE IS REQUIRED, for the reason `term_occurrences`
    gives: "is this word in the corpus" is the question a caller must not be
    able to ask about documents they hold no grant on. A word present only in
    a document they may not read has to count as absent FOR THEM, or the
    correction itself reports that the document exists.
    """
    if not _correctable(word):
        return None
    lowered = word.lower()
    if term_occurrences(
        lowered, document_id, allowed_document_ids=allowed_document_ids
    ) > 0:
        return None
    terms = vocabulary(document_id, allowed_document_ids=allowed_document_ids)
    if not terms:
        return None
    # B12: `terms` is the WHOLE index's vocabulary - fts5vocab cannot be
    # filtered by document - so every candidate is checked against this
    # caller's scope before it is offered, best first. A closer word that
    # occurs only in a document they may not read is skipped, never named.
    for candidate in _close_matches(lowered, terms):
        if candidate == lowered:
            continue
        if term_occurrences(
            candidate, document_id, allowed_document_ids=allowed_document_ids
        ) > 0:
            return candidate
    return None


def spelling_corrections(
    question: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> dict[str, str]:
    """{word as typed: word as the corpus spells it} for this question.

    Only words ABSENT from the corpus are considered, so this can never
    rewrite a term that already matches something. The result is reported, not
    hidden: the caller shows the reader what was searched.
    """
    out: dict[str, str] = {}
    for word in re.findall(r"[A-Za-z][\w.\-/]*", normalise_query(question)):
        if word.lower() in out:
            continue
        correction = fuzzy_corpus_match(
            word, document_id, allowed_document_ids=allowed_document_ids
        )
        if correction:
            out[word.lower()] = correction
    return out


def tolerant_variants(
    question: str, corrections: dict[str, str]
) -> dict[str, list[str]]:
    """{word as typed: every spelling worth trying for it}.

    Three forms per correctable word: the word AS TYPED (its own matches are
    never given up), the corpus spelling difflib found, and the prefix form,
    which catches the truncation case - "struct" for "structural" - that an
    edit-distance correction does not.

    They are OR-ed, never substituted, so a tolerant query can only ADD
    passages. The meaning of the question does not change: "strctural" is
    searched as (strctural OR structural OR strctural*), and a reader asking
    about submittals is never quietly answered about something else.
    """
    variants: dict[str, list[str]] = {}
    for word in normalise_query(question).split():
        key = word.lower()
        if not _correctable(word):
            continue
        forms = [key]
        correction = corrections.get(key)
        if correction and correction not in forms:
            forms.append(correction)
        variants[key] = forms
    return variants


def _escape(token: str) -> str:
    """FTS5 treats several characters as syntax. Quote every token.

    Normalised exactly as `index_text` normalises what is stored, so a term
    ending in a full stop ("no. 1", "MR0175.") asks for the token the index
    actually holds.
    """
    token = " ".join(strip_edge_punctuation(token).split())
    return '"' + token.replace('"', '""') + '"'


def _identifier_expr(identifier: str) -> str:
    """One identifier, in every spelling, as an OR group. See identifier_forms."""
    forms = [_escape(f) for f in identifier_forms(identifier)]
    return forms[0] if len(forms) == 1 else "(" + " OR ".join(forms) + ")"


def word_forms(word: str) -> list[str]:
    """The word and its regular English singular/plural counterpart.

    "pump" <-> "pumps", "valve" <-> "valves", "assembly" <-> "assemblies",
    "flange" <-> "flanges", "box" <-> "boxes". Deliberately NOT a stemmer:
    only ordinary lowercase-or-capitalised alphabetic words of four or more
    letters are folded, never identifiers, codes, acronyms (HRC, WPS) or
    anything with a digit - "A106s" or "API 610s" are never invented. An
    irregular or wrong fold only adds a spelling nobody wrote, which matches
    nothing; it can never remove a match, because the word as typed is always
    the first form.
    """
    if (len(word) < 4 or not word.isalpha() or word.isupper()
            or IDENTIFIER.fullmatch(word)):
        return [word]
    lower = word.lower()
    if lower.endswith(("ed", "ing")):
        # a verb form has no plural; "specifieds" is only noise. NOT "-ly":
        # assembly and supply are nouns this corpus pluralises.
        return [lower]
    forms = [lower]
    if lower.endswith("ies") and len(lower) > 4:
        forms.append(lower[:-3] + "y")
    elif lower.endswith(("sses", "shes", "ches", "xes", "zes")):
        forms.append(lower[:-2])
    elif lower.endswith("s") and not lower.endswith(("ss", "us", "is")):
        forms.append(lower[:-1])
    elif lower.endswith("y") and lower[-2:-1] not in "aeiou":
        forms.append(lower[:-1] + "ies")
    elif lower.endswith(("s", "x", "z", "ch", "sh")):
        forms.append(lower + "es")
    else:
        forms.append(lower + "s")
    return forms


def term_expression(term: str) -> str:
    """The MATCH expression asking whether one term is present, in the forms
    this module treats as the same term. Shared by `search` and
    `term_occurrences`, so the lexical gate never judges a term absent that
    search would have found."""
    stripped = " ".join(strip_edge_punctuation(term).split())
    if IDENTIFIER.fullmatch(stripped):
        return _identifier_expr(stripped)
    forms = word_forms(stripped)
    if len(forms) == 1:
        return _escape(stripped)
    return "(" + " OR ".join(_escape(f) for f in forms) + ")"


# Deliberately small and query-oriented.  Domain words (including short ones
# such as ``oil`` and ``gas``) do not belong here: removing a useful term is
# much more damaging than leaving an uncommon conversational word behind.
STOPWORDS = frozenset({
    "a", "about", "an", "and", "are", "as", "at", "be", "by", "can",
    "could", "do", "does", "for", "from", "how", "i", "in", "is", "it",
    "me", "of", "on", "or", "please", "tell", "that", "the", "this", "to",
    "us", "was", "what", "when", "where", "which", "who", "why", "with",
    "would", "you", "your",
})

_QUERY_TOKEN = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|[\w.\-/]{2,}")


def content_phrases(question: str) -> list[str]:
    """Consecutive runs of two or more meaningful query words.

    Identifiers and numbered designators already have stricter handling, so
    they are blanked before phrase extraction.  Stopwords split a run: this
    avoids inventing a phrase across words the user actually placed between
    its terms.
    """
    excluded = [m.span() for m in IDENTIFIER.finditer(question)]
    excluded.extend(m.span() for m in DESIGNATOR.finditer(question))
    runs: list[list[str]] = []
    run: list[str] = []
    for match in _QUERY_TOKEN.finditer(question):
        if any(start < match.end() and match.start() < end for start, end in excluded):
            if len(run) >= 2:
                runs.append(run)
            run = []
            continue
        token = match.group(0)
        if token.lower() in STOPWORDS:
            if len(run) >= 2:
                runs.append(run)
            run = []
        else:
            run.append(token)
    if len(run) >= 2:
        runs.append(run)
    return [" ".join(words) for words in runs]


def build_phrase_query(question: str) -> str:
    """An optional exact-phrase MATCH expression used as a lexical boost."""
    return " OR ".join(_escape(phrase) for phrase in content_phrases(question))


def build_match_query(
    question: str, variants: dict[str, list[str]] | None = None,
    extra_spellings: list[str] | None = None,
) -> str:
    """Turn a natural question into an FTS5 MATCH expression.

    Identifiers are required rather than merely preferred: a question naming
    `API 610` is asking about API 610, and a passage that does not mention it
    is not an answer. Remaining words are OR-ed so a partial match still
    returns something rather than nothing.
    """
    identifiers = IDENTIFIER.findall(question)
    designators = find_designators(question)
    excluded = [m.span() for m in IDENTIFIER.finditer(question)]
    excluded.extend(m.span() for m in DESIGNATOR.finditer(question))
    words = [
        match.group(0)
        for match in _QUERY_TOKEN.finditer(question)
        if match.group(0).lower() not in STOPWORDS
        and not any(start < match.end() and match.start() < end for start, end in excluded)
    ]

    parts: list[str] = []
    #: Structural designators with a bare integer ("section 4"): preferred,
    #: OR-ed with the ordinary words, never required.
    optional: list[str] = []
    if identifiers:
        # Each identifier is required, in any of its spellings (API 610 /
        # API-610 / API610) - but only as a whole, never its number alone.
        parts.append(" AND ".join(_identifier_expr(i) for i in identifiers))
    if designators:
        # A designator is REQUIRED, like an identifier, but matched across its
        # spellings. "coating system no. 1" and "coating system 1" are the same
        # thing, and retrieving system 4 for a question about system 1 is not a
        # missing answer - it is a confidently wrong one.
        for d in designators:
            # NOT named `variants`: that is this function's parameter, and
            # rebinding it here left it a str by the time the `words` branch
            # called `.get()` on it - AttributeError for every question that
            # carried a designator AND an ordinary word.
            spelled = list(dict.fromkeys(
                _escape(v) for v in designator_variants(d)))
            noun, _, number = d.partition(" ")
            if noun in STRUCTURAL_DESIGNATORS:
                if "." in number:
                    # clause 5.3.2 is findable by "5.3.2" wherever it is
                    # printed - usually the heading, not "clause 5.3.2"
                    spelled.append(_escape(number))
                else:
                    optional.extend(spelled)
                    continue
            parts.append("(" + " OR ".join(spelled) + ")")
    if words or optional:
        spellings: list[str] = list(optional)
        # Abbreviations standing for a spelled-out phrase the question typed
        # (additive; see acronyms.expansion_phrases).
        spellings.extend(_escape(a) for a in (extra_spellings or ()))
        for w in words:
            forms = (variants or {}).get(w.lower())
            if forms:
                # every spelling of a word the corpus does not contain, OR-ed
                # with the word as typed and with its prefix form. See
                # tolerant_variants - additive, never a substitution.
                spellings.extend(_escape(f) for f in forms)
                if _correctable(w):
                    spellings.append(_escape(w) + "*")
            elif _COMMA_GROUPS.fullmatch(w.split(".")[0]):
                # "3,300": the phrase 3 300 as the tokenizer splits it, or the
                # joined alias index_text adds. "0,030" (#622): the phrase
                # ONLY - no "0030" alias is indexed, and a bare "030" would
                # match "1,030" as well.
                spellings.append(_escape(w.replace(",", " ")))
                if _THOUSANDS.fullmatch(w.split(".")[0]):
                    spellings.append(_escape(w.replace(",", "")))
            else:
                spellings.extend(_escape(f) for f in word_forms(w))
        ors = " OR ".join(spellings)
        parts.append(f"({ors})")
    if not parts:
        return ""
    return " AND ".join(parts)


def search(
    question: str,
    limit: int = 30,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
    corrections: dict[str, str] | None = None,
    synonyms: dict[str, list[str]] | None = None,
    labelled: bool = False,
) -> list[dict]:
    """Keyword search over retrievable chunks. bm25: lower is better.

    `labelled=True` searches the SEARCHABLE, LABELLED passages instead
    (`LABELLED_TABLE`: contents pages, headers, short fragments...), with the
    same question, the same variants and the same scope; the default searches
    body text exactly as before.

    `allowed_document_ids` is REQUIRED and keyword-only, and has no default.
    A default would eventually come to mean "every document", which is the one
    thing this parameter exists to prevent - and it would do so silently, at
    whichever call site forgot to pass a scope.

    The restriction is applied INSIDE the SQL, before `ORDER BY ... LIMIT`.
    Filtering the returned rows instead would let an unauthorised chunk consume
    a slot in the candidate set and push an authorised one out, so the caller
    would get fewer results because of a document they are not allowed to know
    exists. Discarding results after selection is not access control.

    IDs are bound as parameters. They are never concatenated into the SQL.

    TYPO TOLERANCE (issue #85). The exact query runs first and its rows are
    kept whatever happens. Only if it comes back with fewer than
    FUZZY_MIN_HITS rows is a second, tolerant query run - the same question
    with each word the corpus does not contain OR-ed against its corpus
    spelling and its prefix form - and its rows are APPENDED to the exact
    ones. A tolerant retry can therefore only ever add passages; it cannot
    reorder or displace what the reader's own spelling found.

    `corrections`, when given, is filled in with {typed: corpus spelling} for
    whatever the retry corrected. An out-parameter, following `deduplicate`'s
    `dropped`, so the signature stays a list of hits for every caller that
    does not care what was corrected.
    """
    # A document that stopped without being answerable (failed, ...) is not
    # searched - states.NOT_SEARCHABLE_STATES. Narrowing only, and first, so
    # the acronym and spelling variants below read the same scope.
    # a search inside ONE paper finds that paper, also when it is set aside as the copy of another (`document_copies`)
    asked = states.searchable_scope(frozenset(allowed_document_ids) & {document_id}) if document_id else frozenset()
    allowed_document_ids = states.searchable_scope(allowed_document_ids) | asked
    question = normalise_query(question)
    variants = _acronym_variants(
        question, document_id, allowed_document_ids=allowed_document_ids
    )
    # Engineering synonyms (app/glossary.py): the typed word OR-ed with the
    # phrasings documents print for it. Additive, keyword side only, and
    # reported through `synonyms` - never a silent substitution.
    for word, phrases in _glossary_variants(question).items():
        variants[word] = list(dict.fromkeys([*variants.get(word, word_forms(word)), *phrases]))
        if synonyms is not None:
            synonyms[word] = list(phrases)
    # A question typed in full ("post weld heat treatment") also finds the
    # passages that only print the abbreviation the library defines for it.
    spelled_as = acronyms.expansion_phrases(
        question, document_id, allowed_document_ids=allowed_document_ids)
    match = build_match_query(question, variants, spelled_as)
    if not match:
        return []

    conn = connect()
    ensure_schema(conn)
    if not allowed_document_ids:
        # An empty scope is a real answer: this caller may see nothing.
        return []

    table = LABELLED_TABLE if labelled else "chunks_fts"
    source, column = (table, "document_id") if labelled else _source(conn)
    where, scope_params = _scope_clause(document_id, allowed_document_ids, table, column)

    # Exact consecutive content words are a preference, not a requirement.
    # Run them separately so a tight glossary phrase is guaranteed entry to
    # the lexical candidate list, then retain ordinary broad recall.
    phrase = build_phrase_query(question)
    hits = _run_match(conn, phrase, where, scope_params, limit, table, source) if phrase else []
    seen = {hit["chunk_id"] for hit in hits}
    for hit in _run_match(conn, match, where, scope_params, limit, table, source):
        if hit["chunk_id"] not in seen:
            seen.add(hit["chunk_id"])
            hits.append(hit)
    hits = hits[:limit]

    if len(hits) < FUZZY_MIN_HITS:
        found = spelling_corrections(
            question, document_id, allowed_document_ids=allowed_document_ids
        )
        if found:
            if corrections is not None:
                corrections.update(found)
            tolerant = build_match_query(
                question, tolerant_variants(question, found)
            )
            if tolerant and tolerant != match:
                seen = {h["chunk_id"] for h in hits}
                for hit in _run_match(
                    conn, tolerant, where, scope_params, limit, table, source
                ):
                    if hit["chunk_id"] not in seen:
                        seen.add(hit["chunk_id"])
                        hits.append(hit)
                hits = hits[:limit]

    return hits


def _scope_clause(
    document_id: str | None, allowed_document_ids: frozenset[str],
    table: str = "chunks_fts", column: str = "document_id",
) -> tuple[str, list[object]]:
    """The WHERE tail and its bound parameters. Extracted only so the exact
    query and the tolerant retry cannot drift apart on access control."""
    if table not in TABLES:
        raise ValueError(f"not a keyword table: {table}")
    params: list[object] = []
    where = f"{table} MATCH ?"
    if document_id:
        where += f" AND {column} = ?"
        params.append(document_id)
    # SQLITE_MAX_VARIABLE_NUMBER is 32,766 here, measured; a 20-document
    # prototype is far inside it. See docs/preflight-inventory.md for the
    # note on what to do at 1,200 documents.
    marks = ",".join("?" * len(allowed_document_ids))
    where += f" AND {column} IN ({marks})"
    params.extend(sorted(allowed_document_ids))
    return where, params

#: A5/#919: the shapes FTS5's own OperationalError takes for a MALFORMED
#: MATCH EXPRESSION - a caller-typed query SQLite's query-string grammar
#: rejects (measured against this process's own SQLite build): a dangling
#: operator or stray punctuation gives "fts5: syntax error near ...", an
#: unclosed quote gives "unterminated string", a leading `*` with no
#: query-name gives "unknown special query: ...", and a column filter naming
#: a column the table does not have gives "no such column: ...". ONLY these
#: read as "no results" (the bug this fixes: a locked or corrupt database
#: gave the exact same answer). Anything else - "database is locked", "disk
#: I/O error", "database disk image is malformed" - is not a malformed
#: query and must be seen, not swallowed.
_MALFORMED_MATCH_MESSAGES = (
    "fts5: syntax error",
    "unterminated string",
    "unknown special query",
    "no such column",
)


def _source(conn: sqlite3.Connection) -> tuple[str, str]:
    """(what to read FROM, the column that says whose row it is) for a scoped search of `chunks_fts`."""
    return (_WITH_OWNERS, "owner_document_id") if _owners_known(conn) else ("chunks_fts", "document_id")


def _is_malformed_match(exc: sqlite3.OperationalError) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _MALFORMED_MATCH_MESSAGES)


def _run_match(
    conn: sqlite3.Connection,
    match: str,
    where: str,
    scope_params: list[object],
    limit: int,
    table: str = "chunks_fts",
    source: str | None = None,
) -> list[dict]:
    if table not in TABLES:
        raise ValueError(f"not a keyword table: {table}")
    source = source or table
    if source not in (table, _WITH_OWNERS):
        raise ValueError("not a keyword source")
    try:
        rows = conn.execute(
            # the best rows are chosen first; only theirs are opened
            f"""SELECT chunk_id, document_id, filename, section, score FROM (
                    SELECT {table}.rowid AS best, bm25({table}, 4.0, 2.0, 1.0) AS score
                    FROM {source}
                    WHERE {where}
                    ORDER BY score, best LIMIT ?
                ) CROSS JOIN {table} ON {table}.rowid = best
                ORDER BY score, best""",
            [match, *scope_params, limit],
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if not _is_malformed_match(exc):
            # A5/#919: a locked or corrupt database is not "no results" -
            # let it surface as the named failure it is.
            raise
        return []

    return [
        {
            "chunk_id": r["chunk_id"],
            "document_id": r["document_id"],
            "filename": r["filename"],
            "section": r["section"] or None,
            "bm25": r["score"],
        }
        for r in rows
        if source == table or r["document_id"] in scope_params  # whose the row is, read from the row itself
    ]


def _glossary_variants(question: str) -> dict[str, tuple[str, ...]]:
    """{typed word (lowercase): document phrasings} - app/glossary.py."""
    from . import glossary

    return glossary.expansions(question)


def _acronym_variants(
    question: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> dict[str, list[str]]:
    """{acronym as typed: [acronym, ...expansions the CORPUS defines]}.

    The expansion map is harvested from the documents themselves, so this can
    only add spellings the corpus actually uses - see app/acronyms.py. Imported
    lazily because acronyms.py imports this module.
    """
    out: dict[str, list[str]] = {}
    for word in re.findall(r"[A-Za-z][\w.\-/]*", question):
        key = word.lower()
        if key in out or not acronyms.looks_like_acronym(word):
            continue
        # A multi-word expansion is kept: _escape quotes it, and a quoted
        # multi-word string is an FTS5 PHRASE query, which is exactly the
        # match wanted for "nominal dry film thickness".
        equivalents = list(
            acronyms.equivalents(
                word, document_id, allowed_document_ids=allowed_document_ids
            )
        )
        if equivalents:
            # The tail of a spelled-out form ("heat treatment" of "post weld
            # heat treatment") is OR-ed too, so the clause that only says
            # "heat treatment" is a CANDIDATE. Candidate generation only: the
            # lexical gate and the reranker still judge it.
            tails = [t for e in equivalents if " " in e
                     for t in acronyms.retrieval_tails(e)]
            out[key] = list(dict.fromkeys([key, *equivalents, *tails]))
    return out


def term_occurrences(
    term: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> int:
    """How many indexed chunks the caller may read contain this term at all.

    Zero is decisive. A question about Inconel against a corpus where Inconel
    appears nowhere needs no semantic judgement to refuse - and the semantic
    score will happily return a confident-looking passage about something else
    if it is the only thing asked. Lexical presence is the cheaper and more
    reliable first gate.

    SCOPED, AND THE SCOPE IS REQUIRED. "Decisive" is exactly why: this count
    reaching zero is what produces the user-visible refusal "none of the terms
    in this question appear in the indexed documents". Computed corpus-wide it
    answered a question about documents the caller has no grant on - a
    presence oracle, and one whose verdict is then read aloud to them. A term
    that appears only in a document they may not read must count as absent
    FOR THEM, because for them it is.
    """
    conn = connect()
    ensure_schema(conn)
    if not allowed_document_ids:
        return 0
    if not strip_edge_punctuation(term).strip():
        return -1
    params: list[object] = [term_expression(term)]
    where = "chunks_fts MATCH ?"
    try:
        source, column = _source(conn)
        if document_id:
            where += f" AND {column} = ?"
            params.append(document_id)
        scope_sql, scope_params = _scope_predicate(allowed_document_ids, column)
        where += scope_sql
        params.extend(scope_params)
        return conn.execute(
            f"SELECT COUNT(*) FROM {source} WHERE {where}", params
        ).fetchone()[0]
    except sqlite3.OperationalError:
        # a term FTS cannot parse tells us nothing either way
        return -1


def term_documents(term: str, *, allowed_document_ids: frozenset[str]) -> frozenset[str]:
    """The documents of `allowed_document_ids` that hold `term` in at least one indexed chunk: ONE query per term.

    The same answer as asking `term_occurrences(term, doc_id, allowed_document_ids=...) > 0` for every document in the scope (the
    same MATCH expression, the same scope inside the SQL), without one FTS query per document: the coverage table asked terms x
    documents queries, each binding and sorting the whole scope, which was most of an answer's time on a large library under load.
    A term FTS cannot parse, or one that is only punctuation, is held by no document (`term_occurrences` gives -1, never > 0)."""
    conn = connect()
    ensure_schema(conn)
    if not allowed_document_ids or not strip_edge_punctuation(term).strip():
        return frozenset()
    try:
        source, column = _source(conn)
        scope_sql, scope_params = _scope_predicate(allowed_document_ids, column)
        rows = conn.execute(
            f"SELECT DISTINCT {column} FROM {source} WHERE chunks_fts MATCH ?{scope_sql}",
            [term_expression(term), *scope_params],
        ).fetchall()
    except sqlite3.OperationalError:
        return frozenset()
    return frozenset(r[0] for r in rows)

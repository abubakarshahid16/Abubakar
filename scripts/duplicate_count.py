"""Count the duplicate documents in a COPY of the library, without writing to it (corrective action 3, `duplicate_links`).

    python scripts/duplicate_count.py --db /path/to/a/copy/rag.sqlite

The copy is opened READ ONLY (SQLite `mode=ro`); the fingerprints and links are made in the connection's own temporary
tables, which vanish when the script ends. Prints COUNTS ONLY (documents, pages, links by kind and state), never a name,
a number or any text, so the output may be pasted into a report. Make the copy with the snapshot tool (SQLite backup),
never by copying the live data folder while the app runs. Never point it at the live database.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

_TEMP_TABLES = """
CREATE TEMP TABLE document_prints (document_id TEXT PRIMARY KEY, version INTEGER NOT NULL, stamp TEXT NOT NULL,
    pages INTEGER NOT NULL, keyed_pages INTEGER NOT NULL, signature TEXT, made_at TEXT NOT NULL, checked_at TEXT);
CREATE TEMP TABLE document_page_prints (document_id TEXT NOT NULL, page_no INTEGER NOT NULL, page_key BLOB,
    words INTEGER NOT NULL, PRIMARY KEY (document_id, page_no));
CREATE INDEX temp.idx_page_prints_key ON document_page_prints(page_key);
CREATE TEMP TABLE document_page_bands (band INTEGER NOT NULL, document_id TEXT NOT NULL, page_no INTEGER NOT NULL);
CREATE INDEX temp.idx_page_bands_band ON document_page_bands(band);
CREATE INDEX temp.idx_page_bands_doc ON document_page_bands(document_id);
CREATE TEMP TABLE document_links (id INTEGER PRIMARY KEY AUTOINCREMENT, pair_key TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL, other_id TEXT NOT NULL, relation TEXT NOT NULL, state TEXT NOT NULL, method TEXT NOT NULL,
    pages_matched INTEGER NOT NULL DEFAULT 0, pages_close INTEGER NOT NULL DEFAULT 0, pages_this INTEGER NOT NULL DEFAULT 0,
    pages_other INTEGER NOT NULL DEFAULT 0, evidence TEXT, found_at TEXT NOT NULL, found_by TEXT NOT NULL, decided_at TEXT,
    decided_by TEXT);
CREATE TEMP TABLE document_link_events (id INTEGER PRIMARY KEY AUTOINCREMENT, link_id INTEGER NOT NULL, action TEXT NOT NULL,
    state TEXT NOT NULL, relation TEXT NOT NULL, at TEXT NOT NULL, by_user TEXT NOT NULL);
CREATE TEMP TABLE duplicate_scan_state (id INTEGER PRIMARY KEY, paused INTEGER NOT NULL DEFAULT 0, paused_by TEXT,
    paused_at TEXT);
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--db",
        required=True,
        help="a COPY of the library's database (opened read only)",
    )
    args = parser.parse_args(argv)
    path = Path(args.db).resolve()
    if not path.is_file():
        print(f"no such file: {path}")
        return 2
    from app import duplicate_links as D

    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.executescript(_TEMP_TABLES)
    # the tables are this connection's temporary ones (nothing is written to the copy) and there is no search cache here;
    # both put back afterwards, so a caller in the same process (a test) keeps the module as it was
    saved = D.ensure, D._cleared
    D.ensure, D._cleared = (lambda _conn: None), (lambda: None)
    try:
        _count(conn, D)
    finally:
        D.ensure, D._cleared = saved
        conn.close()
    return 0


def _count(conn, D) -> None:
    started = time.monotonic()
    marks = ",".join("?" * len(D._answerable()))
    ids = [r[0] for r in conn.execute(f"SELECT id FROM documents WHERE status IN ({marks}) ORDER BY uploaded_at, id",
                                      D._answerable())]  # fmt: skip
    for n, doc in enumerate(ids, 1):
        D.make_print(conn, doc)
        if n % 200 == 0:
            print(f"fingerprinted {n:,} of {len(ids):,}", flush=True)
    for n, doc in enumerate(ids, 1):
        D.check(conn, doc)
        if n % 200 == 0:
            print(f"compared {n:,} of {len(ids):,}", flush=True)
    pages, keyed = conn.execute(
        "SELECT COALESCE(SUM(pages), 0), COALESCE(SUM(keyed_pages), 0) FROM document_prints"
    ).fetchone()
    print(
        f"documents read: {len(ids):,}; pages: {pages:,} ({keyed:,} with enough words to compare)"
    )
    counts = D.counts(conn)
    for relation in D.RELATIONS:
        row = counts[relation]
        print(
            f"{relation}: "
            + ", ".join(f"{state} {row[state]:,}" for state in D.STATES if row[state])
        )
    hiding = conn.execute(
        "SELECT COUNT(DISTINCT document_id) FROM document_links WHERE state IN ('linked', 'confirmed')"
        " AND relation IN ('same_content', 'near_same_content')"
    ).fetchone()[0]
    print(
        f"documents a person who may open the kept copy would no longer see in a search: {hiding:,}"
    )
    print(f"seconds: {time.monotonic() - started:,.0f}")


if __name__ == "__main__":
    raise SystemExit(main())

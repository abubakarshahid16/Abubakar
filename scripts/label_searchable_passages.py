"""Make the passages search used to leave out searchable, labelled (owner C.3, 6 Dec 2026).

WHY. The owner: "Investigate the 14,483 excluded passages out of 82,503. Remove unnecessary search restrictions while
preserving privacy, access controls, benchmark exclusions and genuine duplicate handling." A chunk the chunker left out
(`retrievable = 0`) for a reason other than being a genuine duplicate - a contents page, front matter, an index, a
header, a short fragment, a loose table piece, text in a script the reader cannot check - becomes SEARCHABLE, LABELLED
(`retrievable = 2`, `chunker.LABELLED`): the library search finds it in its own keyword table and shows it apart, with
its label. Body text (`retrievable = 1`) never moves, so no review, rule reader or answer sees anything new. New
documents are chunked this way already (`chunker.retrievable_values`); this script does it for the chunks already
stored, without re-chunking, re-extracting or re-embedding anything.

    python scripts/label_searchable_passages.py              # report only: counts by reason, before and after
    python scripts/label_searchable_passages.py --apply      # write (live: stop the server first)

REPORT reads a WAL-safe diagnostic copy and writes nothing. APPLY writes `chunks.retrievable` (0 -> 2 only) and the
labelled keyword table; a live database is cleared through `live_guard.prepare_live_write` first (a verified backup
and a restore drill; the backup path is the rollback point). Body text is never written: a body row today's rule would
set otherwise (a document chunked before duplicates were left out) is counted, and re-chunking decides it. Output:
counts only - never a document's name, id or text.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def reasons(conn: sqlite3.Connection) -> dict:
    """Every chunk by what search does with it: 'searchable body text', 'searchable, labelled: <label>', or
    'left out: <why>' - a genuine duplicate, or (before --apply) the label it would carry. Counts only."""
    from app import chunker

    out: Counter[str] = Counter()
    docs = [r[0] for r in conn.execute("SELECT DISTINCT document_id FROM chunks")]
    for document_id in docs:
        rows = conn.execute(
            "SELECT kind, section, text, retrievable, quality_flags FROM chunks"
            " WHERE document_id = ? ORDER BY ordinal", (document_id,)).fetchall()
        for r, would in zip(rows, chunker.stored_values(rows), strict=True):
            label = chunker.search_label(r["kind"], r["quality_flags"])
            if r["retrievable"] == chunker.BODY:
                out["searchable body text"] += 1
            elif r["retrievable"] == chunker.LABELLED:
                out[f"searchable, labelled: {label}"] += 1
            elif would == chunker.LABELLED:
                out[f"left out: {label}"] += 1
            elif r["kind"] in chunker.RETRIEVABLE_KINDS or r["kind"] in chunker.LABELLED_KINDS:
                out["left out: genuine duplicate"] += 1
            else:
                out[f"left out: kind {r['kind']}"] += 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def apply(conn: sqlite3.Connection) -> dict:
    from app import chunker, fts_index

    docs = [r[0] for r in conn.execute("SELECT DISTINCT document_id FROM chunks")]
    differs, changed, touched = 0, 0, []
    with conn:
        for document_id in docs:
            result = chunker.relabel_stored(conn, document_id)
            differs += result["body_rows_today_differs"]
            if result["changed"]:
                changed += result["changed"]
                touched.append(document_id)
    # every document with a labelled passage (or a stale labelled row), not only those changed now: a run that stopped between the
    # two transactions above and here is finished by the next run, which finds nothing left to relabel. Idempotent.
    written = fts_index.index_labelled(conn)
    return {"documents": len(docs), "documents_changed": len(touched), "chunks_changed": changed,
            "body_rows_left_as_they_are_older_chunking": differs, "labelled_keyword_rows_written": written}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, default=REPO / "backend" / "data" / "rag_intelligence.sqlite")
    ap.add_argument("--apply", action="store_true", help="write (a live database: stop the server first)")
    args = ap.parse_args(argv)
    path = args.db.resolve()
    if not path.is_file():
        raise SystemExit(f"no database at {path}")

    from app import live_guard
    from app.config import settings

    if not args.apply:
        copy = live_guard.diagnostic_copy(path) if live_guard.is_live_shaped(path) else path
        conn = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        print(json.dumps({"now": reasons(conn)}, indent=1))
        print("Report only. Stop the server, then run again with --apply.", file=sys.stderr)
        return 0

    settings.db_path = path
    if live_guard.is_live_shaped(path):
        clearance = live_guard.prepare_live_write(path, reason="label_searchable_passages: owner C.3")
        print(f"rollback point: {clearance.backup_path}", file=sys.stderr)
    from app import db

    db.reset_connection()
    db.init_db(path)
    conn = db.connect()
    before = reasons(conn)
    result = apply(conn)
    print(json.dumps({"before": before, "after": reasons(conn), "result": result}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Read the Word papers of the held queries again with the present reader, and bring in only what adds signs and takes nothing away.

WHY (28 Dec 2026). The Word reader did not see ticked boxes, signs of a symbol font, crossed-out words, powers, or rows inside a fill-in field
(`app.docx_signs`). It does now, for a paper that comes in from now on; the app never reads a held paper again by itself. Counted on the
backup of 27 Dec: 63 query forms in Word change; nobody saw which of their 35 to 44 tick boxes are ticked.

    python scripts/reread_word.py apply --db DB --out WORK.sqlite [--write]
    python scripts/reread_word.py undo  --db DB --out WORK.sqlite [--write]

Without --write it only counts, and the server may run. With --write the server must be STOPPED; a live database is cleared by
`live_guard` first (backup and restore drill). No AI, no network.

ONLY THE STORED PAGES of a query's own papers change: that is what the writer reads. The passages for the search stay as they are, so
nothing that points to one is touched, and the paper keeps its state. A page is brought in only when every letter and number of the
stored text still stands in the new one, in the same order, and the paper keeps its pages. A paper of which a person, a query or a review
keeps a quote is left alone, for that quote is checked word for word. The old text is kept in WORK, once and for all; UNDO puts it back,
unless the page has changed since. Each paper changes whole or not at all.

WORK holds document text: it stays on this machine, outside the repository. The output holds counts only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

HELD_STATES = ("ready", "indexing_keyword", "partially_searchable")
#: `old` is the text before this script ever touched the page, `prior` the one before its last run, `new` what that run put there.
SCHEMA = """CREATE TABLE IF NOT EXISTS pages (document_id TEXT NOT NULL, page_no INTEGER NOT NULL, file_sha TEXT NOT NULL, old TEXT NOT NULL,
prior TEXT NOT NULL, new TEXT NOT NULL, PRIMARY KEY (document_id, page_no));"""
#: Where quotes of a paper are kept, and the column that names the paper.
QUOTES = {"query_evidence": "document_id", "review_findings": "document_id", "aim_runs": "paper_document_id", "standard_requirements": "standard_document_id"}


def _look(db: Path, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with contextlib.closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, args).fetchall()


def _letters(text: str) -> str:
    """The letters and numbers of a text, one after the other."""
    return "".join(c for c in text if c.isalnum())


def adds_only(old: str, new: str) -> bool:
    """Every letter and number of the old text stands in the new one in the same order."""
    rest = iter(_letters(new))
    return all(c in rest for c in _letters(old))


def _quoted(db: Path, doc_id: str) -> bool:
    held = {r[0] for r in _look(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}
    return any(_look(db, f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (doc_id,)) for table, column in QUOTES.items() if table in held)


def _stored(db: Path, doc_id: str) -> dict[int, str]:
    return {int(r["page_no"]): str(r["text"] or "") for r in _look(db, "SELECT page_no, text FROM pages WHERE document_id = ?", (doc_id,))}


def _papers(db: Path) -> list[sqlite3.Row]:
    return _look(db, "SELECT id, stored_path, sha256, status FROM documents WHERE lower(filename) LIKE '%.docx' AND id IN "
                     "(SELECT document_id FROM query_attachments) ORDER BY id")  # fmt: skip


def _changes(db: Path, counts: Counter):
    """(paper, file, {page: (the text that stands, the new one)}) of each paper whose new reading only adds."""
    from app import extract, stored_paths

    for doc in _papers(db):
        if doc["status"] not in HELD_STATES:
            counts["papers not ready: left alone"] += 1
            continue
        try:
            path = Path(str(stored_paths.local(doc["stored_path"])))
            if hashlib.sha256(path.read_bytes()).hexdigest() != doc["sha256"]:
                counts["papers whose file is another one: left alone"] += 1
                continue
            new = {int(r[0]): str(r[1] or "") for r in extract._non_pdf_rows(str(path))[0] or []}
        except Exception as exc:  # noqa: BLE001 - said by its class; the paper stays as it is
            counts[f"papers that could not be read ({type(exc).__name__}): left alone"] += 1
            continue
        old = _stored(db, doc["id"])
        if old == new:
            counts["papers that read the same"] += 1
        elif old.keys() != new.keys() or not all(adds_only(old[n], new[n]) for n in old):
            counts["papers whose new reading takes something away: left alone"] += 1
        elif _quoted(db, doc["id"]):
            counts["papers of which a quote is kept: left alone"] += 1
        else:
            yield doc["id"], doc["sha256"], {n: (old[n], new[n]) for n in sorted(old) if old[n] != new[n]}


def _held(db: Path, work: sqlite3.Connection, counts: Counter):
    """(paper, file, {page: (the text that stands, the old one)}) of each paper that was brought in and has not changed since."""
    papers: dict[str, list[sqlite3.Row]] = {}
    for r in work.execute("SELECT * FROM pages ORDER BY document_id, page_no"):
        papers.setdefault(r["document_id"], []).append(r)
    for doc_id, rows in papers.items():
        doc, now = _look(db, "SELECT sha256 FROM documents WHERE id = ?", (doc_id,)), _stored(db, doc_id)
        if doc and all(now.get(r["page_no"]) == r["old"] for r in rows):
            counts["papers that hold their old text"] += 1
        elif not doc or doc[0]["sha256"] != rows[0]["file_sha"] or any(now.get(r["page_no"]) not in (r["new"], r["prior"], r["old"]) for r in rows):
            counts["papers changed since: left alone"] += 1
        elif _quoted(db, doc_id):
            counts["papers of which a quote is kept: left alone"] += 1
        else:
            yield doc_id, rows[0]["file_sha"], {r["page_no"]: (now[r["page_no"]], r["old"]) for r in rows if now[r["page_no"]] != r["old"]}


def _one_paper(work: sqlite3.Connection, doc_id: str, sha: str, pages: dict[int, tuple[str, str]], back: bool) -> None:
    from app.db import connect

    if not back:
        with work:  # safe before the first page is replaced; the first old text of a page is never written over
            work.executemany("INSERT INTO pages VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET old = CASE WHEN excluded.old IN (new, prior) THEN old ELSE excluded.old END, "
                             "prior = excluded.prior, new = excluded.new, file_sha = excluded.file_sha", [(doc_id, n, sha, was, was, now) for n, (was, now) in pages.items()])  # fmt: skip
    conn = connect()
    with conn:
        conn.executemany("UPDATE pages SET text = ?, char_count = ? WHERE document_id = ? AND page_no = ? AND text = ?",
                         [(now, len(now.strip()), doc_id, n, was) for n, (was, now) in pages.items()])  # fmt: skip


def bring(db: Path, work: sqlite3.Connection, back: bool, write: bool) -> dict:
    from app import db as store
    from app import live_guard
    from app.config import settings

    settings.db_path, settings.data_dir = db, db.parent
    if write:
        settings.sqlite_synchronous = "FULL"
        if live_guard.is_live_shaped(db):
            print(f"rollback point: {live_guard.prepare_live_write(db, reason='reread_word: Word papers with their boxes and signs').backup_path}", file=sys.stderr)
        store.reset_connection()
        store.init_db(db)
    counts: Counter[str] = Counter()
    for doc_id, sha, pages in _held(db, work, counts) if back else _changes(db, counts):
        if write:
            _one_paper(work, doc_id, sha, pages, back)
        counts["papers"] += 1
        counts["pages"] += len(pages)
    return {("put back" if back else "brought in") if write else "would change": dict(counts)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=("apply", "undo"))
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--write", action="store_true", help="for real; the server must be stopped")
    args = ap.parse_args(argv)
    if not args.db.is_file():
        ap.error("--db must name an existing database")
    if REPO in args.out.resolve().parents:
        ap.error("--out holds document text: put it outside the repository")
    if not args.out.exists():
        args.out.touch(mode=0o600)
    with contextlib.closing(sqlite3.connect(args.out)) as work:
        work.row_factory = sqlite3.Row
        work.executescript(SCHEMA)
        print(json.dumps(bring(args.db.resolve(), work, back=args.step == "undo", write=args.write), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

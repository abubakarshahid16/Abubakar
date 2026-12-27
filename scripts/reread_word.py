"""Read the held Word papers again with the present reader, and bring in only what adds signs and takes nothing away.

WHY (28 Dec 2026). The Word reader did not see ticked boxes, signs of a symbol font, crossed-out words, powers, or rows inside a fill-in field
(`app.docx_signs`). It does now, for a paper that comes in from now on; the app never reads a held paper again by itself. Counted on the
backup of 27 Dec: 64 of 88 held Word papers change, 63 of them query forms whose 35 to 44 tick boxes nobody saw.

    python scripts/reread_word.py apply --db DB --out WORK.sqlite [--write]
    python scripts/reread_word.py undo  --db DB --out WORK.sqlite [--write]

Without --write it only counts, and the server may run. With --write the server must be STOPPED; a live database is cleared by
`live_guard` first (backup and restore drill). No AI, no network.

NOTHING THAT WAS READ IS LOST. A page is brought in only when every letter and number of the stored text still stands in the new one, in
the same order, and the paper keeps its pages; every other paper is counted and left alone, and so is one a person or a review relies on.
The old text is kept in WORK. The paper is cut into passages again and left at `indexing_keyword`: the server's worker rebuilds the word
index and the vectors when it starts. UNDO puts the old text back the same way. A run cut short goes on where it was.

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
SCHEMA = """CREATE TABLE IF NOT EXISTS pages (document_id TEXT NOT NULL, page_no INTEGER NOT NULL, file_sha TEXT NOT NULL, old TEXT NOT NULL,
new TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY (document_id, page_no));"""
#: The state of a paper's pages in WORK: being changed (or a run was cut short there), brought in, put back.
STARTED, IN, BACK = "started", "in", "back"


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


def _relied_on(db: Path, doc_id: str) -> bool:
    return bool(_look(db, "SELECT 1 FROM standard_requirements r WHERE r.chunk_id IN (SELECT id FROM chunks WHERE document_id = ?) AND "
                          "(r.confirmed_by IS NOT NULL OR EXISTS (SELECT 1 FROM review_findings f WHERE f.requirement_id = r.id)) LIMIT 1", (doc_id,)))  # fmt: skip


def _changes(db: Path, work: sqlite3.Connection, counts: Counter):
    """(paper, file, [(page, old, new)]) of each paper whose new reading only adds."""
    from app import extract, stored_paths

    for doc in _look(db, "SELECT id, stored_path, sha256, status FROM documents WHERE lower(filename) LIKE '%.docx' ORDER BY id"):
        cut_short = work.execute("SELECT page_no, old, new FROM pages WHERE document_id = ? AND state = ?", (doc["id"], STARTED)).fetchall()
        if cut_short:
            yield doc["id"], doc["sha256"], [tuple(r) for r in cut_short]
            continue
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
        old = {int(r["page_no"]): str(r["text"] or "") for r in _look(db, "SELECT page_no, text FROM pages WHERE document_id = ?", (doc["id"],))}
        if old == new:
            counts["papers that read the same"] += 1
        elif old.keys() != new.keys() or not all(adds_only(old[n], new[n]) for n in old):
            counts["papers whose new reading takes something away: left alone"] += 1
        elif _relied_on(db, doc["id"]):
            counts["papers whose requirements a person or a review relies on: left alone"] += 1
        else:
            yield doc["id"], doc["sha256"], [(n, old[n], new[n]) for n in sorted(old) if old[n] != new[n]]


def _held(db: Path, work: sqlite3.Connection, counts: Counter):
    """(paper, file, [(page, the text that stands, the old one)]) of each paper that was brought in and has not changed since."""
    papers: dict[str, list[sqlite3.Row]] = {}
    for r in work.execute("SELECT * FROM pages WHERE state IN (?, ?) ORDER BY document_id, page_no", (IN, STARTED)):
        papers.setdefault(r["document_id"], []).append(r)
    for doc_id, rows in papers.items():
        doc = _look(db, "SELECT sha256 FROM documents WHERE id = ?", (doc_id,))
        now = {int(r["page_no"]): str(r["text"] or "") for r in _look(db, "SELECT page_no, text FROM pages WHERE document_id = ?", (doc_id,))}
        if not doc or doc[0]["sha256"] != rows[0]["file_sha"] or any(now.get(r["page_no"]) not in (r["new"], r["old"]) for r in rows):
            counts["papers changed since: left alone"] += 1
            continue
        yield doc_id, doc[0]["sha256"], [(r["page_no"], r["old"], r["new"]) for r in rows]


def _one_paper(work: sqlite3.Connection, doc_id: str, sha: str, pages: list[tuple[int, str, str]], back: bool) -> bool:
    from app import chunker
    from app.db import connect

    def put(which: int) -> None:
        conn = connect()
        with conn:
            conn.executemany("UPDATE pages SET text = ?, char_count = ? WHERE document_id = ? AND page_no = ?", [(p[which], len(p[which].strip()), doc_id, p[0]) for p in pages])

    def mark(state: str) -> None:
        with work:
            work.executemany("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?)", [(doc_id, n, sha, old, new, state) for n, old, new in pages])

    wanted, before = (1, 2) if back else (2, 1)
    mark(STARTED)  # the old text is safe before the first page is replaced
    put(wanted)
    try:
        chunker.chunk_document(doc_id, force=True)
    except Exception as exc:  # noqa: BLE001 - one paper never leaves the rest undone; its text goes back
        put(before)
        mark(IN if back else BACK)
        print(f"one paper could not be cut again: {type(exc).__name__}", file=sys.stderr)
        return False
    mark(BACK if back else IN)
    return True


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
    for doc_id, sha, pages in (_held if back else _changes)(db, work, counts):
        if write and not _one_paper(work, doc_id, sha, pages, back):
            counts["papers that could not be cut again: old text stays"] += 1
            continue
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

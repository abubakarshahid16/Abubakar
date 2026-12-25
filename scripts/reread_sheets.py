"""Read the recognised drawing sheets again with the present reader, beside the running app, and bring in only what is better.

WHY (25 Dec 2026). The app never recognises a page twice, so a repair of the sheet reader (`app.sheet_ocr`) reaches no page that was read
before it. On a plan 9 of 32 lines of notes had lost their beginning or stood in pieces; about 830 sheets were read the same way.

    python scripts/reread_sheets.py read   --db LIVE --out WORK.sqlite [--hours 8] [--limit N]
    python scripts/reread_sheets.py report --out WORK.sqlite
    python scripts/reread_sheets.py apply  --db DB --out WORK.sqlite [--write]
    python scripts/reread_sheets.py undo   --db DB --out WORK.sqlite [--write]

READ writes nothing into the database: it opens it read only, for a moment for each paper, so the server may run. One page at a time in a
process of its own. Run it under `nice -n 19`. It can be stopped at any time and goes on where it was. Local only, no AI.

NOTHING THAT WAS READ IS LOST. The new text of a page is the new reading, then every line of the old text that holds a word or number the
new one does not have. A page whose new reading adds nothing keeps its row as it is, and so does one the reader failed on.

APPLY needs the server STOPPED. Without --write it only counts. A live database is cleared by `live_guard` first (backup and restore
drill). A page is brought in only when its file and its stored text are still the ones that were read; the old row is kept in WORK. The
paper is then cut into passages again and left at `indexing_keyword`: the server's worker rebuilds the word index and the vectors when it
starts. UNDO puts the old rows back the same way.

WORK holds document text: it stays on this machine. The output holds counts and times only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

#: How many pages one recognition process reads before a fresh one takes over (its memory goes back then).
PAGES_A_PROCESS = 40
#: A word or number worth keeping has this many letters and digits.
LEAST = 3
_WORD = re.compile(r"[^\W_][\w./\"'-]*[^\W_]|[^\W_]")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sheets (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, file_sha TEXT NOT NULL, old_hash TEXT NOT NULL,
    state TEXT NOT NULL,            -- no_sheet | same | failed | better
    row TEXT, tables_json TEXT,     -- the new row of a better page
    words INTEGER, kept_lines INTEGER, seconds REAL,
    before TEXT, applied TEXT,      -- the row that was replaced, and when; NULL when it is not brought in
    PRIMARY KEY (document_id, page_no)
);"""
#: The columns of `page_ocr` a new reading replaces, in the order of `ocr.recognise_batch`'s row.
COLUMNS = ("text", "mean_conf", "min_conf", "box_count", "low_conf_boxes", "seconds", "alphabet_violations", "alphabet_sample")
WRITTEN = (*COLUMNS, "char_count", "model", "tables_json", "recognised_at")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(text) if sum(c.isalnum() for c in w) >= LEAST}


def with_what_is_missing(new: str, old: str) -> tuple[str, int]:
    """(the new text and, under it, the old lines that hold something the new one lacks; how many). A plain word that is now part of a
    longer one was a cut piece. A number or tag never counts as that: P-12 may be another pump than P-1234."""
    has = words(new)
    longer = " ".join(w for w in has if not any(c.isdigit() for c in w))
    kept = []
    for line in dict.fromkeys(old.split("\n")):
        lacks = words(line) - has
        if any(any(c.isdigit() for c in w) or w not in longer for w in lacks):
            kept.append(line)
    return "\n".join([new, *kept]), len(kept)


def judged(new: str, old: str) -> tuple[str, str, int, int]:
    """(better or same, text, words gained, old lines kept)."""
    if not new.strip():
        return "same", old, 0, 0
    text, kept = with_what_is_missing(new, old)
    gained = len(words(new) - words(old))
    return ("better" if gained else "same"), text, gained, kept


def _open_work(path: Path) -> sqlite3.Connection:
    if not path.exists():
        path.touch(mode=0o600)
    work = sqlite3.connect(path)
    work.row_factory = sqlite3.Row
    work.executescript(SCHEMA)
    return work


def _look(db: Path, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    """Read only, closed at once: a reader that stays open keeps the live database's side file growing."""
    with contextlib.closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, args).fetchall()


def _sheets_among(stored_path: str, pages: list[int]) -> set[int]:
    from app import pdf_guard, sheet_ocr, stored_paths

    with pdf_guard.open_pdf(stored_paths.local(stored_path)) as doc:
        return {n for n in pages if n <= doc.page_count and sheet_ocr.is_drawn_sheet(doc.load_page(n - 1))}


def read(db: Path, work: sqlite3.Connection, hours: float, limit: int | None) -> dict:
    from app import ocr, stored_paths
    from app.config import settings

    settings.data_dir = db.parent
    model, end, done, trouble = ocr.model_signature(), time.monotonic() + hours * 3600, 0, 0
    papers = _look(db, "SELECT DISTINCT d.id, d.sha256, d.stored_path FROM documents d JOIN page_ocr o ON o.document_id = d.id "
                       "WHERE d.status = 'ready' AND o.error IS NULL AND o.char_count > 0 AND o.model != ? ORDER BY d.page_count, d.id", (model,))  # fmt: skip
    pool, used = None, 0

    def stopped() -> bool:
        return time.monotonic() >= end or (limit is not None and done >= limit)

    def keep(paper, page: int, old: str, state: str, **more) -> None:
        row = {"document_id": paper["id"], "page_no": page, "file_sha": paper["sha256"], "old_hash": _hash(old), "state": state, **more}
        with work:
            work.execute(f"INSERT OR REPLACE INTO sheets ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    try:
        for paper in papers:
            if stopped():
                break
            seen = {r["page_no"]: (r["file_sha"], r["old_hash"]) for r in work.execute("SELECT page_no, file_sha, old_hash FROM sheets WHERE document_id = ?", (paper["id"],))}
            old = {r["page_no"]: r["text"] for r in _look(db, "SELECT page_no, text FROM page_ocr WHERE document_id = ? AND error IS NULL AND char_count > 0 AND model != ?", (paper["id"], model))}
            todo = [n for n, text in sorted(old.items()) if seen.get(n) != (paper["sha256"], _hash(text))]
            if not todo:
                continue
            try:
                sheets = _sheets_among(paper["stored_path"], todo)
            except Exception as exc:  # noqa: BLE001 - one unreadable file never ends the night's work; it is tried again next time
                trouble += 1
                print(f"one paper could not be opened: {type(exc).__name__}", file=sys.stderr)
                continue
            for n in todo:
                if n not in sheets:
                    keep(paper, n, old[n], "no_sheet")
            for n in sorted(sheets):
                if stopped():
                    break
                if pool is None:
                    pool, used = stored_paths.recognition_pool(1), 0
                try:
                    [row] = pool.submit(ocr.recognise_batch, paper["stored_path"], paper["sha256"], [n]).result()
                except Exception as exc:  # noqa: BLE001 - the worker died on this page: said, and the next page gets a fresh one
                    row = (n, "", None, None, 0, 0, 0.0, 0, "", f"worker: {type(exc).__name__}")
                    used = PAGES_A_PROCESS
                done, used = done + 1, used + 1
                if row[9] is not None:
                    keep(paper, n, old[n], "failed", seconds=row[6])
                else:
                    state, text, gained, kept = judged(row[1], old[n])
                    new = {**dict(zip(COLUMNS, row[1:9], strict=True)), "text": text, "char_count": len(text.strip()), "model": model}
                    more = {"row": json.dumps(new), "tables_json": row[10] if len(row) > 10 else None} if state == "better" else {}
                    keep(paper, n, old[n], state, words=gained, kept_lines=kept, seconds=row[6], **more)
                if used >= PAGES_A_PROCESS:
                    pool.shutdown()
                    pool = None
                if done % 25 == 0:
                    print(f"{done} sheets read", file=sys.stderr, flush=True)
    finally:
        if pool is not None:
            pool.shutdown()
    return {"read_now": done, "papers_not_opened": trouble, "finished": not stopped(), **report(work)}


def report(work: sqlite3.Connection) -> dict:
    states = dict(work.execute("SELECT state, COUNT(*) FROM sheets GROUP BY state").fetchall())
    sums = work.execute("SELECT COUNT(DISTINCT document_id), COALESCE(SUM(words), 0), COALESCE(SUM(kept_lines), 0), COUNT(applied) FROM sheets WHERE state = 'better'").fetchone()
    seconds = work.execute("SELECT COALESCE(SUM(seconds), 0) FROM sheets").fetchone()[0]
    return {"pages": states, "better_in_papers": sums[0], "words_gained": sums[1], "old_lines_kept": sums[2], "brought_in": sums[3], "reading_seconds": round(seconds)}


def _bring(db: Path, work: sqlite3.Connection, back: bool, write: bool) -> dict:
    """The better rows into the database (`back`: the old rows again), paper by paper: rows and passages of one paper, or neither."""
    from app import live_guard
    from app.config import settings

    wanted = work.execute(f"SELECT * FROM sheets WHERE state = 'better' AND applied IS {'NOT NULL' if back else 'NULL'} ORDER BY document_id, page_no").fetchall()
    papers: dict[str, list[sqlite3.Row]] = {}
    for r in wanted:
        papers.setdefault(r["document_id"], []).append(r)
    counts: Counter[str] = Counter()
    if write:
        settings.db_path, settings.data_dir = db, db.parent
        if live_guard.is_live_shaped(db):
            print(f"rollback point: {live_guard.prepare_live_write(db, reason='reread_sheets: better readings of drawing sheets').backup_path}", file=sys.stderr)
        from app import db as store

        store.reset_connection()
        store.init_db(db)
    started = time.monotonic()
    for doc_id, rows in papers.items():
        doc = _look(db, "SELECT sha256, status FROM documents WHERE id = ?", (doc_id,))
        if not doc or doc[0]["status"] != "ready":
            counts["pages of papers that are gone or not ready"] += len(rows)
            continue
        ready = []
        for r in rows:
            held = _look(db, "SELECT * FROM page_ocr WHERE document_id = ? AND page_no = ?", (doc_id, r["page_no"]))
            expected = _hash(json.loads(r["row"])["text"]) if back else r["old_hash"]
            if not held or doc[0]["sha256"] != r["file_sha"] or _hash(held[0]["text"]) != expected:
                counts["pages changed since: left alone"] += 1
                continue
            ready.append((r["page_no"], json.loads(r["before"]) if back else {**json.loads(r["row"]), "tables_json": r["tables_json"], "recognised_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}, {k: held[0][k] for k in WRITTEN}))
        if not ready:
            continue
        if write and not _one_paper(work, doc_id, ready, back):
            counts["pages of papers that could not be cut again: old text stays"] += len(ready)
            continue
        counts["pages"] += len(ready)
        counts["papers"] += 1
    return {("put back" if back else "brought in") if write else "would change": dict(counts), "seconds": round(time.monotonic() - started, 1)}


def _one_paper(work: sqlite3.Connection, doc_id: str, ready: list[tuple[int, dict, dict]], back: bool) -> bool:
    from app import chunker
    from app.db import connect

    def put(rows: list[tuple[int, dict]]) -> None:
        conn = connect()
        with conn:
            conn.executemany(f"UPDATE page_ocr SET {', '.join(f'{k} = ?' for k in WRITTEN)} WHERE document_id = ? AND page_no = ?", [(*(row[k] for k in WRITTEN), doc_id, n) for n, row in rows])

    if not back:
        with work:  # the old rows are safe before the first one is replaced
            work.executemany("UPDATE sheets SET before = ? WHERE document_id = ? AND page_no = ?", [(json.dumps(held), doc_id, n) for n, _row, held in ready])
    put([(n, row) for n, row, _held in ready])
    try:
        chunker.chunk_document(doc_id, force=True)
    except Exception as exc:  # noqa: BLE001 - one paper never leaves the rest undone; its old rows go back
        put([(n, held) for n, _row, held in ready])
        print(f"one paper could not be cut again: {type(exc).__name__}", file=sys.stderr)
        return False
    with work:
        work.executemany("UPDATE sheets SET applied = ? WHERE document_id = ? AND page_no = ?", [(None if back else time.strftime("%Y-%m-%d %H:%M"), doc_id, n) for n, _row, _held in ready])
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=("read", "report", "apply", "undo"))
    ap.add_argument("--db", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--write", action="store_true", help="apply or undo for real; the server must be stopped")
    args = ap.parse_args(argv)
    if args.step != "report" and not (args.db and args.db.is_file()):
        ap.error("--db must name an existing database")
    if args.step != "read" and not args.out.is_file():
        ap.error("--out names no file of an earlier reading")
    if REPO in args.out.resolve().parents:
        ap.error("--out holds document text: put it outside the repository")
    with contextlib.closing(_open_work(args.out)) as work:
        if args.step == "read":
            said = read(args.db.resolve(), work, args.hours, args.limit)
        elif args.step == "report":
            said = report(work)
        else:
            said = _bring(args.db.resolve(), work, back=args.step == "undo", write=args.write)
    print(json.dumps(said, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

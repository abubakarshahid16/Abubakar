"""Read the recognised drawing sheets again with the present reader, beside the running app, and bring in only what is better.

WHY (25 Dec 2026). The app never recognises a page twice, so a repair of the sheet reader (`app.sheet_ocr`) reaches no page that was read
before it. On a plan 9 of 32 lines of notes had lost their beginning or stood in pieces; about 830 sheets were read the same way.

    python scripts/reread_sheets.py read   --db LIVE --out WORK.sqlite [--hours 8] [--limit N] [--part 1/16]
    python scripts/reread_sheets.py report --out WORK.sqlite
    python scripts/reread_sheets.py apply  --db DB --out WORK.sqlite [--write]
    python scripts/reread_sheets.py undo   --db DB --out WORK.sqlite [--write]

READ writes nothing into the database: it opens it read only, for a moment for each paper, so the server may run. One page at a time in a
process of its own. Run it under `nice -n 19`. It can be stopped at any time and goes on where it was. Local only, no AI.

ON A SECOND MACHINE, from a checked copy of the data folder, with this repository at the commit the live reader has, the same packages and
the same files of the reader (OCR_MODEL_DIR says where, when they are not in the clone): start one `read` for each part of `--part 1/16` to `16/16`, all with the same --out (one core and about 1 GB
each). When the last one has ended, bring the one --out file back: APPLY leaves every page alone whose file or stored text is another one.

NOTHING THAT WAS READ IS LOST. The new text of a page is the new reading, then every line of the old text that does not stand whole in one
line of the new one. Such a line begins with "[other reading]": where the two differ, nobody knows which is right without the drawing.
Only a line that is spelled a little differently, every number and tag in it the same, is let go. A page whose new reading adds nothing
keeps its row as it is, and so does one the reader failed on.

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
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

#: How many pages one recognition process reads before a fresh one takes over (its memory goes back then).
PAGES_A_PROCESS = 40
#: One page longer than this (seconds) hangs: its process is ended and the page counts as failed. The largest sheets take about two minutes.
ONE_PAGE = 900
#: So many failures one after the other are no bad pages: the reader itself is not working.
FAILURES_IN_A_ROW = 10
#: Papers whose passages may be cut again: the server has read them, whether or not it has finished their vectors.
HELD_STATES = ("ready", "indexing_keyword", "partially_searchable")
#: Before every old line that is kept: neither it nor the new line like it is proven.
OTHER = "[other reading] "
#: Two spellings of one long word, and how many letters that has: PDSH and PDAH are two switches.
ALIKE, LONG_WORD = 0.8, 6
#: `applied` while a paper is being changed: found again, the change was cut short, and the old rows go back first.
STARTED = "started"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sheets (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, file_sha TEXT NOT NULL, old_hash TEXT NOT NULL,
    model TEXT NOT NULL,            -- the reader of the new text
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


def words(text: str) -> list[str]:
    """The words, tags, numbers and signs of a line or page as they stand (-200, .5, <5 and \u00b1 are not 200, 5, >5 and nothing); only the
    stop or comma after a word is left out."""
    return [w.rstrip(".,;:") or w for w in text.casefold().split()]


def _stands_in(line: list[str], page: str) -> bool:
    """All words of the old line stand side by side in one line of the new page. The first may be the end of a longer word there and the
    last one the beginning (BEG of BEGINS: the old reading cut it), never a number, a tag, a "not" or a line of one word."""

    def cut(word: str) -> bool:
        return len(line) > 1 and len(word) >= 3 and word.isalpha() and word != "not"

    said, at = " ".join(line), -1
    while (at := page.find(said, at + 1)) >= 0:
        before, after = page[at - 1], page[at + len(said)]
        if (before.isspace() or (before.isalpha() and cut(line[0]))) and (after.isspace() or (after.isalpha() and cut(line[-1]))):
            return True
    return False


def _spelled_otherwise(line: list[str], new_lines: dict[tuple[str, ...], list[list[str]]]) -> bool:
    """A new line says the same with a letter or two read differently in its longer words. Every word with a digit, every short word and
    every "not" is the same, and the ends of every word: P-101A is another pump than P-101B, UNIT B another unit even when it is read UNITB."""

    def fixed(word: str) -> bool:
        return len(word) < LONG_WORD or not word.isalpha()

    for other in new_lines.get(tuple(w for w in line if fixed(w)), []):
        if len(other) == len(line) and all(a == b or (not fixed(a) and not fixed(b) and a[0] == b[0] and a[-1] == b[-1] and abs(len(a) - len(b)) <= 1
                                                      and SequenceMatcher(None, a, b, autojunk=False).ratio() >= ALIKE) for a, b in zip(line, other, strict=True)):  # fmt: skip
            return True
    return False


def _unspaced(line: str) -> str:
    """Without the spaces beside a letter, which the reader leaves out or puts in. One between numbers says something: 1 1/2 is not 11/2."""
    return re.sub(r"(?<=[^\W\d_])\s+|\s+(?=[^\W\d_])", "", line.casefold().strip())


def with_what_is_missing(new: str, old: str) -> tuple[str, int]:
    """(the new text and, under it, every old line that does not stand whole in one new line; how many)."""
    said = [words(line) for line in new.split("\n")]
    page = "\n" + "\n".join(" ".join(line) for line in said) + "\n"
    alike: dict[tuple[str, ...], list[list[str]]] = {}
    for line in said:
        alike.setdefault(tuple(w for w in line if len(w) < LONG_WORD or not w.isalpha()), []).append(line)
    unspaced = {_unspaced(line) for line in new.split("\n")}
    kept = [
        line
        for line in dict.fromkeys(one.removeprefix(OTHER) for one in old.split("\n"))
        if any(c.isalnum() for c in line) and _unspaced(line) not in unspaced and not _stands_in(words(line), page) and not _spelled_otherwise(words(line), alike)
    ]
    return "\n".join([new, *(OTHER + line for line in kept)]), len(kept)


def judged(new: str, old: str) -> tuple[str, str, int, int]:
    """(better or same, text, words gained, old lines kept)."""
    if not new.strip():
        return "same", old, 0, 0
    text, kept = with_what_is_missing(new, old)
    gained = sum(sum(c.isalnum() for c in w) >= 3 or any(c.isdigit() for c in w) for w in set(words(new)) - set(words(old)))
    return ("better" if gained else "same"), text, gained, kept


def _open_work(path: Path) -> sqlite3.Connection:
    if not path.exists():
        path.touch(mode=0o600)
    work = sqlite3.connect(path, timeout=120)  # the parts write into one file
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


def _reader_is_here() -> None:
    from app.config import settings

    if not settings.ocr_sheets_in_parts:
        raise SystemExit("OCR_SHEETS_IN_PARTS is off: no sheet would be read in parts")
    for name in (settings.ocr_det_model, settings.ocr_rec_model, settings.ocr_cls_model, settings.ocr_sheet_rec_model):
        if not (settings.ocr_model_dir / name).is_file():
            raise SystemExit(f"a file of the reader is missing: {name}")


def _tell_helpers(db: Path) -> None:
    """The data folder is the one the database lies in, here and in the recognition processes: a fresh process reads its settings anew."""
    from app.config import settings

    settings.data_dir = db.parent
    os.environ["DATA_DIR"], os.environ["OCR_MODEL_DIR"] = str(db.parent), str(settings.ocr_model_dir.resolve())


def _files_are_here(papers: list[sqlite3.Row], folder: Path) -> None:
    from app import stored_paths

    missing = sum(not Path(stored_paths.local(p["stored_path"]) or "").is_file() for p in papers)
    if missing * 2 > len(papers):
        raise SystemExit(f"{missing} of {len(papers)} PDFs are not here: the copy of the data folder must hold them beside the database, in {folder}")


def _end(pool) -> None:
    """A process that hangs is ended; waiting for it would hang as well."""
    for process in list((getattr(pool, "_processes", None) or {}).values()):
        process.kill()
    pool.shutdown(wait=False)


def _mine(doc_id: str, page: int, part: tuple[int, int]) -> bool:
    """Every page belongs to one part, and the pages of one paper to many."""
    return int(hashlib.sha256(f"{doc_id} {page}".encode()).hexdigest(), 16) % part[1] == part[0] - 1


def read(db: Path, work: sqlite3.Connection, hours: float, limit: int | None, part: tuple[int, int] = (1, 1)) -> dict:
    from app import ocr, stored_paths

    _reader_is_here()
    _tell_helpers(db)
    model, end, done, trouble, failures = ocr.model_signature(), time.monotonic() + hours * 3600, 0, 0, 0
    papers = _look(db, "SELECT DISTINCT d.id, d.sha256, d.stored_path FROM documents d JOIN page_ocr o ON o.document_id = d.id "
                       "WHERE d.status = 'ready' AND o.error IS NULL AND o.char_count > 0 AND o.model != ? ORDER BY d.page_count, d.id", (model,))  # fmt: skip
    _files_are_here(papers, db.parent)
    # papers with pages that failed before come last: bad pages never keep the rest from being read
    bad = {r[0] for r in work.execute("SELECT DISTINCT document_id FROM sheets WHERE state = 'failed'")}
    papers.sort(key=lambda paper: paper["id"] in bad)
    pool, used = None, 0

    def stopped() -> bool:
        return time.monotonic() >= end or (limit is not None and done >= limit)

    def keep(paper, page: int, old: str, state: str, **more) -> None:
        row = {"document_id": paper["id"], "page_no": page, "file_sha": paper["sha256"], "old_hash": _hash(old), "model": model, "state": state, **more}
        with work:
            work.execute(f"INSERT OR REPLACE INTO sheets ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    try:
        for paper in papers:
            if stopped():
                break
            rows = work.execute("SELECT page_no, file_sha, old_hash, model, state, applied FROM sheets WHERE document_id = ?", (paper["id"],)).fetchall()
            seen = {r["page_no"]: (r["file_sha"], r["old_hash"], r["model"]) for r in rows if r["state"] != "failed"}
            brought = {r["page_no"] for r in rows if r["applied"]}  # their old text stands in WORK: never written over
            old = {r["page_no"]: r["text"] for r in _look(db, "SELECT page_no, text FROM page_ocr WHERE document_id = ? AND error IS NULL AND char_count > 0 AND model != ?", (paper["id"], model))}
            todo = [n for n, text in sorted(old.items()) if _mine(paper["id"], n, part) and n not in brought and seen.get(n) != (paper["sha256"], _hash(text), model)]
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
                    [row] = pool.submit(ocr.recognise_batch, paper["stored_path"], paper["sha256"], [n]).result(timeout=ONE_PAGE)
                except Exception as exc:  # noqa: BLE001 - the worker died on this page: said, and the next page gets a fresh one
                    row = (n, "", None, None, 0, 0, 0.0, 0, "", f"worker: {type(exc).__name__}")
                    _end(pool)
                    pool = None
                done, used = done + 1, used + 1
                failures = failures + 1 if row[9] is not None else 0
                if row[9] is not None:
                    keep(paper, n, old[n], "failed", seconds=row[6])
                else:
                    state, text, gained, kept = judged(row[1], old[n])
                    new = {**dict(zip(COLUMNS, row[1:9], strict=True)), "text": text, "char_count": len(text.strip()), "model": model}
                    more = {"row": json.dumps(new), "tables_json": row[10] if len(row) > 10 else None} if state == "better" else {}
                    keep(paper, n, old[n], state, words=gained, kept_lines=kept, seconds=row[6], **more)
                if failures >= FAILURES_IN_A_ROW:
                    raise SystemExit(f"{failures} pages failed one after the other: the reader is not working; they are read again next time")
                if pool is not None and used >= PAGES_A_PROCESS:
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
    sums = work.execute("SELECT COUNT(DISTINCT document_id), COALESCE(SUM(words), 0), COALESCE(SUM(kept_lines), 0), COALESCE(SUM(applied IS NOT NULL AND applied != 'started'), 0) FROM sheets WHERE state = 'better'").fetchone()
    seconds = work.execute("SELECT COALESCE(SUM(seconds), 0) FROM sheets").fetchone()[0]
    return {"pages": states, "better_in_papers": sums[0], "words_gained": sums[1], "old_lines_kept": sums[2], "brought_in": sums[3], "reading_seconds": round(seconds)}


def _bring(db: Path, work: sqlite3.Connection, back: bool, write: bool) -> dict:
    """The better rows into the database (`back`: the old rows again), paper by paper: rows and passages of one paper, or neither."""
    from app import live_guard
    from app.config import settings

    counts: Counter[str] = Counter()
    if write:
        settings.db_path, settings.data_dir = db, db.parent
        settings.sqlite_synchronous = "FULL"  # a power cut never takes back what WORK already calls done
        if live_guard.is_live_shaped(db):
            print(f"rollback point: {live_guard.prepare_live_write(db, reason='reread_sheets: better readings of drawing sheets').backup_path}", file=sys.stderr)
        from app import db as store

        store.reset_connection()
        store.init_db(db)
    started = time.monotonic()
    halves = work.execute("SELECT * FROM sheets WHERE applied = ? ORDER BY document_id, page_no", (STARTED,)).fetchall()
    if halves and write:
        for doc_id, rows in _by_paper(halves).items():
            counts["papers of a run that was cut short: old text put back first" if _settled(db, work, doc_id, rows) else "papers of a run that was cut short: NOT put back"] += 1
    elif halves:
        counts["papers of a run that was cut short"] = len(_by_paper(halves))
    papers = _by_paper(work.execute(f"SELECT * FROM sheets WHERE state = 'better' AND {'applied IS NOT NULL AND applied != ?' if back else 'applied IS NULL AND ? != 0'} ORDER BY document_id, page_no", (STARTED,)).fetchall())
    for doc_id, rows in papers.items():
        doc = _look(db, "SELECT sha256, status FROM documents WHERE id = ?", (doc_id,))
        if not doc or doc[0]["status"] not in HELD_STATES:
            counts["pages of papers that are gone or not ready"] += len(rows)
            continue
        if not back and _relied_on(db, doc_id):
            counts["pages of papers whose requirements a person or a review relies on: left alone"] += len(rows)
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


def _by_paper(rows: list[sqlite3.Row]) -> dict[str, list[sqlite3.Row]]:
    papers: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        papers.setdefault(r["document_id"], []).append(r)
    return papers


def _relied_on(db: Path, doc_id: str) -> bool:
    """Cutting a paper again replaces its passages, and the way back would not bring back what hangs on them."""
    return bool(_look(db, "SELECT 1 FROM standard_requirements r WHERE r.chunk_id IN (SELECT id FROM chunks WHERE document_id = ?) AND "
                          "(r.confirmed_by IS NOT NULL OR EXISTS (SELECT 1 FROM review_findings f WHERE f.requirement_id = r.id)) LIMIT 1", (doc_id,)))  # fmt: skip


def _settled(db: Path, work: sqlite3.Connection, doc_id: str, rows: list[sqlite3.Row]) -> bool:
    """A paper whose change was cut short holds the new rows, the old ones or old passages: its old rows go back, and it is cut again."""
    doc = _look(db, "SELECT status FROM documents WHERE id = ?", (doc_id,))
    if doc and doc[0]["status"] in ("stopped", "split_into_parts"):
        return False  # a person set it aside since: its marks stay
    ready = []
    for r in rows:
        held = _look(db, "SELECT * FROM page_ocr WHERE document_id = ? AND page_no = ?", (doc_id, r["page_no"]))
        if held and _hash(held[0]["text"]) in (r["old_hash"], _hash(json.loads(r["row"])["text"])):
            ready.append((r["page_no"], json.loads(r["before"]), {k: held[0][k] for k in WRITTEN}))
    if ready and not _one_paper(work, doc_id, ready, back=True):
        return False
    with work:
        work.execute("UPDATE sheets SET applied = NULL WHERE document_id = ? AND applied = ?", (doc_id, STARTED))
    return True


def _one_paper(work: sqlite3.Connection, doc_id: str, ready: list[tuple[int, dict, dict]], back: bool) -> bool:
    from app import chunker
    from app.db import connect

    def put(rows: list[tuple[int, dict]]) -> None:
        conn = connect()
        with conn:
            conn.executemany(f"UPDATE page_ocr SET {', '.join(f'{k} = ?' for k in WRITTEN)} WHERE document_id = ? AND page_no = ?", [(*(row[k] for k in WRITTEN), doc_id, n) for n, row in rows])

    was = {n: work.execute("SELECT applied FROM sheets WHERE document_id = ? AND page_no = ?", (doc_id, n)).fetchone()[0] for n, _row, _held in ready}
    with work:  # the old rows are safe, and the change is marked, before the first one is replaced
        if not back:
            work.executemany("UPDATE sheets SET before = ? WHERE document_id = ? AND page_no = ?", [(json.dumps(held), doc_id, n) for n, _row, held in ready])
        work.executemany("UPDATE sheets SET applied = ? WHERE document_id = ? AND page_no = ?", [(STARTED, doc_id, n) for n in was])
    put([(n, row) for n, row, _held in ready])
    try:
        chunker.chunk_document(doc_id, force=True)
    except Exception as exc:  # noqa: BLE001 - one paper never leaves the rest undone; its old rows go back
        put([(n, held) for n, _row, held in ready])
        with work:
            work.executemany("UPDATE sheets SET applied = ? WHERE document_id = ? AND page_no = ?", [(before, doc_id, n) for n, before in was.items()])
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
    ap.add_argument("--part", default="1/1", help="read only this part of the pages: 3/16")
    ap.add_argument("--write", action="store_true", help="apply or undo for real; the server must be stopped")
    args = ap.parse_args(argv)
    part = re.fullmatch(r"(\d+)/(\d+)", args.part)
    if not part or not 1 <= int(part[1]) <= int(part[2]):
        ap.error("--part is a number of a number: 3/16")
    if args.step != "report" and not (args.db and args.db.is_file()):
        ap.error("--db must name an existing database")
    if args.step != "read" and not args.out.is_file():
        ap.error("--out names no file of an earlier reading")
    if REPO in args.out.resolve().parents:
        ap.error("--out holds document text: put it outside the repository")
    with contextlib.closing(_open_work(args.out)) as work:
        if args.step == "read":
            said = read(args.db.resolve(), work, args.hours, args.limit, (int(part[1]), int(part[2])))
        elif args.step == "report":
            said = report(work)
        else:
            said = _bring(args.db.resolve(), work, back=args.step == "undo", write=args.write)
    print(json.dumps(said, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

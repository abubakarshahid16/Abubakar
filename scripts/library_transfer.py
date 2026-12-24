#!/usr/bin/env python3
"""Move papers that were read in a SEPARATE COPY of the library into the library (24 Dec 2026).

Thousands of papers are read in a copy, so that nobody's search changes while they are read. This brings them in, all at once:

  1. `--mark COPY`   once, right after the copy is made: writes down which papers it began with (`copy-base.json`).
  2. the papers are read in the copy.
  3. `--from COPY`   only says what would move. With `--write`: the files first, then every row in ONE transaction. Either all of the
                     papers are in the library, searchable, or nothing has changed.

The rules it keeps:
  * Only papers ADDED in the copy move, only when their reading is finished, and only when the library does not hold the same file. A
    paper the library already has, or deleted since the copy was made, is never touched and never comes back.
  * It only adds: no row and no file of the library is changed or removed.
  * It refuses when a table of the copy holds rows of these papers that this file does not name (`MOVED`, `LEFT`): nothing is lost unsaid.
  * A live library is written only after `live_guard.prepare_live_write`: a verified backup and a restore drill. Stop the app first.

Every id of a paper comes from its file's own hash, so it is the same in both. Counters (`id INTEGER`) are given anew.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

BASE = "copy-base.json"
READY = ("ready", "ready_partial", "no_searchable_content")

#: The tables whose rows of a paper move, and the column that names the paper. `documents` goes first: the others point to it.
MOVED = {
    "documents": "id",
    "document_classification": "document_id",
    "document_role_access": "document_id",
    "document_kinds": "document_id",
    "document_field_history": "document_id",
    "pages": "document_id",
    "page_ocr": "document_id",
    "page_ledger": "document_id",
    "chunks": "document_id",
    "chunk_vectors": "document_id",
    "exclusions": "document_id",
    "document_parts": "document_id",
    "merged_pdf_plans": "document_id",
    "merged_pdf_parts": "parent_id",
    "drawing_tags": "document_id",
    "drawing_tag_reads": "document_id",
    "drawing_sheet_pages": "document_id",
    "pid_graph_reads": "document_id",
    "pid_graph_pages": "document_id",
    "pid_graph_nodes": "document_id",
    "pid_graph_links": "document_id",
    "jobs": "document_id",
    "stage_runs": "document_id",
    "watch_events": "document_id",
}
#: Tables whose rows are NOT copied, each with the reason.
LEFT = {
    "chunks_fts": "the keyword index is built here from the moved passages",
    "chunks_fts_labelled": "the same",
    "keyword_index_documents": "written with the keyword index",
    "keyword_index_rows": "the same",
    "vector_generation": "written by the library's own triggers when passages arrive",
    "paper_covers": "read again by the app from the stored words",
    "paper_refers": "the same",
    "paper_governs": "the same",
}


class Refused(RuntimeError):
    """Nothing was written."""


def _columns(conn, schema: str, table: str) -> dict[str, tuple[str, int]]:
    return {r[1]: (str(r[2]).upper(), r[5]) for r in conn.execute(f'PRAGMA {schema}.table_info("{table}")')}


def _tables(conn, schema: str) -> set[str]:
    return {r[0] for r in conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table'")}


def mark(copy_dir: Path) -> int:
    """Write down the papers the copy begins with. Refused when it was done before: the first list is the true one."""
    path = copy_dir / BASE
    if path.exists():
        raise Refused(f"{path.name} is there already")
    conn = sqlite3.connect(f"file:{copy_dir / 'rag_intelligence.sqlite'}?mode=ro", uri=True)
    try:
        ids = sorted(r[0] for r in conn.execute("SELECT id FROM documents"))
    finally:
        conn.close()
    path.write_text(json.dumps(ids), encoding="utf-8")
    return len(ids)


def plan(conn, copy_dir: Path) -> dict:
    """What would move. `conn` is the library; the copy is attached to it as `copy`, for reading only."""
    base = set(json.loads((copy_dir / BASE).read_text(encoding="utf-8")))
    held = {r[0] for r in conn.execute("SELECT id FROM main.documents")}
    hashes = {r[0] for r in conn.execute("SELECT sha256 FROM main.documents")}
    move, held_already, not_ready = [], 0, []
    for doc, sha, status in conn.execute("SELECT id, sha256, status FROM copy.documents ORDER BY uploaded_at, id"):
        if doc in base:
            continue
        if doc in held or sha in hashes:
            held_already += 1
        elif status not in READY:
            not_ready.append(doc)
        else:
            move.append(doc)
    return {"move": move, "held_already": held_already, "not_ready": not_ready}


def _check(conn, ids: list[str]) -> None:
    """Refuse when rows of these papers stand where this file does not look, or in a column the library does not have."""
    from app import document_refs

    named = {(t, c) for (t, c) in document_refs.REGISTRY if t not in LEFT and MOVED.get(t) != c}
    here, there = _tables(conn, "main"), _tables(conn, "copy")
    for table in sorted(there):
        cols = _columns(conn, "copy", table)
        if "document_id" in cols and table not in MOVED and table not in LEFT and not table.startswith("chunks_fts"):
            named.add((table, "document_id"))
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS moving (id TEXT PRIMARY KEY)")
    conn.execute("DELETE FROM moving")
    conn.executemany("INSERT INTO moving VALUES (?)", [(d,) for d in ids])
    conn.commit()  # the list only, in a table of this connection
    for table, column in sorted(named):
        if table not in there or column not in _columns(conn, "copy", table):
            continue
        if conn.execute(f'SELECT 1 FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) LIMIT 1').fetchone():
            raise Refused(f"{table}.{column} names a paper that would move, and nothing says what to do with it")
    for table, column in MOVED.items():
        if table not in there:
            continue
        lost = set(_columns(conn, "copy", table)) - (set(_columns(conn, "main", table)) if table in here else set())
        for name in sorted(lost):
            if conn.execute(f'SELECT 1 FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) AND "{name}" IS NOT NULL LIMIT 1').fetchone():
                raise Refused(f"the library has no column {table}.{name}: bring the app up to date first")


def _files(conn, ids: list[str], copy_dir: Path, data_dir: Path) -> list[Path]:
    """Copy the papers' files, each proven by its own hash. Returns the files newly written here."""
    new: list[Path] = []
    try:
        for doc in ids:
            stored, sha = conn.execute("SELECT stored_path, sha256 FROM copy.documents WHERE id = ?", (doc,)).fetchone()
            if os.path.isabs(stored) or ".." in Path(stored).parts:
                raise Refused(f"the file of {doc} does not stand in the copy's own folder")
            name = Path(stored)
            sources = [copy_dir / name]
            original = copy_dir / name.with_name(name.name.removesuffix(".pdf"))  # an image: its original beside its pages
            if original != sources[0] and original.exists():
                sources.append(original)
            if sha not in {hashlib.sha256(s.read_bytes()).hexdigest() for s in sources}:
                raise Refused(f"the file of {doc} is not the one that was read")
            for source in sources:
                target = data_dir / source.relative_to(copy_dir)
                if target.exists():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(f".{target.name}.part")
                shutil.copyfile(source, part)
                part.replace(target)
                new.append(target)
    except BaseException:
        for path in new:
            path.unlink(missing_ok=True)
        raise
    return new


def _rows(conn, table: str, column: str) -> int:
    here, there = _columns(conn, "main", table), _columns(conn, "copy", table)
    names = [n for n in there if n in here and not (here[n] == ("INTEGER", 1) and sum(k > 0 for _, k in here.values()) == 1)]  # a counter is given anew
    cols = ", ".join(f'"{n}"' for n in names)
    values = ", ".join("NULL" if table in ("documents", "jobs") and n in ("claimed_by", "claimed_at") else f'"{n}"' for n in names)
    done = conn.execute(f'INSERT INTO main."{table}" ({cols}) SELECT {values} FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) ORDER BY rowid')
    return done.rowcount


def move(conn, copy_dir: Path, data_dir: Path, ids: list[str]) -> dict:
    """The files, then all rows and the keyword index in one transaction. On any failure nothing stays."""
    from app import fts_index

    if not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise Refused("this connection does not check that rows point to something that exists")
    _check(conn, ids)
    there = _tables(conn, "copy")
    new = _files(conn, ids, copy_dir, data_dir)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            taken = conn.execute("SELECT COUNT(*) FROM main.documents WHERE id IN (SELECT id FROM moving) OR sha256 IN"
                                 " (SELECT sha256 FROM copy.documents WHERE id IN (SELECT id FROM moving))").fetchone()[0]  # fmt: skip
            if taken:
                raise Refused("a paper was added to the library meanwhile: look at the plan again")
            counts = {t: _rows(conn, t, c) for t, c in MOVED.items() if t in there}
            counts["keyword passages"] = sum(fts_index._index_rows(conn, d) for d in ids)
            for table, column in MOVED.items():
                want = conn.execute(f'SELECT COUNT(*) FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving)').fetchone()[0] if table in there else 0
                if counts.get(table, 0) != want:
                    raise Refused(f"{table}: {counts.get(table, 0)} rows came over, not {want}")
    except BaseException:
        for path in new:
            path.unlink(missing_ok=True)
        raise
    fts_index.reset_vocabulary_cache()
    return {"papers": len(ids), "files": len(new), **counts}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mark", type=Path, metavar="COPY", help="write down the papers a fresh copy begins with")
    ap.add_argument("--from", dest="source", type=Path, metavar="COPY", help="the copy's data folder")
    ap.add_argument("--write", action="store_true", help="move them; without it nothing is written")
    ap.add_argument("--only", type=Path, help="a file with the ids to move, one on each line")
    args = ap.parse_args(argv)
    try:
        if args.mark:
            print(f"the copy begins with {mark(args.mark.resolve())} papers")
            return 0
        if not args.source:
            ap.error("say --mark or --from")
        from app import db, fts_index, live_guard
        from app.config import settings

        source = args.source.resolve()
        data = Path(settings.data_dir).resolve()
        if source == data:
            raise Refused("the copy and the library are the same folder")
        if args.write:
            live_guard.clear_if_live("move papers read in a separate copy into the library")
            conn = db.connect()
        else:
            conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
        if not (source / "rag_intelligence.sqlite").is_file() or not (source / BASE).is_file():
            raise Refused("this folder is no marked copy of the library")
        conn.execute("ATTACH ? AS copy", (str(source / "rag_intelligence.sqlite"),))  # read only by this file's own statements
        try:
            todo = plan(conn, source)
            if args.only:
                wanted = set(args.only.read_text(encoding="utf-8").split())
                todo["move"] = [d for d in todo["move"] if d in wanted]
            print(f"to move: {len(todo['move'])}; the library has already: {todo['held_already']}; not finished: {len(todo['not_ready'])}")
            if not args.write or not todo["move"]:
                return 0
            fts_index.ensure_schema(conn)
            print(json.dumps(move(conn, source, data, todo["move"]), indent=1))
            return 0
        finally:
            conn.execute("DETACH copy")
    except (Refused, sqlite3.Error, OSError) as exc:
        print(f"REFUSED, nothing was written: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

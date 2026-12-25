#!/usr/bin/env python3
"""Move papers that were read in a SEPARATE COPY of the library into the library (24 Dec 2026).

Thousands of papers are read in a copy, so that nobody's search changes while they are read. This brings them in, all at once:

  1. `--mark COPY`   once, right after the copy is made: writes down which papers it began with (`copy-base.json`).
  2. the papers are read in the copy.
  3. `--from COPY`   only says what would move. With `--write`: the files first, then every row in ONE transaction. Either all of the
                     papers are in the library, searchable, or nothing has changed.

The rules it keeps:
  * Only papers ADDED in the copy move, only when their reading is finished, and only when the library does not hold the same file. A
    paper the library already has is not touched, and one it deleted never comes back. A paper nobody may read stays behind.
  * A merged PDF and the papers it was split into move together or not at all.
  * Every paper that does not move is counted, with the reason (`HELD_BACK`).
  * It only adds: no row and no file of the library is changed or removed.
  * A contract paper, a price or a letter starts closed to the teams, whatever the copy let them open (`admin_only_papers`), and it is
    closed before the papers become visible. The other papers keep the rights they had in the copy.
  * It refuses when a table of the copy holds rows of these papers that this file does not name (`MOVED`, `LEFT`): nothing is lost unsaid.
  * Files are copied first and proven by their hash. After a failure they stay: their name is their hash, no row names them, the next run
    uses them, and a paper that came in by itself meanwhile may already do so.
  * A live library is written only after `live_guard.prepare_live_write`: a verified backup and a restore drill. The app must be stopped.

Every id of a paper comes from its file's own hash, so it is the same in both. Counters (`id INTEGER`) are given anew.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

BASE = "copy-base.json"
READY = ("ready", "ready_partial", "no_searchable_content", "split_into_parts")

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
    "audit_events": "what the copy's reader did; the library gets one line of its own for the whole transfer",
}
#: Why a paper of the copy does not move.
HELD_BACK = {
    "in the library": "the library has it already",
    "deleted": "it was deleted in the library",
    "not finished": "its reading is not finished",
    "nobody": "nobody would be allowed to read it",
    "family": "it belongs to a merged PDF of which another part does not move",
    "not asked": "not on the list given with --only",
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


def _whole_families(conn, move: set[str], held: set[str]) -> set[str]:
    """`move` without the merged PDFs, and the papers split from them, that would come over in pieces."""
    if "merged_pdf_parts" not in _tables(conn, "copy"):
        return move
    links = conn.execute("SELECT parent_id, child_id, duplicate_of, revision_of FROM copy.merged_pdf_parts").fetchall()
    while True:
        out = set()
        for parent, child, *others in links:
            # a part must itself be moving: one the library already holds would become the arriving PDF's part, and take over its readers
            if parent in move and ((child and child not in move) or any(d and d not in move and d not in held for d in others)):
                out.add(parent)
            if child in move and parent not in move:
                out.add(child)
        if not out:
            return move
        move = move - out


def plan(conn, copy_dir: Path, only: set[str] | None = None) -> dict:
    """{"move": ids in order, "held_back": {reason of `HELD_BACK`: ids}}. `conn` is the library; the copy is attached to it as `copy`,
    for reading only. `only`: the ids asked for; one the copy does not have as a new paper is refused."""
    base = set(json.loads((copy_dir / BASE).read_text(encoding="utf-8")))
    held = {r[0] for r in conn.execute("SELECT id FROM main.documents")}
    hashes = {r[0] for r in conn.execute("SELECT sha256 FROM main.documents")}
    deleted = {r[0] for r in conn.execute("SELECT resource_id FROM main.audit_events WHERE action = 'document.deleted'")}
    readable = {r[0] for r in conn.execute("SELECT DISTINCT document_id FROM copy.document_role_access")}
    new = [r for r in conn.execute("SELECT id, sha256, status FROM copy.documents ORDER BY uploaded_at, id") if r[0] not in base]
    if only is not None and (unknown := only - {r[0] for r in new}):
        raise Refused(f"{len(unknown)} papers of the list are no new papers of the copy, for example {sorted(unknown)[0]}")
    why: dict[str, str] = {}
    for doc, sha, status in new:
        if doc in held or sha in hashes:
            why[doc] = "in the library"
        elif doc in deleted:
            why[doc] = "deleted"
        elif status not in READY:
            why[doc] = "not finished"
        elif doc not in readable:
            why[doc] = "nobody"
        elif only is not None and doc not in only:
            why[doc] = "not asked"
    free = {r[0] for r in new} - set(why)
    move = _whole_families(conn, free, held)
    why.update(dict.fromkeys(free - move, "family"))
    held_back: dict[str, list[str]] = {}
    for doc, reason in why.items():
        held_back.setdefault(reason, []).append(doc)
    return {"move": [r[0] for r in new if r[0] in move], "held_back": held_back}


def _check(conn, ids: list[str]) -> None:
    """Refuse when rows of these papers stand where this file does not look, or in a column the library does not have."""
    from app import document_refs

    named = {(t, c) for (t, c) in document_refs.REGISTRY if t not in LEFT and MOVED.get(t) != c}
    here, there = _tables(conn, "main"), _tables(conn, "copy")
    for table in there:  # whatever its column is called
        if table not in MOVED and table not in LEFT and not table.startswith(("chunks_fts", "sqlite_")):
            named |= {(table, column) for column in _columns(conn, "copy", table)}
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS moving (id TEXT PRIMARY KEY)")
    conn.execute("DELETE FROM moving")
    conn.executemany("INSERT INTO moving VALUES (?)", [(d,) for d in ids])
    conn.commit()  # the list only, in a table of this connection
    for table, column in sorted(named):
        if table not in there or column not in _columns(conn, "copy", table):
            continue
        if conn.execute(f'SELECT 1 FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) LIMIT 1').fetchone():
            raise Refused(f"{table}.{column} names a paper that would move, and nothing says what to do with it")
    for table, key in MOVED.items():  # "replaced by" and the like: no link may be lost, and none may point to nothing
        if table == "merged_pdf_parts":  # `_whole_families`
            continue
        for column in _columns(conn, "copy", table) if table in there else ():
            if column == key or not column.endswith(("_id", "_by", "_of", "_from")):
                continue
            lost = conn.execute(f'SELECT "{key}" FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) AND "{key}" NOT IN (SELECT id FROM moving) LIMIT 1').fetchone()
            if lost:
                raise Refused(f"{table}.{column} of {lost[0]}, which stays, names a paper that would move; that link would be lost")
            empty = conn.execute(f'SELECT "{key}" FROM copy."{table}" WHERE "{key}" IN (SELECT id FROM moving) AND "{column}" IN (SELECT id FROM copy.documents)'
                                 f' AND "{column}" NOT IN (SELECT id FROM moving) AND "{column}" NOT IN (SELECT id FROM main.documents) LIMIT 1').fetchone()  # fmt: skip
            if empty:
                raise Refused(f"{table}.{column} of {empty[0]}, which would move, names a paper that does not come with it")
    for table, column in MOVED.items():
        if table not in there:
            continue
        lost = set(_columns(conn, "copy", table)) - (set(_columns(conn, "main", table)) if table in here else set())
        for name in sorted(lost):
            if conn.execute(f'SELECT 1 FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) AND "{name}" IS NOT NULL LIMIT 1').fetchone():
                raise Refused(f"the library has no column {table}.{name}: bring the app up to date first")


def _hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _files(conn, ids: list[str], copy_dir: Path, data_dir: Path) -> int:
    """Copy the papers' files; the paper's own file is proven by the hash its row holds, every file by the hash of its source.
    How many were newly written here. One that stands here already must be the same file."""
    new = 0
    for doc in ids:
        stored, sha = conn.execute("SELECT stored_path, sha256 FROM copy.documents WHERE id = ?", (doc,)).fetchone()
        if os.path.isabs(stored) or ".." in Path(stored).parts:
            raise Refused(f"the file of {doc} does not stand in the copy's own folder")
        name = Path(stored)
        sources = [copy_dir / name]
        original = copy_dir / name.with_name(name.name.removesuffix(".pdf"))  # an image: its original beside its pages
        if original != sources[0] and original.exists():
            sources.append(original)
        hashes = {source: _hash(source) for source in sources}
        if sha not in hashes.values():
            raise Refused(f"the file of {doc} is not the one that was read")
        for source, proof in hashes.items():
            target = data_dir / source.relative_to(copy_dir)
            if target.exists():
                if _hash(target) != proof:
                    raise Refused(f"the library holds another file under the name of the file of {doc}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(f".{target.name}.part")
            try:
                shutil.copyfile(source, part)
                with part.open("rb+") as handle:
                    os.fsync(handle.fileno())
                if _hash(part) != proof:
                    raise Refused(f"the file of {doc} did not arrive whole")
                part.replace(target)
            finally:
                part.unlink(missing_ok=True)
            new += 1
    return new


def _rows(conn, table: str, column: str) -> int:
    here, there = _columns(conn, "main", table), _columns(conn, "copy", table)
    names = [n for n in there if n in here and not (here[n] == ("INTEGER", 1) and sum(k > 0 for _, k in here.values()) == 1)]  # a counter is given anew
    cols = ", ".join(f'"{n}"' for n in names)
    values = ", ".join("NULL" if table in ("documents", "jobs") and n in ("claimed_by", "claimed_at") else f'"{n}"' for n in names)
    done = conn.execute(f'INSERT INTO main."{table}" ({cols}) SELECT {values} FROM copy."{table}" WHERE "{column}" IN (SELECT id FROM moving) ORDER BY rowid')
    return done.rowcount


def move(conn, copy_dir: Path, data_dir: Path, ids: list[str]) -> dict:
    """The files, then all rows and the keyword index in one transaction. On any failure no row stays."""
    from app import admin_only_papers, fts_index

    if not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise Refused("this connection does not check that rows point to something that exists")
    if not fts_index._owners_known(conn):  # without it every paper costs a walk through the whole index
        raise Refused("start the app once at this version first: its keyword index is not up to date")
    _check(conn, ids)
    there = _tables(conn, "copy")
    new = _files(conn, ids, copy_dir, data_dir)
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
        counts["closed to the teams"] = admin_only_papers.close_moved_in(conn, ids)
        shut = conn.execute("SELECT id FROM moving WHERE id NOT IN (SELECT document_id FROM main.document_role_access) LIMIT 1").fetchone()
        if shut:
            raise Refused(f"{shut[0]} would be open to nobody: give the administrator access to it in the copy first")
        conn.execute("INSERT INTO main.audit_events (at, actor_username, action, resource_type, outcome, detail)"
                     " VALUES (?, 'library_transfer', 'library.papers_moved_in', 'library', 'ok', ?)",
                     (datetime.now(UTC).isoformat(timespec="seconds"), json.dumps({"papers": len(ids), "from": copy_dir.name})))  # fmt: skip
    return {"papers": len(ids), "files": new, **counts}


def _app_answers() -> bool:
    """Does something listen where the app does?"""
    from app.config import settings

    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", settings.port), timeout=2):
        return True
    return False


def _may_write(source: Path, data: Path) -> None:
    from app import live_guard
    from app.config import settings

    if Path(settings.db_path).resolve().parent != data:
        raise Refused("the library's database and its files stand in different folders")
    if live_guard.is_server_process():
        raise Refused(f"{live_guard.SERVER_ENV} is set: this program is not the server, and no backup would be made")
    if live_guard.is_live_shaped(settings.db_path) and _app_answers():
        raise Refused("the app is running: stop it first")
    live_guard.clear_if_live("move papers read in a separate copy into the library")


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
        return _bring_in(args.source.resolve(), args.write, args.only)
    except (Refused, sqlite3.Error, OSError) as exc:
        print(f"REFUSED, no paper was moved: {exc}. Files already copied stay under their hash; the next run uses them")
        return 2


def _bring_in(source: Path, write: bool, only: Path | None) -> int:
    from app import db, fts_index
    from app.config import settings

    data = Path(settings.data_dir).resolve()
    if source == data:
        raise Refused("the copy and the library are the same folder")
    if not (source / "rag_intelligence.sqlite").is_file() or not (source / BASE).is_file():
        raise Refused("this folder is no marked copy of the library")
    if write:
        _may_write(source, data)
        conn = db.connect()
    else:
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
    conn.execute("ATTACH ? AS copy", (str(source / "rag_intelligence.sqlite"),))  # read only by this file's own statements
    try:
        todo = plan(conn, source, set(only.read_text(encoding="utf-8").split()) if only else None)
        print(f"to move: {len(todo['move'])}")
        for reason, docs in todo["held_back"].items():
            print(f"stays behind: {len(docs)}: {HELD_BACK[reason]}" + ("" if reason in ("in the library", "not asked") else f": {' '.join(docs)}"))
        if not write or not todo["move"]:
            return 0
        fts_index.ensure_schema(conn)
        done = move(conn, source, data, todo["move"])
    finally:
        with contextlib.suppress(sqlite3.Error):  # the transaction is over either way
            conn.execute("DETACH copy")
    # from here on the papers are in: nothing below may be told as a refusal
    try:
        print("ALL PAPERS ARE IN.", json.dumps(done, indent=1), flush=True)
        fts_index.reset_vocabulary_cache()
    except Exception as exc:  # noqa: BLE001
        with contextlib.suppress(OSError):
            print(f"All papers are in; only a last step failed ({type(exc).__name__}). Starting the app makes up for it", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

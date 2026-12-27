"""Every search vector in one flat table, read straight from a mapped file: the quick half of the search by meaning.

WHY (25 Dec 2026). A question over most of the library made sqlite-vec walk its whole index file (1.2 GB for 583,000 vectors): 3 s a
question on the live app, 9 s with the 3,534 papers still to come. The same multiplication over one flat table takes hundredths of a
second and finds the same passages.

WHAT. `build` writes the vectors of the library's papers one after another into a file, each paper with the token its vectors had
(`vector_generation`: replaced by every write that can change what this search returns). `find` multiplies the question with it.

A PAPER THAT CHANGED SINCE IS NEVER ANSWERED FROM HERE. `vector_store` hands over the papers of the caller's scope with their present
tokens. Only a paper whose token is still the same is searched in the table (`usable`); the others are searched in the index, exactly as
before, and the two answers are put together. So the table may be behind, but it is never wrong, and it is written anew beside the open
app when too many papers changed.

SCOPE (CLAUDE.md rule 5): the rows of a paper outside the scope are masked before the best rows are chosen.

MEMORY. The file is mapped, not read into the app: its pages belong to the machine's file cache and are given back when others need them.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import IO, NamedTuple

import numpy as np

from . import helper_process, live_guard
from .config import settings
from .db import connect
from .embedder import EMBEDDING_DIM, embedding_tag, searchable_tags

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

log = logging.getLogger("uvicorn.error")

FORMAT = 1
#: Below this many rows in scope the index is as quick, and needs no table.
SMALL = 20_000
#: The table is written anew when this many of the library's vectors (and this share of them) are not in it ...
BEHIND_ROWS, BEHIND_SHARE = 20_000, 0.05
#: ... and not more often than this, however fast papers come in.
PAUSE_SECONDS = 600.0
#: Rows this close to the last place are compared again exactly, so rounding never decides who is in.
_NEAR = 1e-5
_BLOCK = 4096
_READ = 8 * 2**20
#: Files of an unfinished table that nobody wrote to for this long were left by a run that was killed.
LEFT_SECONDS = 300.0


class Table(NamedTuple):
    name: str
    #: paper -> (token its vectors had, its place in `documents`)
    tokens: dict[str, tuple[int, int]]
    #: row -> place of its paper, and rows of each paper
    doc_index: np.ndarray
    rows: np.ndarray
    ids: np.ndarray
    matrix: np.ndarray


_lock = threading.Lock()
_building = threading.Lock()
#: folder -> the table served from it (None: looked for, none there)
_live: dict[tuple[str, str, str], Table | None] = {}
_last_try = 0.0


def folder() -> Path:
    return settings.data_dir / "vector_table"


def _about() -> dict:
    """What a table must have been made for to be believed."""
    return {
        "format": FORMAT,
        "tag": embedding_tag(),
        "dim": EMBEDDING_DIM,
        "source_db": str(Path(settings.db_path).resolve()),
    }


def _key() -> tuple[str, str, str]:
    return str(folder()), embedding_tag(), str(settings.db_path)


# ---------------------------------------------------------------- writing


def sound(vector: bytes | None) -> bool:
    """Whether these stored bytes are a vector a question can be compared with: whole, finite, and not all zero. The index and the table
    ask the same; one damaged vector in the index made sqlite-vec lose good passages of other papers (25 Dec 2026)."""
    if vector is None or len(vector) != EMBEDDING_DIM * 4:
        return False
    v = np.frombuffer(vector, dtype="<f4").astype(np.float64)
    size = float(v @ v)
    return np.isfinite(size) and size > 0


def build() -> str | None:
    """Write a new table from `chunk_vectors` and return its name; None when there is nothing to write. Never changes the database."""
    conn = connect()
    tags = set(searchable_tags())
    # tokens BEFORE rows: a write in between leaves the older token beside newer rows, and that paper is then asked in the index
    tokens = dict(conn.execute("SELECT document_id, token FROM vector_generation WHERE document_id != ''"))
    folder().mkdir(parents=True, exist_ok=True)
    _sweep()
    name = f"table-{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    part = folder() / f"{name}.f32.tmp"
    ids: list[bytes] = []
    documents, counts = [], []
    try:
        with part.open("wb") as out:
            for document_id, token in sorted(tokens.items()):
                rows = [
                    (r[0], r[1])
                    for r in conn.execute(
                        """SELECT v.chunk_id, v.vector, v.model FROM chunk_vectors v
                           JOIN chunks c ON c.id = v.chunk_id AND c.document_id = v.document_id
                           WHERE v.document_id = ? AND c.retrievable = 1""",
                        (document_id,),
                    )
                    if r[2] in tags and sound(r[1])
                ]
                if not rows:
                    continue
                block = np.frombuffer(b"".join(r[1] for r in rows), dtype="<f4").reshape(len(rows), EMBEDDING_DIM)
                length = np.linalg.norm(block.astype(np.float64), axis=1, keepdims=True)
                out.write((block / length).astype("<f4").tobytes())
                ids += [r[0].encode() for r in rows]
                documents.append((document_id, token))
                counts.append(len(rows))
            _on_disk(out)
        if not ids:
            part.unlink()
            return None
        with (folder() / f"{name}.ids.npy").open("wb") as out:
            np.save(out, np.array(ids, dtype=np.bytes_))
            _on_disk(out)
        part.replace(folder() / f"{name}.f32")
        # written last and moved into place whole: a table without it does not exist
        about = folder() / f"{name}.json.tmp"
        with about.open("w", encoding="utf-8") as out:
            json.dump({**_about(), "documents": documents, "counts": counts}, out)
            _on_disk(out)
        about.replace(folder() / f"{name}.json")
    except BaseException:
        for left in folder().glob(f"{name}.*"):
            with contextlib.suppress(OSError):
                left.unlink()
        raise
    return name


def _on_disk(out: IO) -> None:
    """Really written before the next step names it finished, so a power cut never leaves a finished name on an empty file."""
    out.flush()
    if hasattr(fcntl, "F_FULLFSYNC"):  # macOS: a plain fsync leaves it in the drive's own memory
        with contextlib.suppress(OSError):  # a disk that does not know it
            fcntl.fcntl(out.fileno(), fcntl.F_FULLFSYNC)
            return
    os.fsync(out.fileno())


def _sweep(newest: str = "") -> None:
    """Remove the finished tables before `newest`, and what a killed run left behind. A table another process is still writing stays."""
    made: dict[str, list[Path]] = {}
    for path in folder().glob("table-*"):
        made.setdefault(path.name.split(".")[0], []).append(path)
    for name, files in made.items():
        with contextlib.suppress(OSError):  # gone meanwhile, or still open elsewhere: the next time
            if any(p.name == f"{name}.json" for p in files):
                old = name < newest
            else:
                old = name != newest and time.time() - max(p.stat().st_mtime for p in files) > LEFT_SECONDS
            for path in files if old else ():
                path.unlink(missing_ok=True)


# ---------------------------------------------------------------- reading


def _open(name: str) -> Table | None:
    about = json.loads((folder() / f"{name}.json").read_text(encoding="utf-8"))
    if {k: about.get(k) for k in _about()} != _about():
        return None
    counts = np.asarray(about["counts"], dtype=np.int64)
    ids = np.load(folder() / f"{name}.ids.npy", mmap_mode="r")
    data = folder() / f"{name}.f32"
    total = int(counts.sum())
    if total == 0 or len(ids) != total or data.stat().st_size != total * EMBEDDING_DIM * 4:
        return None  # cut short: never map a short file
    return Table(
        name,
        {d: (t, at) for at, (d, t) in enumerate(about["documents"])},
        np.repeat(np.arange(len(counts), dtype=np.int32), counts),
        counts,
        ids,
        np.memmap(data, dtype="<f4", mode="r", shape=(total, EMBEDDING_DIM)),
    )


def current() -> Table | None:
    """The newest table that can be read, or None."""
    key = _key()
    if key in _live:
        return _live[key]
    with _lock:
        if key not in _live:
            found = None
            names = sorted((p.stem for p in folder().glob("table-*.json")), reverse=True) if folder().is_dir() else []
            for name in names:
                try:
                    found = _open(name)
                except Exception as exc:  # noqa: BLE001 - a damaged table is no table: the index answers, a new one is written
                    log.info("search table: one could not be read (%s)", type(exc).__name__)
                if found is not None:
                    break
            _live[key] = found
        return _live[key]


def read_ahead() -> int:
    """After a start: bring the table's file into the machine's file cache, so the first question does not wait for the disk. Returns
    the bytes read; they are not kept in the app, and reading a file lets the pages go on."""
    table, read = current(), 0
    if table is not None:
        for path in (folder() / f"{table.name}.f32", folder() / f"{table.name}.ids.npy"):
            with path.open("rb", buffering=0) as file:
                while block := file.read(_READ):
                    read += len(block)
    return read


def usable(table: Table, wanted: dict[str, int | None]) -> list[str]:
    """The papers of `wanted` (paper -> its present token) whose vectors in the table are the present ones."""
    return [d for d, token in wanted.items() if token is not None and table.tokens.get(d, (None, 0))[0] == token]


def rows_of(table: Table, documents: list[str]) -> int:
    return int(sum(table.rows[table.tokens[d][1]] for d in documents))


def find(table: Table, query: np.ndarray, limit: int, documents: list[str]) -> list[tuple[str, float]]:
    """The exact best `limit` rows of these papers: (passage, cosine), best first, equal ones by passage id."""
    allowed = np.zeros(len(table.rows), dtype=bool)
    allowed[[table.tokens[d][1] for d in documents]] = True
    q = np.asarray(query, dtype=np.float64).ravel()
    length = np.linalg.norm(q)
    if not np.isfinite(length) or length == 0 or limit <= 0 or not allowed.any():
        return []
    q /= length
    # masked BEFORE the best are chosen: a row outside the scope never takes a place
    scores = np.where(allowed[table.doc_index], table.matrix @ q.astype(np.float32), -np.inf)
    k = min(limit, int(table.rows[allowed].sum()))
    last = np.partition(scores, len(scores) - k)[len(scores) - k]
    near = np.flatnonzero(scores >= last - _NEAR)
    exact = np.concatenate(
        [np.einsum("ij,j->i", table.matrix[near[at : at + _BLOCK]].astype(np.float64), q) for at in range(0, len(near), _BLOCK)]
    )
    found = sorted(((table.ids[row].decode(), float(score)) for row, score in zip(near, exact, strict=True)), key=lambda r: (-r[1], r[0]))
    return found[:k]


# ---------------------------------------------------------------- keeping it near


def is_behind(wanted: dict[str, tuple[int | None, int]]) -> bool:
    """Whether a new table is due. `wanted`: paper -> (present token, vectors) of the whole index."""
    total = sum(n for _, n in wanted.values())
    if total < SMALL:
        return False
    table = current()
    if table is None:
        return True
    good = set(usable(table, {d: t for d, (t, _) in wanted.items()}))
    missing = sum(n for d, (_, n) in wanted.items() if d not in good)
    return missing > max(BEHIND_ROWS, BEHIND_SHARE * total)


def renew_in_background(wanted: dict[str, tuple[int | None, int]]) -> threading.Thread | None:
    """In the server only: write a new table in a process of its own when one is due. Questions go on meanwhile."""
    global _last_try
    waiting = _last_try > 0 and time.monotonic() - _last_try < PAUSE_SECONDS
    if waiting or not live_guard.is_server_process() or not is_behind(wanted) or not _building.acquire(blocking=False):
        return None
    _last_try = time.monotonic()
    key = _key()

    def run() -> None:
        try:
            name = helper_process.TABLE.run(build)
            made = _open(name) if name else None
            if made is not None:
                with _lock:
                    _live[key] = made
                _sweep(name)
                log.info("search table: %d vectors", len(made.ids))
        except helper_process.ServerStopping:
            log.info("search table: the server is stopping")
        except Exception as exc:  # noqa: BLE001 - the index answers without it
            log.warning("search table: not written (%s); the index answers", type(exc).__name__)
        finally:
            helper_process.TABLE.stop()  # needed again in minutes at the earliest: its memory goes back now
            _building.release()

    thread = threading.Thread(target=run, name="search-table", daemon=True)
    try:
        thread.start()
    except RuntimeError:  # no thread to be had: the next question tries again
        _building.release()
        return None
    return thread


def give_up() -> None:
    """The open table failed while asked: it is not asked again, and a new one is due."""
    with _lock:
        _live[_key()] = None


def reset() -> None:
    """Forget what is open (tests, another data folder)."""
    global _last_try
    with _lock:
        _live.clear()
    _last_try = 0.0

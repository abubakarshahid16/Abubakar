"""A large upload sent in parts, that survives a dropped connection, a page reload and a restart.

Owner order of 2 Dec 2026: an engineer uploads an 89 MB or a 320 MB PDF through the normal screen,
watches it arrive, can cancel it, and can continue it after the connection or the app was interrupted.

THE ONE INGEST PATH. Nothing here stores a document. Parts are kept on disk under the upload folder
(never in the database), and `complete` hands the parts, read in order as ONE stream, to
`upload.ingest` - the same function the one-request upload calls - with the whole-file SHA-256 the
client sent at the start, so a file that arrived changed is refused before it is stored.

ON DISK, one folder per upload: `<upload_dir>/.partial-uploads/<id>/`
  session.json     what was asked at the start (never changed afterwards) - its time is the last activity
  part-000003      one received part, renamed into place only after its size and SHA-256 matched
  finishing        present while `complete` runs, so two finishes of one upload never race
  result.json      the answer `complete` gave, so a finish repeated after a dropped answer gets it again

No state lives in memory, so a new app instance sees every upload the last one left. A folder untouched
for `IDLE_SECONDS` is removed by `sweep` (run at startup and whenever an upload starts or is read).
Only the folder of an upload is ever removed: these are temporary parts, never a stored document.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import BinaryIO

from .config import settings

#: The size of every part but the last. 8 MB: a 320 MB file is 40 parts, and a lost part costs seconds.
CHUNK_BYTES = 8 * 1024 * 1024
#: An upload nobody touched for this long is removed with its parts.
IDLE_SECONDS = 24 * 3600

_ID = re.compile(r"^[0-9a-f]{32}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PART = re.compile(r"^part-(\d{6})$")
_META = "session.json"
_RESULT = "result.json"
_FINISHING = "finishing"
#: Bytes of part 0 read before its opening is checked (a PNG signature, the longest, is 8).
_HEAD = 16


class SessionError(Exception):
    """A refusal with its HTTP status, a client error code and an everyday sentence."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class Session:
    id: str
    owner: str | None
    name: str
    size: int
    sha256: str
    chunk_bytes: int
    total_chunks: int
    disciplines: list[str] = field(default_factory=list)
    document_role: str | None = None
    uploaded_from: str | None = None
    created_at: float = 0.0


def root() -> Path:
    return settings.upload_dir / ".partial-uploads"


def _dir(session_id: str) -> Path:
    # The id is checked before it ever becomes a path, so no caller can name a folder outside `root()`.
    if not _ID.match(session_id or ""):
        raise SessionError(
            404,
            "not_found",
            "This upload was not found. Choose the file again to start over.",
        )
    return root() / session_id


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def part_count(size: int, chunk_bytes: int | None = None) -> int:
    return max(1, -(-size // (chunk_bytes or CHUNK_BYTES)))


def expected_part_size(session: Session, n: int) -> int:
    if n < session.total_chunks - 1:
        return session.chunk_bytes
    return session.size - session.chunk_bytes * (session.total_chunks - 1)


#: Open (unfinished) uploads one person may hold at once, and their total size as a multiple of the upload cap.
MAX_OPEN_PER_PERSON = 3
MAX_OPEN_BYTES_FACTOR = 2


def _open_sessions(owner: str | None) -> list[Session]:
    base = root()
    if not base.is_dir():
        return []
    out = []
    for entry in os.scandir(base):
        if not entry.is_dir() or not _ID.match(entry.name):
            continue
        session = load(entry.name)
        if session is not None and session.owner == owner and result(session) is None:
            out.append(session)
    return out


def free_bytes() -> int:
    """Free space where the parts and the stored file go (one volume: the upload folder)."""
    return shutil.disk_usage(settings.upload_dir).free


def _check_room(owner: str | None, size: int) -> None:
    """A person may hold `MAX_OPEN_PER_PERSON` unfinished uploads, together at most `MAX_OPEN_BYTES_FACTOR`
    times the upload cap; and the disk must hold this file about twice (its parts, then the stored copy)."""
    mine = _open_sessions(owner)
    if len(mine) >= MAX_OPEN_PER_PERSON:
        raise SessionError(
            409,
            "upload_limit",
            f"You already have {len(mine)} unfinished uploads. Finish or cancel one, then try again.",
        )
    cap = settings.max_upload_mb * 1024 * 1024
    if sum(x.size for x in mine) + size > MAX_OPEN_BYTES_FACTOR * cap:
        raise SessionError(
            409,
            "upload_limit",
            "Your unfinished uploads are too large together. Finish or cancel one, then try again.",
        )
    if free_bytes() < 2 * size:
        raise SessionError(
            507,
            "disk_full",
            "There is not enough free disk space for this file. Ask whoever runs the app to free some space.",
        )


def create(
    *,
    owner: str | None,
    name: str,
    size: int,
    sha256: str,
    disciplines: list[str] | None,
    document_role: str | None,
    uploaded_from: str | None,
) -> Session:
    """Start an upload. The caller has already run the one-request upload's checks (identity, role, grants)."""
    sha = (sha256 or "").strip().lower()
    if not _SHA.match(sha):
        raise SessionError(
            422,
            "invalid_parameter",
            "The file's check code is missing or not valid. Choose the file again.",
        )
    if size <= 0:
        raise SessionError(400, "not_pdf", "The file was empty")
    limit = settings.max_upload_mb * 1024 * 1024
    if size > limit:
        # The same sentence the one-request upload gives (`upload.stream_to_temp`).
        raise SessionError(
            400, "too_large", f"File exceeds the {settings.max_upload_mb} MB limit"
        )
    settings.ensure_dirs()
    _check_room(owner, int(size))
    session = Session(
        id=uuid.uuid4().hex,
        owner=owner,
        name=(name or "")[:400],
        size=int(size),
        sha256=sha,
        chunk_bytes=CHUNK_BYTES,
        total_chunks=part_count(int(size)),
        disciplines=sorted({d for d in (disciplines or []) if d}),
        document_role=document_role,
        uploaded_from=uploaded_from,
        created_at=time.time(),
    )
    folder = root() / session.id
    folder.mkdir(parents=True, exist_ok=False)
    _write_json(folder / _META, asdict(session))
    return session


def load(session_id: str) -> Session | None:
    folder = _dir(session_id)
    try:
        data = json.loads((folder / _META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return Session(
        **{k: data.get(k) for k in Session.__dataclass_fields__ if k in data}
    )


def visible_to(
    session: Session, *, user_id: str | None, unrestricted: bool, is_admin: bool
) -> bool:
    """Only the person who started it, or an administrator. Sign-in off: everyone, as every route."""
    if unrestricted:
        return True
    if user_id is None:
        return False
    return session.owner == user_id or is_admin


def touch(session: Session) -> None:
    with contextlib.suppress(OSError):
        os.utime(root() / session.id / _META)


def received(session: Session) -> list[int]:
    """The parts on disk, in order. Only a part whose size and check code matched is ever renamed into place."""
    folder = root() / session.id
    out = []
    try:
        names = [p.name for p in folder.iterdir()]
    except OSError:
        return []
    for name in names:
        m = _PART.match(name)
        if m and int(m.group(1)) < session.total_chunks:
            out.append(int(m.group(1)))
    return sorted(out)


def result(session: Session) -> dict | None:
    try:
        return json.loads((root() / session.id / _RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def finishing(session: Session) -> bool:
    return (root() / session.id / _FINISHING).exists()


async def put_part(
    session: Session, n: int, sha256: str, body: AsyncIterator[bytes]
) -> bool:
    """Store part `n` if its bytes match `sha256` and its size is the expected one.

    Read as it arrives and written straight to a temporary file, so at most one network piece is in
    memory. Refused the moment it is longer than it should be. A part sent twice is stored again
    (renamed over the first copy), so a client that is unsure whether a part arrived simply sends it.
    Returns True when this part was already on disk before.
    """
    if not (0 <= n < session.total_chunks):
        raise SessionError(
            422, "invalid_parameter", "That part number does not belong to this upload."
        )
    want = (sha256 or "").strip().lower()
    if not _SHA.match(want):
        raise SessionError(
            422,
            "invalid_parameter",
            "A part arrived without a valid check code. The page will send it again.",
        )
    if result(session) is not None or finishing(session):
        raise SessionError(
            409, "upload_busy", "This upload is already finished or being finished."
        )
    expected = expected_part_size(session, n)
    folder = root() / session.id
    if not folder.is_dir():  # cancelled or swept meanwhile
        raise SessionError(
            404,
            "not_found",
            "This upload was not found. Choose the file again to start over.",
        )
    final = folder / f"part-{n:06d}"
    had = final.exists()
    tmp = folder / f".part-{n:06d}.{uuid.uuid4().hex}.tmp"
    digest = hashlib.sha256()
    total = 0
    head = (
        b"" if n == 0 else None
    )  # part 0: its first bytes are checked before the rest is kept
    try:
        with tmp.open("wb") as out:
            async for piece in body:
                if not piece:
                    continue
                total += len(piece)
                if total > expected:
                    raise SessionError(
                        422,
                        "upload_changed",
                        "A part of the file arrived longer than expected. The page will send it again.",
                    )
                if head is not None:
                    head += piece[:_HEAD]
                    if len(head) >= _HEAD:
                        _check_opening(head)
                        head = None
                digest.update(piece)
                out.write(piece)
        if head is not None:
            _check_opening(head)
        if total != expected:
            raise SessionError(
                422,
                "upload_changed",
                "A part of the file arrived incomplete. The page will send it again.",
            )
        if digest.hexdigest() != want:
            raise SessionError(
                422,
                "upload_changed",
                "A part of the file arrived changed. The page will send it again.",
            )
        tmp.replace(final)
    finally:
        tmp.unlink(missing_ok=True)
    touch(session)
    return had


def _check_opening(first: bytes) -> None:
    """The first bytes are checked at once, with the one-request upload's own check, so a file that is not a
    PDF or a Word file is refused before 300 MB of it is sent."""
    from . import upload

    try:
        upload.check_opening(first)
    except upload.UploadError as exc:
        raise SessionError(400, exc.code, exc.message) from exc


class _PartsReader:
    """The parts, read in order as one file. `read(n)` never returns more than `n` bytes, so the ingest's own
    block size bounds memory."""

    def __init__(self, paths: list[Path]):
        self._paths = list(paths)
        self._fh: BinaryIO | None = None

    def read(self, n: int = -1) -> bytes:
        size = n if n and n > 0 else settings.upload_chunk_bytes
        while True:
            if self._fh is None:
                if not self._paths:
                    return b""
                # held open across read() calls; closed by close()
                self._fh = self._paths.pop(0).open("rb")
            block = self._fh.read(size)
            if block:
                return block
            self._fh.close()
            self._fh = None

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


def begin_finish(session: Session) -> _PartsReader:
    """Claim the finish (one at a time) and return the parts as one stream. Every part must be on disk."""
    missing = [
        n for n in range(session.total_chunks) if n not in set(received(session))
    ]
    if missing:
        raise SessionError(
            409,
            "upload_incomplete",
            f"{len(missing)} of {session.total_chunks} parts have not arrived yet. "
            "The page will send them, then try again.",
        )
    folder = root() / session.id
    try:
        fd = os.open(folder / _FINISHING, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError as exc:
        raise SessionError(
            409, "upload_busy", "This upload is already being finished. Wait a moment."
        ) from exc
    return _PartsReader([folder / f"part-{n:06d}" for n in range(session.total_chunks)])


def end_finish(session: Session, answer: dict) -> None:
    """After the ingest stored the file: keep the answer (so a finish repeated after a lost reply gets the same
    one) and remove the parts. A refused file is removed whole with `cancel` instead."""
    folder = root() / session.id
    _write_json(folder / _RESULT, answer)
    for name in [p.name for p in folder.iterdir()]:
        if _PART.match(name) or name.startswith(".part-"):
            (folder / name).unlink(missing_ok=True)
    (folder / _FINISHING).unlink(missing_ok=True)
    touch(session)


def release_finish(session: Session) -> None:
    """A finish that failed for a reason the person can retry (not a changed file): the parts stay."""
    (root() / session.id / _FINISHING).unlink(missing_ok=True)


def cancel(session: Session) -> None:
    """Remove this upload's own folder: its temporary parts and nothing else."""
    folder = _dir(session.id)
    if folder.parent != root():
        return
    shutil.rmtree(folder, ignore_errors=True)


def sweep(*, now: float | None = None, at_startup: bool = False) -> int:
    """Remove uploads untouched for `IDLE_SECONDS`. At startup no finish can be running, so a `finishing`
    marker left by a stopped app is cleared and that upload can be finished again. Returns uploads removed.

    ONE APP PROCESS ONLY: `at_startup=True` assumes no other process is finishing an upload in this folder. The
    app runs as one server process on one machine; a second process sharing the upload folder would need a
    real lock here instead of the startup sweep."""
    base = root()
    if not base.is_dir():
        return 0
    now = time.time() if now is None else now
    removed = 0
    for entry in os.scandir(base):
        if not entry.is_dir() or not _ID.match(entry.name):
            continue
        folder = Path(entry.path)
        try:
            last = (folder / _META).stat().st_mtime
        except OSError:
            last = entry.stat().st_mtime
        if at_startup:
            (folder / _FINISHING).unlink(missing_ok=True)
        if now - last > IDLE_SECONDS:
            if (folder / _FINISHING).exists():
                continue  # being finished right now: never swept from under the finish
            shutil.rmtree(folder, ignore_errors=True)
            removed += 1
    return removed

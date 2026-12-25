"""Read waiting papers into a SEPARATE COPY of the library, never into the live one (`docs/library-copy.md`).

Run it only through `read.sh`: macOS itself then refuses this program and every helper it starts all network, every write under the live
app's folder, and every read of the live data and its settings file. So it cannot send mail, watch the inbox, start a review or call Claude.
The first step proves that fence and stops when it does not stand.

Usage: read.sh <backend folder of a clone without .env> <copy's data folder> <file with one path per line> [how many]
In the copy's folder: the file PAUSE lets it rest before the next step of a paper (PAUSED then says that it rests), STOP ends it (also while it rests).
COPY_OWNER_ID: the id of the user in whose name the papers are uploaded; their access rights follow from it.
COPY_ROLE: what the papers are: COMPANY_STANDARD (when it is not set), CONTRACT_DOCUMENT (the contract's drawings) or SUPPORTING_DOCUMENT.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import time
from contextlib import suppress
from pathlib import Path

#: It ends well before the disk gets tight, and when so many papers in a row could not be read: then the fault is not in the papers.
KEEP_FREE = 150 * 10**9
FAILED_IN_A_ROW = 10
ROLES = ("COMPANY_STANDARD", "CONTRACT_DOCUMENT", "SUPPORTING_DOCUMENT")


def prove_fence(live: Path) -> None:
    """Try what must be impossible. Anything but a refusal by the Mac ends the program."""

    def refused(what: str, attempt) -> None:
        with suppress(PermissionError):
            attempt()
            sys.exit(f"STOP: {what}")

    refused("the network is open", lambda: socket.create_connection(("127.0.0.1", 8000), timeout=3).close())
    refused("the live library can be read", lambda: (live / "backend/data/rag_intelligence.sqlite").open("rb").close())
    refused("the live folder can be written", lambda: (live / "backend/fence-test").write_text("x"))


class Signs:
    """The files in the copy's folder by which a person or another program steers the reading, and its diary."""

    def __init__(self, copy: Path):
        self.copy = copy
        self.log = (copy / "copyread.log").open("a")
        (copy / "PAUSED").unlink(missing_ok=True)

    def say(self, **facts) -> None:
        self.log.write(json.dumps({"at": time.strftime("%H:%M:%S"), **facts}) + "\n")
        self.log.flush()

    def hold(self) -> None:
        if not (self.copy / "PAUSE").exists():
            return
        (self.copy / "PAUSED").touch()
        self.say(paused=True)
        while (self.copy / "PAUSE").exists() and not (self.copy / "STOP").exists():
            time.sleep(2)
        (self.copy / "PAUSED").unlink(missing_ok=True)
        self.say(paused=False)

    def must_end(self) -> str | None:
        if (self.copy / "STOP").exists():
            return "the file STOP"
        return "little free disk" if shutil.disk_usage(self.copy).free < KEEP_FREE else None


def grants_of(owner: str):
    """What a paper this user uploads gets: the administrator's role and the user's own disciplines (`admin.grant_on_upload`)."""
    from app import upload
    from app.db import connect

    conn = connect()
    if conn.execute("SELECT 1 FROM users WHERE id = ?", (owner,)).fetchone() is None:
        sys.exit("STOP: COPY_OWNER_ID names no user of the library; nobody could read the papers")
    admin = conn.execute("SELECT id FROM roles WHERE name = 'admin' AND kind = 'capability'").fetchone()
    if admin is None:
        sys.exit("STOP: the copy has no administrator's role")
    own = conn.execute("SELECT r.id FROM user_roles u JOIN roles r ON r.id = u.role_id WHERE u.user_id = ? AND r.kind = 'discipline'", (owner,))
    return upload.UploadGrants(admin[0], [r[0] for r in own], owner)


def role() -> str:
    """One of the roles a whole folder may be given; any other word ends the program before a paper is read."""
    if (said := os.environ.get("COPY_ROLE", "COMPANY_STANDARD")) not in ROLES:
        sys.exit(f"STOP: COPY_ROLE is one of {', '.join(ROLES)}")
    return said


def read_one(path: Path, worker, signs: Signs, grants) -> str | None:
    """Take one file in and read it to the end. Its status, or None when the copy holds the same file already."""
    from app import classification, job_queue, upload
    from app.db import connect

    with path.open("rb") as handle:
        row, _job, same = upload.ingest(handle, path.name, priority=job_queue.PRIORITY_BACKFILL, grants=grants)  # its rights come with its row
    if same is not None:
        return None
    classification.set_role(row["id"], role(), only_if_unset=False)
    began = time.time()
    while (doc := worker._next_document()) is not None:
        try:
            worker.process(doc)
        finally:
            worker._release(doc)
    status, pages = connect().execute("SELECT status, page_count FROM documents WHERE id = ?", (row["id"],)).fetchone()
    signs.say(doc=row["id"], status=status, pages=pages, seconds=round(time.time() - began, 1))
    return status


def read_all(files: list[Path], signs: Signs, most: int, grants=None) -> dict:
    from app import helper_process, ingest

    helper_process.open_all()
    worker = ingest.IngestionWorker()
    touch = worker._touch_claim
    worker._touch_claim = lambda doc: (signs.hold(), touch(doc))[1]  # called before every step: a pause does not wait for a long paper to end
    count = {"read": 0, "already_there": 0, "failed": 0}
    in_a_row = 0
    for number, path in enumerate(files):
        signs.hold()
        if count["read"] + count["failed"] >= most:
            break
        if why := signs.must_end():
            signs.say(ended=why)
            break
        try:
            status = read_one(path, worker, signs, grants)
        except Exception as exc:  # noqa: BLE001 - one paper never ends the run
            signs.say(failed=type(exc).__name__, line=number + 1)
            status = "failed"
        count["already_there" if status is None else "failed" if status == "failed" else "read"] += 1
        in_a_row = in_a_row + 1 if status == "failed" else 0
        if in_a_row >= FAILED_IN_A_ROW:
            signs.say(ended=f"{in_a_row} papers in a row could not be read")
            break
    return count


def main() -> None:
    copy, names = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    most = int(sys.argv[3]) if len(sys.argv) > 3 else 10**9
    live = Path(os.environ["LIVE_ROOT"]).resolve()
    if live == copy or live in copy.parents:
        sys.exit("STOP: the copy must not be in the live app's folder")
    if not (owner := os.environ.get("COPY_OWNER_ID")):
        sys.exit("STOP: say in COPY_OWNER_ID which user uploads the papers; without it nobody could read them")
    role()
    prove_fence(live)
    os.environ.update(DATA_DIR=str(copy), UPLOAD_DIR=str(copy / "uploads"), DB_PATH=str(copy / "rag_intelligence.sqlite"), WATCH_FOLDER="")
    from app.config import BACKEND_DIR, settings

    if (BACKEND_DIR / ".env").exists():
        sys.exit("STOP: run it from a clone without a settings file")
    if {Path(settings.db_path).resolve().parent, Path(settings.upload_dir).resolve().parent} != {copy}:
        sys.exit("STOP: the app would not write into the copy")
    signs = Signs(copy)
    began = time.time()
    files = [Path(line) for line in names.read_text(encoding="utf-8").splitlines() if line.strip()]
    count = read_all(files, signs, most, grants_of(owner))
    signs.say(end=True, minutes=round((time.time() - began) / 60, 1), **count)
    print(count)


if __name__ == "__main__":  # the helper processes import this file again: without this line each of them would read all papers too
    main()

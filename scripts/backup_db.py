"""Safe backup and verify for the WAL-mode database. Phase 10.

Copying the .sqlite file alone LOSES whatever lives in the -wal file - the
project's own docs record this trap (CLAUDE.md, tooling traps). sqlite's
online backup API is the correct tool: one consistent snapshot containing
everything, taken while the app keeps running.

Pre-built and pre-tested by Cowork (4 standalone tests) on branch
cowork/phase-10-ops. One of the tests caught a real flaw in the first
version: the copy inherits WAL mode and grows its own -wal sidecar,
recreating the exact three-file trap - hence the DELETE-mode fold below.

WHAT IT COSTS (owner, 25 Dec 2026: the disk was full of backups). The database is 9 GB. The first backup of a day in a folder is a full
copy with blocks of its own, so that one bad block of the disk cannot spoil every backup. Each further one that day is a CLONE where the
disk can make one (`_clone`): it shares the blocks that did not change, is a whole file of its own, and is verified the same way.
NEVER beside a working app: on 25 Nov 2026 the server died in SQLite's reader of the -wal 3 s after its files had been cloned. While any
program, this one included, has the database open, the copy is made by SQLite as before, and takes its full room.

Usage:
  python scripts/backup_db.py backup  backend/data/rag_intelligence.sqlite  <backup_dir>
  python scripts/backup_db.py verify  <backup_file>
"""
import contextlib
import ctypes
import datetime as _dt
import os
import pathlib
import sqlite3
import subprocess
import sys


def backup(live_path: str, backup_dir: str, *, throwaway: bool = False) -> str:
    """One consistent snapshot, timestamped, verified before returning. `throwaway`: a copy for looking only, deleted soon after, so it
    may always be a clone and is never the full copy of a day.

    Refuses rather than succeeding on the wrong contents. Both of the guards
    below exist because the first version did exactly that, reproduced on the
    production machine on 2026-09-19 before either was fixed:

    * A ONE-LETTER TYPO IN THE SOURCE PATH was backed up as an empty
      database and verified ok. `sqlite3.connect` CREATES a file that does
      not exist - so the tool made an empty database at the typo, copied it,
      and `integrity_check` passed, because an empty file is internally
      consistent. The source is now opened READ-ONLY by URI, which refuses a
      missing file and can never write to the live database either.
    * TWO BACKUPS IN THE SAME SECOND SHARED A FILENAME, and the second opened
      the first's file and overwrote it: a 10-row backup silently became a
      3-row one. The stamp now carries microseconds, and the destination is
      created exclusively - see `_reserve_name` for what happens on a tie.
    * THE DESTINATION DIRECTORY WAS NEVER CHECKED, so a backup into a path
      that did not exist yet died inside `_reserve_name` with a bare
      `FileNotFoundError` naming a file nobody had asked for - and it died
      at exactly the moment a backup was being taken, before a destructive
      change. It is REFUSED here instead, naming the directory: this module
      creates nothing it was not asked to create, for the same reason the
      source is opened read-only. A backup written somewhere the operator
      did not mean is a backup nobody will look for.
    """
    source = pathlib.Path(live_path)
    if not source.is_file():
        raise FileNotFoundError(f"no database at {live_path}")
    # BEFORE the source is opened, so a refused backup leaves no handle and
    # no connection behind.
    destination = pathlib.Path(backup_dir)
    if not destination.is_dir():
        raise FileNotFoundError(
            f"no backup directory at {backup_dir}: create it first, or pass "
            "one that exists - this tool does not create it for you")
    src = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    tables = src.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        " AND name NOT LIKE 'sqlite_%'").fetchone()[0]
    if tables == 0:
        src.close()
        raise RuntimeError(
            f"refusing to back up {live_path}: it has no tables - an empty "
            "database is never what a backup of this system should contain")

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest_file = _reserve_name(destination, stamp)
    dest_path = str(dest_file)
    full_today = destination / f"full-copy-{stamp[:8]}.txt"
    cloned = False
    if throwaway or _names_a_backup(full_today):
        src.close()  # our own look at the tables must not be open either
        cloned = _nobody_has_it_open(source.resolve(), dest_file) and _clone(source.resolve(), dest_file)
        src = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    dest = sqlite3.connect(dest_path)
    if not cloned:
        with dest:
            # WAL-safe online copy of EVERYTHING, in ONE step (`pages=-1`). A copy made in small steps (the sqlite3 program's `.backup`,
            # or `pages=100`) starts over at every write of another connection: beside a working app it never ends (25 Dec 2026).
            src.backup(dest, pages=-1)
    # The copy inherits WAL mode from the source, so the backup would grow
    # its own -wal sidecar the moment it is touched - recreating the very
    # three-file trap this tool exists to avoid. DELETE mode checkpoints
    # and folds everything into the one file.
    dest.execute("PRAGMA journal_mode=DELETE")
    src.close()
    dest.close()
    report = verify(dest_path)
    if not report["ok"]:
        raise RuntimeError(f"backup wrote a bad file: {report}")
    if not (cloned or throwaway):
        full_today.write_text(dest_file.name + "\n", encoding="utf-8")
    return dest_path


def _names_a_backup(note: pathlib.Path) -> bool:
    """Does today's note name a full copy that is still there?"""
    try:
        name = note.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return bool(name) and (note.parent / name).is_file()


def _nobody_has_it_open(source: pathlib.Path, ours: pathlib.Path) -> bool:
    """True only when the system says that no process has the database, its -wal or its -shm open. `ours` is held open meanwhile and must
    be in the answer, so that an answer that saw nothing is never taken for "nobody". (The database itself is not opened for this: closing
    a second handle would drop the locks of a connection in this process.)"""
    files = [str(f) for f in (source, source.with_name(source.name + "-wal"), source.with_name(source.name + "-shm")) if f.exists()]
    try:
        with ours.open("rb"):
            said = subprocess.run(["lsof", "-n", "-P", "-w", "-F", "pfn", "--", str(ours), *files], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    names = {os.path.realpath(line[1:]) for line in said.stdout.splitlines() if line.startswith("n")}
    return names == {os.path.realpath(ours)}


def _clonefile(source: pathlib.Path, target: pathlib.Path) -> None:
    """A copy that shares its blocks with the source (macOS, APFS). OSError where the disk or the system cannot."""
    if sys.platform != "darwin":
        raise OSError("no clones on this system")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.clonefile(os.fsencode(source), os.fsencode(target), 0):
        raise OSError(ctypes.get_errno(), "clonefile")


def _state(files) -> list:
    """What changes whenever one of these files is written, created or removed."""
    out = []
    for f in files:
        try:
            s = f.stat()
            out.append((s.st_ino, s.st_size, s.st_mtime_ns))
        except FileNotFoundError:
            out.append(None)
    return out


#: A write between the two clones is rare beside a quiet app; after this many the ordinary copy is taken.
CLONE_ATTEMPTS = 3


def _clone(source: pathlib.Path, dest_file: pathlib.Path) -> bool:
    """Put a clone of the database, with everything that still sits in its -wal file, in the place of the empty `dest_file`. False,
    and `dest_file` still empty, when it cannot be done safely: the caller then copies.

    The two files belong together only if nobody wrote between the two clones. Every write of sqlite changes the size or the time of
    one of them, so both are looked at before and after. A rollback journal means an unfinished write that only sqlite may undo."""
    wal, journal = (source.with_name(source.name + end) for end in ("-wal", "-journal"))
    part = dest_file.with_name(dest_file.name + ".part")
    part_wal = part.with_name(part.name + "-wal")
    try:
        for _ in range(CLONE_ATTEMPTS):
            _remove(part, part_wal)
            before = _state((source, wal, journal))
            if before[2] is not None:
                return False
            _clonefile(source, part)
            if before[1] is not None:
                _clonefile(wal, part_wal)
            if _state((source, wal, journal)) != before:
                continue
            fold = sqlite3.connect(part)
            try:  # the clone's own -wal goes into the clone, never into the source
                mode = fold.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            finally:
                fold.close()
            if mode != "delete" or part_wal.exists():
                return False
            os.replace(part, dest_file)
            return True
        return False
    except (OSError, sqlite3.Error):
        return False
    finally:
        _remove(part, part_wal, part.with_name(part.name + "-shm"))


def _remove(*files: pathlib.Path) -> None:
    for f in files:
        with contextlib.suppress(FileNotFoundError):
            f.unlink()


#: Suffixed names tried after the plain stamp. A clock tie takes a second
#: name; a hundred taken names is not a tie, it is something else wrong.
NAME_ATTEMPTS = 100


def _reserve_name(backup_dir: pathlib.Path, stamp: str) -> pathlib.Path:
    """Create, and return, a backup file that did not exist a moment ago.

    B30: the microsecond stamp still ties on Windows, whose clock is coarser
    than a microsecond, and the second backup then CRASHED on the exclusive
    create. A tie now takes the next free name (`-1`, `-2`, ...). The create
    stays EXCLUSIVE, so a name that exists is skipped - never opened by sqlite
    and written over. Past NAME_ATTEMPTS it raises rather than looping.
    """
    for attempt in range(NAME_ATTEMPTS):
        suffix = f"-{attempt}" if attempt else ""
        candidate = backup_dir / f"rag_intelligence-{stamp}{suffix}.sqlite"
        try:
            with open(candidate, "xb"):
                pass
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError(
        f"no free backup name for stamp {stamp} in {backup_dir} "
        f"after {NAME_ATTEMPTS} attempts")


def verify(backup_path: str) -> dict:
    """integrity_check plus per-table row counts, so a restore drill can
    compare against the live database with real numbers."""
    conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    tables = {}
    for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%'"):
        tables[name] = conn.execute(
            f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
    conn.close()
    return {"ok": integrity == "ok", "integrity": integrity,
            "tables": tables}


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "backup":
        print(backup(sys.argv[2], sys.argv[3]))
    elif len(sys.argv) >= 3 and sys.argv[1] == "verify":
        print(verify(sys.argv[2]))
    else:
        print(__doc__)

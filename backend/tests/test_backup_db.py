"""The backup captures the WAL, stands alone, and survives a live writer."""
import datetime
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
import backup_db
from backup_db import backup, verify


def test_backup_captures_rows_still_sitting_in_the_wal(tmp_path):
    live = str(tmp_path / "live.sqlite")
    conn = sqlite3.connect(live)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE docs (id INTEGER)")
    conn.executemany("INSERT INTO docs VALUES (?)",
                     [(i,) for i in range(50)])
    conn.commit()  # committed, but living in -wal rather than the main file
    assert (tmp_path / "live.sqlite-wal").exists(), "precondition: WAL in use"
    out = backup(live, str(tmp_path))
    report = verify(out)
    assert report["ok"] and report["tables"]["docs"] == 50
    conn.close()


def test_backup_is_a_single_self_contained_file(tmp_path):
    """THE TEST THAT CAUGHT THE FIRST VERSION: the copy inherited WAL mode
    and grew its own sidecar, recreating the three-file trap."""
    live = str(tmp_path / "live.sqlite")
    c = sqlite3.connect(live)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t (x)")
    c.execute("INSERT INTO t VALUES (1)")
    c.commit()
    out = backup(live, str(tmp_path))
    assert not pathlib.Path(out + "-wal").exists()
    assert verify(out)["tables"]["t"] == 1
    c.close()


def test_backup_while_a_writer_holds_the_db(tmp_path):
    live = str(tmp_path / "live.sqlite")
    writer = sqlite3.connect(live)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE t (x)")
    writer.execute("INSERT INTO t VALUES (1)")
    writer.commit()
    out = backup(live, str(tmp_path))  # writer connection still open
    assert verify(out)["ok"]
    writer.close()


def test_a_backup_ends_while_the_app_goes_on_writing(tmp_path):
    """A copy in small steps starts over at every write and never ended beside the working app (25 Dec 2026)."""
    live = str(tmp_path / "live.sqlite")
    with sqlite3.connect(live) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (x)")
        c.executemany("INSERT INTO t VALUES (?)", ((b"x" * 4000,) for _ in range(20_000)))
    c.close()
    stop, made = threading.Event(), []

    def write():
        w = sqlite3.connect(live, timeout=30)
        while not stop.is_set():
            w.execute("INSERT INTO t VALUES (1)")
            w.commit()
            time.sleep(0.002)
        w.close()

    writer = threading.Thread(target=write)
    copier = threading.Thread(target=lambda: made.append(backup(live, str(tmp_path))))
    writer.start()
    copier.start()
    copier.join(20)
    ended = not copier.is_alive()
    stop.set()
    writer.join()
    copier.join()
    assert ended and verify(made[0])["tables"]["t"] >= 20_000


def test_verify_reports_counts_with_names(tmp_path):
    live = str(tmp_path / "live.sqlite")
    c = sqlite3.connect(live)
    c.execute("CREATE TABLE a (x)")
    c.execute("CREATE TABLE b (x)")
    c.executemany("INSERT INTO a VALUES (?)", [(1,), (2,)])
    c.commit()
    c.close()
    out = backup(live, str(tmp_path))
    assert verify(out)["tables"] == {"a": 2, "b": 0}


# ============================================ found by running it, 2026-09-19
#
# Two ways the first version lost data WITHOUT AN ERROR, both reproduced on
# this machine before they were fixed. For a backup tool, "succeeded" on the
# wrong contents is the worst available failure: the one moment anybody reads
# a backup is the moment the original is already gone.


def test_a_missing_source_is_refused_rather_than_created(tmp_path):
    """A ONE-LETTER TYPO BACKED UP NOTHING AND CALLED IT VERIFIED.
    `sqlite3.connect` CREATES a database at a path that does not exist, so
    `backup("rag_inteligence.sqlite", ...)` made an empty file at the typo,
    copied it, and `verify` reported ok=True with zero tables."""
    typo = tmp_path / "rag_inteligence.sqlite"

    with pytest.raises((FileNotFoundError, sqlite3.OperationalError)):
        backup(str(typo), str(tmp_path))

    assert not typo.exists(), "the backup CREATED the file it was asked to copy"


def test_a_source_with_no_tables_is_refused(tmp_path):
    """An empty database is never what a backup of this system should hold,
    and `integrity_check` passes on an empty file - so `verify`'s ok=True
    cannot be the only guard."""
    empty = tmp_path / "empty.sqlite"
    sqlite3.connect(empty).close()

    with pytest.raises(RuntimeError, match="no tables"):
        backup(str(empty), str(tmp_path))


def test_two_backups_in_the_same_second_never_overwrite_each_other(tmp_path):
    """THE FILENAME HAD ONE-SECOND RESOLUTION, and the second backup opened
    the first's file and wrote over it: A's 10 rows became B's 3. Reproduced
    before it was fixed."""
    a, b = tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    for path, rows in ((a, 10), (b, 3)):
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE t (x)")
        c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
        c.commit()
        c.close()

    out_a = backup(str(a), str(tmp_path))
    out_b = backup(str(b), str(tmp_path))

    assert out_a != out_b
    assert verify(out_a)["tables"]["t"] == 10, "the first backup was overwritten"
    assert verify(out_b)["tables"]["t"] == 3


def _db(path, rows):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE t (x)")
    c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    c.commit()
    c.close()
    return str(path)


@pytest.fixture
def frozen_clock(monkeypatch):
    """Every backup gets the SAME microsecond stamp: the Windows clock tie
    behind B30, made certain instead of left to chance."""
    fixed = datetime.datetime(2026, 9, 22, 12, 0, 0, 123456)
    monkeypatch.setattr(backup_db, "_dt", types.SimpleNamespace(
        datetime=types.SimpleNamespace(now=lambda: fixed)))
    return fixed.strftime("%Y%m%d-%H%M%S-%f")


def test_a_clock_tie_takes_the_next_name_and_every_backup_survives(tmp_path, frozen_clock):
    """B30: a second backup on the same stamp CRASHED with FileExistsError.
    It must take a free name instead, and still overwrite nothing."""
    sources = [_db(tmp_path / f"s{rows}.sqlite", rows) for rows in (10, 3, 7)]
    out = [backup(s, str(tmp_path)) for s in sources]

    assert [pathlib.Path(p).name for p in out] == [
        f"rag_intelligence-{frozen_clock}.sqlite",
        f"rag_intelligence-{frozen_clock}-1.sqlite",
        f"rag_intelligence-{frozen_clock}-2.sqlite",
    ]
    assert [verify(p)["tables"]["t"] for p in out] == [10, 3, 7], \
        "a tied backup was written over"


def test_a_name_already_taken_is_never_written_over(tmp_path, frozen_clock):
    """Whatever already holds the name - here, not even a database - is
    skipped untouched, byte for byte."""
    taken = tmp_path / f"rag_intelligence-{frozen_clock}.sqlite"
    taken.write_bytes(b"someone else's file")

    out = backup(_db(tmp_path / "live.sqlite", 4), str(tmp_path))

    assert taken.read_bytes() == b"someone else's file"
    assert pathlib.Path(out) != taken
    assert verify(out)["tables"]["t"] == 4


def test_running_out_of_names_fails_loudly_rather_than_looping(tmp_path, frozen_clock, monkeypatch):
    monkeypatch.setattr(backup_db, "NAME_ATTEMPTS", 2)
    for name in (f"rag_intelligence-{frozen_clock}.sqlite",
                 f"rag_intelligence-{frozen_clock}-1.sqlite"):
        (tmp_path / name).write_bytes(b"taken")

    with pytest.raises(FileExistsError, match="no free backup name"):
        backup(_db(tmp_path / "live.sqlite", 1), str(tmp_path))
    assert sorted(p.read_bytes() for p in tmp_path.glob("rag_intelligence-*")) \
        == [b"taken", b"taken"]


def test_a_backup_directory_that_does_not_exist_is_refused_by_name(tmp_path):
    """B41. It used to die inside `_reserve_name` with a bare
    FileNotFoundError naming a FILE nobody asked for - at exactly the moment
    a safety backup was being taken, before a destructive change. The refusal
    names the DIRECTORY, and the tool creates nothing on its own."""
    live = _db(tmp_path / "live.sqlite", 5)
    missing = tmp_path / "not_created_yet" / "nested"

    with pytest.raises(FileNotFoundError, match="no backup directory at"):
        backup(live, str(missing))

    assert str(missing) in _refusal(live, missing)
    assert not missing.exists(), "the tool created the directory it refused"


def test_the_refusal_comes_before_the_source_is_opened(tmp_path):
    """No sqlite handle is opened for a backup that is going to be refused:
    the destination is checked first, so nothing leaks on the failure path."""
    live = _db(tmp_path / "live.sqlite", 5)
    opened: list[str] = []
    real = sqlite3.connect

    def watched(*args, **kwargs):
        opened.append(str(args[0]))
        return real(*args, **kwargs)

    import backup_db
    backup_db.sqlite3.connect = watched
    try:
        with pytest.raises(FileNotFoundError):
            backup(live, str(tmp_path / "absent"))
    finally:
        backup_db.sqlite3.connect = real
    assert opened == [], f"a connection was opened before refusing: {opened}"


def _refusal(live: str, missing) -> str:
    try:
        backup(live, str(missing))
    except FileNotFoundError as exc:
        return str(exc)
    raise AssertionError("it did not refuse")


def test_the_source_is_never_written(tmp_path):
    """The live database is opened READ-ONLY. A backup tool holding a write
    handle on the thing it protects is one bug away from damaging it."""
    live = tmp_path / "live.sqlite"
    c = sqlite3.connect(live)
    c.execute("CREATE TABLE t (x)")
    c.execute("INSERT INTO t VALUES (1)")
    c.commit()
    c.close()
    before = live.read_bytes()

    backup(str(live), str(tmp_path))

    assert live.read_bytes() == before


# ---------------------------------------------------------------- one full copy a day, clones after it (owner, 25 Dec 2026)

mac = pytest.mark.skipif(sys.platform != "darwin", reason="clones are macOS files")


@pytest.fixture()
def live(tmp_path):
    """A database in WAL mode whose last rows still sit in the -wal file, its connection, and an empty backup folder."""
    path, folder = tmp_path / "live.sqlite", tmp_path / "backups"
    folder.mkdir()
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    yield path, conn, folder
    conn.close()


@pytest.fixture()
def clones(monkeypatch):
    """How many files were cloned; a plain copy stands in for the clone where the system has none."""
    made = []
    real = backup_db._clonefile if sys.platform == "darwin" else lambda a, b: pathlib.Path(b).write_bytes(pathlib.Path(a).read_bytes())

    def one(source, target):
        real(source, target)
        made.append(pathlib.Path(target).name)

    monkeypatch.setattr(backup_db, "_clonefile", one)
    monkeypatch.setattr(backup_db, "_nobody_has_it_open", lambda *_: True)  # the test's own connection stays open; asked for itself below
    return made


def _rows(path) -> int:
    return verify(str(path))["tables"]["t"]


def test_the_first_backup_of_a_day_is_a_full_copy_and_the_next_ones_are_clones(live, clones):
    path, conn, folder = live
    first = backup(str(path), str(folder))
    assert clones == []
    conn.execute("INSERT INTO t VALUES (2)")
    conn.commit()  # only in the -wal file
    second = backup(str(path), str(folder))
    assert len(clones) == 2  # the database and its -wal
    assert (_rows(first), _rows(second)) == (1, 2)
    assert next(folder.glob("full-copy-*.txt")).read_text().strip() == pathlib.Path(first).name  # never a clone
    assert sorted(p.name for p in folder.iterdir() if p.suffix != ".txt") == sorted(pathlib.Path(x).name for x in (first, second))


def test_what_is_written_later_never_reaches_a_clone(live, clones):
    path, conn, folder = live
    backup(str(path), str(folder))
    kept = pathlib.Path(backup(str(path), str(folder)))
    assert clones
    before = kept.read_bytes()
    conn.execute("DELETE FROM t")
    conn.execute("INSERT INTO t SELECT value FROM json_each('[5,6,7]')")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert kept.read_bytes() == before and _rows(kept) == 1


def test_the_source_and_its_wal_are_not_changed_by_a_clone(live, clones):
    path, _conn, folder = live
    backup(str(path), str(folder))
    wal = path.with_name(path.name + "-wal")
    before = path.read_bytes(), wal.read_bytes()
    backup(str(path), str(folder))
    assert clones and (path.read_bytes(), wal.read_bytes()) == before


@pytest.mark.parametrize("always", [False, True])
def test_a_write_between_the_two_clones_is_seen(live, clones, monkeypatch, always):
    """Once: it clones again. At every try: the ordinary copy is taken. Either way every committed row is there."""
    path, conn, folder = live
    backup(str(path), str(folder))
    plain, wrote = backup_db._clonefile, []

    def busy(source, target):
        plain(source, target)
        if not str(source).endswith("-wal") and (always or not wrote):
            wrote.append(1)
            conn.execute("INSERT INTO t VALUES (9)")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # the main file changes, and the -wal no longer fits the clone

    monkeypatch.setattr(backup_db, "_clonefile", busy)
    out = backup(str(path), str(folder))
    assert len(wrote) == (backup_db.CLONE_ATTEMPTS if always else 1)
    assert _rows(out) == 1 + len(wrote)
    assert not [p for p in folder.iterdir() if ".part" in p.name]


def test_a_disk_that_cannot_clone_gets_the_ordinary_copy(live, clones, monkeypatch):
    path, _conn, folder = live
    backup(str(path), str(folder))

    def no(*_):
        raise OSError("not supported")

    monkeypatch.setattr(backup_db, "_clonefile", no)
    assert _rows(backup(str(path), str(folder))) == 1
    assert not [p for p in folder.iterdir() if ".part" in p.name]


def test_an_unfinished_write_is_left_to_sqlite(live, clones):
    path, _conn, folder = live
    backup(str(path), str(folder))
    path.with_name(path.name + "-journal").write_bytes(b"")
    assert _rows(backup(str(path), str(folder))) == 1
    assert clones == []


def test_when_the_full_copy_is_gone_or_it_is_another_day_a_full_one_is_made_again(live, clones, monkeypatch):
    path, _conn, folder = live
    first = pathlib.Path(backup(str(path), str(folder)))
    first.unlink()
    backup(str(path), str(folder))
    assert clones == []
    backup(str(path), str(folder))
    assert len(clones) == 2
    note = next(folder.glob("full-copy-*.txt"))
    note.rename(folder / "full-copy-20200101.txt")
    backup(str(path), str(folder))
    assert len(clones) == 2


def test_a_clone_that_is_damaged_is_refused_like_any_backup(live, clones, monkeypatch):
    path, _conn, folder = live
    backup(str(path), str(folder))
    monkeypatch.setattr(backup_db, "verify", lambda _p: {"ok": False, "integrity": "bad"})
    with pytest.raises(RuntimeError, match="bad file"):
        backup(str(path), str(folder))


def test_a_clone_that_cannot_be_folded_into_one_file_gives_way_to_the_ordinary_copy(live, clones, monkeypatch):
    path, _conn, folder = live
    backup(str(path), str(folder))
    monkeypatch.setattr(backup_db, "_clonefile", lambda _s, target: pathlib.Path(target).write_bytes(b"no database" * 500))
    assert _rows(backup(str(path), str(folder))) == 1
    assert not [p for p in folder.iterdir() if ".part" in p.name]


def test_a_throwaway_copy_is_a_clone_and_never_counts_as_the_days_full_copy(live, clones):
    path, _conn, folder = live
    assert _rows(backup(str(path), str(folder), throwaway=True)) == 1
    assert len(clones) == 2 and not list(folder.glob("full-copy-*.txt"))
    backup(str(path), str(folder))
    assert len(clones) == 2  # the first real backup of the day is a full one


lsof = pytest.mark.skipif(shutil.which("lsof") is None, reason="needs lsof")


@pytest.fixture()
def counted(monkeypatch):
    """How often a clone was tried, with the real question who has the database open."""
    tried = []

    def one(source, target):
        tried.append(pathlib.Path(target).name)
        pathlib.Path(target).write_bytes(pathlib.Path(source).read_bytes())

    monkeypatch.setattr(backup_db, "_clonefile", one)
    return tried


@lsof
def test_a_database_that_a_program_has_open_is_never_cloned(tmp_path, counted):
    """The server died 3 s after its files had been cloned (25 Nov 2026)."""
    path, folder = pathlib.Path(_db(tmp_path / "live.sqlite", 3)), tmp_path / "backups"
    folder.mkdir()
    backup(str(path), str(folder))
    app = subprocess.Popen(
        [sys.executable, "-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=WAL'); c.execute('INSERT INTO t VALUES (9)'); c.commit(); print('up', flush=True); sys.stdin.read()", str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        assert app.stdout.readline().strip() == "up"
        assert _rows(backup(str(path), str(folder))) == 4
        assert _rows(backup(str(path), str(folder), throwaway=True)) == 4
        assert counted == []
    finally:
        app.communicate("")
    assert _rows(backup(str(path), str(folder))) == 4
    assert counted  # nobody has it open any more


@lsof
def test_a_connection_of_this_very_program_counts_too(live, counted):
    path, _conn, folder = live
    backup(str(path), str(folder))
    assert _rows(backup(str(path), str(folder))) == 1
    assert counted == []


@pytest.mark.parametrize("answer", ["", "p1\nf3\nn/somewhere/else\n", None])
def test_an_answer_that_proves_nothing_means_no_clone(tmp_path, counted, monkeypatch, answer):
    path, folder = _db(tmp_path / "live.sqlite", 3), tmp_path / "backups"
    folder.mkdir()
    backup(path, str(folder))

    def said(*_a, **_k):
        if answer is None:
            raise subprocess.TimeoutExpired("lsof", 60)
        return types.SimpleNamespace(stdout=answer, returncode=1)

    monkeypatch.setattr(backup_db.subprocess, "run", said)
    assert _rows(backup(path, str(folder))) == 3
    assert counted == []


@mac
def test_a_clone_takes_almost_no_room_of_its_own(tmp_path):
    path, folder = tmp_path / "live.sqlite", tmp_path / "backups"
    folder.mkdir()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x)")
    conn.executemany("INSERT INTO t VALUES (?)", [("w" * 1000,) for _ in range(20000)])
    conn.commit()
    conn.close()
    target = folder / "c"
    backup_db._clonefile(path, target)
    assert target.stat().st_ino != path.stat().st_ino and target.read_bytes() == path.read_bytes()

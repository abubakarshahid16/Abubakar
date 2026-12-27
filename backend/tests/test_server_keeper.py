"""The server's keeper: starts the app when it is down, never into an update, and proves its nightly backup."""

from __future__ import annotations

import json
import os
import plistlib
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import backup_data
import server_keeper as keeper


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    with sqlite3.connect(folder / "rag_intelligence.sqlite") as conn:
        conn.execute("CREATE TABLE documents(id TEXT)")
        conn.execute("INSERT INTO documents VALUES('a')")
    return folder


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Ports, programs and answers as the test sets them; the start command leaves an x in `started`, and by that the app is up."""
    state = {"up": False, "answers": True, "installing": False, "start_helps": True, "started": tmp_path / "started"}
    monkeypatch.setattr(keeper, "listening", lambda _port: state["up"] or (state["start_helps"] and state["started"].exists()))
    monkeypatch.setattr(keeper, "answers", lambda _url: state["answers"])
    monkeypatch.setattr(keeper, "installing", lambda: state["installing"])
    return state


def _watch(data, world, code=0):
    start = f"{sys.executable} -c \"import sys;open(r'{world['started']}','a').write('x');sys.exit({code})\""
    assert keeper.main(["watch", "--data-dir", str(data), "--start", start]) == 0
    return json.loads((data / "server_keeper" / "watch.json").read_text())


def _starts(world):
    return len(world["started"].read_text()) if world["started"].exists() else 0


def test_an_app_that_is_down_is_started(data, world):
    assert _watch(data, world)["did"] == "started the app"
    assert _starts(world) == 1


def test_a_start_that_brings_nothing_up_is_not_called_a_start(data, world):
    world["start_helps"] = False
    seen = _watch(data, world)
    assert seen["did"] == "the start ended well, but something is still down"
    assert "the pages: not running" in seen["problems"]


def test_an_app_that_runs_is_left_alone(data, world):
    world["up"] = True
    seen = _watch(data, world)
    assert (seen["did"], seen["problems"], _starts(world)) == ("nothing", [], 0)


def test_a_busy_app_is_reported_and_never_restarted(data, world):
    world.update(up=True, answers=False)
    assert "the app: running, but not answering" in _watch(data, world)["problems"]
    assert _starts(world) == 0


def test_nothing_is_started_into_an_update_or_a_pause(data, world):
    world["installing"] = True
    assert _watch(data, world)["did"] == "an update is being installed"
    world["installing"] = False
    (data / "server_keeper" / "PAUSED").touch()
    assert _watch(data, world)["did"] == "paused by a person"
    assert _starts(world) == 0


def test_a_start_that_keeps_failing_is_given_up_for_the_hour(data, world):
    world["start_helps"] = False
    for _ in range(keeper.MAX_STARTS):
        assert _watch(data, world, code=1)["did"] == "the start failed (exit 1)"
    assert _watch(data, world)["did"].startswith("gave up for now")
    assert _starts(world) == keeper.MAX_STARTS


def test_the_log_holds_only_changes(data, world):
    world["up"] = True
    _watch(data, world)
    _watch(data, world)
    assert len((data / "server_keeper" / "watch.log").read_text().splitlines()) == 1


@pytest.mark.parametrize(
    "command, runs",
    [
        ("/bin/bash /Users/x/live/install_live.sh abc", True),
        ("bash h-start.sh", True),
        ("/opt/lib/Python.app/Contents/MacOS/Python -I scripts/library_transfer.py --write", True),
        ("python3 -W ignore scripts/library_transfer.py --write", True),
        ("bash -o pipefail /x/install_live.sh abc", True),
        ("vim install_live.sh", False),
        ("tail -f install_live.sh.log", False),
        ("/x/.venv/bin/python /x/scripts/server_keeper.py watch --start bash /x/h-start.sh", False),
        ("/bin/zsh -c grep h-order13.sh notes", False),
        ("", False),
    ],
)
def test_an_update_is_seen_by_its_program_not_by_its_name(command, runs):
    assert keeper.is_installer(command) is runs


@pytest.mark.skipif(sys.platform == "win32", reason="a Mac's or Linux's process list")
def test_the_keeper_does_not_take_its_own_start_line_for_an_update(data, tmp_path):
    """The real program with the real process list: the start script has the name of an installer."""
    script = tmp_path / "h-start.sh"
    script.write_text(f"touch '{tmp_path}/ran'\n")
    subprocess.run(
        [sys.executable, keeper.__file__, "watch", "--data-dir", str(data), "--start", f"bash {script}", "--port", "1", "--pages-port", "2"], check=True, timeout=60
    )
    assert (tmp_path / "ran").exists()


def test_a_slow_start_is_not_doubled(data, world, monkeypatch):
    monkeypatch.setattr(keeper, "START_SECONDS", 0.5)
    slow = f"{sys.executable} -c 'import time; time.sleep(60)'"
    for said in ("the start takes long", "an earlier start is still at work"):
        assert keeper.main(["watch", "--data-dir", str(data), "--start", slow]) == 0
        seen = json.loads((data / "server_keeper" / "watch.json").read_text())
        assert seen["did"] == said
    assert len(seen["starts"]) == 1
    os.kill(seen["starter"], 9)


def test_when_the_programs_cannot_be_listed_nothing_is_started(monkeypatch):
    def broken(*_a, **_k):
        raise OSError

    monkeypatch.setattr(keeper.subprocess, "run", broken)
    assert keeper.installing()


@pytest.fixture
def _room(monkeypatch):
    monkeypatch.setattr(keeper, "LOW_DISK_GB", 0)


def _backup(data, root, *more):
    code = keeper.main(["backup", "--data-dir", str(data), "--backups", str(root), *more])
    return code, json.loads((data / "server_keeper" / "backup.json").read_text())


def test_the_nightly_backup_is_proven_and_seen_as_fresh(data, tmp_path, _room):
    root = tmp_path / "backups"
    root.mkdir()
    code, said = _backup(data, root)
    assert (code, said["failed"], said["done"]) == (0, None, ["backup", "retention"])
    assert keeper.last_backup_hours(root) == 0.0


def test_a_failed_second_copy_is_said_and_its_old_copies_stay(data, tmp_path, monkeypatch, _room):
    root, second, thinned = tmp_path / "backups", tmp_path / "second", []
    root.mkdir()
    second.mkdir()  # the same disk: backup_data refuses it as a second place
    monkeypatch.setattr(backup_data, "prune", lambda place, **_k: thinned.append(place))
    code, said = _backup(data, root, "--second", str(second))
    assert (code, said["failed"], thinned) == (1, "second copy: BackupError", [root])
    assert "backup: the last one failed at second copy: BackupError" in keeper.problems(data, root, 1, 2)


def test_an_interrupted_backup_does_not_count_as_one(data, tmp_path, _room):
    root = tmp_path / "backups"
    root.mkdir()
    assert _backup(data, root)[0] == 0
    made = next(root.iterdir())
    made.rename(made.with_name(made.name + backup_data.UNPROVEN))  # what a power cut during the drill leaves
    assert keeper.last_backup_hours(root) is None


def test_a_file_that_goes_away_while_the_size_is_taken_is_passed_over(data, monkeypatch):
    (data / "step.json").touch()
    real = Path.stat

    def stat(self, **kw):
        if self.name == "step.json":
            raise FileNotFoundError(self)
        return real(self, **kw)

    monkeypatch.setattr(Path, "is_file", lambda _p: True)
    monkeypatch.setattr(Path, "stat", stat)
    assert keeper.size_of(data) > 0


def test_a_full_disk_is_said_before_anything_is_copied(data, tmp_path, monkeypatch):
    root = tmp_path / "backups"
    root.mkdir()
    monkeypatch.setattr(keeper, "LOW_DISK_GB", 10**9)
    assert _backup(data, root)[1]["failed"] == "disk space: BackupError"
    assert not list(root.iterdir())


def test_the_agents_are_whole_and_the_app_outlives_the_keeper(data, tmp_path, capsys):
    (tmp_path / "b").mkdir()
    home, script = tmp_path / "home", tmp_path / "a b" / "start.sh"
    script.parent.mkdir()
    script.touch()
    args = ["--data-dir", str(data), "--backups", str(tmp_path / "b"), "--start", f"bash '{script}'", "--home", str(home)]
    assert keeper.main(["install", *args]) == 0
    assert capsys.readouterr().out.count("launchctl bootstrap") == 2
    kept = plistlib.loads(keeper.plist(home, keeper.KEEPER).read_bytes())
    assert kept["RunAtLoad"] and kept["AbandonProcessGroup"] and kept["StartInterval"] == 60
    assert kept["ProgramArguments"][-1] == f"bash '{script}'"
    assert plistlib.loads(keeper.plist(home, keeper.BACKUP).read_bytes())["StartCalendarInterval"] == {"Hour": 2, "Minute": 30}
    assert keeper.main(["uninstall", "--home", str(home)]) == 0
    assert not keeper.plist(home, keeper.KEEPER).exists()


def test_agents_for_a_start_script_that_is_not_there_are_refused(data, tmp_path):
    args = ["--data-dir", str(data), "--backups", str(tmp_path), "--start", "bash ~/nowhere/start.sh", "--home", str(tmp_path / "home")]
    assert keeper.main(["install", *args]) == 1
    assert not (tmp_path / "home").exists()


def test_a_missing_word_is_refused(data):
    with pytest.raises(SystemExit):
        keeper.main(["watch", "--data-dir", str(data)])

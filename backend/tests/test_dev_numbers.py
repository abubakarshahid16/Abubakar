"""scripts/dev_numbers.py counts changes, their size and what was rewritten, from the history of main alone."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
DAY = 86400
NOW = 1_800_000_000


def _load(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    for name in ("lessons", "repeat_blocks", "dev_numbers"):
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
    return module


def _git(root, when, *args):
    day = f"{when} +0000"
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_AUTHOR_DATE": day, "GIT_COMMITTER_DATE": day},
    )


def _change(root, when, files):
    _git(root, when, "checkout", "-q", "-b", "work")
    for name, text in files.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    _git(root, when, "add", "-A")
    _git(root, when, "commit", "-q", "-m", "a part")
    _git(root, when, "checkout", "-q", "main")
    _git(root, when, "merge", "-q", "--no-ff", "-m", "merge", "work")
    _git(root, when, "branch", "-q", "-D", "work")


def test_two_periods_beside_each_other(monkeypatch, tmp_path):
    numbers = _load(monkeypatch)
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, NOW - 20 * DAY, "init", "-q", "-b", "main")
    _git(root, NOW - 20 * DAY, "commit", "-q", "--allow-empty", "-m", "start")
    first = "".join(f"old {n}\n" for n in range(450))
    _change(
        root,
        NOW - 10 * DAY,
        {"backend/app/a.py": first, "backend/tests/test_a.py": "x\n" * 900},
    )
    # half of it is written anew three days ago, and a new file joins
    second = "".join(f"new {n}\n" for n in range(225)) + "".join(
        f"old {n}\n" for n in range(225, 450)
    )
    _change(
        root, NOW - 3 * DAY, {"backend/app/a.py": second, "frontend/src/B.tsx": "b\n"}
    )
    before, now = numbers.report(root, "main", 7, NOW).splitlines()
    assert (
        "1 changes, middle size 450" in before and "1 above 400, 0 above 1000" in before
    )
    assert "225 of 450 lines rewritten" in before
    assert "1 changes, middle size 226" in now and "0 of 226 lines rewritten" in now


def test_a_file_that_only_moved_is_neither_new_nor_rewritten(monkeypatch, tmp_path):
    numbers = _load(monkeypatch)
    _git(tmp_path, NOW - 9 * DAY, "init", "-q", "-b", "main")
    _git(tmp_path, NOW - 9 * DAY, "commit", "-q", "--allow-empty", "-m", "start")
    text = "".join(f"line {n}\n" for n in range(450))
    _change(tmp_path, NOW - 8 * DAY, {"backend/app/api/a.py": text})
    (tmp_path / "backend/app/api/a.py").unlink()
    _change(tmp_path, NOW - 2 * DAY, {"backend/app/b.py": text})
    before, now = numbers.report(tmp_path, "main", 7, NOW).splitlines()
    assert "0 of 450 lines rewritten" in before
    assert "1 changes" in now and "no app lines" in now


def test_an_empty_period_is_said_and_is_no_zero(monkeypatch, tmp_path):
    numbers = _load(monkeypatch)
    _git(tmp_path, NOW, "init", "-q", "-b", "main")
    _git(tmp_path, NOW, "commit", "-q", "--allow-empty", "-m", "start")
    assert numbers.report(tmp_path, "main", 7, NOW).splitlines() == [
        "before  no merged changes",
        "now     no merged changes",
    ]

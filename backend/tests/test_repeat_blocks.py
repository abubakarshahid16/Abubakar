"""scripts/repeat_blocks.py refuses a push that brings back a mistake we already made twice, and lets ordinary work through."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def B(monkeypatch, tmp_path):
    monkeypatch.setenv("SANAD_LESSONS_DIR", str(tmp_path / "learning"))
    for name in ("lessons", "repeat_blocks"):
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
    return module


def _git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _commit(root, name, text, message):
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    for n in range(8):
        _commit(
            root, "backend/app/letter_reply.py", f"X = {n}\n", f"Letters: repair {n}"
        )
        _commit(root, "backend/app/other.py", f"X = {n}\n", f"Other: change {n}")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(root, "checkout", "-q", "-b", "work")
    return root


@pytest.mark.parametrize(
    ("line", "stops"),
    [
        ("assert time.monotonic() - began < 5", True),
        ("assert found and time.perf_counter() - began <= 0.5", True),
        ("assert 2 > time.monotonic() - began", True),
        ("assert (\n        time.monotonic() - began < 2\n    ), 'slow'", True),
        ("took = time.perf_counter() - began\n    assert took < 2", True),
        ("assert time.process_time() - began < 1", False),
        ("assert time.monotonic() - began < 60", False),
        ("assert time.monotonic() - began < 2 * 60", False),
        ("assert time.monotonic() - began < 1e3", False),
        ("assert len(rows) < 3 and time.monotonic() - began < 60", False),
        ("assert time.monotonic() - began > 2", False),
        ("assert row['elapsed_seconds'] < 5", False),
        ("began = time.monotonic()", False),
    ],
)
def test_a_short_limit_on_the_wall_clock_stops(B, line, stops):
    source = f"def test_a():\n    {line}\n"
    assert bool(B.clock_in_a_test(source, set(range(1, 9)))) is stops
    assert B.clock_in_a_test(source, set()) == []  # an old line stops nothing


def test_the_same_name_in_another_test_is_another_thing(B):
    source = "def test_a():\n    took = time.monotonic() - began\n\n\ndef test_b():\n    assert took < 5\n"
    assert B.clock_in_a_test(source, set(range(1, 9))) == []


def test_only_the_new_lines_of_a_push_are_read(B, repo, capsys):
    old = "def test_a():\n    assert time.monotonic() - began < 5\n"
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "backend/tests/test_a.py", old, "Tests: old")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "-B", "work")
    _commit(
        repo,
        "backend/tests/test_a.py",
        old + "\n\ndef test_b():\n    pass\n",
        "Tests: another",
    )
    assert B.main(["--root", str(repo)]) == 0
    _commit(
        repo,
        "backend/tests/test_a.py",
        old + "\n\ndef test_b():\n    assert time.monotonic() - began < 1\n",
        "Tests: another",
    )
    assert B.main(["--root", str(repo)]) == 1
    assert "test_a.py line 6" in capsys.readouterr().out


def test_what_to_do_is_never_cut_off_by_the_push_check(B, repo, capsys):
    long = "An invented and very long title " * 8
    _git(repo, "checkout", "-q", "main")
    for n in range(9):
        for name in ("letter_a", "letter_b", "technical_query_c"):
            _commit(repo, f"backend/app/{name}.py", f"X = {n}\n", f"{long} {name} {n}")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "-B", "work")
    for name in ("letter_a", "letter_b", "technical_query_c"):
        _commit(repo, f"backend/app/{name}.py", "X = 99\n", "Letters: again")
    assert B.main(["--root", str(repo)]) == 1
    shown = capsys.readouterr().out.strip()[-1500:]
    assert "CHANGED AGAIN AND AGAIN" in shown and "Tried before:" in shown


def test_an_answer_file_changed_again_stops_until_a_commit_says_what_was_tried(
    B, repo, capsys
):
    _commit(repo, "backend/app/letter_reply.py", "X = 99\n", "Letters: one more repair")
    assert B.main(["--root", str(repo)]) == 1
    said = capsys.readouterr().out
    assert (
        "8 merged changes" in said
        and "Letters: repair 7" in said
        and "Tried before:" in said
    )
    assert (
        '"stopped_by": ["changed-again"]'
        in (B.lessons.folder() / "used.jsonl").read_text()
    )
    _git(
        repo,
        "commit",
        "-q",
        "--amend",
        "-m",
        "Letters: one more repair\n\nTried before: yes",
    )
    assert B.main(["--root", str(repo)]) == 1  # too short to say anything
    _git(
        repo,
        "commit",
        "-q",
        "--amend",
        "-m",
        "Letters: one more repair\n\nTried before: two word lists; now the clause itself is compared",
    )
    assert B.main(["--root", str(repo)]) == 0


def test_a_file_that_decides_no_answer_and_a_quiet_answer_file_go_through(B, repo):
    _commit(repo, "backend/app/other.py", "X = 99\n", "Other: change")
    _commit(repo, "backend/app/letter_new.py", "X = 1\n", "Letters: a new part")
    assert B.main(["--root", str(repo)]) == 0


@pytest.mark.parametrize(
    ("lines", "message", "code", "said"),
    [
        (300, "Pages: a part", 0, ""),
        (401, "Pages: a part", 0, "WARNING (not a stop): 401"),
        (1001, "Pages: everything", 1, "TOO LARGE: 1001"),
        (1001, "Pages: everything\n\nLarge change: yes", 1, "TOO LARGE"),
        (
            1001,
            "Pages: joined\n\nLarge change: a joined release of parts already reviewed",
            0,
            "WARNING",
        ),
    ],
)
def test_a_change_too_large_to_review_stops_until_a_commit_says_why(
    B, repo, capsys, lines, message, code, said
):
    text = "x\n" * lines
    _commit(repo, "backend/tests/test_big.py", "\n" * 2000, "Tests: do not count")
    _commit(repo, "frontend/src/Big.test.tsx", "\n" * 2000, "Tests: do not count")
    _commit(repo, "frontend/src/Big.tsx", text, message)
    assert B.main(["--root", str(repo)]) == code
    out = capsys.readouterr().out
    assert said in out if said else not out


def test_app_code_is_told_from_tests(B):
    for name in ("backend/app/admin_test_accounts.py", "backend/app/latest.py"):
        assert B.APP.search(name)
    for name in ("frontend/src/test/setup.ts", "frontend/src/A.test.tsx"):
        assert not B.APP.search(name)


def test_the_push_check_runs_it_only_where_it_has_something_to_read(B, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "guard_for_blocks", SCRIPTS / "pre_push_guard.py"
    )
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    def steps(file):
        return [s[0] for s in guard.plan([file], None, tmp_path)]

    assert "no mistake that came back" in steps("backend/app/technical_query_direct.py")
    assert "no mistake that came back" in steps("backend/tests/test_a.py")
    assert "no mistake that came back" in steps("frontend/src/App.tsx")
    assert "no mistake that came back" not in steps("README.md")

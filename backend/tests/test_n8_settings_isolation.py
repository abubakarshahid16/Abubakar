"""A test cannot leave the process settings changed for the tests after it.

Found on the Mac: 150 to 200 tests failed in a full run that passed alone, because
some test assigned `settings.<field>` and never put it back (the bench scripts'
`main()` did it through `use_settings_of`, with the main checkout's real `.env`).
The two tests below run in file order on one worker: the first changes a path, a
switch and a host list on purpose, the second must see the original values.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
INNER = Path(__file__).resolve().parent / "n8_inner_settings_leak.py"


def test_a_test_cannot_leave_the_settings_changed_for_the_next_one():
    """Step a changes settings on purpose and step b must see the originals. They need ONE process in file
    order; under `pytest -n auto` two tests of a file can land on different workers (CI shard 2/3, 22 Dec
    2026: b ran alone, KeyError), so they run here as a serial child process of their own."""
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", str(INNER)],
        capture_output=True, text=True, cwd=INNER.parent.parent, timeout=300,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout[-1500:] + out.stderr[-500:]
    assert "2 passed" in out.stdout, out.stdout[-500:]


def test_bench_main_under_pytest_does_not_look_for_a_real_env_file(
    monkeypatch, tmp_path
):
    """In a checkout with no backend/.env (a git worktree), `_settings_file` asked git for the
    MAIN checkout and returned its real `.env`. Under pytest it must answer None without asking."""
    spec = importlib.util.spec_from_file_location(
        "bench_script_n8", REPO / "scripts" / "crs_bench.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "REPO", tmp_path)  # a checkout with no backend/.env

    def refuse(*a, **k):
        raise AssertionError("looked for the main checkout's .env: " + repr(a))

    monkeypatch.setattr(subprocess, "run", refuse)
    assert script._settings_file(None) is None
    given = tmp_path / "given.env"  # an explicit file is still honoured
    assert script._settings_file(str(given)) == given

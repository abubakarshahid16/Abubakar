"""Every test file runs in exactly one CI shard, and the shards take about the same time."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import ci_shard_files as sf  # noqa: E402

BACKEND = REPO / "backend"


def test_every_test_file_is_in_exactly_one_shard():
    dealt = [f for n in range(1, 13) for f in sf.shard_files(f"{n}/12")]
    assert len(dealt) > 1000
    assert sorted(dealt) == sf.test_files(BACKEND / "tests")


def test_another_process_works_out_the_same_split():
    code = "import ci_shard_files as s; print(*sorted(f.name for f in s.shard_files('5/12')))"
    other = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO / "scripts",
        env={**os.environ, "PYTHONHASHSEED": "7"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert other.stdout.split() == sorted(f.name for f in sf.shard_files("5/12"))


def test_only_the_shards_own_files_are_collected():
    mine = sf.shard_files("5/12")
    config = SimpleNamespace(_ci_shard_files=mine)
    other = next(f for f in sf.test_files(BACKEND / "tests") if f not in mine)
    assert sf.pytest_ignore_collect(next(iter(mine)), config) is None
    assert sf.pytest_ignore_collect(other, config) is True
    assert sf.pytest_ignore_collect(BACKEND / "tests" / "conftest.py", config) is None
    assert sf.pytest_ignore_collect(BACKEND / "tests", config) is None


@pytest.mark.parametrize("shard", ["", "0/12", "13/12", "3", "3/12x", "all"])
def test_a_wrong_shard_is_an_error_not_the_whole_suite(shard, monkeypatch):
    monkeypatch.setenv("CI_SHARD", shard)
    with pytest.raises(pytest.UsageError):
        sf.pytest_configure(SimpleNamespace())


def test_the_work_is_even_and_group_one_has_room_for_the_audit():
    cost = {f"tests/test_{n}.py": float(n % 17 + 1) for n in range(300)}
    groups = sf.deal(cost, 12, head_start=50)
    load = [sum(cost[f] for f in g) for g in groups]
    load[0] += 50
    assert max(load) - min(load) <= max(cost.values())


def test_a_file_nobody_timed_costs_its_tests_times_the_average():
    text = "def test_a(): ...\n\nclass T:\n    async def test_b(self): ...\n\ndef helper(): ...\n"
    cost = sf.costs(
        ["tests/test_new.py", "tests/test_old.py"],
        lambda f: text,
        {
            "tests/test_old.py::test_x": 2.0,
            "tests/test_old.py::test_y[a::b]": 4.0,
            "tests/test_old.py::test_y[c]": 3.0,
        },
    )
    assert cost["tests/test_old.py"] == pytest.approx(9.0 + sf.PER_FILE)
    assert cost["tests/test_new.py"] == pytest.approx(2 * 3.0 + sf.PER_FILE)

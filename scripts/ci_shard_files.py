"""The test files one CI shard runs: whole files, dealt out by measured time.

    cd backend && CI_SHARD=3/12 PYTHONPATH=../scripts:tests python -m pytest -p ci_shard_files

A pytest plugin. pytest-split picks a shard's tests AFTER every xdist worker has
collected the whole suite: about 45 of a shard's 210 seconds (24 Dec 2026, 53,390
tests). This one skips the other shards' files before they are imported. (Naming the
files on the command line is no faster: pytest lists the whole folder again for each.)

Every process works this out alone, from the same checkout and the same durations
file, so the answer must not depend on anything else. Nothing here is trusted to be
right: `scripts/ci_test_ids.py compare` fails the required check when a collected
test ran in no shard or in two.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
#: Seconds to import one test file, on top of its tests.
PER_FILE = 0.05
#: Group 1 also collects the whole suite once, for the audit. In test seconds: that
#: step is one process, the tests run on four workers.
AUDIT = 14 * 4


def test_files(tests: Path) -> list[Path]:
    """What pytest collects by default (python_files: test_*.py and *_test.py)."""
    return sorted({*tests.rglob("test_*.py"), *tests.rglob("*_test.py")})


def costs(files: list[str], text_of, durations: dict[str, float]) -> dict[str, float]:
    """Seconds per file. A file nobody timed yet costs its number of tests x the average."""
    timed: dict[str, float] = {}
    for test, seconds in durations.items():
        name = test.split("::")[0]
        timed[name] = timed.get(name, 0.0) + seconds
    average = sum(durations.values()) / len(durations) if durations else 1.0
    return {
        f: PER_FILE
        + (
            timed[f]
            if f in timed
            else average
            * len(re.findall(r"^\s*(?:async )?def test_", text_of(f), re.M))
        )
        for f in files
    }


def deal(
    cost: dict[str, float], splits: int, head_start: float = AUDIT
) -> list[list[str]]:
    """The longest file first, each to the group with the least work so far."""
    load = [head_start, *[0.0] * (splits - 1)]
    groups: list[list[str]] = [[] for _ in range(splits)]
    for name in sorted(cost, key=lambda n: (-cost[n], n)):
        n = load.index(min(load))
        groups[n].append(name)
        load[n] += cost[name]
    return [sorted(g) for g in groups]


def shard_files(shard: str, backend: Path = BACKEND) -> set[Path]:
    """The files of shard "3/12". Anything else in CI_SHARD is an error, never "all"."""
    m = re.fullmatch(r"(\d+)/(\d+)", shard)
    if not m or not 1 <= int(m[1]) <= int(m[2]):
        raise pytest.UsageError(f"CI_SHARD must look like 3/12, not {shard!r}")
    files = [p.relative_to(backend).as_posix() for p in test_files(backend / "tests")]
    durations = json.loads((backend / ".test_durations").read_text(encoding="utf-8"))
    cost = costs(files, lambda f: (backend / f).read_text(encoding="utf-8"), durations)
    return {backend / f for f in deal(cost, int(m[2]))[int(m[1]) - 1]}


def pytest_configure(config):
    shard = os.environ.get("CI_SHARD")
    if not shard:
        raise pytest.UsageError("-p ci_shard_files needs CI_SHARD, e.g. CI_SHARD=3/12")
    config._ci_shard_files = shard_files(shard)


def pytest_ignore_collect(collection_path, config):
    """True skips a test file of another shard; None leaves the rest to pytest."""
    name = collection_path.name
    if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
        return None if collection_path in config._ci_shard_files else True
    return None

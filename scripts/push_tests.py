"""The few tests the push check runs: its fixed list (given as arguments) and, after them, the learned ones of `lessons.py`, for 15 seconds at most.

In a checkout without the staged search models the tests' own stop (tests/conftest.py) would refuse them all, so until 28 Dec 2026 a cloud session
pushed without them and heard it from GitHub. Here they run; one that then really asks for a model is left to GitHub and does not stop the push.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons

SECONDS = 15


class Push:
    def __init__(self, fixed: set[str], models: bool):
        self.fixed, self.models, self.spent = fixed, models, 0.0
        self.ran: set[str] = set()
        self.failed: set[str] = set()

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self, session):
        for plugin in session.config.pluginmanager.get_plugins():
            if not self.models and hasattr(plugin, "REQUIRED_MODEL_FILES"):
                plugin.REQUIRED_MODEL_FILES = ()

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_protocol(self, item):
        started = time.monotonic()
        done = yield
        if item.nodeid.split("[")[0] not in self.fixed:
            self.spent += time.monotonic() - started
        return done

    def pytest_runtest_setup(self, item):
        if item.nodeid.split("[")[0] not in self.fixed and self.spent > SECONDS:
            pytest.skip("the time of the push check is used up; GitHub runs it")

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item):
        report = yield
        name = item.nodeid.split("[")[0]
        if report.failed and not self.models and "not staged" in str(report.longrepr):
            report.outcome, report.longrepr = "skipped", (item.nodeid, 0, "needs a search model; GitHub runs it")
        if report.when == "call" and not report.skipped:
            self.ran.add(name)
        if report.failed:
            self.failed.add(name)
        return report


def main(fixed: list[str]) -> int:
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX"):
        os.environ.pop(name, None)  # git sets them for a hook; a test that makes its own small repository would write into ours
    backend = lessons.REPO / "backend"
    lessons.refresh()
    learned = [one["test"] for one in lessons.lessons() if one["test"] not in fixed]
    push = Push(set(fixed), (backend / "models" / "e5-small").is_dir())
    code = int(pytest.main(["-q", "--no-header", *fixed, *learned], plugins=[push]))
    print(f"{len(push.ran - push.fixed)} of {len(learned)} learned tests ran")
    lessons.used(sorted(push.ran & set(learned)), sorted(push.failed))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

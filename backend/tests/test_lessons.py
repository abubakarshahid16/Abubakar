"""scripts/lessons.py learns from red GitHub runs which tests send branches back, and scripts/push_tests.py runs them before a push."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def L(monkeypatch, tmp_path):
    monkeypatch.setenv("SANAD_LESSONS_DIR", str(tmp_path / "learning"))
    module = _load("lessons")
    monkeypatch.setitem(sys.modules, "lessons", module)
    return module


def _root(tmp_path, clock=""):
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "backend" / "tests" / "test_a.py").write_text(f"def test_list():\n    assert True{clock}\n\n\ndef test_other():\n    pass\n")
    return tmp_path


def _runs(n, test="tests/test_a.py::test_list", files=("docs/flags.md",)):
    return {"runs": {str(i): [f"b{i}", "2026-12-20", [test], list(files)] for i in range(n)}}


def test_three_branches_make_a_lesson_two_do_not_and_the_forgotten_file_is_named(L, tmp_path):
    root = _root(tmp_path)
    assert L.lessons(_runs(2), root) == []
    assert L.lessons(_runs(3), root) == [{"test": "tests/test_a.py::test_list", "branches": 3, "last": "2026-12-20", "forgot": ["docs/flags.md"]}]
    same = _runs(3)
    for one in same["runs"].values():
        one[0] = "b"
    assert L.lessons(same, root) == []  # one branch, red three times


def test_a_test_that_is_gone_or_measures_time_is_no_lesson(L, tmp_path):
    root = _root(tmp_path, "  # time.monotonic()")
    assert L.lessons(_runs(3), root) == [] == L.lessons(_runs(3, "tests/test_a.py::test_gone"), root)


def test_it_learns_from_github_keeps_names_only_and_reads_a_run_once(L, monkeypatch):
    asked = []

    def gh(path, until):
        asked.append(path)
        if "status=failure" in path:
            return json.dumps({"workflow_runs": [{"id": 7, "head_branch": "b", "head_sha": "r", "created_at": "2026-12-20T01:00:00Z"}]})
        if "status=success" in path:
            return json.dumps({"workflow_runs": [{"id": 8, "head_branch": "b", "head_sha": "g", "created_at": "2026-12-20T02:00:00Z"}]})
        if "/jobs?" in path:
            return json.dumps({"jobs": [{"id": 1, "name": "backend shard 1/12", "conclusion": "failure"}, {"id": 2, "name": "backend shard 2/12", "conclusion": "success"}]})
        if "/logs" in path:
            return "x FAILED tests/test_a.py::test_list[case] - AssertionError: an invented secret"
        return json.dumps({"files": [{"filename": "docs/flags.md"}]})

    monkeypatch.setattr(L, "_gh", gh)
    now = dt.datetime(2026, 12, 21, tzinfo=dt.UTC)
    assert L.learn(now)["runs"] == {"7": ["b", "2026-12-20", ["tests/test_a.py::test_list"], ["docs/flags.md"]]}
    assert "secret" not in (L.folder() / "red-runs.json").read_text()
    asked.clear()
    L.learn(now)
    assert not any("/logs" in a for a in asked)


def test_a_slow_github_keeps_what_was_read_and_the_next_push_reads_on(L, monkeypatch):
    monkeypatch.setattr(L, "_red_tests", lambda run, until: ["tests/test_a.py::test_list"])
    monkeypatch.setattr(L, "_gh", lambda path, until: json.dumps({"workflow_runs": [{"id": 7, "head_branch": "b", "head_sha": "r", "created_at": "2026-12-20T01:00:00Z"}] if "failure" in path else []}))
    now = dt.datetime(2026, 12, 21, tzinfo=dt.UTC)
    late = L.learn(now, patience=0)
    assert list(late["runs"]) == ["7"] and "read_at" not in late
    assert "read_at" in L.learn(now)


def test_a_test_in_another_class_now_is_no_lesson(L, tmp_path):
    root = _root(tmp_path)
    (root / "backend/tests/test_b.py").write_text("class TestNew:\n    def test_in(self):\n        pass\n")
    assert L.lessons(_runs(3, "tests/test_b.py::TestNew::test_in"), root)
    assert L.lessons(_runs(3, "tests/test_b.py::TestOld::test_in"), root) == [] == L.lessons(_runs(3, "tests/test_b.py::test_in"), root)


def test_a_broken_line_hides_no_other_mistake(L):
    L.mistake("page", "A button did nothing.", "Trace the click.")
    with (L.folder() / "mistakes.jsonl").open("ab") as f:
        f.write(b'{"kind": "pa\xc3\n')
    assert "NOT THE FIRST TIME" in L.mistake("page", "Another button.", "")


def test_github_away_never_stops_a_push(L, monkeypatch, capsys):
    def away(path, until):
        raise OSError("away")

    monkeypatch.setattr(L, "_gh", away)
    L.refresh()
    assert "no new lessons" in capsys.readouterr().out


def test_a_mistake_of_the_same_kind_is_said_at_once_with_its_rule(L):
    assert "first of the kind" in L.mistake("unfair-test", "The copy had not read the forms.", "Count the read files first.")
    second = L.mistake("unfair-test", "The copy was older.", "")
    assert "NOT THE FIRST TIME: mistake 2" in second and "Count the read files first." in second
    assert "2 times unfair-test" in L.show()


@pytest.mark.parametrize(("models", "stops"), [(False, set()), (True, {"tests/test_a.py::test_needs_a_model"})])
def test_a_test_that_needs_an_absent_model_is_left_to_github_a_real_failure_stops(L, monkeypatch, tmp_path, models, stops):
    push = _load("push_tests")
    file = tmp_path / "tests" / "test_a.py"
    file.parent.mkdir()
    file.write_text("def test_needs_a_model():\n    raise FileNotFoundError('tokenizer not staged at x')\n\n\ndef test_wrong():\n    assert 1 == 2\n")
    monkeypatch.chdir(tmp_path)
    watch = push.Push(set(), models)
    code = pytest.main(["-q", "-p", "no:cacheprovider", "--import-mode=importlib", "--rootdir", str(tmp_path), str(file)], plugins=[watch])
    assert code == 1 and watch.failed == {"tests/test_a.py::test_wrong"} | stops

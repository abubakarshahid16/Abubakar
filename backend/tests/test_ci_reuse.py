"""`scripts/ci_reuse.py`: main reuses a pull request's full run only on proof."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "ci_reuse", ROOT / "scripts" / "ci_reuse.py"
)
reuse = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reuse)

TREE, HEAD = "a" * 40, "b" * 40
RUN = {
    "event": "pull_request",
    "path": reuse.WORKFLOW,
    "status": "completed",
    "conclusion": "success",
    "html_url": "the run",
}


def artifact(**origin):
    run = {"id": 7, "head_sha": HEAD, "repository_id": 1, "head_repository_id": 1}
    return {
        "name": reuse.ARTIFACT + TREE,
        "expired": False,
        "workflow_run": {**run, **origin},
    }


def test_the_same_files_passed_in_the_merged_pull_request_are_reused():
    assert reuse.proof([artifact()], TREE, HEAD, lambda _: RUN) == ("reused", "the run")


@pytest.mark.parametrize(
    "item, run",
    [
        ({**artifact(), "name": reuse.ARTIFACT + "c" * 40}, RUN),  # other files
        ({**artifact(), "expired": True}, RUN),
        (artifact(head_sha="c" * 40), RUN),  # another pull request's head
        (artifact(head_repository_id=2), RUN),  # a fork
        (artifact(repository_id=None, head_repository_id=None), RUN),
        (artifact(), {**RUN, "conclusion": "failure"}),
        (artifact(), {**RUN, "conclusion": "cancelled"}),
        (artifact(), {**RUN, "event": "push"}),
        (artifact(), {**RUN, "path": ".github/workflows/other.yml"}),
    ],
)
def test_anything_else_proves_nothing(item, run):
    assert reuse.proof([item], TREE, HEAD, lambda _: run)[0] == "full"
    assert reuse.proof([], TREE, HEAD, lambda _: run)[0] == "full"


def test_a_run_still_closing_is_waited_for():
    run = {**RUN, "status": "in_progress", "conclusion": None}
    assert reuse.proof([artifact()], TREE, HEAD, lambda _: run)[0] == "wait"


@pytest.fixture
def merged(tmp_path, monkeypatch):
    """A repository whose HEAD merges one branch; returns a function that makes it."""

    def git(*args):
        base = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*base, *args], cwd=tmp_path, check=True, capture_output=True)

    def make(changed: str, merge: bool = True):
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "base")
        git("checkout", "-q", "-b", "work")
        (tmp_path / changed).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / changed).write_text("x", encoding="utf-8")
        git("add", ".")
        git("commit", "-q", "-m", "work")
        if merge:
            git("checkout", "-q", "main")
            git("merge", "-q", "--no-ff", "-m", "merge", "work")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(reuse, "WAITS", ())
    out = tmp_path.parent / f"{tmp_path.name}-out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    make.out = out
    return make


def _api_for_head(path: str) -> dict:
    if path.startswith("actions/runs/"):
        return RUN
    if path.startswith("actions/workflows/"):
        return {"total_count": 0}
    item = artifact(head_sha=reuse._git("rev-parse", "HEAD^2"))
    tree = reuse._git("rev-parse", "HEAD^{tree}")
    return {"artifacts": [{**item, "name": reuse.ARTIFACT + tree}]}


def test_a_merge_with_proof_is_reused(merged, monkeypatch):
    merged("backend/app/thing.py")
    monkeypatch.setattr(reuse, "_api", _api_for_head)
    assert reuse.main() == 0
    assert merged.out.read_text(encoding="utf-8") == "full=reused\n"


def test_a_merge_before_the_proof_is_written_waits_for_it(merged, monkeypatch):
    merged("backend/app/thing.py")
    asked = []

    def api(path):
        if path.startswith("actions/artifacts"):
            asked.append(path)
            if len(asked) == 1:
                return {"artifacts": []}
        if path.startswith("actions/workflows/"):
            return {"total_count": 1}
        return _api_for_head(path)

    monkeypatch.setattr(reuse, "WAITS", (0,))
    monkeypatch.setattr(reuse, "_api", api)
    reuse.main()
    assert len(asked) == 2
    assert merged.out.read_text(encoding="utf-8") == "full=reused\n"


@pytest.mark.parametrize("changed", sorted(reuse.ALWAYS_FULL))
def test_a_change_to_what_the_runners_install_runs_everything(
    merged, monkeypatch, changed
):
    assert (ROOT / changed).is_file()
    merged(changed)
    monkeypatch.setattr(reuse, "_api", _api_for_head)
    reuse.main()
    assert merged.out.read_text(encoding="utf-8") == "full=true\n"


def test_a_plain_commit_or_an_api_error_runs_everything(merged, monkeypatch):
    def broken(path):
        raise OSError("no answer")

    merged("a.txt", merge=False)
    monkeypatch.setattr(reuse, "_api", broken)
    reuse.main()
    assert merged.out.read_text(encoding="utf-8") == "full=true\n"


def test_an_api_error_on_a_merge_runs_everything(merged, monkeypatch):
    def broken(path):
        raise OSError("no answer")

    merged("a.txt")
    monkeypatch.setattr(reuse, "_api", broken)
    reuse.main()
    assert merged.out.read_text(encoding="utf-8") == "full=true\n"

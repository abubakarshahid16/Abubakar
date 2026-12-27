"""What ECC's learning may write down: code steps only, never content (scripts/ecc_dev/observe_filter.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ecc_dev"))

from observe_filter import reduced

SECRET_TEXT = "INVENTED CONTENT 123"


def step(root: Path, tool: str, given: dict, phase: str = "PostToolUse", **more: object) -> dict | None:
    return reduced({"hook_event_name": phase, "tool_name": tool, "tool_input": given, "cwd": str(root),
                    "session_id": "s", "tool_response": {"stdout": SECRET_TEXT}, **more}, root)


def test_a_failed_test_run_keeps_its_error(tmp_path: Path) -> None:
    kept = step(tmp_path, "Bash", {"command": "cd backend && python -m pytest tests/test_x.py -q 2>&1 | tail -5"},
                "PostToolUseFailure", error="ModuleNotFoundError: app")
    assert kept and kept["tool_response"] == "failed: ModuleNotFoundError: app"
    assert kept["hook_event_name"] == "PostToolUse"


@pytest.mark.parametrize("command", ["cat notes.md", "git show HEAD", "git diff", "git log -p", "python x.py",
                                     "git status; cat notes.md", "git status && cat notes.md",
                                     "ruff check . | cat notes.md", "git add $(cat notes.md)", "git status\ncat notes.md",
                                     "git status -v", "git commit -vm x", "git add -p", "git checkout --patch"])
def test_other_output_is_never_kept(tmp_path: Path, command: str) -> None:
    kept = step(tmp_path, "Bash", {"command": command})
    assert kept and SECRET_TEXT not in str(kept)


def test_file_content_and_edits_are_never_kept(tmp_path: Path) -> None:
    path = str(tmp_path / "backend" / "app" / "x.py")
    for tool in ("Read", "Edit", "Write"):
        kept = step(tmp_path, tool, {"file_path": path, "content": SECRET_TEXT, "new_string": SECRET_TEXT})
        assert kept and SECRET_TEXT not in str(kept)
        assert kept["tool_input"] == {"file_path": "backend/app/x.py"}


@pytest.mark.parametrize("command", [
    "sqlite3 x 'select 1'", "ls backend/data/uploads", "cat backend/.env", "python read.py paper.pdf",
    "ls /Users/someone/project", "ls ~/Downloads", "ls ../other", "cat $HOME/x", "cp a.docx b.docx",
    "cat //Users/x/notes.txt", "cd .. && git status --porcelain ../x", "curl -u a:b https://h.invalid",
])
def test_steps_on_papers_data_or_outside_are_dropped_whole(tmp_path: Path, command: str) -> None:
    assert step(tmp_path, "Bash", {"command": command}) is None


def test_other_tools_and_other_folders_are_dropped(tmp_path: Path) -> None:
    assert step(tmp_path, "mcp__mail__read", {"id": "1"}) is None
    assert step(tmp_path, "Grep", {"pattern": SECRET_TEXT}) is None
    assert step(tmp_path, "Read", {"file_path": "/etc/hosts"}) is None
    assert step(tmp_path / "dev", "Bash", {"command": "git status"}, cwd=str(tmp_path / "live")) is None


def test_a_script_inside_a_command_is_cut_to_its_first_line(tmp_path: Path) -> None:
    kept = step(tmp_path, "Bash", {"command": f"python3 - <<'E'\nprint('{SECRET_TEXT}')\nE"}, "PreToolUse")
    assert kept and SECRET_TEXT not in str(kept)


@pytest.mark.parametrize("command", ["sshpass -p INVENTEDpass99 ssh h", "cd .. && cat notes.md INVENTEDpass99",
                                     "cd && cat INVENTEDpass99", "grep INVENTEDpass99 notes.md"])
def test_of_an_unknown_command_only_the_program_is_kept(tmp_path: Path, command: str) -> None:
    kept = step(tmp_path, "Bash", {"command": command})
    assert kept and kept["tool_input"] == {"command": command.split()[0]} and kept["tool_response"] == "done"


def test_a_command_that_starts_with_a_setting_is_dropped(tmp_path: Path) -> None:
    assert step(tmp_path, "Bash", {"command": "DB_PASS=INVENTEDpass99 ./x"}) is None

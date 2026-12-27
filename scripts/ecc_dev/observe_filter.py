"""Stands in front of ECC's learning: decides what it may write down.

ECC's own recorder stores up to 5,000 characters of every step's input and output. This filter passes on
only steps of code work inside the development folder: which tool, which file or known command, and the end of
the output of known test and git commands; of any other command only the program's name. Never the content of a file, an edit, a search or a connector.
A step that names a paper, a database, a data folder or a place outside the folder is dropped whole.

Used by the hooks that `ecc_dev.py on` writes. Any doubt or fault means: nothing is recorded, and the
session goes on.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

OUTPUT_LIMIT = 1500
FILE_TOOLS = {"Read", "Edit", "Write", "MultiEdit"}
KNOWN_COMMAND = re.compile(
    r"\s*(?:cd [\w-]+(?:/[\w-]+)* && )?(?:npx --no-install )?"
    r"(?:git (?:add|commit|push|pull|fetch|merge|rebase|checkout|switch|status|worktree)|ruff|pytest|python3? -m pytest"
    r"|npm (?:run|test|ci)|vitest|tsc)\b[^|;&<>`$\r\n]*(?:2>&1)?(?:[ ]*\|[ ]*(?:tail|head)(?: -[\w ]+)?)?[ ]*"
)
SHOWS_CONTENT = re.compile(r"\bgit\b.*\s(?:-\w*[pv]\w*|--patch|--verbose)\b")
PROGRAM = re.compile(r"\s*([a-z][a-z0-9_.-]*)(?=\s|$)")
CLOSED = re.compile(
    r"\.env\b|\.(?:db|sqlite3?|pdf|docx?|xlsx?|xlsm|csv|eml|msg|zip|jsonl)\b|sqlite3|\bdata/|/data\b|uploads|inbox|backups?\b"
    r"|downloads|onedrive|\bexam|trial-data|mcp_host|password|secret|token|keychain|~|\$HOME|\.\./|://|//",
    re.IGNORECASE,
)
ABSOLUTE = re.compile(r"(?<![\w.:/-])/(?!dev/null)[A-Za-z][\w.+-]*(?:/[^\s\"';|&)]*)?")


def reduced(event: dict, root: Path) -> dict | None:
    """The event as ECC may store it, or None when nothing may be stored."""
    phase = event.get("hook_event_name")
    tool = event.get("tool_name")
    given = event.get("tool_input")
    if phase not in {"PreToolUse", "PostToolUse", "PostToolUseFailure"} or not isinstance(given, dict):
        return None
    if not inside(str(event.get("cwd") or ""), root):
        return None
    if tool == "Bash":
        what = str(given.get("command") or "")
        named = ABSOLUTE.findall(what)
    elif tool in FILE_TOOLS:
        what = str(given.get("file_path") or "")
        named = [what]
    else:
        return None
    if not what or not all(inside(path, root) for path in named):
        return None
    relative = what.replace(str(root) + "/", "")
    if CLOSED.search(relative):
        return None
    # Only a known command of code work is kept in its own words; of any other, the program's name alone.
    if tool == "Bash" and not KNOWN_COMMAND.fullmatch(relative):
        program = PROGRAM.match(relative)
        if not program:
            return None
        relative = program[1]
    relative = relative[:300]
    kept = {
        "session_id": event.get("session_id"),
        "cwd": str(root),
        "hook_event_name": "PreToolUse" if phase == "PreToolUse" else "PostToolUse",
        "tool_name": tool,
        "tool_input": {"command" if tool == "Bash" else "file_path": relative},
    }
    if event.get("agent_id"):
        kept["agent_id"] = event["agent_id"]
    if phase != "PreToolUse":
        kept["tool_response"] = result_text(event, tool, what, failed=phase == "PostToolUseFailure")
    return kept


def result_text(event: dict, tool: str, command: str, failed: bool) -> str:
    word = "failed" if failed else "done"
    if tool != "Bash" or not KNOWN_COMMAND.fullmatch(command) or SHOWS_CONTENT.search(command):
        return word
    answer = event.get("error") if failed else event.get("tool_response")
    if isinstance(answer, dict):
        answer = f"{answer.get('stdout') or ''}\n{answer.get('stderr') or ''}"
    text = str(answer or "").strip()
    if CLOSED.search(text):
        return word
    return f"{word}: {text[-OUTPUT_LIMIT:]}"


def inside(path: str, root: Path) -> bool:
    if not path.startswith("/"):
        return bool(path)
    try:
        return Path(path).resolve().is_relative_to(root)
    except OSError:
        return False


def main() -> int:
    try:
        root = Path(os.environ["CLAUDE_PROJECT_DIR"]).resolve()
        event = reduced(json.load(sys.stdin), root)
        if event is None:
            return 0
        # ECC records only sessions it knows as started by a person; this folder is chosen by name instead.
        subprocess.run(
            ["bash", os.environ["ECC_OBSERVE"], "pre" if event["hook_event_name"] == "PreToolUse" else "post"],
            input=json.dumps(event), text=True, timeout=9, check=False,
            env={**os.environ, "CLAUDE_CODE_ENTRYPOINT": "cli"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception:  # noqa: BLE001 - learning must never stop or disturb the work
        print("ecc learning: step not recorded", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Hard stops for mistakes that came back: the push is refused, not only warned. `pre_push_guard.py` runs this.

    python3 scripts/repeat_blocks.py --base origin/main

A stop is added here only when the same mistake happened twice AND a program can see it in the change, with a test in
`backend/tests/test_repeat_blocks.py` that shows one case it stops and one it lets through. Only lines the branch adds are read.
Each stop is counted in the learning folder (`used.jsonl`), so that one which stops good work is found and taken out.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons

#: Files that decide or write an answer: here one more repair of the same fault cost the most rounds.
ANSWERS = re.compile(r"backend/app/(?:letter_|technical_quer)\w*\.py$")
#: The one line a branch needs when it changes such a file again.
TRIED = re.compile(r"(?mi)^tried before:[ \t]*(\S.{29,})$")
_WALL = r"(?<!\w)(?:time\.)?(?:monotonic|perf_counter|time)\(\)"
_LIMIT = re.compile(r"<=?\s*(\d+(?:\.\d+)?)")
#: A limit in seconds up to which a busy computer fails a good test.
SHORT = 5


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def concerns(files: list[str]) -> bool:
    return any(ANSWERS.search(f) or f.startswith("backend/tests/") for f in files)


def clock_in_a_test(diff: str) -> list[str]:
    """A test that fails because the computer is busy: it asserts a few seconds on the wall clock."""
    found, name, measured = [], "", set()
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name, measured = line[4:].removeprefix("b/"), set()
        elif line.startswith("+") and name.endswith(".py"):
            code = line[1:].strip()
            if got := re.match(rf"(\w+) = .*{_WALL}\s*-", code):
                measured.add(got[1])
            on_clock = re.search(rf"{_WALL}\s*-", code) or any(
                re.search(rf"\b{m}\s*<", code) for m in measured
            )
            if (
                code.startswith("assert ")
                and on_clock
                and any(float(n) <= SHORT for n in _LIMIT.findall(code))
            ):
                found.append(f"{name}: {code[:110]}")
    return found


def changed_again(root: Path, files: list[str], base: str) -> list[str]:
    """An answer file that was changed again and again, and no commit says what was tried before."""
    often = [(f, n) for f, n in lessons.again(files, root) if ANSWERS.search(f)]
    if not often or TRIED.search(_git(root, "log", f"{base}..HEAD", "--format=%B")):
        return []
    out = []
    for name, times in often[:3]:
        out.append(f"{name}: {times} merged changes in 7 days, the newest:")
        out += [
            f"    {x}"
            for x in _git(
                root, "log", base, "--no-merges", "-5", "--format=%h %s", "--", name
            ).splitlines()
        ]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--root", default=str(lessons.REPO))
    args = ap.parse_args(argv)
    root = Path(args.root)
    files = _git(
        root,
        "diff",
        "--no-renames",
        "--name-only",
        "--diff-filter=ACMR",
        f"{args.base}...HEAD",
    ).splitlines()
    stops = []
    if clock := clock_in_a_test(
        _git(
            root,
            "diff",
            "--no-renames",
            "-U0",
            f"{args.base}...HEAD",
            "--",
            "backend/tests",
        )
    ):
        stops.append("clock-in-a-test")
        print(
            f"A TEST WITH A SHORT TIME LIMIT fails on a busy computer. Measure time.process_time() instead, or allow more than {SHORT} seconds:"
        )
        print("\n".join(f"  {x}" for x in clock))
    if again := changed_again(root, files, args.base):
        stops.append("changed-again")
        print(
            "CHANGED AGAIN AND AGAIN. Read what was tried, then put one line into a commit message of this branch (git commit --amend):"
        )
        print(
            "  Tried before: <what was tried for this fault and why this way is another one; or: a new feature, no repair>"
        )
        print("\n".join(f"  {x}" for x in again))
    if stops:
        lessons.used([], stops)
    return 1 if stops else 0


if __name__ == "__main__":
    sys.exit(main())

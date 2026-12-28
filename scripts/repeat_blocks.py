"""Hard stops for mistakes that came back: the push is refused, not only warned. `pre_push_guard.py` runs this.

    python3 scripts/repeat_blocks.py --base origin/main

A stop is added here only when the same mistake happened twice AND a program can see it in the change, with a test in
`backend/tests/test_repeat_blocks.py` that shows one case it stops and one it lets through. Only lines the branch adds are read.
Each stop is counted in the learning folder (`used.jsonl`), so that one which stops good work is found and taken out.
"""

from __future__ import annotations

import argparse
import ast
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
WALL = ("monotonic", "perf_counter", "time")
#: New lines of app code (tests, styles and lists left out) above which a change is told to be split, and above which it is stopped.
LARGE, TOO_LARGE = 400, 1000
APP = re.compile(
    r"(?!.*(?:/tests?/|/test_|\.test\.))(?:backend/app|frontend/src)/.*\.(?:py|tsx?)$"
)
#: The one line that lets a large change through: a joined release, moved code, or a part that cannot stand alone.
WHY_LARGE = re.compile(r"(?mi)^large change:[ \t]*(\S.{29,})$")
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
    return any(
        ANSWERS.search(f) or APP.search(f) or f.startswith("backend/tests/")
        for f in files
    )


def _reads_clock(node: ast.AST) -> bool:
    """`time.monotonic() - began`: a stretch of time on the wall clock (`process_time` counts only our own work)."""
    if (
        not isinstance(node, ast.BinOp)
        or not isinstance(node.op, ast.Sub)
        or not isinstance(node.left, ast.Call)
    ):
        return False
    called = node.left.func
    return (
        called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")
    ) in WALL


def _number(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        a, b = _number(node.left), _number(node.right)
        return None if a is None or b is None else a * b
    return None


def _short_limit(compared: ast.Compare, measured: set[str]) -> bool:
    parts = [compared.left, *compared.comparators]
    for left, op, right in zip(parts, compared.ops, parts[1:], strict=False):
        small, big = (
            (left, right) if isinstance(op, ast.Lt | ast.LtE) else (right, left)
        )
        if not isinstance(op, ast.Lt | ast.LtE | ast.Gt | ast.GtE):
            continue
        limit = _number(big)
        on_clock = _reads_clock(small) or (
            isinstance(small, ast.Name) and small.id in measured
        )
        if on_clock and limit is not None and limit <= SHORT:
            return True
    return False


def clock_in_a_test(source: str, added: set[int]) -> list[str]:
    """Asserts among the added lines that allow only a few seconds on the wall clock: they fail because the computer is busy."""
    try:
        functions = [
            n
            for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        ]
    except SyntaxError:
        return []  # the tests themselves say it
    found = {}
    for function in functions:
        nodes = list(ast.walk(function))
        measured = {
            t.id
            for n in nodes
            if isinstance(n, ast.Assign) and _reads_clock(n.value)
            for t in n.targets
            if isinstance(t, ast.Name)
        }
        for one in nodes:
            if (
                isinstance(one, ast.Assert)
                and added & set(range(one.lineno, (one.end_lineno or one.lineno) + 1))
                and any(
                    isinstance(c, ast.Compare) and _short_limit(c, measured)
                    for c in ast.walk(one.test)
                )
            ):
                found[one.lineno] = (
                    f"line {one.lineno}: {' '.join(ast.unparse(one).split())[:100]}"
                )
    return [found[n] for n in sorted(found)]


def clocks(root: Path, files: list[str], base: str) -> list[str]:
    out = []
    for name in files:
        if name.startswith("backend/tests/") and name.endswith(".py"):
            diff = _git(
                root, "diff", "--no-renames", "-U0", f"{base}...HEAD", "--", name
            )
            added: set[int] = set()
            for start, count in re.findall(r"(?m)^@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff):
                added |= set(range(int(start), int(start) + int(count or 1)))
            out += [
                f"{name} {x}"
                for x in clock_in_a_test(_git(root, "show", f"HEAD:{name}"), added)
            ]
    return out


def changed_again(root: Path, files: list[str], base: str) -> list[str]:
    """An answer file that was changed again and again, and no commit says what was tried before."""
    often = [(f, n) for f, n in lessons.again(files, root) if ANSWERS.search(f)]
    if not often or TRIED.search(_git(root, "log", f"{base}..HEAD", "--format=%B")):
        return []
    out = []
    for name, times in often[:2]:
        out.append(f"{name}: {times} merged changes in 7 days, the newest:")
        out += [
            f"    {x}"
            for x in _git(
                root,
                "log",
                base,
                "--no-merges",
                "-3",
                "--format=%h %<(90,trunc)%s",
                "--",
                name,
            ).splitlines()
        ]
    return out


def added_lines(root: Path, *span: str) -> dict[str, int]:
    """{app file: lines added}; a file that only moved adds none."""
    out = {}
    for row in _git(root, "diff", "-M", "--numstat", *span).splitlines():
        count, _, name = row.split("\t")
        name = re.sub(r"\{.* => (.*)\}", r"\1", name).split(" => ")[-1]
        name = name.replace("//", "/")  # an emptied part of "a/{b => }/c"
        if count != "-" and APP.search(name):
            out[name] = int(count)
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
    stops = []  # what to do stands last: the push check shows the end of this text
    if again := changed_again(root, files, args.base):
        stops.append("changed-again")
        print("\n".join(again))
        print(
            "CHANGED AGAIN AND AGAIN. Read what was tried, then put one line into a commit message of this branch (a new commit will do):"
        )
        print(
            "  Tried before: <what was tried for this fault and why this way is another one; or: a new feature, no repair>"
        )
    if clock := clocks(root, files, args.base):
        stops.append("clock-in-a-test")
        print("\n".join(clock[:3]))
        print(
            f"A SHORT TIME LIMIT IN A TEST fails on a busy computer. Measure time.process_time() instead, or allow more than {SHORT} seconds."
        )
    size = sum(added_lines(root, f"{args.base}...HEAD").values())
    if size > TOO_LARGE and not WHY_LARGE.search(
        _git(root, "log", f"{args.base}..HEAD", "--format=%B")
    ):
        stops.append("too-large")
        print(
            f"TOO LARGE: {size} new lines of app code. Split it into parts that each work alone (about {LARGE}), or put one line into a commit message:"
        )
        print(
            "  Large change: <why it cannot be split; or: a joined release of parts already reviewed> (30 characters or more)"
        )
    elif size > LARGE:
        print(
            f"WARNING (not a stop): {size} new lines of app code in one change; about {LARGE} is the aim, larger ones are hard to review."
        )
    if stops:
        lessons.used([], stops)
    return 1 if stops else 0


if __name__ == "__main__":
    sys.exit(main())

"""How we develop, in numbers, from the history of main alone (no network, no client text): this week beside the week before.

    python3 scripts/dev_numbers.py             # 7 days
    python3 scripts/dev_numbers.py --days 3

"Rewritten" = of the app lines a period's changes added, the share that is no longer on main as it was added. A later
improvement counts like a repair, and the older period had more time to be rewritten, so read it as a sign, not a fault rate.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repeat_blocks import APP, LARGE, TOO_LARGE

REPO = Path(__file__).resolve().parents[1]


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


def merged(root: Path, main: str, since: int, until: int) -> dict[str, Counter]:
    """Each merged change of the period: {its merge commit: {app file: lines it added}}."""
    out = {}
    log = _git(root, "log", main, "--first-parent", "--merges", "--format=%H %ct")
    for line in log.splitlines():
        commit, when = line.split()
        if since <= int(when) < until:
            rows = _git(
                root, "diff", "--no-renames", "--numstat", f"{commit}^1", commit
            )
            parts = [row.split("\t") for row in rows.splitlines()]
            out[commit] = Counter(
                {f: int(a) for a, _, f in parts if a != "-" and APP.search(f)}
            )
    return out


def still_there(root: Path, main: str, changes: dict[str, Counter]) -> int:
    """How many of the added lines stand on main today, by `git blame`."""
    own = {
        c for m in changes for c in _git(root, "rev-list", f"{m}^1..{m}").splitlines()
    }
    today = set(_git(root, "ls-tree", "-r", "--name-only", main).splitlines())
    names = {f for added in changes.values() for f in added} & today

    def kept(name: str) -> int:
        blame = _git(root, "blame", "--porcelain", main, "--", name)
        groups = re.findall(r"(?m)^([0-9a-f]{40}) \d+ \d+ (\d+)$", blame)
        return sum(int(lines) for commit, lines in groups if commit in own)

    with ThreadPoolExecutor() as pool:
        return sum(pool.map(kept, names))


def report(root: Path, main: str, days: float, now: int) -> str:
    span = int(days * 86400)
    rows = []
    for name, until in (("before", now - span), ("now", now)):
        changes = merged(root, main, until - span, until)
        if not changes:
            rows.append(f"{name:<7} no merged changes")
            continue
        sizes = [sum(added.values()) for added in changes.values()]
        total = sum(sizes)
        gone = max(0, total - still_there(root, main, changes))
        share = f"{gone} of {total} lines rewritten" if total else "no app lines"
        rows.append(
            f"{name:<7} {len(sizes)} changes, middle size {median(sizes):.0f} new app lines, "
            f"{sum(s > LARGE for s in sizes)} above {LARGE}, {sum(s > TOO_LARGE for s in sizes)} above {TOO_LARGE}, {share}"
        )
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--main", default="origin/main")
    ap.add_argument("--root", default=str(REPO))
    args = ap.parse_args(argv)
    root = Path(args.root)
    if _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        weeks = int(args.days * 2) + 7
        print(
            f"note: this clone holds only part of the history. If a line looks empty: git fetch --shallow-since={weeks}.days origin main"
        )
    print(report(root, args.main, args.days, int(time.time())))
    return 0


if __name__ == "__main__":
    sys.exit(main())

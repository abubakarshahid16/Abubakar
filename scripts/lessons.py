"""Learns from our own red GitHub runs which tests keep sending a branch back, and what was forgotten each time. No AI, nobody types a lesson.

    python3 scripts/lessons.py show     # the lessons, a few lines
    python3 scripts/lessons.py learn    # read the new red runs now (the push check does it by itself, at most every 6 hours)
    python3 scripts/lessons.py mistake unfair-test "the test copy had not read the forms" --rule "count the read files first"

A lesson: one test was red on at least THREE different branches in the last 45 days. Beside it stand the files that most of these branches changed
before they were green again. `pre_push_guard.py` runs the lessons' tests before every push that touches the app, so the fourth branch hears it in
seconds. A test that did not send a branch back for 45 days leaves by itself.

What no program can see (a wrong answer, an unfair test, a time that did not hold) a session writes down with `mistake`, in general words and without a
name, number or text of a client paper. The answer says at once when it is not the first of its kind.

Kept: names of tests, branches and files of this public repository, and counts. Never a log's text. The place is the project's shared folder, so
that a lesson learned in one session reaches every other one; a computer without that folder keeps its own list.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GITHUB = "repos/abubakarshahid16/abubakar"
SHARED = Path("/mnt/project-files/")
#: Branches a test must have sent back, how long that counts, the pause between two readings, the red runs read at most in one go.
BRANCHES, DAYS, PAUSE_HOURS, RUNS = 3, 45, 6, 300
#: Seconds a push gives to GitHub; what was read by then is kept and the next push reads on.
PATIENCE = 40
#: Merged changes of one file in 7 days that make another one worth a second thought, and the files every feature adds a line to.
AGAIN, LISTS = 8, frozenset({"settings_ext.py", "main.py", "api_tags.py", "config.py", "App.tsx"})
KINDS = ("wrong-answer", "failed-repair", "unfair-test", "withdrawn-number", "wrong-time", "forgotten-decision", "said-without-looking", "install", "page", "other")
_TEST = re.compile(r"FAILED (?:backend/)?(tests/\w+\.py::\w+(?:::\w+)?)")
_CLOCK = re.compile(r"perf_counter|monotonic\(|time\.time\(|under_the_limit|timing")


def folder() -> Path:
    chosen = os.environ.get("SANAD_LESSONS_DIR")
    if chosen:
        return Path(chosen)
    return (SHARED if SHARED.is_dir() else Path.home() / ".cache" / "sanad") / "learning"


def load() -> dict:
    """{"read_at": when GitHub was last read, "runs": {run id: [branch, day, its red tests, the files that made it green or null]}}"""
    try:
        got = json.loads((folder() / "red-runs.json").read_text("utf-8"))
        return got if isinstance(got.get("runs"), dict) else {"runs": {}}
    except (OSError, ValueError, AttributeError):
        return {"runs": {}}


def _save(kept: dict) -> None:
    place = folder()
    place.mkdir(parents=True, exist_ok=True)
    new = place / f"red-runs.{os.getpid()}.tmp"
    new.write_text(json.dumps(kept, ensure_ascii=False), "utf-8")
    new.replace(place / "red-runs.json")


def _gh(path: str, until: float) -> str:
    left = until - time.monotonic()
    if left <= 0:
        raise OSError("the time for GitHub is used up")
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True, errors="replace", timeout=min(left, 60))
    if done.returncode:
        raise OSError(f"GitHub did not answer ({path.split('?')[0]})")
    return done.stdout


def _red_tests(run: int, until: float) -> list[str]:
    found: set[str] = set()
    for job in json.loads(_gh(f"{GITHUB}/actions/runs/{run}/jobs?per_page=100", until))["jobs"]:
        if job["conclusion"] == "failure" and "shard" in job["name"]:
            found |= set(_TEST.findall(_gh(f"{GITHUB}/actions/jobs/{job['id']}/logs", until)))
    return sorted(found)


def _repair(sha: str, branch: str, after: str, greens: list[dict], until: float) -> list[str] | None:
    """The files changed between a red run and the branch's next green one; []: too many to say anything; None: there is none yet."""
    later = [g for g in greens if g["head_branch"] == branch and g["created_at"] > after]
    if not later:
        return None
    files = json.loads(_gh(f"{GITHUB}/compare/{sha}...{min(later, key=lambda g: g['created_at'])['head_sha']}", until)).get("files") or []
    return [f["filename"] for f in files] if len(files) <= 30 else []


def learn(now: dt.datetime | None = None, patience: float = 600) -> dict:
    until = time.monotonic() + patience
    now = now or dt.datetime.now(dt.UTC)
    since = (now - dt.timedelta(days=DAYS)).date().isoformat()
    kept = load()

    def runs(status: str) -> list[dict]:
        out: list[dict] = []
        for page in range(1, RUNS // 100 + 1):
            got = json.loads(_gh(f"{GITHUB}/actions/workflows/tests.yml/runs?event=pull_request&status={status}&created=>{since}&per_page=100&page={page}", until))["workflow_runs"]
            out += got
            if len(got) < 100:
                break
        return out

    red, green = runs("failure"), runs("success")
    todo = [r for r in red if (old := kept["runs"].get(str(r["id"]))) is None or (old[2] and old[3] is None)]

    def one(r: dict) -> tuple[str, list] | None:
        try:
            old = kept["runs"].get(str(r["id"]))
            tests = old[2] if old else _red_tests(r["id"], until)
            return str(r["id"]), [r["head_branch"], r["created_at"][:10], tests, _repair(r["head_sha"], r["head_branch"], r["created_at"], green, until) if tests else None]
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            return None  # read again next time

    with ThreadPoolExecutor(12) as pool:
        kept["runs"].update(x for x in pool.map(one, todo) if x)
    kept["runs"] = {k: v for k, v in kept["runs"].items() if v[1] >= since}
    if time.monotonic() < until:
        kept["read_at"] = now.isoformat(timespec="seconds")
    _save(kept)
    return kept


def _source(test: str, root: Path) -> str:
    """The test's own code; "" when it is gone or stands in another class now."""
    name, _, rest = test.partition("::")
    try:
        text = (root / "backend" / name).read_text("utf-8")
    except OSError:
        return ""
    group, _, own = rest.rpartition("::")
    if group:
        inside = re.search(rf"(?ms)^class {re.escape(group)}\b.*?(?=^\S|\Z)", text)
        text = inside[0] if inside else ""
    found = re.search(rf"(?ms)^{'[ ]+' if group else ''}(?:async )?def {re.escape(own)}\(.*?(?=^(?:def|class|async|@)|\Z)", text)
    return found[0] if found else ""


def lessons(kept: dict | None = None, root: Path = REPO) -> list[dict]:
    """[{"test", "branches", "last", "forgot"}], the most frequent first. A test that measures time is none: a busy computer fails it too."""
    branches: dict[str, dict[str, str]] = {}
    repairs: dict[str, dict[str, set[str]]] = {}
    for branch, day, tests, files in (kept or load())["runs"].values():
        for t in tests:
            seen = branches.setdefault(t, {})
            seen[branch] = max(day, seen.get(branch, ""))
            if files:
                repairs.setdefault(t, {}).setdefault(branch, set()).update(files)
    out = []
    for t, seen in branches.items():
        if len(seen) < BRANCHES or not (code := _source(t, root)) or _CLOCK.search(code + t):
            continue
        fixed = repairs.get(t, {})
        often = Counter(f for files in fixed.values() for f in files)
        out.append({"test": t, "branches": len(seen), "last": max(seen.values()), "forgot": [f for f, n in often.most_common(2) if n >= BRANCHES and 2 * n > len(fixed)]})
    return sorted(out, key=lambda x: (-x["branches"], x["test"]))


def refresh() -> None:
    """Reads GitHub when the last reading is old. A push never waits for a failure here."""
    try:
        last = load().get("read_at")
        if last is None or dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(last) > dt.timedelta(hours=PAUSE_HOURS):
            learn(patience=PATIENCE)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"  note: no new lessons were read ({type(exc).__name__})")


def used(ran: list[str], failed: list[str]) -> None:
    """One line for each push that the lessons checked: the proof that they reach other sessions, and whether they ever stop anything."""
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    _add("used.jsonl", {"at": _now(), "branch": branch, "learned_tests_run": len(ran), "stopped_by": failed})


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="minutes")


def _add(name: str, line: dict) -> None:
    try:
        folder().mkdir(parents=True, exist_ok=True)
        with (folder() / name).open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"  note: {name} was not written ({type(exc).__name__})")


def again(files: list[str], root: Path = REPO) -> list[tuple[str, int]]:
    """Of these files the ones that were changed again and again: [(file, merged changes of the last 7 days)]. A list every feature adds a line to is none."""
    done = subprocess.run(["git", "log", "origin/main", "--first-parent", "-m", "--since=7.days", "--name-only", "--format=tformat:@"], cwd=root, capture_output=True, text=True)
    if done.returncode:
        print("  note: the history of main could not be read")
        return []
    count = Counter(f for change in done.stdout.split("@") for f in set(change.split()))
    mine = [f for f in files if f.startswith(("backend/app/", "frontend/src/")) and ".test." not in f and Path(f).name not in LISTS]
    return sorted(((f, count[f]) for f in mine if count[f] >= AGAIN), key=lambda x: -x[1])


def mistakes() -> list[dict]:
    try:
        lines = (folder() / "mistakes.jsonl").read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for x in lines:
        try:
            one = json.loads(x)
        except ValueError:
            continue  # one half-written line hides no other
        if isinstance(one, dict) and one.get("kind") in KINDS and one.get("what"):
            out.append(one)
    return out


def mistake(kind: str, what: str, rule: str) -> str:
    """Writes one mistake down and says at once when it is not the first of its kind."""
    before = [m for m in mistakes() if m["kind"] == kind]
    _add("mistakes.jsonl", {"at": _now(), "kind": kind, "what": what[:300], "rule": rule[:300]})
    if not before:
        return f"Written down: the first of the kind {kind}."
    rules = list(dict.fromkeys(m["rule"] for m in before if m.get("rule")))[-3:]
    return "\n".join([f"NOT THE FIRST TIME: mistake {len(before) + 1} of the kind {kind}. Another repair of the same sort will not do; change the method.", *(f"- the rule after an earlier one: {x}" for x in rules), "Can a program see it in a change? Then make it a hard stop: scripts/repeat_blocks.py."])


def show() -> str:
    kept = load()
    found = lessons(kept)
    lines = [f"LEARNED BY THE PROGRAM: {len(found)} tests each sent {BRANCHES} or more changes back, from {len(kept['runs'])} red runs of {DAYS} days (read {kept.get('read_at', 'never')}). The push check runs them. The most frequent:"]
    for one in found[:5]:
        lines.append(f"- {one['branches']} times {one['test'].split('::')[-1]}" + (f" (forgotten: {', '.join(one['forgot'])})" if one["forgot"] else ""))
    kinds: dict[str, list[dict]] = {}
    for m in mistakes():
        kinds.setdefault(m["kind"], []).append(m)
    if kinds:
        lines.append("MISTAKES THE SESSIONS WROTE DOWN, most frequent first, with the newest rule:")
        lines += [f"- {len(ms)} times {kind}: {ms[-1].get('rule') or ms[-1]['what']}" for kind, ms in sorted(kinds.items(), key=lambda x: -len(x[1]))]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    todo = ap.add_subparsers(dest="do", required=True)
    todo.add_parser("show")
    todo.add_parser("learn")
    one = todo.add_parser("mistake")
    one.add_argument("kind", choices=KINDS)
    one.add_argument("what")
    one.add_argument("--rule", default="", help="what prevents it next time")
    args = ap.parse_args()
    if args.do == "mistake":
        print(mistake(args.kind, args.what, args.rule))
        return 0
    if args.do == "learn":
        learn()
    print(show())
    return 0


if __name__ == "__main__":
    sys.exit(main())

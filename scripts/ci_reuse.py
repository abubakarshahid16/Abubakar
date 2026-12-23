"""Has a pull request already passed the FULL set on exactly this code?

Run by the job `mode` of `.github/workflows/tests.yml` on a push to main. A merge
whose files are byte for byte those the pull request's full run tested does not
need the same run again. This script says "reused" only when ALL hold:

  1. HEAD is a merge commit and no file that decides what the runners install or
     which checks run changed in it (requirements, package lock, model list,
     tests.yml): then main runs the full set itself and refills its own caches.
  2. The repository holds an unexpired artifact `full-set-passed-<tree>` for
     HEAD's git tree. A git tree id is a checksum of every file, so equal ids mean
     equal files. The last job of a full pull-request run writes it, only after
     every other job passed.
  3. That artifact was made for the merged pull request's own head commit, by a
     branch of this repository (never a fork), in a pull-request run of tests.yml
     whose conclusion is success.

Anything else - no artifact, main moved in between, an API error - says "full":
the full set runs. The nightly run is always full.

    python3 scripts/ci_reuse.py     # needs GITHUB_REPOSITORY and GITHUB_TOKEN
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

ARTIFACT = "full-set-passed-"
WORKFLOW = ".github/workflows/tests.yml"
#: A change to one of these always runs the full set on main.
ALWAYS_FULL = frozenset(
    {
        "backend/requirements.txt",
        "frontend/package-lock.json",
        "scripts/fetch_models.py",
        "scripts/ci_reuse.py",
        WORKFLOW,
    }
)
#: The pull request's last job may still be closing when the merge lands.
WAITS = (10, 20, 30)


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _api(path: str) -> dict:
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def proof(artifacts: list[dict], tree: str, head: str, get_run) -> tuple[str, str]:
    """("reused" | "wait" | "full", why) for the artifacts found under the tree's name."""
    waiting = False
    for item in artifacts:
        origin = item.get("workflow_run") or {}
        if item.get("name") != ARTIFACT + tree or item.get("expired") is not False:
            continue
        if origin.get("head_sha") != head:
            continue
        repo = origin.get("repository_id")
        if repo is None or origin.get("head_repository_id") != repo:
            continue  # a fork's run proves nothing here
        run = get_run(origin["id"])
        if run.get("event") != "pull_request" or run.get("path") != WORKFLOW:
            continue
        if run.get("status") != "completed":
            waiting = True
        elif run.get("conclusion") == "success":
            return "reused", run.get("html_url") or str(origin["id"])
    if waiting:
        return "wait", "the pull request's run is still closing"
    return "full", f"no full pull-request run passed on tree {tree}"


def decide() -> tuple[bool, str]:
    parents = _git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    if len(parents) != 2:
        return False, "not a merge of one pull request"
    changed = set(_git("diff", "--name-only", "HEAD^1", "HEAD").splitlines())
    if setup := sorted(changed & ALWAYS_FULL):
        return False, f"a file that sets up the checks changed: {', '.join(setup)}"
    tree = _git("rev-parse", "HEAD^{tree}")
    for pause in (*WAITS, None):
        found = _api(f"actions/artifacts?per_page=100&name={ARTIFACT}{tree}")
        state, why = proof(
            found["artifacts"], tree, parents[1], lambda i: _api(f"actions/runs/{i}")
        )
        if state == "full" and _api(
            "actions/workflows/tests.yml/runs?event=pull_request&status=in_progress"
            f"&per_page=1&head_sha={parents[1]}"
        ).get("total_count"):
            state, why = "wait", "the pull request's run is still closing"
        if state != "wait" or pause is None:
            break
        time.sleep(pause)
    return state == "reused", why


def main() -> int:
    try:
        reused, why = decide()
    except Exception as exc:  # any doubt means the full set, never a skipped one
        reused, why = False, f"could not check ({type(exc).__name__}: {exc})"
    print(f"{'REUSED' if reused else 'FULL SET'}: {why}")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"full={'reused' if reused else 'true'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

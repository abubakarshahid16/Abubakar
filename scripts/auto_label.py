"""Order 216 item 3: put the `state:approved` label on a pull request by rule,
so an approved-and-green PR no longer waits for a person to click.

The label goes ON when BOTH hold for the PR's CURRENT head:
  (a) every check of the set that applies is present on the head and green (a
      check not yet created counts as pending, so a PR cannot be labelled before
      its tests have started; skipped and neutral runs are ignored; the newest
      record of a name counts). The set: REQUIRED_CHECKS (the full set) when the
      PR carries `live-update` or `full-checks`, or a full-only job ran on the
      head; otherwise FAST_REQUIRED_CHECKS, the set a fast run really shows, and
  (b) the NEWEST comment from the owner, a member or a collaborator that
      approves or withdraws this head approves it, in the one form
      "approved at <first 8 or more characters of the head sha>". A hedge or
      negation in that sentence ("not yet", "will be", "once", "cannot", "was
      ... earlier", "unapproved", "changes requested") means it is not an
      approval, and a later comment that names the head and refuses or hedges
      cancels an earlier approval. A comment on an older head names an older sha.
It comes OFF the moment a new head is pushed, a check on the head fails, or the
approval no longer names the head.

LABELS ONLY. This never merges, never pushes, never edits a comment, and the
workflow that runs it has no `contents: write`. It never checks out or runs
code from the pull request (on `pull_request` the workflow checks out the BASE
commit, so this script is the base branch's), and
it reads comment text only through a regular expression: nothing from a
comment reaches a shell.

LIMIT, stated plainly: every session posts as the owner's account, so (b)
cannot tell a reviewer from the author: the PR's own author could post "approved at
<sha>" once the checks are green. Only a reviewer's comment should say it; s2's
proof before release is unchanged. The rule still gives what it can: the
sha in the comment must be the current head, so an approval can never carry
over a later push.

    python scripts/auto_label.py        # in the workflow (needs GITHUB_TOKEN)
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

LABEL = "state:approved"
MIN_SHA = 8
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
BAD_CONCLUSIONS = {
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "startup_failure",
    "stale",
}
IGNORED_CONCLUSIONS = {"skipped", "neutral"}
#: The checks a FULL run shows (a push to main, the nightly, a manual start, and a
#: pull request labelled `live-update` or `full-checks`: .github/workflows/tests.yml,
#: job `mode`). "Green" needs EVERY one present and successful, because a small
#: workflow (gitleaks) finishes in seconds while the tests have not even created
#: their jobs. A renamed check stops the label until this list is updated: that is
#: the safe direction.
REQUIRED_CHECKS = (
    "backend (pytest)",
    "backend lint, anchors and benchmarks",
    "backend shard 1/3",
    "backend shard 2/3",
    "backend shard 3/3",
    "does the app start?",
    "frontend (vitest + tsc)",
    "accessibility (axe serious/critical gate)",
    "gitleaks",
    "no-client-data guard",
    "dependency audit (python)",
    "dependency audit (frontend)",
)
#: Jobs that run ONLY in a full run: one of them on the head means the full set ran.
FULL_ONLY_CHECKS = frozenset(REQUIRED_CHECKS[2:8])
#: The checks a FAST run shows (a routine pull request): the full-only jobs are
#: skipped there, so requiring them would leave a fast pull request pending forever.
FAST_REQUIRED_CHECKS = (
    *(name for name in REQUIRED_CHECKS if name not in FULL_ONLY_CHECKS),
    "fast backend (changed tests and cheap checks)",
    "fast frontend (tsc, lint, related tests)",
)
#: A pull request with one of these labels must pass the FULL set, whatever ran.
FULL_LABELS = frozenset({"live-update", "full-checks"})
#: The ONLY form that approves: "approved at <sha>" (or "on"), the sha being the head's.
_APPROVAL = re.compile(
    rf"\bapproved\s+(?:at|on)\s+`?([0-9a-f]{{{MIN_SHA},40}})\b", re.IGNORECASE
)
#: Words that make a sentence about approval a hedge, a refusal or a withdrawal.
_HEDGE = re.compile(
    r"\b(not|never|yet|cannot|can'?t|won'?t|wouldn'?t|would|will|once|if|until|unless|isn'?t|wasn'?t|"
    r"withheld|revoked|withdrawn|pending|wait|earlier|older|previous|changes\s+requested|"
    r"request(?:ed)?\s+changes)\b|\b(?:un|dis)[\s-]*approved\b",
    re.IGNORECASE,
)
_SHA = re.compile(rf"\b[0-9a-f]{{{MIN_SHA},40}}\b", re.IGNORECASE)
_SENTENCE = re.compile(r"[.;!?\n]+")


def _names_head(text: str, head_sha: str) -> bool:
    return any(
        head_sha.lower().startswith(token.lower()) for token in _SHA.findall(text)
    )


def approves(body: str, head_sha: str) -> bool:
    """Does this comment approve exactly this head? Only "approved at <sha>" does,
    with that sha the head's, in a sentence that holds no hedge or negation."""
    head = head_sha.lower()
    for sentence in _SENTENCE.split(body or ""):
        found = _APPROVAL.search(sentence)
        if (
            found
            and head.startswith(found.group(1).lower())
            and not _HEDGE.search(sentence)
        ):
            return True
    return False


def withdraws(body: str, head_sha: str) -> bool:
    """A comment that names this head and refuses, hedges on or withdraws approval."""
    text = body or ""
    return (
        _names_head(text, head_sha)
        and bool(_HEDGE.search(text))
        and not approves(text, head_sha)
    )


def _latest_by_name(check_runs: list[dict]) -> dict[str, dict]:
    """The newest record of each check name on this head, skipped and neutral ones
    left out (a later run that skipped a job does not undo the run that ran it).
    A name still holding `${{` is the placeholder GitHub records for a matrix job
    that never started (skipped, or its run cancelled before it began); the real
    jobs carry the expanded names, so the placeholder is not a check of its own."""
    latest: dict[str, tuple[tuple[int, int], dict]] = {}
    for position, run in enumerate(check_runs):
        name = run.get("name") or ""
        if "${{" in name or run.get("conclusion") in IGNORED_CONCLUSIONS:
            continue
        order = (run.get("id") or 0, position)  # a newer run has a higher id
        if name not in latest or order > latest[name][0]:
            latest[name] = (order, run)
    return {name: run for name, (_, run) in latest.items()}


def required_for(latest: dict[str, dict], full_required: bool) -> tuple[str, ...]:
    """The full set when the pull request asks for it or a full run is on the
    head; otherwise the fast set."""
    if full_required or FULL_ONLY_CHECKS & latest.keys():
        return REQUIRED_CHECKS
    return FAST_REQUIRED_CHECKS


def checks_state(check_runs: list[dict], full_required: bool = True) -> str:
    """'green', 'red' or 'pending' for the runs on one head. `full_required`
    (default) demands the full set; False accepts the set of the mode that ran."""
    latest = _latest_by_name(check_runs)
    required = required_for(latest, full_required)
    # A cancelled job outside the set this head needs (the fast job of a run that
    # a `live-update` label superseded) is not a failure; a cancelled required one is.
    bad = [
        run
        for name, run in latest.items()
        if run.get("conclusion") in BAD_CONCLUSIONS
        and (run.get("conclusion") != "cancelled" or name in required)
    ]
    if bad:
        return "red"
    for name in required:
        run = latest.get(name)
        if run is None or run.get("status") != "completed":
            return "pending"
    if any(run.get("status") != "completed" for run in latest.values()):
        return "pending"
    counted = [
        run
        for name, run in latest.items()
        if not (run.get("conclusion") == "cancelled" and name not in required)
    ]
    return (
        "green" if all(run.get("conclusion") == "success" for run in counted) else "red"
    )


def approved_now(comments: list[dict], head_sha: str) -> bool:
    """The newest trusted human comment that approves or withdraws THIS head decides."""
    for c in reversed(comments):  # the API lists comments oldest first
        if (
            c.get("author_association") not in TRUSTED
            or (c.get("user") or {}).get("type") == "Bot"
        ):
            continue
        body = c.get("body") or ""
        if approves(body, head_sha):
            return True
        if withdraws(body, head_sha):
            return False
    return False


def decide(
    *,
    event: str,
    head_sha: str,
    comments: list[dict],
    check_runs: list[dict],
    labelled: bool,
    full_required: bool = True,
    action: str = "",
) -> str:
    """'add', 'remove' or 'keep'. `full_required`: the pull request carries a label
    in FULL_LABELS (the full set must pass); otherwise the set of the mode that ran.
    `action`: the pull_request event's action; only `synchronize` (or the old
    pull_request_target) is a new head. A `labeled`/`unlabeled` event changes which
    set applies: the label stays only while that set is already green."""
    if event in NEW_HEAD_EVENTS and action not in LABEL_ACTIONS:
        return "remove" if labelled else "keep"  # a new head: the old approval is void
    state = checks_state(check_runs, full_required)
    approved = approved_now(comments, head_sha)
    if state == "green" and approved:
        return "keep" if labelled else "add"
    if labelled and action in LABEL_ACTIONS:
        # given under the fast set; a full label arrived: off until the full set is green
        return "remove"
    if labelled and (state == "red" or not approved):
        # red, or the approval does not name this head (a push whose own event
        # was missed): the label never outlives the head it was given for
        return "remove"
    return "keep"


#: The events that mean "a new head was pushed". `pull_request_target` is kept for
#: the record; GitHub now refuses it by default on a public repository (every run
#: of it ended `startup_failure`), so the workflow listens to `pull_request`.
NEW_HEAD_EVENTS = frozenset({"pull_request", "pull_request_target"})
#: pull_request actions that change the labels, not the head.
LABEL_ACTIONS = frozenset({"labeled", "unlabeled"})


def pr_numbers(event: str, payload: dict) -> list[int]:
    if event == "issue_comment":
        issue = payload.get("issue") or {}
        return (
            [issue["number"]] if "pull_request" in issue and issue.get("number") else []
        )
    if event in NEW_HEAD_EVENTS:
        number = (payload.get("pull_request") or {}).get("number")
        return [number] if number else []
    if event == "workflow_run":
        return [
            p["number"]
            for p in (payload.get("workflow_run") or {}).get("pull_requests") or []
            if p.get("number")
        ]
    return []


class Api:
    def __init__(self, repo: str, token: str):
        self.base = f"https://api.github.com/repos/{repo}"
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(
            self.base + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and method == "DELETE":
                return None
            raise
        return json.loads(raw) if raw else None

    def pages(self, path: str, key: str | None = None) -> list[dict]:
        found, page = [], 1
        while page <= 10:
            data = self.call(
                "GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}"
            )
            items = data.get(key, []) if key else data
            found += items
            if len(items) < 100:
                break
            page += 1
        return found


def run(api, event: str, payload: dict) -> list[str]:
    done = []
    for number in pr_numbers(event, payload):
        pr = api.call("GET", f"/pulls/{number}")
        if pr.get("state") != "open":
            continue
        head = pr["head"]["sha"]
        names = {label["name"] for label in pr.get("labels", [])}
        action = decide(
            event=event,
            head_sha=head,
            comments=api.pages(f"/issues/{number}/comments"),
            check_runs=api.pages(f"/commits/{head}/check-runs", key="check_runs"),
            labelled=LABEL in names,
            full_required=bool(names & FULL_LABELS),
            action=str(payload.get("action") or ""),
        )
        if action == "add":
            api.call("POST", f"/issues/{number}/labels", {"labels": [LABEL]})
        elif action == "remove":
            api.call("DELETE", f"/issues/{number}/labels/{LABEL.replace(':', '%3A')}")
        done.append(f"#{number}: {action}")
    return done


def main() -> int:
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    payload = json.loads(
        Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")
    )
    api = Api(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    for line in run(api, event, payload) or ["no pull request in this event"]:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

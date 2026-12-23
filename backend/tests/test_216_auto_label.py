"""Order 216 item 3: the `state:approved` label rule (scripts/auto_label.py).

Pure decisions plus a fake GitHub API; no network, no token, no model.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "auto_label", REPO / "scripts" / "auto_label.py"
)
al = importlib.util.module_from_spec(spec)
sys.modules["auto_label"] = al
spec.loader.exec_module(al)

HEAD = "42baceb9d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6"
OLD = "9f8e7d6c5b4a39281706f5e4d3c2b1a098765432"


def run(name, conclusion="success", status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion}


ALL = [run(name) for name in al.REQUIRED_CHECKS]
GREEN = [*ALL, run("backend slow tests (nightly)", "skipped")]


def comment(body, assoc="OWNER", kind="User"):
    return {"body": body, "author_association": assoc, "user": {"type": kind}}


def decide(comments, runs=GREEN, labelled=False, event="issue_comment", head=HEAD):
    return al.decide(
        event=event,
        head_sha=head,
        comments=comments,
        check_runs=runs,
        labelled=labelled,
    )


def test_green_and_approved_at_the_current_head_adds_the_label():
    assert (
        decide([comment("code approved at 42baceb9, nothing more from you")]) == "add"
    )
    assert decide([comment("Approved on 42baceb9d1e2")]) == "add"
    assert (
        decide([comment("**approved at `42baceb9`** (re-check)")]) == "add"
    )  # how reviewers write it


def test_an_approval_of_an_older_head_does_not_count():
    assert decide([comment(f"approved at {OLD[:8]}")]) == "keep"
    assert decide([comment("approved")]) == "keep"  # no sha at all


@pytest.mark.parametrize(
    "text",
    [
        "NOT approved at 42baceb9",
        "unapproved 42baceb9",
        "approved? no: changes requested 42baceb9",
        "approval withheld at 42baceb9",
        "not-approved 42baceb9",
        "42baceb9 is fine",
        # reviewers' probes (s3, cloud) on the first version:
        "Pushed 42baceb9, s2 approved the earlier head",
        "#1284 reviewed; approved. head 42baceb9 is rebased",
        "not yet approved at 42baceb9",
        "cannot be approved at 42baceb9",
        "will be approved once green at 42baceb9",
        "approved at 42baceb9 -- NO WAIT, revoked",
        "needs approval; was approved at 9f8e7d6c, now at 42baceb9",
        "approved on 9f8e7d6c, 42baceb9 not yet reviewed",
        "Code approved; one fix (head 42baceb9)",
    ],
)
def test_a_negated_hedged_stale_or_loose_comment_never_approves(text):
    assert decide([comment(text)]) == "keep"


def test_the_newest_trusted_comment_about_this_head_decides():
    ask = comment("changes requested at 42baceb9")
    ok = comment("approved at 42baceb9")
    assert decide([ok, ask]) == "keep"  # a later refusal cancels the approval
    assert decide([ask, ok]) == "add"  # a later approval wins
    status = comment("s2 quick run on 42baceb9: 11 of 19 caught")
    assert decide([ok, status]) == "add"  # a plain mention does not cancel it
    assert decide([ok, comment("withdrawn: not approved at 42baceb9")]) == "keep"
    assert (
        decide([ok, comment("changes requested at 42baceb9", assoc="NONE")]) == "add"
    )  # untrusted ignored


def test_a_short_sha_is_not_enough():
    assert decide([comment("approved at 42bace")]) == "keep"


def test_only_a_trusted_human_comment_counts():
    assert decide([comment("approved at 42baceb9", assoc="NONE")]) == "keep"
    assert decide([comment("approved at 42baceb9", assoc="CONTRIBUTOR")]) == "keep"
    assert decide([comment("approved at 42baceb9", kind="Bot")]) == "keep"


@pytest.mark.parametrize(
    "runs, state",
    [
        (GREEN, "green"),
        (
            [run("gitleaks")],
            "pending",
        ),  # only a fast workflow has reported (s3's probe)
        (ALL[:-1], "pending"),  # one required check not created yet
        ([*ALL, run("extra", status="in_progress", conclusion=None)], "pending"),
        (
            [
                *ALL[:-1],
                run(al.REQUIRED_CHECKS[-1], status="in_progress", conclusion=None),
            ],
            "pending",
        ),
        ([*ALL, run("extra", "failure")], "red"),
        ([*GREEN[:-2], run(al.REQUIRED_CHECKS[-1], "cancelled")], "red"),
        ([run("backend slow tests (nightly)", "skipped")], "pending"),
        ([], "pending"),
    ],
)
def test_the_state_of_the_checks(runs, state):
    assert al.checks_state(runs) == state


def test_approved_but_not_green_gets_no_label():
    pending = [run("gitleaks")]
    red = [*GREEN, run("extra", "failure")]
    assert decide([comment("approved at 42baceb9")], runs=pending) == "keep"
    assert decide([comment("approved at 42baceb9")], runs=red) == "keep"


def test_the_label_comes_off_on_a_new_head_and_when_a_check_fails():
    assert decide([], event="pull_request_target", labelled=True) == "remove"
    assert decide([], event="pull_request_target", labelled=False) == "keep"
    red = [*GREEN, {"status": "completed", "conclusion": "failure"}]
    assert (
        decide([comment("approved at 42baceb9")], runs=red, labelled=True) == "remove"
    )
    pending = [*GREEN, {"status": "in_progress", "conclusion": None}]
    assert (
        decide([comment("approved at 42baceb9")], runs=pending, labelled=True) == "keep"
    )


def test_which_pull_requests_an_event_names():
    assert al.pr_numbers(
        "issue_comment", {"issue": {"number": 5, "pull_request": {}}}
    ) == [5]
    assert (
        al.pr_numbers("issue_comment", {"issue": {"number": 5}}) == []
    )  # a plain issue
    assert al.pr_numbers("pull_request_target", {"pull_request": {"number": 7}}) == [7]
    assert al.pr_numbers("pull_request", {"pull_request": {"number": 8}}) == [8]
    assert al.pr_numbers(
        "workflow_run", {"workflow_run": {"pull_requests": [{"number": 9}, {}]}}
    ) == [9]
    assert al.pr_numbers("push", {}) == []


class FakeApi:
    def __init__(self, labelled=False, state="open"):
        self.pr = {
            "state": state,
            "head": {"sha": HEAD},
            "labels": [{"name": al.LABEL}] if labelled else [],
        }
        self.calls = []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.pr if (method == "GET" and path.startswith("/pulls/")) else None

    def pages(self, path, key=None):
        if path.endswith("/comments"):
            return [comment("approved at 42baceb9")]
        return GREEN


def test_run_adds_the_label_and_only_the_label():
    api = FakeApi()
    out = al.run(api, "issue_comment", {"issue": {"number": 3, "pull_request": {}}})
    assert out == ["#3: add"]
    writes = [c for c in api.calls if c[0] != "GET"]
    assert writes == [
        ("POST", "/issues/3/labels", {"labels": [al.LABEL]})
    ]  # never a merge, a push or a comment


def test_run_removes_it_on_a_new_head_and_skips_a_closed_pull_request():
    api = FakeApi(labelled=True)
    assert al.run(api, "pull_request_target", {"pull_request": {"number": 3}}) == [
        "#3: remove"
    ]
    assert [c[0] for c in api.calls if c[0] != "GET"] == ["DELETE"]
    closed = FakeApi(state="closed")
    assert (
        al.run(closed, "issue_comment", {"issue": {"number": 3, "pull_request": {}}})
        == []
    )


def test_the_workflow_can_only_write_labels():
    text = (REPO / ".github" / "workflows" / "auto-label.yml").read_text()
    permissions = [
        line.strip()
        for line in text.splitlines()
        if line.startswith("  ") and ": " in line
    ][:8]
    assert "contents: read" in permissions and "contents: write" not in permissions
    # pull_request_target ends startup_failure on a public repository; the new-head
    # trigger is pull_request, and its checkout is the base commit
    assert "\n  pull_request_target:" not in text and "\n  pull_request:" in text
    assert "github.event.pull_request.base.sha" in text
    assert "github.event.comment.body" not in text  # comment text never reaches a shell


# --- the set of checks depends on the mode that ran (fast or full) ---------------

FAST = [run(name) for name in al.FAST_REQUIRED_CHECKS]
PLACEHOLDER = "backend shard ${{ matrix.group }}/12"


def test_a_green_fast_run_is_green_when_the_full_set_is_not_asked_for():
    skipped_full = [run(name, "skipped") for name in al.FULL_ONLY_CHECKS]
    runs = [*FAST, *skipped_full, run(PLACEHOLDER, "skipped")]
    assert al.checks_state(runs, full_required=False) == "green"
    assert (
        decide([comment("approved at 42baceb9")], runs=runs) == "keep"
    )  # default: full
    assert (
        al.decide(
            event="issue_comment",
            head_sha=HEAD,
            comments=[comment("approved at 42baceb9")],
            check_runs=runs,
            labelled=False,
            full_required=False,
        )
        == "add"
    )


def test_a_release_label_still_needs_the_full_set():
    assert al.checks_state(FAST, full_required=True) == "pending"
    assert al.checks_state([*FAST, *ALL], full_required=True) == "green"


def test_a_full_job_on_the_head_means_the_full_set_is_needed():
    one_shard = [*FAST, run("backend shard 1/12")]
    assert al.checks_state(one_shard, full_required=False) == "pending"
    failed = [*FAST, run("backend shard 2/12", "failure")]
    assert al.checks_state(failed, full_required=False) == "red"


def test_a_fast_run_with_a_missing_or_failed_fast_job_is_not_green():
    assert al.checks_state(FAST[:-1], full_required=False) == "pending"
    assert (
        al.checks_state(
            [*FAST[:-1], run(FAST[-1]["name"], "failure")], full_required=False
        )
        == "red"
    )


def test_a_never_started_matrix_placeholder_is_not_a_failure():
    # a run cancelled before its shards began records the unexpanded name
    runs = [*ALL, run(PLACEHOLDER, "cancelled")]
    assert al.checks_state(runs) == "green"
    # nor one left queued or marked stale: it never becomes a real job
    assert al.checks_state([*ALL, run(PLACEHOLDER, None, "queued")]) == "green"
    assert al.checks_state([*ALL, run(PLACEHOLDER, "stale")]) == "green"


def test_the_newest_record_of_a_name_counts():
    old = {**run("backend shard 1/12", "cancelled"), "id": 10}
    new = {**run("backend shard 1/12"), "id": 20}
    rest = [r for r in ALL if r["name"] != "backend shard 1/12"]
    assert al.checks_state([*rest, new, old]) == "green"
    assert al.checks_state([*rest, {**old, "id": 30}, new]) == "red"


def test_a_cancelled_fast_job_of_a_superseded_run_does_not_block_a_full_run():
    # PR opened (fast run) and labelled live-update a second later (full run)
    runs = [*ALL, run("fast backend (changed tests and cheap checks)", "cancelled")]
    assert al.checks_state(runs, full_required=True) == "green"


def test_the_label_comes_off_when_the_approval_no_longer_names_the_head():
    assert decide([comment(f"approved at {OLD[:8]}")], labelled=True) == "remove"
    assert decide([comment("approved at 42baceb9")], labelled=True) == "keep"


def test_a_full_label_takes_off_a_label_given_under_the_fast_set():
    approved = [comment("approved at 42baceb9")]

    def on_label(runs, labelled=True, action="labeled"):
        return al.decide(
            event="pull_request",
            head_sha=HEAD,
            comments=approved,
            check_runs=runs,
            labelled=labelled,
            full_required=True,
            action=action,
        )

    assert on_label(FAST) == "remove"  # full set not green yet
    assert on_label([*FAST, *ALL]) == "keep"  # full set already green
    assert on_label(FAST, action="unlabeled") == "remove"
    # a label event is not a new head: with the full set green and approved it may add
    assert on_label([*FAST, *ALL], labelled=False) == "add"
    # a push still voids the approval
    assert (
        al.decide(
            event="pull_request",
            head_sha=HEAD,
            comments=approved,
            check_runs=ALL,
            labelled=True,
            action="synchronize",
        )
        == "remove"
    )


def test_run_reads_the_action_and_the_full_labels():
    api = FakeApi(labelled=True)
    api.pr["labels"].append({"name": "live-update"})
    api.pages = lambda path, key=None: (
        [comment("approved at 42baceb9")] if path.endswith("/comments") else FAST
    )
    out = al.run(
        api, "pull_request", {"action": "labeled", "pull_request": {"number": 3}}
    )
    assert out == ["#3: remove"]


def test_the_workflow_listens_to_the_full_labels_only():
    import yaml

    wf = yaml.safe_load((REPO / ".github" / "workflows" / "auto-label.yml").read_text())
    assert set(wf[True]["pull_request"]["types"]) == {
        "synchronize",
        "labeled",
        "unlabeled",
    }
    cond = wf["jobs"]["label"]["if"]
    assert "github.event.action == 'synchronize'" in cond
    assert "github.event.label.name == 'live-update'" in cond
    assert "github.event.label.name == 'full-checks'" in cond

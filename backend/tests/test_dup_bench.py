"""THE DUPLICATE-COMMENT BENCHMARK (ARCHITECTURE-CONSOLIDATION step 1): main measured as it is, no product change.

15 invented fixtures (`tests/fixtures/synthetic/duplicates/`), each run as a user runs a review (plan, start with the shown list, the
worker's real job) on its route: the connected Claude app (a fake app answering in app style, read by the real `host_model` reader),
the Claude API (a fake `reader_transport`, USD 0) or Local only (a fake `model_transport`). Then the page, the team workbook, the
client CRS and, for the signed case, the contractor copy are re-read from their xlsx bytes and their rows mapped back to the planted
issues by each issue's invented token (`tests/dup_bench/harness.py`).

HARD (holds on main today): the harness's own planted-fault checks; every route took its own lane; completeness on every route; no
silent loss; the same row partition over 3 runs and one with the answer order permuted; the signed case's files byte-identical
after a new run; no case worse than the recorded baseline (`tests/dup_bench/baseline.json`, a ratchet).

THE BAR (not met on main; strict expected failures carrying the measured numbers): no false merge on any case; no extra row on the
cases whose target is 0 (1, 3, 6, 10, 14), and on 2 and 7 no extra row that is not labelled a possible repeat. A later step that
meets the bar turns its expected failure into an unexpected pass: that step flips it to a plain assertion and lowers the baseline.

`scripts/dup_bench.py` runs this file and prints the table (exit 1 while the bar is not met). DUP_BENCH_REPORT=<path> writes the
measured results there as JSON (counts only).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.dup_bench import harness as H

#: The cases whose target is no extra row at all; and those where a repeat is allowed when it is labelled a possible repeat.
ZERO_EXTRA = (1, 3, 6, 10, 14)
LABELLED_EXTRA = (2, 7)


@pytest.fixture(scope="module")
def bench(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("dup_bench")
    results = {case["id"]: H.run_case(root, case) for case in H.load_cases()}
    report = os.environ.get("DUP_BENCH_REPORT")
    if report:
        Path(report).write_text(
            json.dumps(
                {"results": results, "totals": H.totals(results)},
                indent=1,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    return results


def _cases() -> dict[int, dict]:
    return {c["id"]: c for c in H.load_cases()}


def _baseline() -> dict:
    return json.loads(H.BASELINE.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ the harness's own planted faults


def test_the_fixtures_are_invented_and_complete():
    cases = H.load_cases()
    assert [c["id"] for c in cases] == list(range(1, 16))
    seen: set[str] = set()
    for c in cases:
        tokens = set(c["issues"])
        assert tokens and not (tokens & seen), c[
            "id"
        ]  # every token unique across the benchmark
        seen |= tokens
        text = "\n".join(c["pages"].values())
        assert all(text.count(t) == 1 for t in tokens), c[
            "id"
        ]  # each token stands on exactly one line of the paper
        assert "INVENTED" in text, c["id"]
        assert c["route"] in (*H.ROUTES, "all")
        assert all(a in tokens and b in tokens for a, b in c.get("apart", []))
    assert {r for c in cases for r in H.routes_of(c)} == set(H.ROUTES)


def test_the_metrics_catch_each_planted_fault():
    case = {
        "issues": {"ZQ-990": "I1", "ZQ-991": "I1", "ZQ-992": "I2", "ZQ-993": "I3"},
        "apart": [["ZQ-990", "ZQ-992"]],
    }
    clean = ["1 | ZQ-990 a | x", "2 | ZQ-992 b", "3 | ZQ-993 c"]
    s = H.score_rows(clean, case, clean)
    assert (
        s["expected"],
        s["extra_rows"],
        s["false_merge_rows"],
        s["silent_loss"],
        s["apart_joined"],
    ) == (3, 0, 0, 0, 0)
    dup = H.score_rows(
        [*clean, "4 | ZQ-991 same issue, other page"], case, clean
    )  # planted: one issue on two rows
    assert dup["extra_rows"] == 1 and dup["false_merge_rows"] == 0
    merged = H.score_rows(
        ["1 | ZQ-990 and ZQ-992 joined", "3 | ZQ-993"], case, clean
    )  # planted: two issues on one row
    assert (
        merged["false_merge_rows"] == 1
        and merged["apart_joined"] == 1
        and merged["extra_rows"] == 0
    )
    lost = H.score_rows(
        clean[:2], case, clean[:2]
    )  # planted: an issue on no row and not on All points
    assert lost["silent_loss"] == 1 and lost["not_on_rows"] == 1
    kept = H.score_rows(
        clean[:2], case, clean
    )  # on All points with its reason: not a silent loss
    assert kept["silent_loss"] == 0 and kept["not_on_rows"] == 1
    assert (
        H.score_rows(clean, case, [])["partition"]
        != H.score_rows(list(reversed(clean))[:2], case, [])["partition"]
    )
    assert (
        H.score_rows(clean, case, [])["partition"]
        == H.score_rows(list(reversed(clean)), case, [])["partition"]
    )


def test_each_app_style_answer_form_is_read_by_the_real_reader():
    """REVIEW.md, 16 Dec 2026: a fake proves a step only when it answers as the app does (words, a fenced block, a closing line)."""
    from app.aim_review.prompts import ANSWER_KEYS, parse_json

    case = _cases()[1]
    for step in (
        "aim_write",
        "aim_check",
        "aim_check_pages",
        "aim_resolve",
        "aim_crs_editor",
        "aim_same_issue_groups",
        "aim_identify",
    ):
        obj = H.Script(case).answer(
            step, "=== PAGE 1 ===\nInvented line of text long enough to quote\n", ""
        )
        for n in range(3):
            assert parse_json(H.app_text(obj, n), ANSWER_KEYS.get(step)) == obj, (
                step,
                n,
            )


# ------------------------------------------------------------------ hard: what holds on main today


def test_every_route_took_its_own_lane(bench):
    want = {"app": {"claude_mcp"}, "api": {"claude"}, "local": {"local"}}
    for cid, res in bench.items():
        for route, r in res.items():
            assert r["engines"] and set(r["engines"]) <= want[route], (
                cid,
                route,
                r["engines"],
            )


def test_completeness_holds_on_every_route(bench):
    for cid, res in bench.items():
        for route, r in res.items():
            assert r["score"]["completeness_ok"] and r["score"]["team_status"] == 200, (
                cid,
                route,
            )


def test_no_planted_issue_is_silently_lost(bench):
    for cid, res in bench.items():
        for route, r in res.items():
            for out in ("team", "crs", "contractor"):
                if out in r["score"]:
                    assert r["score"][out]["silent_loss"] == 0, (cid, route, out)


def test_the_row_partition_repeats_over_runs_and_answer_order(bench):
    for cid, res in bench.items():
        for route, r in res.items():
            assert r["repeatable"], (cid, route, r["partitions"])


def test_the_signed_case_keeps_its_files_byte_identical_after_a_new_run(bench):
    signed = [cid for cid, c in _cases().items() if c.get("signed")]
    assert signed
    for cid in signed:
        same = bench[cid]["app"]["score"][
            "signed_identical"
        ]  # {file: (every byte, every byte but the write-time stamp)}
        assert set(same) == {"team", "crs", "contractor"}, same
        assert same["contractor"][0], (
            same
        )  # the copy kept at the sign-off: byte for byte
        # the team file and the client CRS are built at each download: every part identical; only openpyxl's write-time stamp
        # (`harness.WRITE_TIME_PART`, to the second) may differ when the new run crossed a second
        assert all(parts for _b, parts in same.values()), same


def test_no_case_is_worse_than_the_recorded_baseline(bench):
    base = _baseline()["cases"]
    for cid, res in bench.items():
        for route, r in res.items():
            b = base[str(cid)][route]
            for out in ("team", "crs"):
                if out in b:
                    got = r["score"][out]
                    assert got["extra_rows"] <= b[out]["extra_rows"], (
                        cid,
                        route,
                        out,
                        got,
                        b[out],
                    )
                    assert got["false_merge_rows"] <= b[out]["false_merge_rows"], (
                        cid,
                        route,
                        out,
                        got,
                        b[out],
                    )


# ------------------------------------------------------------------ the bar: recorded as the baseline, expected to fail on main


def _false_merges(bench) -> dict:
    return {f"{cid}/{route}/{out}": r["score"][out]["false_merge_rows"] for cid, res in bench.items() for route, r in res.items()
            for out in ("team", "crs", "contractor") if r["score"].get(out, {}).get("false_merge_rows")}  # fmt: skip


def _extra(bench) -> dict:
    got = {}
    for cid, res in bench.items():
        for route, r in res.items():
            for out in ("team", "crs"):
                s = r["score"].get(out)
                if not s:
                    continue
                n = s[
                    "extra_rows"
                ]  # silent extra rows only: a flagged repeat is counted apart (`flagged_repeat`)
                if cid in (*ZERO_EXTRA, *LABELLED_EXTRA) and n:
                    got[f"{cid}/{route}/{out}"] = n
    return got


@pytest.mark.xfail(
    strict=True,
    reason="BASELINE step 3 round 3, 16 Dec 2026 (baseline.json): 1 false-merge row each on cases 4, 5, 9, 13 (app lane; team 4 of 25 rows"
    " naming an issue: the resolution's and the editor's joins, and a writer's list); api 0 of 7, local 0 of 7",
)
def test_bar_no_false_merge(bench):
    assert _false_merges(bench) == {}


@pytest.mark.xfail(
    strict=True,
    reason="BASELINE step 4, 16 Dec 2026 (baseline.json): code joins word-for-word repeats (cases 1, 10); on the connected Claude"
    " app the AI's grouping joins the reworded repeats of cases 2 and 14 (client CRS 0 extra) and one of case 3's two (the page"
    " pass's line shares neither page nor field with the checker's, so no clique: 1 extra); on the Claude API and Local only the"
    " step does not run ('Repeats not grouped'): client CRS 1 extra row on 6/api, 11/local, 14/api, 14/local; team rows of every"
    " repeat are flagged (counted apart, 'two rule books' included)",
)
def test_bar_no_unlabelled_extra_row_on_the_target_cases(bench):
    assert _extra(bench) == {}

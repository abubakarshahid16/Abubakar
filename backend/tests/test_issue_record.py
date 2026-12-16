"""THE CANONICAL ISSUE RECORD (ARCHITECTURE-CONSOLIDATION step 2): additive tables and columns, written for new runs at store time,
read by nothing that groups, words or counts rows.

  * the schema: `aim_issues`, `aim_issue_links`, the line columns (`requirement_item_id`, `producer`, `action`, `subject_tag`),
    `aim_runs.issue_record_version`, a nullable `aim_comment_decisions.issue_id`; a migration of an older database adds them, nullable;
  * a new run records the marker `issue-1` when it starts and gets the record from data the pipeline already has (no AI call): the
    checklist requirement id a focused line used to lose (D9), who wrote each line, the writer's own action, the paper's recorded
    equipment tag where its verified quote prints it; one issue per line, its `own` link;
  * a run without the marker (every run made before) and a signed run: nothing written;
  * OLD RUNS BYTE-IDENTICAL: over every benchmark fixture, the page and every file of a run read the same with the record, with the
    record stripped back to the older database shape (no new tables, no new columns), and after the migration adds them again
    (team and client CRS every part but openpyxl's write-time stamp; a signed run's contractor copy byte for byte).

Invented values only (the benchmark's own fixtures, `tests/fixtures/synthetic/duplicates/`).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from app import aim_review_issues as I
from app import aim_review_store as S
from tests.dup_bench import harness as H

NEW_LINE_COLUMNS = ("requirement_item_id", "producer", "action", "subject_tag")


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info('{table}')")}


def _mem():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------------------------ schema and marker


def test_issue_record_columns():
    conn = _mem()
    S._create(conn)
    assert {"run_id", "issue_id", "requirement_item_id", "book_document_id", "clause", "source_document_id", "source_revision",
            "page", "subject_tag", "deviation", "action", "evidence_lines_json", "applicability", "status", "decision_key",
            "made_by", "made_at"} <= _columns(conn, I.ISSUES)  # fmt: skip
    assert {
        "run_id",
        "line_no",
        "issue_id",
        "relation",
        "made_by",
        "reason",
        "made_at",
    } <= _columns(conn, I.ISSUE_LINKS)
    assert set(NEW_LINE_COLUMNS) <= _columns(conn, S.LINES)
    assert "issue_record_version" in _columns(conn, S.RUNS)
    assert "issue_id" in _columns(conn, S.DECISIONS)
    # the column list the line insert names is unchanged: an older line shape still stores
    assert not set(NEW_LINE_COLUMNS) & set(S.LINE_COLUMNS)


def test_a_migration_of_an_older_database_adds_nullable_columns_and_keeps_its_rows():
    conn = _mem()
    S._create(conn)
    _strip(conn)
    conn.execute(
        f"INSERT INTO {S.RUNS} (run_id, paper_document_id, status, created_at) VALUES ('run-old', 'doc-old', 'done', 'x')"
    )
    conn.execute(
        f"INSERT INTO {S.LINES} (run_id, line_no, item_id, label, shown_label) VALUES ('run-old', 1, 'R1', 'Met', 'x')"
    )
    S._create(conn)
    S._create(conn)  # twice: idempotent
    row = dict(
        conn.execute(f"SELECT * FROM {S.LINES} WHERE run_id = 'run-old'").fetchone()
    )
    assert all(row[c] is None for c in NEW_LINE_COLUMNS) and row["item_id"] == "R1"
    assert S.run(conn, "run-old")["issue_record_version"] is None
    assert I.issues(conn, "run-old") == []


def test_a_new_run_records_the_marker_and_an_older_run_gets_no_record():
    conn = _mem()
    S._create(conn)
    S.start_run(conn, "run-new", "doc-new", "2026-12-16T00:00:00Z")
    assert S.run(conn, "run-new")["issue_record_version"] == I.ISSUE_RECORD == "issue-1"
    conn.execute(
        f"INSERT INTO {S.RUNS} (run_id, paper_document_id, status, created_at) VALUES ('run-old', 'doc-new', 'queued', 'x')"
    )
    line = {"label": "AI opinion", "item_id": "W001", "requirement_item_id": "R7", "producer": "writer", "action": "State it.",
            "page": 1, "quote": "invented words", "comment": "invented comment"}  # fmt: skip
    for run_id in ("run-new", "run-old"):
        S.finish_run(
            conn, run_id, {"status": "done", "lines": [line]}, "2026-12-16T00:00:01Z"
        )
    new = I.issue_fields(conn, "run-new")
    assert new == [
        {
            "line_no": 1,
            "requirement_item_id": "R7",
            "producer": "writer",
            "action": "State it.",
            "subject_tag": None,
        }
    ]
    assert I.issue_fields(conn, "run-old") == [
        {"line_no": 1, **dict.fromkeys(NEW_LINE_COLUMNS)}
    ]
    assert I.issues(conn, "run-old") == []
    (issue,) = I.issues(conn, "run-new")
    assert (
        issue["requirement_item_id"] == "R7"
        and issue["evidence_lines"] == [1]
        and issue["status"] == "open"
    )
    assert (
        issue["deviation"] == "concern"
        and issue["source_document_id"] == "doc-new"
        and issue["decision_key"] is None
    )
    assert [lk["relation"] for lk in issue["links"]] == ["own"]
    # the page and the files read `lines()`: the record's columns are not in it, for the new run as for the old
    assert not set(NEW_LINE_COLUMNS) & set(S.lines(conn, "run-new")[0])


def test_a_signed_run_is_never_written_again():
    conn = _mem()
    S._create(conn)
    S.start_run(conn, "run-s", "doc-s", "x")
    conn.execute(f"INSERT INTO {S.SIGNOFFS} (id, run_id, paper_document_id, signed_by, signed_at, review_code, counts_json,"
                 " decisions_digest, team_sha256) VALUES ('s1', 'run-s', 'doc-s', 'u', 'x', 'c', '{}', 'd', 't')")  # fmt: skip
    S.finish_run(
        conn,
        "run-s",
        {"status": "done", "lines": [{"label": "Met", "producer": "writer"}]},
        "x",
    )
    assert (
        I.issues(conn, "run-s") == []
        and I.issue_fields(conn, "run-s")[0]["producer"] is None
    )


def test_a_fault_in_the_record_never_stops_the_store(monkeypatch):
    conn = _mem()
    S._create(conn)
    S.start_run(conn, "run-f", "doc-f", "x")

    def boom(*_a, **_k):
        raise RuntimeError("invented fault")

    monkeypatch.setattr(I, "_write", boom)
    S.finish_run(conn, "run-f", {"status": "done", "lines": [{"label": "Met"}]}, "x")
    assert len(S.lines(conn, "run-f")) == 1 and S.run(conn, "run-f")["status"] == "done"
    assert I.issues(conn, "run-f") == []


def test_the_deviation_kind_is_read_from_the_stored_label():
    assert (
        I.deviation_kind({"label": "Question", "shown_label": "Question"}) == "question"
    )
    assert (
        I.deviation_kind({"label": "Not met", "shown_label": S.FAIL_BY_CODE}) == "value"
    )
    assert (
        I.deviation_kind({"label": "Not met", "shown_label": "AI opinion: not met"})
        == "not met"
    )
    assert (
        I.deviation_kind({"label": "AI opinion", "shown_label": "AI opinion"})
        == "concern"
    )
    assert (
        I.deviation_kind({"label": "Met", "shown_label": "Question"}) == "question"
    )  # a deferred value
    assert (
        I.deviation_kind({"label": "Does not apply", "shown_label": S.NOT_CITED_SHOWN})
        == "does not apply"
    )


def test_the_subject_tag_is_a_recorded_tag_the_verified_quote_prints():
    tags = ["99-PV-0417", "99-PV-0418"]
    assert I.subject_tag(tags, "valve 99 PV 0417 seat leakage", "") == "99-PV-0417"
    assert I.subject_tag(tags, "", "tag 99-PV-0418 body") == "99-PV-0418"
    assert I.subject_tag(tags, "no tag here", "nor here") == ""
    assert I.subject_tag([], "99-PV-0417", "") == ""


# ------------------------------------------------------------------ on the real job: every route of the benchmark


def _strip(conn) -> None:
    """The database as it was before step 2: no issue tables, none of the added columns."""
    conn.execute(f"DROP TABLE IF EXISTS {I.ISSUES}")
    conn.execute(f"DROP TABLE IF EXISTS {I.ISSUE_LINKS}")
    for table, cols in (
        (S.LINES, NEW_LINE_COLUMNS),
        (S.RUNS, ("issue_record_version",)),
        (S.DECISIONS, ("issue_id",)),
    ):
        for col in cols:
            if col in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    conn.commit()


def _read_all(client, h, paper: str, run_id: str) -> dict:
    """The page as served (less the completeness check's own read time, stamped at each read) and every file the run has (sha256 and
    the parts hash without openpyxl's write-time stamp)."""
    page = client.get(
        f"/api/reviews/papers/{paper}/general", params={"run_id": run_id}, headers=h
    )
    assert page.status_code == 200, page.text
    body = page.json()
    (body.get("completeness") or {}).pop("checked_at", None)
    files = {}
    for copy in ("team", "crs", "contractor"):
        r = client.get(f"/api/reviews/papers/{paper}/general/sheet", params={"run_id": run_id, "copy": copy, "rough_draft_ok": True},
                       headers=h)  # fmt: skip
        files[copy] = (r.status_code, hashlib.sha256(r.content).hexdigest() if copy == "contractor" and r.status_code == 200 else "",
                       H._parts_hash(r.content) if r.status_code == 200 else "")  # fmt: skip
    pages = client.get(f"/api/reviews/runs/{run_id}/pages", headers=h)
    assert pages.status_code == 200, pages.text
    return {
        "page": json.dumps(body, sort_keys=True),
        "files": files,
        "pages": (pages.status_code, pages.text),
    }


def _one_run(tmp, case: dict):
    from fastapi.testclient import TestClient

    from app import db
    from app.main import app

    route = H.routes_of(case)[0]
    with H.world(tmp, case, route) as w:
        client, h, paper = TestClient(app), w["headers"], H.paper_id(case)
        run_id = H._start_and_run(
            client,
            h,
            paper,
            "local" if route == "local" else "claude",
            route,
            H.Script(case),
        )
        if case.get("signed"):
            H._sign(client, h, paper, run_id)
        conn = db.connect()
        record = {"run": S.run(conn, run_id), "fields": I.issue_fields(conn, run_id), "issues": I.issues(conn, run_id),
                  "lines": S.lines(conn, run_id)}  # fmt: skip
        with_record = _read_all(client, h, paper, run_id)
        _strip(conn)
        old_shape = _read_all(client, h, paper, run_id)
        S.ensure_schema(conn)
        migrated = _read_all(client, h, paper, run_id)
        after = {
            "run": S.run(conn, run_id),
            "issues": I.issues(conn, run_id),
            "fields": I.issue_fields(conn, run_id),
        }
        return record, with_record, old_shape, migrated, after


@pytest.fixture(scope="module")
def runs(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("issue_record")
    out = {}
    for case in H.load_cases():
        d = root / f"c{case['id']:02d}"
        d.mkdir()
        out[case["id"]] = (case, *_one_run(d, case))
    return out


def test_every_new_run_carries_the_record_one_issue_per_line(runs):
    for cid, (case, record, *_rest) in runs.items():
        assert record["run"]["issue_record_version"] == "issue-1", cid
        n = len(record["lines"])
        assert n and len(record["fields"]) == n and len(record["issues"]) == n, cid
        # step 3: a joined issue's lead lists every line it holds; the issues it took say "joined" (each still lists its own line)
        open_ = [x for x in record["issues"] if x["status"] != "joined"]
        assert sorted(i for x in open_ for i in x["evidence_lines"]) == list(
            range(1, n + 1)
        ), cid
        assert len({x["issue_id"] for x in record["issues"]}) == n, cid
        assert all(
            f["producer"] in (*I.PRODUCERS, "other") for f in record["fields"]
        ), cid
        assert all(
            x["source_document_id"] == H.paper_id(case) for x in record["issues"]
        ), cid
        # every line has its `own` link; step 3 adds only `exact` (joined by code), `proposed_same` and `kept_apart` links, by code
        owns = sorted(
            lk["line_no"]
            for x in record["issues"]
            for lk in x["links"]
            if lk["relation"] == "own"
        )
        assert owns == list(range(1, n + 1)), cid
        assert all(
            (
                lk["relation"] in ("own", "exact", "proposed_same", "kept_apart")
                and lk["made_by"] == "code"
            )
            # step 4 (`aim_review_same_issue`, the connected app only): a flagged pair the AI judged one point, made by "ai"
            or (
                lk["relation"] == "ai_joined"
                and lk["made_by"] == "ai"
                and case["route"] in ("app", "all")
            )
            for x in record["issues"]
            for lk in x["links"]
        ), cid


def test_the_focused_line_keeps_its_checklist_requirement_id_and_who_wrote_it(runs):
    """D9: `item_id` is the comment id (W001 / E002); `requirement_item_id` keeps the checklist item the comment's basis names."""
    _case, record, *_rest = runs[
        3
    ]  # writer, checker and page pass raise the same point
    by_item = {
        ln["item_id"]: f
        for ln, f in zip(record["lines"], record["fields"], strict=True)
    }
    comments = {
        k: v for k, v in by_item.items() if k and k[0] in "WE" and k[1:].isdigit()
    }
    assert {f["producer"] for f in comments.values()} == {
        "writer",
        "checker",
        "page pass",
    }
    assert all(
        f["requirement_item_id"] and f["requirement_item_id"] != k
        for k, f in comments.items()
    )
    assert all(f["action"] for f in comments.values())
    # the same requirement across producers is a key code can read (the join itself: step 3, `aim_review_issue_join`)
    assert len({f["requirement_item_id"] for f in comments.values()}) < len(comments)


def test_old_runs_read_byte_identical_with_and_without_the_record(runs):
    """A run made before the record (its tables and columns taken away, then migrated) reads byte-identical. With the record, a run
    reads the same unless step 3 joined or flagged one of its lines (`tests/test_dup_bench_golden.py` pins what then differs)."""
    for cid, (_case, record, with_record, old_shape, migrated, _after) in runs.items():
        assert migrated == old_shape, cid
        touched = any(
            lk["relation"] != "own" for x in record["issues"] for lk in x["links"]
        )
        assert (with_record == old_shape) is not touched, cid


def test_a_run_made_before_is_left_untouched_by_the_migration(runs):
    for cid, (*_rest, after) in runs.items():
        assert after["run"]["issue_record_version"] is None, cid
        assert after["issues"] == [], cid
        assert all(f[c] is None for f in after["fields"] for c in NEW_LINE_COLUMNS), cid


def test_the_signed_case_files_identical(runs):
    signed = [cid for cid, (case, *_r) in runs.items() if case.get("signed")]
    assert signed
    for cid in signed:
        _case, _record, with_record, old_shape, migrated, _after = runs[cid]
        assert with_record["files"]["contractor"][0] == 200, cid
        assert with_record["files"] == old_shape["files"] == migrated["files"], cid

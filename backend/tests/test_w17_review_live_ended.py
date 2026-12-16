"""The live centre for runs that ended early or with a note, and the plants the reviewer named. Invented values only."""

import json

from app import aim_review_store, db
from tests.test_aim_sheet_rule import (  # noqa: F401 - fixture
    BOOK,
    HIDDEN_BOOK,
    PAPER,
    RUN,
    world,
)
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_w17_review_live import _live, _running


def _set(
    status: str,
    stop: str | None = None,
    lines: bool = True,
    outcome: dict | None = None,
) -> None:
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET status = ?, stop_reason = ? WHERE run_id = ?",
            (status, stop, RUN),
        )
        if not lines:
            conn.execute(
                f"DELETE FROM {aim_review_store.LINES} WHERE run_id = ?", (RUN,)
            )
        if outcome is not None:
            conn.execute(
                "UPDATE review_runs SET outcome_json = ? WHERE id = ?",
                (json.dumps(outcome), RUN),
            )
        conn.commit()


def test_a_stopped_run_with_no_lines_never_shows_every_step_completed(world):  # noqa: F811
    _set("stopped", "aim_judge: stop account_no_credit", lines=False)
    body = _live().json()
    assert [s["state"] for s in body["steps"]] == ["pending"] * 5
    states = {c["id"]: c["state"] for c in body["capabilities"]}
    assert states["checklist"] == "pending" and states["judging"] == "pending"
    assert body["findings_total"] == 0 and body["ended"] is True


def test_a_stopped_run_shows_the_step_it_stopped_on_as_stopped(world):  # noqa: F811
    _set("stopped", lines=False)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, review_run_id, progress_done, progress_total, progress_label)"
            " VALUES ('job_s', ?, 'aim_review', 'failed', '2026-12-07T10:00:00Z', '2026-12-07T10:01:00Z', ?, 2, 5, 'checklist')",
            (PAPER, RUN),
        )
        conn.commit()
    body = _live().json()
    assert [s["state"] for s in body["steps"]] == [
        "completed",
        "completed",
        "stopped",
        "pending",
        "pending",
    ]
    assert {c["id"]: c["state"] for c in body["capabilities"]}["judging"] == "pending"


def test_judging_is_not_completed_while_it_is_pending(world):  # noqa: F811
    _running("name the paper")
    states = {c["id"]: c["state"] for c in _live().json()["capabilities"]}
    assert states["judging"] == "pending" and states["checklist"] == "pending"


def test_a_failed_run_says_a_plain_sentence_never_an_error_code(world):  # noqa: F811
    _set("failed", "StepTimeLimit", lines=False)
    got = _live().json()
    assert (
        got["ended_note"]
        == "The review stopped on an error and was not retried; start it again."
    )
    assert "StepTimeLimit" not in json.dumps(got)


def test_a_cancel_that_came_after_the_points_were_saved_is_said_only_when_done(world):  # noqa: F811
    note = "Cancel came while the points were being stored; the review finished and its points are kept."
    _set("done", outcome={"cancel_note": note})
    assert _live().json()["ended_note"] == note
    _set("running", outcome={"cancel_note": note})
    assert _live().json()["ended_note"] is None


def test_no_second_reader_is_claimed_when_none_is_stored(world):  # noqa: F811
    body = _live().json()
    assert body["findings"] and all(
        f["independent_check"] is None for f in body["findings"]
    )
    assert "independent" not in {c["id"] for c in body["capabilities"]}


def test_findings_counts_by_stage_come_from_the_server_not_from_the_capped_list(world):  # noqa: F811
    body = _live().json()
    by = body["findings_by_stage"]
    assert by["draft_sheet"] + by["preliminary"] == body["findings_total"]


def test_a_book_the_caller_may_not_open_is_in_no_key_of_a_finished_run(world):  # noqa: F811
    from tests.test_aim_sheet_rule import make_run as _make

    with db.connect() as conn:
        conn.execute("DELETE FROM aim_runs WHERE run_id = ?", (RUN,))
        conn.execute("DELETE FROM aim_lines WHERE run_id = ?", (RUN,))
        conn.execute("DELETE FROM review_runs WHERE id = ?", (RUN,))
    _make(books=[BOOK, HIDDEN_BOOK])  # a finished run that used a book the caller may not open
    got = _live(allowed=(PAPER, BOOK))  # gated whole (readable_refs, #2277): counted, never named
    assert got.status_code == 403 and "1 rule book(s) you cannot open" in got.text
    assert HIDDEN_BOOK not in got.text and "invented-secret" not in got.text

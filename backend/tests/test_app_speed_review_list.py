# ruff: noqa: F811
"""The review list opens at once (24 Dec 2026): an unchanged review's older numbers are shown and counted again beside the pages, never
inside a request. A changed review is counted at once, as before. Invented values."""

from __future__ import annotations

import threading

import pytest

from app import aim_review_runs, helper_process, live_guard
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture

SEAL = "INSERT INTO record_seals (run_id, cause_document_id, cause, sealed_at) VALUES (?, ?, 'book', '2026-12-24T10:00:00Z')"


class Conn:
    """What `counts_of` asks a connection for."""

    def execute(self, _sql):
        return [(0, "main", "x.sqlite")]


@pytest.fixture
def lane(monkeypatch):
    """The look-up process, watched: what it was asked, and a gate to hold it."""
    monkeypatch.setenv(live_guard.SERVER_ENV, live_guard.SERVER_VALUE)
    monkeypatch.setattr(aim_review_runs, "_counts_kept", {})
    monkeypatch.setattr(aim_review_runs, "_again", {})
    monkeypatch.setattr(aim_review_runs, "COUNTS_KEPT_SECONDS", 0.0)
    here: list[str] = []
    asked: list[str] = []
    state = {"sig": ("a",), "points": 1, "fault": None}
    gate = threading.Event()

    def count(_conn, run_id):
        here.append(run_id)
        return {"points": state["points"]}

    def run(fn, run_id):
        assert fn is aim_review_runs.counts_now
        asked.append(run_id)
        gate.wait(10)
        if state["fault"]:
            raise state["fault"]
        return state["sig"], {"points": state["points"]}

    monkeypatch.setattr(aim_review_runs, "_counts_of", count)
    monkeypatch.setattr(helper_process.LOOKUP, "run", run)
    yield state, here, asked, gate
    gate.set()
    _settled()


def _settled() -> None:
    thread = aim_review_runs._again_thread
    if thread is not None:
        thread.join(10)
    assert aim_review_runs._again_thread is None and not aim_review_runs._again


def _points(state) -> int:
    return aim_review_runs.counts_of(Conn(), "r", state["sig"])["points"]


def test_an_older_number_is_shown_at_once_and_counted_again_beside_the_page(lane):
    state, here, asked, gate = lane
    assert _points(state) == 1 and here == ["r"]
    state["points"] = 2  # something outside the review itself moved its number
    assert [_points(state) for _ in range(5)] == [
        1
    ] * 5  # nobody waits for the held look-up process
    assert here == ["r"]
    gate.set()
    _settled()
    assert asked == ["r"]  # five openings, one count
    assert _points(state) == 2 and here == ["r"]


def test_a_changed_review_is_counted_at_once(lane):
    state, here, _asked, _gate = lane
    _points(state)
    state.update(sig=("b",), points=7)
    assert _points(state) == 7 and here == ["r", "r"]


def test_a_count_that_failed_leaves_no_old_number_behind(lane):
    state, here, _asked, gate = lane
    _points(state)
    state["fault"] = helper_process.HelperStopped("ended")
    gate.set()
    _points(state)
    _settled()
    state["points"] = 3
    assert _points(state) == 3 and here == ["r", "r"]


def test_without_the_look_up_process_it_is_counted_in_the_request_as_before(
    lane, monkeypatch
):
    state, here, asked, _gate = lane
    monkeypatch.setattr(helper_process, "apart", lambda: False)
    _points(state)
    state["points"] = 2
    assert _points(state) == 2 and here == ["r", "r"] and asked == []


def test_a_closing_server_ends_the_line(lane):
    state, _here, asked, gate = lane
    _points(state)
    state["fault"] = helper_process.ServerStopping("closing")
    gate.set()
    aim_review_runs._count_again([("x.sqlite", "r"), ("x.sqlite", "s")])
    _settled()
    assert asked == ["r"]


def test_the_numbers_from_the_look_up_process_are_the_ones_of_the_request(
    temp_db, monkeypatch
):
    """A real child process and stored reviews, as after a start: the first opening of the list counts nothing itself."""
    from app import db
    from app.config import settings
    from tests import test_aim_sheet_rule as sheet

    sheet._doc(sheet.PAPER, "invented-paper.pdf")
    sheet._doc(sheet.BOOK, "invented-book.pdf")
    sheet.make_run("gen_a", created="2026-11-17T10:00:00Z")
    sheet.make_run("gen_running", status="running", created="2026-11-18T10:00:00Z")
    monkeypatch.setenv(live_guard.SERVER_ENV, live_guard.SERVER_VALUE)
    monkeypatch.setattr(aim_review_runs, "_counts_kept", {})
    monkeypatch.setattr(aim_review_runs, "_again", {})
    monkeypatch.setattr(settings, "startup_warmup", True)
    conn = db.connect()
    truth = aim_review_runs._counts_of(conn, "gen_a")
    try:
        assert aim_review_runs.count_ahead()
        _settled()
    finally:
        helper_process.LOOKUP.stop()
    monkeypatch.setattr(
        aim_review_runs,
        "_counts_of",
        lambda *_a: pytest.fail("counted inside the request"),
    )
    assert [k[1] for k in aim_review_runs._counts_kept] == ["gen_a"]
    assert aim_review_runs.counts_of(conn, "gen_a") == truth and truth["points"] > 0


def test_a_sealed_review_never_shows_its_old_numbers(temp_db, monkeypatch):
    from app import db
    from tests import test_aim_sheet_rule as sheet

    sheet._doc(sheet.PAPER, "invented-paper.pdf")
    sheet._doc(sheet.BOOK, "invented-book.pdf")
    sheet.make_run("gen_a", created="2026-11-17T10:00:00Z")
    monkeypatch.setattr(aim_review_runs, "_counts_kept", {})
    monkeypatch.setattr(aim_review_runs, "_count_again", lambda _keys: True)
    conn = db.connect()
    assert aim_review_runs.counts_of(conn, "gen_a")["points"] > 0
    with conn:
        conn.execute(SEAL, ("gen_a", sheet.BOOK))
    assert aim_review_runs.counts_of(conn, "gen_a") is None
    assert aim_review_runs.counts_now("gen_a") == (None, None)


def test_a_thread_that_could_not_start_is_tried_again(lane, monkeypatch):
    state, here, asked, gate = lane
    _points(state)
    with monkeypatch.context() as full:

        def no_thread(_self):
            raise RuntimeError("can't start new thread")

        full.setattr(threading.Thread, "start", no_thread)
        assert _points(state) == 1 and here == ["r", "r"]  # the page counted by itself
    gate.set()
    _points(state)
    _settled()
    assert asked == ["r"]


def test_the_app_opens_when_the_reviews_cannot_be_counted_ahead(monkeypatch):
    from app import aim_review_store
    from app.config import settings

    monkeypatch.setattr(settings, "startup_warmup", True)

    def broken(_conn):
        raise OSError("disk")

    monkeypatch.setattr(aim_review_store, "has_tables", broken)
    assert aim_review_runs.count_ahead() is False
    monkeypatch.setattr(settings, "startup_warmup", False)
    assert aim_review_runs.count_ahead() is False

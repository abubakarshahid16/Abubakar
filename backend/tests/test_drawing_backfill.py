"""The idle back-fill also reads the drawing pages a finished pass left, then the P&ID pages among them, one page at a time
(`app/drawing_backfill.py`), and the document page offers "Read drawings as pictures" with honest counts.

Everything is invented (ZQ tags, 2031 dates): PDFs made here, a thread plays the connected Claude app, no network, no Claude API, USD 0.

  B1 a finished pass leaves pages (past its limit); the back-fill hands them over ONE at a time, each one request, until none is owed;
  B2 a page already read (or with nothing more than its text, or refused by the gate, or read in a review) is never asked again; a
     new version of the file is read afresh;
  B3 a blocked file (by name, by checksum, or blocked after its first page) is never handed over; it is counted, never named;
  B4 it gives way to a person's request waiting for the app (before a page, and between pages);
  B5 a page the app calls a P&ID gets its structured reading, once, through the same lane;
  B6 an administrator's "Read drawings as pictures" works with the automatic lines off, for that document only;
  B7 the routes: counts with reasons, who may start it, a document the caller may not read.
"""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import access, claude_approved, claude_host, pid_reading
from app import document_parts as DP
from app import drawing_backfill as BF
from app import drawing_pictures as DPIC
from app.aim_review import figure_pages, host_queue
from app.config import settings
from tests.test_aim_method_helpers import _hex, open_aim_db
from tests.test_drawing_pictures import _paper, _scan, _sketch

PID_READING = {
    "kind": "piping and instrument diagram",
    "reading": "Invented ZQ sheet: pump ZQ-P-101 to valve ZQ-XV-102. Dated 2031-01-05.",
    "not_understood": "",
}
DRAWING = {
    "kind": "drawing",
    "reading": "Invented ZQ sketch, dated 2031-01-05.",
    "not_understood": "",
}
#: Answers both shapes the lane asks for (a page's picture reading, a P&ID part's items).
ANSWER = {
    **PID_READING,
    **{k: [] for k in pid_reading.LISTS},
    "connections": [],
    "flow_summary": "",
}


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def lane(tmp_path, monkeypatch):
    root = tmp_path / "mcp_lane"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    monkeypatch.setattr(settings, "library_pictures_auto_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: root)
    monkeypatch.setattr(DPIC, "_paused_until", 0.0)
    monkeypatch.setattr(
        DPIC, "kick", lambda: None
    )  # the line itself is driven by hand here
    for name in ("_FOUND", "_FAILED_AT", "_INFLIGHT", "_CLEAN", "_TRIED", "_ASKED"):
        monkeypatch.setattr(BF, name, type(getattr(BF, name))())
    monkeypatch.setattr(DPIC, "_KEPT", {})
    host_queue.touch_alive(root)
    return root


class _Stop(threading.Event):
    """Ends the invented app and waits until it has ended: a loop still looking would take the next request a test puts down."""

    line = None

    def set(self):
        super().set()
        self.line.join(10)


def _app(root, seen, answer=None):
    stop = _Stop()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(
                root, req["id"], json.dumps(answer or DRAWING), "invented-model"
            )

    stop.line = threading.Thread(target=loop, daemon=True)
    stop.line.start()
    return stop


def _pages(conn, doc):
    return {r["page_no"]: r for r in DP.of(conn, doc) if r["kind"] == figure_pages.KIND}


def _drive(conn, *, auto=True, most=20):
    """What the background line does, by hand: the next unit, then do it, until nothing is owed. The units done."""
    done = []
    for _ in range(most):
        unit = BF.next_unit(conn, auto)
        if unit is None:
            break
        done.append(unit)
        BF.execute(unit, lambda: False)
    return done


def _first_pass_with_limit(
    conn, tmp_path, monkeypatch, doc="doc_bf1", makers=(_sketch, _scan, _sketch)
):
    monkeypatch.setattr(figure_pages, "MAX_PAGES", 1)
    doc = _paper(conn, tmp_path, list(makers), doc=doc)
    assert DPIC.read_document(doc) == {
        "page_picture read": 1,
        "page_picture refused": len(makers) - 1,
    }
    return doc


def _waiting_request(root, name="0000000000001-0001-review"):
    host_queue._write_atomic(
        root / "requests" / f"{name}.json", {"id": name, "lane": "review"}
    )


# ------------------------------------------------------------------ B1


def test_b1_the_pages_a_finished_pass_left_are_read_one_page_at_a_time(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
        assert doc not in DPIC.pending(
            aim_db, 100
        )  # the old line is done with it: this is the gap the back-fill closes
        before = len(seen)
        got = _drive(aim_db)
    finally:
        stop.set()
    assert [u[3] for u in got] == [
        frozenset({2}),
        frozenset({3}),
    ]  # one page a unit, in page order
    assert len(seen) - before == 2  # one request a page
    assert {n: r["state"] for n, r in _pages(aim_db, doc).items()} == {
        1: DP.READ,
        2: DP.READ,
        3: DP.READ,
    }
    assert [c["why"] for c in _consents_of(aim_db, doc)][1:] == [
        DPIC.WHY_BACKFILL
    ] * 2  # a consent record before each page
    got = BF.status(aim_db, doc)
    assert (got["found"], got["read"], got["not_read"]) == (3, 3, 0)


def _consents_of(conn, doc):
    DPIC.ensure(conn)
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM picture_reading_consent WHERE document_id = ? ORDER BY created_at",
            (doc,),
        )
    ]


def test_b1_the_counts_say_why_a_page_is_not_read(aim_db, tmp_path, lane, monkeypatch):
    stop = _app(lane, [])
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
    finally:
        stop.set()
    got = BF.status(aim_db, doc)
    assert (got["found"], got["read"], got["not_read"]) == (3, 1, 2)
    assert got["reasons"] == [{"reason": _PLAIN_PAST, "pages": 2}]
    with aim_db:  # a page nobody asked yet says so
        aim_db.execute(
            "DELETE FROM document_parts WHERE document_id = ? AND part_no = 3", (doc,)
        )
    assert {r["reason"] for r in BF.status(aim_db, doc)["reasons"]} == {
        _PLAIN_PAST,
        BF.NOT_TRIED,
    }


def test_b1_with_the_switch_off_nothing_is_picked(aim_db, tmp_path, lane, monkeypatch):
    stop = _app(lane, [])
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
        monkeypatch.setattr(settings, "library_pictures_auto_enabled", False)
        assert DPIC._next() is None and BF.next_unit(aim_db, False) is None
        monkeypatch.setattr(settings, "library_pictures_auto_enabled", True)
        assert (
            DPIC._next() is not None and BF.next_unit(aim_db, True)[0] == doc
        )  # the library's own pending documents come first
    finally:
        stop.set()


# ------------------------------------------------------------------ B2: never read again


def test_b2_a_page_already_read_is_never_asked_again(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
        _drive(aim_db)
        settled = len(seen)
        assert BF.next_unit(aim_db, True) is None  # all three read
        assert BF.owed_pages(aim_db, doc, _hex(doc)) == []
        # even a forced unit for a page already read asks nothing (the store, by file checksum, answers)
        BF.execute((doc, DPIC.WHY_BACKFILL, None, frozenset({1})), lambda: False)
        BF.execute((doc, DPIC.WHY_BACKFILL, None, frozenset({3})), lambda: False)
    finally:
        stop.set()
    assert len(seen) == settled


def test_b2_nothing_more_than_its_text_and_a_gate_refusal_are_final_but_a_new_file_is_read_afresh(
    aim_db, tmp_path, lane, monkeypatch
):
    stop = _app(lane, [])
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
    finally:
        stop.set()
    sha = _hex(doc)
    with aim_db:
        DP.put(
            aim_db,
            doc,
            figure_pages.KIND,
            2,
            method=DP.CLAUDE_MCP,
            state=DP.NO_TEXT,
            page_no=2,
            file_sha256=sha,
        )
        DP.put(aim_db, doc, figure_pages.KIND, 3, method=DP.CLAUDE_MCP, state=DP.REFUSED, page_no=3, file_sha256=sha,
               reason=DPIC.REFUSED_WORDS)  # fmt: skip
    assert (
        BF.owed_pages(aim_db, doc, sha) == []
    )  # a page with only its text, and a page the gate refused: not asked again
    assert BF.owed_pages(aim_db, doc, "f" * 64) == [
        1,
        2,
        3,
    ]  # another version of the file: nothing of the old one counts


def test_b2_a_page_read_by_a_review_is_not_read_again_here(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [_sketch, _scan], doc="doc_bf2")
    sha = _hex(doc)
    with aim_db:  # what a review's own reader stored (same store, same method)
        for n in (1, 2):
            DP.put(
                aim_db,
                doc,
                figure_pages.KIND,
                n,
                method=DP.CLAUDE_MCP,
                state=DP.READ,
                page_no=n,
                text="x",
                file_sha256=sha,
            )
    assert BF.owed_pages(aim_db, doc, sha) == []


def test_b2_a_page_asked_once_in_this_run_and_not_answered_is_not_asked_again_until_a_restart(
    aim_db, tmp_path, lane, monkeypatch
):
    monkeypatch.setattr(
        settings, "claude_host_task_timeout_seconds", 1
    )  # a silent app is waited for one second
    stop = _app(lane, [])
    try:
        _first_pass_with_limit(aim_db, tmp_path, monkeypatch, makers=(_sketch, _sketch))
    finally:
        stop.set()
    time.sleep(0.1)
    unit = BF.next_unit(aim_db, True)
    assert unit[3] == frozenset({2})
    BF.execute(unit, lambda: False)  # nobody answers
    assert (
        BF.next_unit(aim_db, True) is None
    )  # a loop on a silent app cannot spin on one page


# ------------------------------------------------------------------ B3: a blocked file


def _block(name_key=None, sha=None):
    claude_approved.block_file_path().write_text(
        json.dumps(
            {
                "blocked_names": [name_key] if name_key else [],
                "blocked_sha256": [sha] if sha else [],
            }
        )
    )


@pytest.mark.parametrize("how", ["name", "checksum"])
def test_b3_a_file_blocked_after_its_first_page_hands_over_nothing_more(
    aim_db, tmp_path, lane, monkeypatch, how
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch, doc="doc_blk")
        before = len(seen)
        _block(name_key="doc_blk") if how == "name" else _block(sha=_hex(doc))
        unit = BF.next_unit(
            aim_db, True
        )  # the unit is picked (the block is the send gate's to say) ...
        got = BF.execute(
            unit, lambda: False
        )  # ... and refused there, before any picture is made
        assert got == {"skipped": "blocked: never handed to the Claude app"}
        assert (
            BF.next_unit(aim_db, True) is None
        )  # the pass is marked skipped: the line does not come back to it
    finally:
        stop.set()
    assert len(seen) == before  # nothing was handed over
    assert (
        len(_consents_of(aim_db, doc)) == 1
    )  # no consent row for a page that never left (only the first pass)
    got = BF.status(aim_db, doc)
    assert (got["read"], got["not_read"]) == (1, 2) and "doc_blk" not in json.dumps(
        got
    )  # counted, never named


# ------------------------------------------------------------------ B4: a person's request waits


def test_b4_it_does_not_start_while_another_request_waits_for_the_app(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
    finally:
        stop.set()
    before, consents = len(seen), len(_consents_of(aim_db, doc))
    _waiting_request(lane)
    assert DPIC._next() is None  # the line does not even pick a page
    unit = (doc, DPIC.WHY_BACKFILL, None, frozenset({2}))
    assert "waiting" in BF.execute(
        unit, lambda: False
    )  # nor does a unit already picked go through
    assert "waiting" in BF.execute(
        (doc, BF.WHY_PID, None, frozenset({1})), lambda: False
    )
    assert len(seen) == before and len(_consents_of(aim_db, doc)) == consents
    assert BF.owed_pages(aim_db, doc, _hex(doc)) == [
        2,
        3,
    ]  # and the pages are still owed


def test_b4_a_request_that_arrives_between_two_pages_stops_the_next_page(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
        first = BF.next_unit(aim_db, True)
        assert "waiting" not in BF.execute(first, lambda: False)
    finally:
        stop.set()
    time.sleep(0.1)
    before = len(seen)
    _waiting_request(lane)  # a person's review step arrives now
    assert DPIC._next() is None
    assert "waiting" in BF.execute(
        (doc, DPIC.WHY_BACKFILL, None, frozenset({3})), lambda: False
    )
    assert len(seen) == before


# ------------------------------------------------------------------ B5: P&ID pages


def test_b5_a_page_the_app_calls_a_pid_gets_its_structured_reading_once(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen, ANSWER)  # every page is called a P&ID
    try:
        doc = _first_pass_with_limit(
            aim_db, tmp_path, monkeypatch, makers=(_sketch, _sketch)
        )
        units = _drive(aim_db)
        assert [(u[1] == BF.WHY_PID, sorted(u[3])) for u in units] == [
            (False, [2]),
            (True, [1]),
            (True, [2]),
        ]
        settled = len(seen)
        assert _drive(aim_db) == [] and BF.next_unit(aim_db, True) is None
    finally:
        stop.set()
    assert len(seen) == settled  # a structured reading is never asked again
    assert pid_reading.pages_of(aim_db, doc) == [1, 2]
    assert pid_reading.stored(aim_db, doc, 1)["state"] == pid_reading.DONE
    assert (
        BF.status(aim_db, doc)["pid_pages"] == 2
        and BF.status(aim_db, doc)["pid_read"] == 2
    )


def test_b5_a_page_not_called_a_pid_has_no_structured_reading_asked(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        doc = _first_pass_with_limit(
            aim_db, tmp_path, monkeypatch, makers=(_sketch, _sketch)
        )
        _drive(aim_db)
    finally:
        stop.set()
    assert (
        BF.pid_pages(aim_db, doc, _hex(doc)) == []
        and pid_reading.pages_of(aim_db, doc) == []
    )


def test_b5_a_structured_reading_cut_short_is_read_again_once(
    aim_db, tmp_path, lane, monkeypatch
):
    stop = _app(lane, [], ANSWER)
    try:
        doc = _first_pass_with_limit(
            aim_db, tmp_path, monkeypatch, makers=(_sketch, _sketch)
        )
    finally:
        stop.set()
    sha = _hex(doc)
    assert BF.pid_owed(aim_db, doc, sha) == [1]
    pid_reading._put(
        aim_db,
        doc,
        1,
        sha,
        pid_reading.DONE,
        "code and claude_mcp",
        "m",
        "picture read in 1 of 4 overlapping parts, 3 not read",
        {},
    )
    assert BF.pid_owed(aim_db, doc, sha) == [1]
    pid_reading._put(
        aim_db,
        doc,
        1,
        sha,
        pid_reading.DONE,
        "code and claude_mcp",
        "m",
        "picture read in 4 of 4 overlapping parts",
        {},
    )
    assert BF.pid_owed(aim_db, doc, sha) == []


# ------------------------------------------------------------------ B6: the administrator's button


def test_b6_an_administrators_request_works_with_the_switch_off_and_only_for_that_document(
    aim_db, tmp_path, lane, monkeypatch
):
    seen = []
    stop = _app(lane, seen)
    try:
        asked = _paper(aim_db, tmp_path, [_sketch, _scan], doc="doc_asked")
        other = _paper(aim_db, tmp_path, [_sketch], doc="doc_other")
        monkeypatch.setattr(settings, "library_pictures_auto_enabled", False)
        assert DPIC._next() is None
        BF.ask(asked, None)
        assert BF.running(asked) and DPIC._next()[0] == asked
        _drive(aim_db, auto=False)
    finally:
        stop.set()
    assert {r["state"] for r in _pages(aim_db, asked).values()} == {DP.READ}
    assert _pages(aim_db, other) == {} and not BF.has_asked() and not BF.running(asked)


def test_b6_stop_drops_what_was_asked(aim_db, tmp_path, lane, monkeypatch):
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_stop")
    BF.ask(doc, None)
    DPIC.stop()
    assert not BF.has_asked()


# ------------------------------------------------------------------ B7: the routes


def _client(scope=None):
    from app.main import app

    if scope is not None:
        app.dependency_overrides[access.current_scope] = lambda: scope
    return TestClient(app), app


def test_b7_the_status_route_gives_counts_and_reasons_and_the_start_route_is_for_administrators(
    aim_db, tmp_path, lane, monkeypatch
):
    stop = _app(lane, [])
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch, doc="doc_api")
    finally:
        stop.set()
    client, app = _client()
    try:
        got = client.get(f"/api/library/drawing-pictures/{doc}/status").json()
        assert (got["drawing_pages_found"], got["read"], got["not_read"]) == (3, 1, 2)
        assert got["not_read_reasons"] == [{"reason": _PLAIN_PAST, "pages": 2}]
        _assert_plain([r["reason"] for r in got["not_read_reasons"]])  # what the route really gives the screen
        assert (
            got["can_start"] is True
            and got["running"] is False
            and got["words"] == "1 of 3 drawing pages are read as pictures"
        )
        started = client.post(f"/api/library/drawing-pictures/{doc}/start").json()
        assert started["queued"] is True and BF.running(doc)
        assert (
            client.get(f"/api/library/drawing-pictures/{doc}/status").json()["running"]
            is True
        )
        assert (
            client.post(
                "/api/library/drawing-pictures/no-such-document/start"
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/library/drawing-pictures/no-such-document/status"
            ).status_code
            == 404
        )
        # a person who is not an administrator sees the counts and may not start it
        app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(
            user_id="u1", allowed_document_ids=frozenset({doc})
        )
        assert (
            client.post(f"/api/library/drawing-pictures/{doc}/start").status_code == 403
        )
        assert (
            client.get(f"/api/library/drawing-pictures/{doc}/status").json()[
                "can_start"
            ]
            is False
        )
        # a document the caller may not read: the same 404 as a missing one, nothing counted
        app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(
            user_id="u2", allowed_document_ids=frozenset()
        )
        assert (
            client.get(f"/api/library/drawing-pictures/{doc}/status").status_code == 404
        )
        assert (
            client.post(f"/api/library/drawing-pictures/{doc}/start").status_code == 404
        )
    finally:
        app.dependency_overrides.pop(access.current_scope, None)


def test_b7_switched_off_and_not_ready_documents_say_so(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_off")
    client = _client()[0]
    monkeypatch.setattr(settings, "library_pictures_enabled", False)
    assert (
        "switched off"
        in client.get(f"/api/library/drawing-pictures/{doc}/status").json()["words"]
    )
    assert client.post(f"/api/library/drawing-pictures/{doc}/start").status_code == 404
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    with aim_db:
        aim_db.execute(
            "UPDATE documents SET status = 'extracting' WHERE id = ?", (doc,)
        )
    got = client.get(f"/api/library/drawing-pictures/{doc}/status").json()
    assert (
        got["counted"] is False
        and got["can_start"] is False
        and "not ready" in got["words"]
    )
    assert (
        client.post(f"/api/library/drawing-pictures/{doc}/start").json()["queued"]
        is False
    )
    assert not BF.running(doc)


# ------------------------------------------------------------------ the fix round: plain words, no re-measuring, no spinning


_PLAIN_PAST = "more pages than one automatic reading takes; they are read one by one"


def _assert_plain(lines):
    import re

    words = _internal_words()
    for line in lines:
        assert line and line not in (DP.REFUSED, DP.FAILED, DP.NOT_READABLE, DPIC.PAST_LIMIT, DPIC.REFUSED_WORDS, DPIC.WHY_LATER)
        assert not re.search(r"not read:.*not read|read drawing pages now|send gate", line, re.I)
        for w in words:
            assert not re.search(rf"(?<![A-Za-z0-9_]){w.replace(' ', r'\s+')}(?![A-Za-z0-9_])", line, re.I), (w, line)


def _internal_words():
    import re
    from pathlib import Path

    src = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "everydayWords.test.ts"
    ).read_text()
    block = src.split("export const INTERNAL = [", 1)[1].split("];", 1)[0]
    return re.findall(r'"([^"]+)"', block)


def test_c1_every_real_reason_is_shown_in_plain_words(aim_db, tmp_path, lane):
    import re

    from app import part_reading

    reasons = [
        "", DPIC.REFUSED_WORDS, DPIC.PAST_LIMIT, "past the limit of 20 pages read as pictures in one review", DPIC.WHY_LATER,
        DPIC.NOT_CONNECTED, part_reading.WHY_HUGE, "not read: the review was stopped",
        "not read: the picture reader stopped (ValueError)", "the page's picture holds nothing more than its text",
    ]  # fmt: skip
    said = [BF.plain_reason(None)]
    for state in (DP.REFUSED, DP.FAILED, DP.NOT_READABLE):
        said += [BF.plain_reason({"reason": r, "state": state}) for r in reasons]
    words = _internal_words()
    assert len(words) > 50
    for line in said:
        assert line and line not in (
            DP.REFUSED,
            DP.FAILED,
            DP.NOT_READABLE,
        )  # never a raw state code
        assert not re.search(
            r"not read:.*not read|read drawing pages now|send gate", line, re.I
        )
        for w in words:
            assert not re.search(
                rf"(?<![A-Za-z0-9_]){w.replace(' ', r'\s+')}(?![A-Za-z0-9_])",
                line,
                re.I,
            ), (w, line)


def test_c2_a_one_page_read_does_not_measure_the_whole_document_again(
    aim_db, tmp_path, lane, monkeypatch
):
    stop = _app(lane, [])
    try:
        doc = _first_pass_with_limit(aim_db, tmp_path, monkeypatch)
        calls = []
        real = DPIC.drawing_pages
        monkeypatch.setattr(
            DPIC, "drawing_pages", lambda *a, **k: calls.append(1) or real(*a, **k)
        )
        _drive(aim_db)
    finally:
        stop.set()
    assert BF.status(aim_db, doc)["read"] == 3
    assert (
        len(calls) == 1
    )  # measured once for the checksum, then two pages read from it


def test_c3_a_document_whose_measuring_fails_is_not_measured_again_for_that_checksum(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_fail")
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise ValueError("invented")

    monkeypatch.setattr(DPIC, "drawing_pages", boom)
    for _ in range(3):
        assert BF.status(aim_db, doc)["found"] is None
    assert len(calls) == 1


def test_c4_a_failure_that_repeats_never_spins_the_line(monkeypatch):
    waits, ran = [], []

    class Wake:
        def wait(self, t):
            waits.append(t)
            monkeypatch.setattr(
                DPIC, "_gen", DPIC._gen + 1
            )  # ends the loop after the first rest

        def clear(self):
            pass

        def set(self):
            pass

    monkeypatch.setattr(DPIC, "_wake", Wake())
    monkeypatch.setattr(DPIC, "_next", lambda: ("doc_x", DPIC.WHY_BACKFILL, None, None))
    monkeypatch.setattr(
        BF,
        "execute",
        lambda item, stopped: (
            ran.append(1) or (_ for _ in ()).throw(ValueError("invented"))
        ),
    )
    DPIC._loop(DPIC._gen)
    assert ran == [1] and waits == [DPIC.YIELD_SECONDS]


def test_d1_a_failed_count_is_tried_again_after_a_while_not_on_every_look(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_retry")
    real, calls = DPIC.drawing_pages, []
    fail = {"on": True}

    def flaky(*a, **k):
        calls.append(1)
        if fail["on"]:
            raise ValueError("invented")
        return real(*a, **k)

    monkeypatch.setattr(DPIC, "drawing_pages", flaky)
    assert BF.status(aim_db, doc)["found"] is None
    assert BF.status(aim_db, doc)["found"] is None
    assert len(calls) == 1
    fail["on"] = False
    assert BF.status(aim_db, doc)["found"] is None  # not due yet
    for key in list(BF._FAILED_AT):
        BF._FAILED_AT[key] -= BF.FOUND_RETRY_SECONDS + 1
    assert BF.status(aim_db, doc)["found"] == 1
    assert not BF._FAILED_AT


def test_d2_the_failure_path_keeps_the_count_under_its_cap(monkeypatch):
    monkeypatch.setattr(BF, "_KEEP", 5)
    monkeypatch.setattr(BF, "_FOUND", {})
    monkeypatch.setattr(BF, "_FAILED_AT", {})
    for i in range(20):
        BF._remember((f"d{i}", "s"), None if i % 2 else {1: "x"})
    assert len(BF._FOUND) <= 5
    assert set(BF._FAILED_AT) <= set(BF._FOUND)


def test_d3_the_kept_pages_are_keyed_by_file_and_checksum(monkeypatch):
    monkeypatch.setattr(DPIC, "_KEPT", {})
    calls = []
    monkeypatch.setattr(
        DPIC, "drawing_pages", lambda c, d, p: calls.append(p) or {len(calls): "w"}
    )
    a = DPIC.drawing_pages_kept(None, "d", "sha1", "/f/a.pdf")
    assert DPIC.drawing_pages_kept(None, "d", "sha1", "/f/a.pdf") == a
    assert DPIC.drawing_pages_kept(None, "d", "sha1", "/f/b.pdf") != a  # another file
    assert DPIC.drawing_pages_kept(None, "d", "sha2", "/f/a.pdf") != a  # another checksum
    DPIC.drawing_pages_kept(None, "d", "", "/f/a.pdf")
    DPIC.drawing_pages_kept(None, "d", "", "/f/a.pdf")
    assert len(calls) == 5  # no checksum: never kept


def test_d4_two_starts_never_double_run(aim_db, tmp_path, lane, monkeypatch):
    monkeypatch.setattr(BF, "_ASKED", {})
    monkeypatch.setattr(DPIC, "kick", lambda: None)
    assert BF.ask("doc_a", "u") is True
    assert BF.ask("doc_a", "u") is False
    started, release, results = threading.Event(), threading.Event(), []

    def slow(document_id, **k):
        started.set()
        release.wait(5)
        return {"picture read": 1}

    monkeypatch.setattr(DPIC, "read_document", slow)
    monkeypatch.setattr(BF, "_INFLIGHT", set())
    monkeypatch.setattr(BF, "_TRIED", set())
    item = ("doc_a", DPIC.WHY_ASKED, None, frozenset({1}))
    t = threading.Thread(target=lambda: results.append(BF.execute(item, lambda: False)))
    t.start()
    assert started.wait(5)
    second = BF.execute(item, lambda: False)  # a second start while the first is in hand
    release.set()
    t.join(5)
    assert "waiting" in second
    assert results == [{"picture read": 1}]

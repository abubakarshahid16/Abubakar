"""Whole-document questions asked of stored P&ID readings (`app/pid_index.py`, its two routes). Invented tags only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import access
from app import document_parts as DP
from app import pid_index as IX
from app import pid_reading as R
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    yield from open_aim_db(tmp_path, monkeypatch)


def _reading(page, line="ZQ-1001", extra_valve=None):
    box = [0, 0, 1, 1]
    sure = {"page": page, "box": box, "confidence": R.READ}
    valves = [{"tag": "XV-101", "kind": "ball", "line": line, **sure}, {"tag": "XV-102", "kind": "check", "line": "ZQ-2002", **sure}]
    if extra_valve:
        valves.append({"tag": extra_valve, "kind": "ball", "line": line, **sure})
    return {
        "equipment": [{"tag": "P-1", "kind": "pump", **sure}],
        "valves": valves,
        "instruments": [{"tag": "PIT-101", "function": "pressure transmitter", **sure}, {"tag": "FIC-101", **sure}],
        "lines": [{"tag": line, "size": '6"', **sure}],
        "connections": [{"from": "P-1", "to": "XV-101", "line": line, "flow": "P-1 -> XV-101", "confidence": R.READ}],
    }


def _paper(conn, doc="doc_ix1", pages=(1, 3)):
    with conn:
        _doc(conn, doc, f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", {1: "", 2: "", 3: ""})
    sha = DP.file_sha(conn, doc) or "sha-ix"
    if not DP.file_sha(conn, doc):
        with conn:
            conn.execute("UPDATE documents SET sha256 = ? WHERE id = ?", (sha, doc))
    for n in pages:
        R._put(conn, doc, n, sha, R.DONE, "picture", "m", "", _reading(n, extra_valve="XV-103" if n == 3 else None))
    return doc, sha


def test_x1_a_line_is_found_on_every_page_that_has_it_with_its_valves_and_instruments(aim_db):
    doc, _ = _paper(aim_db)
    got = IX.document_line(aim_db, doc, "zq 1001")  # the same line written another way
    assert [p["page"] for p in got["pages"]] == [1, 3]
    assert got["valves"] == 3  # XV-101 on page 1, XV-101 and XV-103 on page 3; XV-102 sits on another line
    assert {v["tag"] for p in got["pages"] for v in p["valves"]} == {"XV-101", "XV-103"}
    assert all(v["page"] in (1, 3) and v["box"] for p in got["pages"] for v in p["valves"])
    assert got["pages_with_a_structured_reading"] == [1, 3]
    assert got["label"] == R.LABEL


def test_x2_a_line_that_is_not_there_is_said_for_the_read_pages_only(aim_db):
    doc, _ = _paper(aim_db)
    got = IX.document_line(aim_db, doc, "ZQ-9999")
    assert got["pages"] == [] and got["valves"] == 0
    assert "2 page(s) with a structured reading" in got["words"] and "unread pages" in got["words"]


def test_x3_a_document_with_no_reading_never_answers_no_valves(aim_db):
    with aim_db:
        _doc(aim_db, "doc_ix2", "doc_ix2.pdf", "CONTRACTOR_SUBMITTAL", {1: ""})
    got = IX.document_line(aim_db, "doc_ix2", "ZQ-1001")
    assert got["pages_with_a_structured_reading"] == [] and "No page of this document has a structured P&ID reading" in got["words"]
    assert IX.document_summary(aim_db, "doc_ix2")["pages"] == {}


def test_x4_a_pid_page_without_a_structured_reading_is_listed_not_counted_as_empty(aim_db):
    doc, sha = _paper(aim_db, pages=(1,))
    DP.put(aim_db, doc, "page_picture", 2, method=DP.CLAUDE_MCP, state=DP.READ, page_no=2, file_sha256=sha,
           text="what it is: piping and instrument diagram. invented")  # fmt: skip
    got = IX.document_line(aim_db, doc, "ZQ-1001")
    assert got["p_and_id_pages_not_read"] == [2]
    assert IX.document_summary(aim_db, doc)["p_and_id_pages_not_read"] == [2]


def test_x5_summary_groups_instruments_by_function_and_says_what_was_guessed(aim_db):
    doc, _ = _paper(aim_db)
    s = IX.document_summary(aim_db, doc)
    page = s["pages"]["1"]
    assert page["counts"]["instruments"] == 2 and page["counts"]["valves"] == 2
    assert page["instruments_by_function"]["pressure transmitter"] == 1
    assert page["instrument_functions_guessed_from_tag"] == 1  # FIC-101 named no function: read from its letters, said so
    assert page["valves_by_kind"] == {"ball": 1, "check": 1}
    assert s["totals"]["instruments"] == 4 and s["totals"]["valves"] == 5
    assert "2 page(s)" in s["words"]


def test_x6_the_routes_are_read_only_and_a_hidden_document_is_a_404(aim_db):
    doc, _ = _paper(aim_db)
    from app.main import app

    admin = SimpleNamespace(may_read=lambda d: True, is_admin=True, user_id="u1")
    outsider = SimpleNamespace(may_read=lambda d: False, is_admin=False, user_id="u2")
    try:
        app.dependency_overrides[access.current_scope] = lambda: admin
        c = TestClient(app)
        ok = c.get(f"/api/documents/{doc}/pid/line", params={"line": "ZQ-1001"})
        assert ok.status_code == 200 and ok.json()["valves"] == 3
        assert c.get(f"/api/documents/{doc}/pid/summary").json()["totals"]["valves"] == 5
        assert c.get(f"/api/documents/{doc}/pid/line").status_code == 422
        app.dependency_overrides[access.current_scope] = lambda: outsider
        hidden = c.get(f"/api/documents/{doc}/pid/line", params={"line": "ZQ-1001"})
        missing = c.get("/api/documents/doc_nowhere/pid/line", params={"line": "ZQ-1001"})
        assert hidden.status_code == missing.status_code == 404
        assert c.get(f"/api/documents/{doc}/pid/summary").status_code == 404
    finally:
        app.dependency_overrides.pop(access.current_scope, None)


def test_x7_switched_off_the_routes_say_so(aim_db, monkeypatch):
    doc, _ = _paper(aim_db)
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", False)
    from app.main import app

    app.dependency_overrides[access.current_scope] = lambda: SimpleNamespace(may_read=lambda d: True, is_admin=True, user_id="u1")
    try:
        assert TestClient(app).get(f"/api/documents/{doc}/pid/summary").status_code == 404
    finally:
        app.dependency_overrides.pop(access.current_scope, None)

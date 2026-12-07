"""Two P&IDs compared by code (`pid_index.compare`, `GET /api/documents/pid/compare`), plus the follow-ups of the index review. Invented tags only."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import access, drawing_pictures
from app import document_parts as DP
from app import pid_index as IX
from app import pid_reading as R
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    yield from open_aim_db(tmp_path, monkeypatch)


def _r(items: dict, page=1):
    sure = {
        "page": page,
        "box": [0, 0, 1, 1],
        "confidence": R.READ,
        "source": R.FROM_PICTURE,
    }
    return {name: [{**e, **sure} for e in es] for name, es in items.items()}


def _paper(conn, doc, readings: dict[int, dict], pages=(1, 2, 3), sha=True):
    with conn:
        _doc(conn, doc, f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", dict.fromkeys(pages, ""))
        conn.execute(
            "UPDATE documents SET sha256 = ? WHERE id = ?",
            (f"sha-{doc}" if sha else "", doc),
        )
    for n, reading in readings.items():
        R._put(conn, doc, n, f"sha-{doc}", R.DONE, "picture", "m", "", reading)
    return doc


def _two(conn):
    a = _paper(
        conn,
        "doc_ca",
        {
            1: _r(
                {
                    "valves": [
                        {"tag": "XV-101", "kind": "ball"},
                        {"tag": "XV-102", "kind": "check"},
                        {"tag": "XV-103", "kind": "gate"},
                    ],
                    "instruments": [
                        {"tag": "PIT-101", "function": "pressure transmitter"}
                    ],
                    "lines": [{"tag": "ZQ-1001", "size": '6"'}],
                }
            )
        },
    )
    b = _paper(
        conn,
        "doc_cb",
        {
            1: _r(
                {
                    "valves": [
                        {"tag": "XV-101", "kind": "globe"},
                        {"tag": "xv 102", "kind": "Check"},
                        {"tag": "XV-104", "kind": "ball"},
                    ],
                    "instruments": [
                        {"tag": "PIT-101", "function": "pressure transmitter"}
                    ],
                    "lines": [{"tag": "ZQ-1001", "size": "8in"}],
                }
            )
        },
    )
    return a, b


def test_c1_only_in_one_in_both_and_changed(aim_db):
    a, b = _two(aim_db)
    got = IX.compare(aim_db, a, b)
    assert [i["tag"] for i in got["only_in_first"]] == ["XV-103"]
    assert [i["tag"] for i in got["only_in_second"]] == ["XV-104"]
    assert {i["tag"] for i in got["in_both"]} == {
        "XV-101",
        "XV-102",
        "PIT-101",
        "ZQ-1001",
    }  # "xv 102" is XV-102
    ch = {(c["tag"], c["attribute"]): c for c in got["changed"]}
    assert set(ch) == {
        ("XV-101", "kind"),
        ("ZQ-1001", "size"),
    }  # "Check" = "check": not a change
    assert (
        ch[("XV-101", "kind")]["a"] == ["ball"]
        and ch[("XV-101", "kind")]["b"] == ["globe"]
        and ch[("XV-101", "kind")]["pages_a"] == [1]
    )
    assert got["only_in_first"][0]["read_from"].startswith("picture")


def test_c2_an_attribute_stated_on_one_side_only_is_not_a_change(aim_db):
    a = _paper(aim_db, "doc_ca", {1: _r({"valves": [{"tag": "XV-1", "kind": "ball"}]})})
    b = _paper(aim_db, "doc_cb", {1: _r({"valves": [{"tag": "XV-1"}]})})
    assert IX.compare(aim_db, a, b)["changed"] == []


def test_c3_unread_pages_are_listed_never_no_difference(aim_db, monkeypatch):
    from app import drawing_backfill

    a, b = _two(aim_db)
    monkeypatch.setattr(
        drawing_backfill, "pid_pages", lambda conn, d, sha: [1, 2, 3] if d == a else [1]
    )  # P&ID pages by picture reading
    got = IX.compare(aim_db, a, b)
    assert (
        got["first"]["p_and_id_pages_not_read"] == [2, 3]
        and got["second"]["p_and_id_pages_not_read"] == []
    )
    assert (
        "first document has 2 P&ID page(s) not read yet" in got["words"]
        and "not 'no difference'" in got["words"]
    )
    c = _paper(aim_db, "doc_cc", {})
    none = IX.compare(aim_db, a, c)
    assert none["only_in_first"] and not none["in_both"]
    assert (
        "second document has no structured reading yet" in none["words"]
        and "nothing about it" in none["words"]
    )


def test_c4_no_checksum_is_unknown_not_nothing_unread(aim_db):
    doc = _paper(aim_db, "doc_cx", {}, sha=False)
    assert DP.file_sha(aim_db, doc) in (None, "")
    assert IX._pid_pages_without_reading(aim_db, doc, set()) is None
    s = IX.document_summary(aim_db, doc)
    assert s["p_and_id_pages_not_read"] is None and "unknown" in s["words"].lower()
    ln = IX.document_line(aim_db, doc, "ZQ-1")
    assert ln["p_and_id_pages_not_read"] is None and "unknown" in ln["words"].lower()
    assert "unknown" in IX.compare(aim_db, doc, doc)["words"].lower()


def test_c5_null_renders_as_nothing(aim_db):
    doc = _paper(
        aim_db,
        "doc_cn",
        {
            1: _r(
                {
                    "lines": [{"tag": "ZQ-1001"}, {"tag": None}, {}],
                    "valves": [{"tag": None, "kind": "ball"}, {"tag": "XV-1"}],
                }
            )
        },
    )
    s = IX.document_summary(aim_db, doc)
    assert s["pages"]["1"]["lines"] == ["ZQ-1001"]
    assert "None" not in str(s["pages"]["1"]["lines"])
    other = _paper(aim_db, "doc_co", {1: _r({"valves": [{"tag": "XV-1"}]})})
    got = IX.compare(aim_db, doc, other)
    assert [i["tag"] for i in got["only_in_first"]] == [
        "ZQ-1001"
    ] and "None" not in repr(
        [
            i["tag"]
            for k in ("only_in_first", "only_in_second", "in_both")
            for i in got[k]
        ]
    )


def test_c6_route_checks_both_documents_and_leaks_nothing(aim_db):
    a, b = _two(aim_db)
    from app.main import app

    seen = {"doc_ca"}
    scope = SimpleNamespace(may_read=lambda d: d in seen, is_admin=False, user_id="u2")
    try:
        app.dependency_overrides[access.current_scope] = lambda: scope
        c = TestClient(app)
        hidden_b = c.get("/api/documents/pid/compare", params={"a": a, "b": b})
        missing = c.get(
            "/api/documents/pid/compare", params={"a": a, "b": "doc_nowhere"}
        )
        seen.clear()
        hidden_a = c.get("/api/documents/pid/compare", params={"a": a, "b": b})
        assert (
            hidden_a.status_code == hidden_b.status_code == missing.status_code == 404
        )
        for r in (hidden_a, hidden_b, missing):
            assert "XV-" not in r.text and "ZQ-" not in r.text
        seen.update({"doc_ca", "doc_cb"})
        ok = c.get("/api/documents/pid/compare", params={"a": a, "b": b})
        assert ok.status_code == 200 and len(ok.json()["changed"]) == 2
        assert c.get("/api/documents/pid/compare", params={"a": a}).status_code == 422
    finally:
        app.dependency_overrides.pop(access.current_scope, None)


def test_c7_switched_off_the_route_is_a_404_and_writes_nothing(aim_db, monkeypatch):
    a, b = _two(aim_db)
    before = aim_db.execute("SELECT COUNT(*) FROM pid_drawing_readings").fetchone()[0]
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", False)
    from app.main import app

    app.dependency_overrides[access.current_scope] = lambda: SimpleNamespace(
        may_read=lambda d: True, is_admin=True, user_id="u1"
    )
    try:
        assert (
            TestClient(app)
            .get("/api/documents/pid/compare", params={"a": a, "b": b})
            .status_code
            == 404
        )
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert (
        aim_db.execute("SELECT COUNT(*) FROM pid_drawing_readings").fetchone()[0]
        == before
    )


def test_c8_regexes_on_document_text_are_fast_on_50000_characters():
    for text in (
        " " * 50000 + "x",
        "A" * 50000 + "-",
        "1-" * 25000 + " ",
        '"' * 50000 + "x",
    ):
        t0 = time.perf_counter()
        R.instrument_parts(text)
        R.line_size(text)
        R.norm(text)
        IX._value(text)
        assert time.perf_counter() - t0 < 0.1


def test_c9_the_kept_cache_survives_threads_inserting_and_evicting(monkeypatch):
    monkeypatch.setattr(drawing_pictures, "_KEPT_MOST", 5)
    monkeypatch.setattr(drawing_pictures, "drawing_pages", lambda conn, d, p: {1: "x"})
    errors = []

    def work(k):
        try:
            for i in range(300):
                drawing_pictures.drawing_pages_kept(None, f"d{k}-{i}", "s", None)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    ts = [threading.Thread(target=work, args=(k,)) for k in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(drawing_pictures._KEPT) <= 5 + len(ts)

"""Readings of pictures, equations and notes searchable apart from the author's text (package 007, milestone 1). Invented values."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import document_parts as DP
from app import part_search
from tests.test_aim_method_helpers import _doc, _hex, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _parts(conn):
    _doc(conn, "doc_a", "a.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented page one."})
    _doc(conn, "doc_b", "b.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented page."})
    with conn:
        DP.put(conn, "doc_a", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, model="invented-model",
               text="what it is: piping and instrument diagram\nP-101 -> V-201 relief valve PSV-9 set 12 barg", file_sha256=_hex("doc_a"))  # fmt: skip
        DP.put(conn, "doc_a", "equation", 1, method=DP.FILE, state=DP.READ, page_no=1, text="Q = m * cp * dT",
               file_sha256=_hex("doc_a"))  # fmt: skip
        DP.put(conn, "doc_a", "picture", 2, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, text="PSV-9 old reading",
               file_sha256="an-older-file")  # fmt: skip
        DP.put(conn, "doc_b", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, text="PSV-9 on another paper",
               file_sha256=_hex("doc_b"))  # fmt: skip
        DP.put(
            conn,
            "doc_a",
            "picture",
            3,
            method=DP.CLAUDE_MCP,
            state=DP.NOT_READABLE,
            page_no=1,
            reason="old format",
        )


def test_a_hit_says_whether_it_is_the_authors_content_or_an_ai_interpretation(aim_db):
    _parts(aim_db)
    hits = part_search.search(aim_db, "Where is PSV-9 and its set pressure?", {"doc_a"})
    assert [h["part"] for h in hits] == [
        "picture 1"
    ]  # doc_b is not readable by this caller; the older file's reading is never served
    h = hits[0]
    assert (
        h["origin"] == "ai_interpretation"
        and h["status"] == "AI, to be checked"
        and "through MCP" in h["label"]
    )
    assert (
        h["file_sha256"] == _hex("doc_a")
        and h["page_no"] == 1
        and h["model"] == "invented-model"
    )
    eq = part_search.search(aim_db, "equation cp dT", {"doc_a"})
    assert (
        eq[0]["origin"] == "author_file"
        and eq[0]["status"] == "read from the file by code"
    )
    assert (
        part_search.search(aim_db, "PSV-9", {"doc_a"}, origins=("author_file",)) == []
    )


def test_permissions_only_narrow_and_a_part_with_none_of_the_words_is_not_returned(
    aim_db,
):
    _parts(aim_db)
    assert part_search.search(aim_db, "PSV-9", set()) == []
    assert {
        h["document_id"]
        for h in part_search.search(aim_db, "PSV-9", {"doc_a", "doc_b"})
    } == {"doc_a", "doc_b"}
    assert {
        h["document_id"]
        for h in part_search.search(
            aim_db, "PSV-9", {"doc_a", "doc_b"}, document_ids={"doc_b"}
        )
    } == {"doc_b"}
    assert part_search.search(aim_db, "nothing matches zebra", {"doc_a"}) == []
    assert part_search.readings_of(aim_db, "doc_a", {"doc_b"}) == []
    assert {h["part"] for h in part_search.readings_of(aim_db, "doc_a", {"doc_a"})} == {
        "picture 1",
        "equation 1",
    }
    text = part_search.as_context(part_search.search(aim_db, "PSV-9", {"doc_a"}))
    assert (
        text.startswith(
            "[picture 1, read from its picture by Claude (through MCP), AI, to be checked]"
        )
        and "AI, to be checked)" in text
    )


def test_the_route_serves_only_documents_the_caller_may_read(aim_db, monkeypatch):
    from app import access, states
    from app.main import app

    _parts(aim_db)
    monkeypatch.setattr(states, "searchable_scope", lambda ids: frozenset(ids))
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"doc_b"}))
    app.dependency_overrides[access.current_scope] = lambda: scope
    try:
        got = (
            TestClient(app)
            .get("/api/document-parts/search", params={"q": "PSV-9"})
            .json()
        )
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert [h["document_id"] for h in got["hits"]] == ["doc_b"] and "may read" in got[
        "boundary"
    ]

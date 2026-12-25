"""A picture reading reaches chat's Claude as a labelled source, and a grant revoked later withholds the answer that read it.
Faked Claude transport (no network); synthetic documents only.

ORIGIN OF THIS RULE: the owner decided on 2 Dec 2026 (commit 29539505) that a picture reading is context only in chat. On 6 Dec 2026
the owner approved in session chat ("Yes, approve"): chat may cite a drawing's picture reading as a source, always labelled "AI reading
of the picture, to be checked", replacing the 2 Dec "context only" decision for CHAT ONLY (technical queries and comparisons keep their
own rules). The first test below was changed from "never a source" to "a labelled source" on that decision."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import chat_claude_first, db, document_parts as DP
from app.main import app
from tests.test_chat import temp_storage, upload  # noqa: F401 - the fixture is autouse
from tests.test_chat_claude_first import _ask, _on, _scripted, _text, _tool_use

pytestmark = pytest.mark.usefixtures("temp_storage")


def test_a_reading_is_handed_over_as_a_labelled_source(monkeypatch, tmp_path):
    """6 Dec 2026 (replaces the 2 Dec 'context only' rule): a picked document's picture reading is numbered evidence for chat, each
    piece saying it is an AI reading of the picture, to be checked (`test_chat_picture_readings_as_evidence.py` holds the rest)."""
    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        DP.put(conn, doc, "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256=sha,
               text="Invented sketch reading: the vent nozzle points east.")  # fmt: skip
    calls: list = []
    _scripted(monkeypatch, [
        _tool_use("read_document", {"document_id": doc}),
        _text('The coating is specified [S1 "shall have a NDFT nominal dry film thickness of 280 um"].'),
    ], calls)
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "tell me about this document", document_id=doc, tier="generated")
    second = json.dumps(calls[1])
    assert "the vent nozzle points east" in second and "AI reading of the picture, to be checked" in second
    assert any(p.get("ai_reading") and "vent nozzle" in p["text"] for p in body["passages"])


def test_an_answer_that_read_a_reading_as_context_is_withheld_once_its_document_is_no_longer_readable(monkeypatch, tmp_path):
    """Review A of 29539505 (privacy): the documents whose readings an answer read as context are kept with it
    (`context_document_ids`, walked by `chat.referenced_document_ids`), so a revoked grant withholds the answer."""
    from app import chat

    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        DP.put(conn, doc, "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256=sha,
               text="Invented sketch reading: the vent nozzle points east.")  # fmt: skip
    from app import chat_tools

    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})  # no page text: only the reading is read
    _scripted(monkeypatch, [_tool_use("search_documents", {"query": "vent nozzle points east"}),
                            _text("The sketch was looked at; no page text answers this.")])  # fmt: skip
    convo = client.post("/api/conversations").json()["id"]
    _ask(client, convo, "which way does the vent nozzle point?", document_id=doc, tier="generated")
    stored = chat.get_messages(convo, allowed_document_ids=frozenset({doc}))[-1]
    assert doc in chat.referenced_document_ids(stored.get("payload") or stored)
    withheld = chat.get_messages(convo, allowed_document_ids=frozenset())[-1]
    assert withheld["text"] == chat.WITHHELD_TEXT


def test_the_drawings_not_read_for_tags_are_said_to_the_model_even_when_the_search_found_passages(monkeypatch, tmp_path):
    """Second review of #2058: the sentence reached the model only when a search found nothing at all; with passages found it
    was dropped, so a tag absent from them could be taken as absent (rule 4). It now goes with every result."""
    from app import chat_tools

    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    hit = {"chunk_id": "c1", "document_id": doc, "filename": "x.pdf", "page_start": 1, "page_end": 1, "text": "Invented passage.",
           "score": 1.0}  # fmt: skip
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": [hit]})
    said = "1 drawing(s) not read for tags yet: a tag not found here may still stand on them"
    monkeypatch.setattr(chat_tools, "drawing_tags_unread", lambda query, scope: said)
    calls: list = []
    _scripted(monkeypatch, [_tool_use("search_documents", {"query": "where is FIC-101?"}), _text("Not found on the pages read.")], calls)
    convo = client.post("/api/conversations").json()["id"]
    _ask(client, convo, "where is FIC-101?", document_id=doc, tier="generated")
    result = calls[1]["messages"][-1]["content"][0]["content"]
    assert any(said in (b.get("text") or "") for b in result) and any("Invented passage." in (b.get("text") or "") for b in result)

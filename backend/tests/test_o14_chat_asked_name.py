"""Chat with ONE paper picked (live walk of 6 Dec 2026): the model is told the paper's id, and a name the model asks a tool for that
is not a document the person may read in this turn (a guessed file name) gets "not found" and carries nothing - it is never declared
to the send gate, which refused the whole turn as an unknown document. Faked Claude transport, synthetic documents only."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import chat_coverage
from app.config import settings
from app.main import app
from tests.test_chat import temp_storage, upload  # noqa: F401 - the fixture is autouse
from tests.test_chat_claude_first import _ask, _on, _scripted, _text, _tool_use

pytestmark = pytest.mark.usefixtures("temp_storage")


def test_a_guessed_file_name_does_not_stop_the_turn(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(
        settings, "claude_approved_list_enforced", True
    )  # as live: an unknown declared document is refused
    client = TestClient(app)
    doc = upload(client)
    calls: list = []
    _scripted(monkeypatch, [
        _tool_use("read_document", {"document_id": "invented drawing pages 1-9.pdf"}),
        _tool_use("read_document", {"document_id": doc}, id_="toolu_2"),
        _text("The datasheet is about a coating system."),
    ], calls)  # fmt: skip
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(
        client,
        convo,
        "what is this document about",
        document_ids=[doc],
        model="claude",
        tier="generated",
    )
    assert len(calls) == 3, (
        body
    )  # the requests after the guessed name were sent, not refused
    first = json.dumps(calls[0]["messages"][0])
    assert doc in first and "never its file name" in first
    assert body.get(
        "answer_type"
    ) == "generated" and "unknown_document" not in json.dumps(body), body


def test_one_paper_block_names_exactly_one_paper_by_id(tmp_path):
    client = TestClient(app)
    doc = upload(client)
    line = chat_coverage.one_paper_block(frozenset({doc}))
    assert line.startswith("THE PAPER IN SCOPE") and f"- {doc}:" in line
    assert chat_coverage.one_paper_block(frozenset()) == ""
    assert chat_coverage.one_paper_block(frozenset({doc, "doc_other"})) == ""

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


def _watched(monkeypatch, payloads, seen):
    """Like `_scripted`, and each request also records what the send gate was told it carries at that moment."""
    from app import claude_approved
    from app import reasoning_provider as rp
    from tests.test_chat_pr1_model_lane import _stream_events

    n = {"i": 0}

    def send(url, *, headers, body, timeout, cancel=None):
        seen.append((json.dumps(body), claude_approved.carried()))
        i = min(n["i"], len(payloads) - 1)
        n["i"] += 1
        yield from _stream_events(payloads[i])

    real = rp.ClaudeProvider
    monkeypatch.setattr(
        rp,
        "get_provider",
        lambda role="reasoning", *, step=None: real(
            settings.claude_reasoning_model, step=step, stream_transport=send
        ),
    )


def test_a_paper_named_in_the_first_message_is_declared_before_the_first_request(
    monkeypatch, tmp_path
):
    """Automatic (no model chosen) on the Claude lane, one paper in scope: the first message names it, so the send gate is told
    it carries that paper on the very first request (review of #2161: it was named but not declared)."""
    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    seen: list = []
    _watched(monkeypatch, [_text("It is about a coating system.")], seen)
    convo = client.post("/api/conversations").json()["id"]
    _ask(client, convo, "what does it say about coating", tier="generated")
    named = [(body, carried) for body, carried in seen if doc in body]
    assert named, "the paper was expected to be named in a request"
    assert all(carried is not None and doc in carried for _body, carried in named)


def test_a_guessed_name_inside_a_list_of_ids_does_not_stop_the_turn(
    monkeypatch, tmp_path
):
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    client = TestClient(app)
    doc = upload(client)
    calls: list = []
    _scripted(monkeypatch, [
        _tool_use("search_documents", {"query": "coating", "document_ids": ["invented drawing pages 1-9.pdf", doc]}),
        _text("The datasheet is about a coating system."),
    ], calls)  # fmt: skip
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(
        client,
        convo,
        "what does it say about coating",
        document_ids=[doc],
        model="claude",
        tier="generated",
    )
    assert len(calls) == 2, body
    assert body.get(
        "answer_type"
    ) == "generated" and "unknown_document" not in json.dumps(body), body

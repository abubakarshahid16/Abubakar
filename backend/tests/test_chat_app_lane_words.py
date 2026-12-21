"""Owner's MANDATORY CORRECTIVE ACTION 1 (2 Dec 2026): with the Claude app connected, every chat document route reads the documents the
person may open through the app (the subscription, no paid API), and no message calls that "the cloud", the Claude API or an
approval the person must give. Invented documents only; the connected app is played by a scripted answer; no model, no network.

  W1 with the app connected, no chat route reaches the Claude API (`reader_transport`), although the API itself is set up: picked
     papers, one picked paper, nothing picked, a comparison and a summary of picked papers, a general question;
  W2 with nothing picked, a question about the documents is read by the app over the documents the person may open;
  W3 the Model menu says Claude comes through the app; a refusal inside an app request never speaks of the cloud model;
  W4 an answer that quotes no document says it is the app's own wording, not checked against the pages.
"""

from __future__ import annotations

import json

import pytest

from app import (
    chat,
    chat_agentic,
    chat_model,
    claude_approved,
    claude_host,
    claude_spend,
    reader_transport,
)
from app.config import settings
from tests.test_agentic_rag_chat import (  # noqa: F401 - library: the autouse invented library
    ALL,
    library,
)

HONEST = "The documents read do not say which barrier fluid suits the seal flush."


@pytest.fixture(autouse=True)
def read_whole():
    """Every page of the invented library read and indexed (the summary asks for a complete page record first)."""
    from app import db

    with db.connect() as conn:
        for n, r in enumerate(
            conn.execute("SELECT document_id, page_no, text FROM pages").fetchall()
        ):
            conn.execute("INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at) "
                         "VALUES (?, ?, 'text', 'not_required', 'retrievable', '2026-12-02')", (r[0], r[1]))  # fmt: skip
            conn.execute("INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash) "
                         "VALUES (?, ?, ?, 0, ?, ?, ?, 10, ?)", (f"c{n}", r[0], f"{r[0]}.pdf", r[1], r[1], r[2], f"h{n}"))  # fmt: skip


@pytest.fixture
def app_and_api(monkeypatch):
    """The Claude API set up and reachable (so a fall-back to it would happen), and the Claude app connected. The API's transport
    records any call; the app answers every request by its shape."""
    monkeypatch.setattr(settings, "reasoning_provider", "claude")
    monkeypatch.setenv("STANDARDS_READER_ENABLED", "true")
    monkeypatch.setenv("STANDARDS_READER_ALLOW_PUBLIC_EGRESS", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-invented-test-key")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)
    api_calls, app_calls = [], []

    def send(url, *, headers, body, timeout):
        api_calls.append(url)
        raise AssertionError(
            "a chat request reached the paid Claude API while the Claude app was connected"
        )

    send.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "bytes_sent": 0}
    monkeypatch.setattr(reader_transport, "transport", lambda: send)

    def reason(self, packet, cancel=None):
        app_calls.append(packet.step)
        names = {t.get("name") for t in packet.tools or ()}
        if "finish" in names and packet.tool_choice != {"type": "none"}:
            call = {
                "type": "tool_use",
                "id": f"f{len(app_calls)}",
                "name": "finish",
                "input": {"answer": HONEST, "points": []},
            }
            return self._response(
                "", packet, "tool_use", "claude (through MCP)", 0.1, (call,)
            )
        if packet.json_schema:
            text = json.dumps({"agree": [], "differ": []})
        else:
            text = "A short answer written by the app."
        return self._response(
            text,
            packet,
            "stop",
            "claude (through MCP)",
            0.1,
            ({"type": "text", "text": text},),
        )

    monkeypatch.setattr(claude_host.HostProvider, "reason", reason)
    return api_calls, app_calls


ROUTES = [
    (
        "what do they say about the barrier fluid?",
        frozenset({"ctr", "std"}),
    ),  # picked papers
    ("what does it say about the flush plan?", frozenset({"ctr"})),  # one picked paper
    (
        "what does the contract say about the flush plan?",
        None,
    ),  # nothing picked, a document question
    (
        "compare these documents",
        frozenset({"ctr", "std"}),
    ),  # the comparison of picked papers
    (
        "summarize these documents",
        frozenset({"ctr", "std"}),
    ),  # the summary of picked papers
    ("what is a gate valve?", None),  # a general question
]


@pytest.mark.parametrize("question,picked", ROUTES)
def test_w1_with_the_app_connected_no_chat_route_reaches_the_paid_api(
    app_and_api, question, picked
):
    api_calls, app_calls = app_and_api
    monkeypatch_free = chat.ask(chat.create_conversation()["id"], question, allowed_document_ids=ALL, document_ids=picked,
                                model="claude")  # fmt: skip
    assert api_calls == []
    assert app_calls, "the Claude app was not asked"
    assert monkeypatch_free.get("provider") in ("claude", None)
    words = json.dumps(monkeypatch_free.get("notices") or [])
    assert "cloud" not in words.lower() and "Anthropic" not in words


def test_w2_nothing_picked_a_document_question_is_read_by_the_app(
    app_and_api, monkeypatch
):
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    _api, app_calls = app_and_api
    result = chat.ask(chat.create_conversation()["id"], "what does the contract say about the flush plan?", allowed_document_ids=ALL,
                      model="claude")  # fmt: skip
    assert result["retrieval_mode"] == "agentic" and set(app_calls) == {
        chat_agentic.STEP
    }
    assert result["answer"] == HONEST and chat_agentic.NO_QUOTE in result["notices"]
    monkeypatch.setattr(
        settings, "chat_agentic_enabled", False
    )  # the way back: no investigation; the library is searched on the local model (owner's rule, 2 Dec 2026 21:15 PKT)
    searched = []
    monkeypatch.setattr(chat, "_document_answer", lambda cid, resolved, understood, **kw: searched.append(kw["model"]) or ({
        "retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
        "answer": "a local answer", "reason": None, "passages": [], "provider": "ollama"}, resolved))  # fmt: skip
    before = chat.ask(chat.create_conversation()["id"], "what does the contract say about the flush plan?", allowed_document_ids=ALL,
                      model="claude")  # fmt: skip
    # owner, 15 Dec 2026: nothing picked is no reason for a local answer while the app is connected: with the investigation's
    # switch off, Claude-first answers through the app over the readable library; never the Claude API
    assert before["retrieval_mode"] != "agentic" and (searched == ["local"] or before["retrieval_mode"] == "claude_tools")
    assert _api == []
    # a request to list documents is the records' question, never an investigation
    assert not chat_agentic.about_documents("list all documents about pumps")
    assert chat_agentic.about_documents(
        "what does the contract say about the flush plan?"
    )


def test_w3_the_menu_names_the_app_and_a_refusal_inside_it_never_speaks_of_the_cloud(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(chat_model, "_host_ready", lambda: True)
    claude = next(
        m for m in chat_model.available_models()["models"] if m["id"] == "claude"
    )
    assert claude["via"] == "app" and claude["available"] is True
    monkeypatch.setattr(chat_model, "_host_ready", lambda: False)
    assert (
        next(m for m in chat_model.available_models()["models"] if m["id"] == "claude")[
            "via"
        ]
        == "api"
    )

    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": ["INV-BLOCKED-300"]}), encoding="utf-8"
    )
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    from app import reasoning_provider as rp

    packet = rp.Packet(prompt="q", num_ctx=1000, num_predict=10, step="chat")
    with claude_approved.carrying({"blk"}):
        with pytest.raises(
            claude_spend.DocumentNotApproved
        ) as in_app:  # the app's own gate, before anything is written
            claude_host.HostProvider(claude_host.CHAT, root=tmp_path / "queue").reason(
                packet
            )
        with pytest.raises(claude_spend.DocumentNotApproved) as on_api:
            claude_spend._refuse_unapproved(
                ["chat"], model="m", prompt_sha256="", batch=False
            )
    assert in_app.value.app_words and not getattr(on_api.value, "app_words", None)
    assert not (tmp_path / "queue").exists()  # a refused request writes nothing
    for words in (
        claude_spend.refusal_words(in_app.value, ""),
        chat_model.fallback_words(in_app.value),
    ):
        assert "cloud" not in words and "Claude app on this computer" in words
    assert "cloud model" in claude_spend.refusal_words(
        on_api.value, ""
    )  # the Claude API keeps its own, true words


def test_w4_an_answer_with_no_quote_says_it_is_the_apps_own_wording():
    assert (
        chat_agentic.NO_QUOTE
        == "This answer quotes no document; it is the Claude app's own wording, not checked against the pages."
    )


def test_claude_only_chat_picker_offers_no_local_model_and_defaults_to_claude(monkeypatch):
    """Claude-only reasoning (owner, 16 Dec 2026): the picker never lists the AI on this computer."""
    from app import chat_model, claude_only

    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    out = chat_model.available_models()
    assert [m["id"] for m in out["models"]] == ["claude"]
    assert out["default"] == "claude"

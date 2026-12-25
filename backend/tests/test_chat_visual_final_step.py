"""The no-tool Claude chat answer (only `drop_citations` on its own path) still ends in the shared final step: a forged chart is
stored rebuilt with the server's check ("no_source": AI-made, to be checked), and one with a sentence for a title is left out.
Faked Claude transport, no network; invented values."""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from app import chat_visual_blocks
from app.main import app
from tests.test_chat import temp_storage  # noqa: F401 - the fixture
from tests.test_chat_claude_first import _ask, _on, _scripted, _text
from tests.test_chat_visual_blocks import FORGED, FORGED_SHORT

pytestmark = pytest.mark.usefixtures("temp_storage")


def _stored(client, convo) -> str:
    msgs = client.get(f"/api/conversations/{convo}").json()["messages"]
    return [m for m in msgs if m["role"] == "assistant"][-1]["text"]


def test_no_tool_answer_never_keeps_an_ai_written_check(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    _scripted(monkeypatch, [_text(f"Here is a sketch.\n{FORGED_SHORT}\nDone.")])
    client = TestClient(app)
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "What is a gate valve?")
    assert body["answer_type"] == "general"
    stored = client.get(f"/api/conversations/{convo}").json()["messages"][-1]
    for text, checks in ((body["answer"], body["visual_checks"]), (stored["text"], stored["visual_checks"])):
        raw = re.search(r"```chart\n(.*?)\n```", text, re.S).group(1)
        assert "check" not in json.loads(raw)
        assert [(c["hash"], c["state"], c["checked"]) for c in checks] == [(chat_visual_blocks.block_hash(raw), "no_source", [])]


def test_no_tool_answer_leaves_out_a_block_with_a_sentence_title(monkeypatch, tmp_path):
    """With the visual grammar off (its way back); on, the block is carried over and labelled (test_chat_visual_blocks)."""
    from app.config import settings

    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", False)
    _on(monkeypatch, tmp_path)
    _scripted(monkeypatch, [_text(f"Here is a sketch.\n{FORGED}\nDone.")])
    client = TestClient(app)
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "What is a gate valve?")
    for text in (body["answer"], _stored(client, convo)):
        assert "B16.34" not in text and "```" not in text and chat_visual_blocks.LEFT_OUT in text

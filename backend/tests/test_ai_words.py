"""People read "the AI", never the engine's name (owner, 25 Dec 2026); the records and a document's own words keep every letter."""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import ai_words
from app.ai_words import plain
from app.config import settings


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "plain_names_enabled", True)


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("Claude read the terms in the contract.", "The AI read the terms in the contract."),
        ("Written by Claude (claude-opus-4-8) through the Claude app.", "Written by the AI."),
        ("Written by Claude Opus 5.5 and code.", "Written by the AI and code."),
        ("Waiting for the Claude app. Open the Claude app on this computer and try again.", "Waiting for the AI. Connect the AI and try again."),
        ("Claude's sign-in has expired; press Connect Claude.", "The AI's sign-in has expired; press Connect the AI."),
        ("a Claude run stopped", "an AI run stopped"),
        ("The Claude approval list refused it", "The AI approval list refused it"),
        ("3 document(s) will be sent to Claude", "3 document(s) will be read by the AI"),
        ("Text of this paper leaves this computer for Claude.", "Text of this paper is read by the AI."),
        ("no Claude API cost", "no paid AI service cost"),
        ("Answered by the Claude app on this computer.", "Answered by the AI."),  # never "on this computer": the text leaves it
        ("Engine: Claude", "Engine: AI"),
        ("Claude (claude-opus-4-8) through the Claude app", "the AI"),  # a name in a list
        ("Claude", "AI"),
        ("Open Terminal, run claude, and sign in; then press Connect Claude.", "Sign in to it again on the app's computer; then press Connect the AI."),
        ("Anthropic may keep requests.", "The AI service may keep requests."),
    ],
)
def test_the_name_becomes_the_ai_in_a_whole_sentence(said, read):
    assert plain(said) == read
    assert plain(read) == read


@pytest.mark.parametrize("kept", ["Claude Dupont signed it", "Mr. Claude asked", "Jean-Claude Martin", "claude", "claude-opus-4-8", "claude_mcp", "No name here"])
def test_a_person_and_a_code_keep_their_name(kept):
    assert plain(kept) == kept


def test_a_documents_own_words_are_never_changed():
    given = {"quote": "Claude shall pay", "filename": "Claude.pdf", "note": "Claude found it", "rows": [{"question": "Is Claude in?", "why": "Claude is off"}], "n": 1.5, "none": None}
    assert ai_words.clean(given) == {
        "quote": "Claude shall pay", "filename": "Claude.pdf", "note": "The AI found it", "rows": [{"question": "Is Claude in?", "why": "The AI is off"}], "n": 1.5, "none": None,
    }  # fmt: skip


def _served(path: str, kind: str, bodies: list[bytes], method: str = "GET"):
    async def inner(scope, receive, send):
        size = str(sum(map(len, bodies))).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", kind.encode()), (b"content-length", size)]})
        for i, b in enumerate(bodies):
            await send({"type": "http.response.body", "body": b, "more_body": i < len(bodies) - 1})

    return TestClient(ai_words.PlainAiNames(inner)).request(method, path)


def test_every_json_answer_leaves_without_the_name_and_with_its_right_length():
    whole = json.dumps({"note": "Claude\u2019s reading", "id": "claude"}, ensure_ascii=False).encode()
    got = _served("/api/x", "application/json", [whole[:12], whole[12:]])
    assert got.json() == {"note": "The AI\u2019s reading", "id": "claude"}
    assert int(got.headers["content-length"]) == len(got.content)


def test_the_chat_stream_a_file_the_engine_setting_and_a_papers_own_pages():
    event = b'event: done\ndata: {"answer": "Claude could not check it"}\n\n'
    assert b"The AI could not check it" in _served("/api/x", "text/event-stream", [event]).content
    raw = b'{"note": "Claude read it"}'
    assert _served("/api/x", "application/pdf", [raw]).content == raw
    for path in ("/api/admin/review-model", "/api/documents/d1/pages", "/api/documents/d1/pages/3", "/api/documents/d1/chunks"):
        assert _served(path, "application/json", [raw]).content == raw
    assert b"The AI read it" in _served("/api/documents/d1", "application/json", [raw]).content


def test_the_way_back(monkeypatch):
    monkeypatch.setattr(settings, "plain_names_enabled", False)
    raw = b'{"note": "Claude read it"}'
    assert _served("/api/x", "application/json", [raw]).content == raw
    assert ai_words.written("Claude") == "Claude"


def test_the_app_itself_answers_so_and_no_layer_stands_outside_it():
    from app.main import app

    assert app.user_middleware[0].cls is ai_words.PlainAiNames


def test_a_workbook_is_cleaned_before_it_is_saved():
    wb = Workbook()
    wb.active["A1"], wb.active["A2"], wb.active["A3"] = "Read by Claude (claude-opus-4-8)", 5, "Claude Dupont"
    ai_words.workbook(wb)
    assert [wb.active[c].value for c in ("A1", "A2", "A3")] == ["Read by the AI", 5, "Claude Dupont"]


def test_every_file_a_person_downloads_goes_through_it():
    from pathlib import Path

    app = Path(ai_words.__file__).parent
    for name in ("aim_review_client_crs", "aim_review_contractor", "aim_review_sheet", "crs_export", "crs_one"):
        text = (app / f"{name}.py").read_text()
        assert len(re.findall(r"\bwb\.save\(", text)) == len(re.findall(r"ai_words\.workbook\(wb\)\n +wb\.save\(", text)) > 0, name
    assert (app / "reports.py").read_text().count("ai_words.written(to_html(snapshot))") == 2
    assert (app / "technical_query_check_mail.py").read_text().count("ai_words.written(as_") == 2

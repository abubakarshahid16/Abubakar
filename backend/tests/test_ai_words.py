"""People read "the AI", never the engine's name (owner, 25 Dec 2026); the records and a document's own words keep every letter."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app import ai_words
from app.ai_words import plain
from app.config import settings


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "plain_names_enabled", True)


@pytest.mark.parametrize(
    ("said", "read"),
    [
        (
            "Claude read the terms in the contract.",
            "The AI read the terms in the contract.",
        ),
        (
            "Written by Claude (claude-opus-4-8) through the Claude app.",
            "Written by the AI.",
        ),
        ("Written by Claude Opus 5.5 and code.", "Written by the AI and code."),
        (
            "Waiting for the Claude app. Open the Claude app on this computer and try again.",
            "Waiting for the AI. Connect the AI and try again.",
        ),
        (
            "Claude's sign-in has expired; press Connect Claude.",
            "The AI's sign-in has expired; press Connect the AI.",
        ),
        ("a Claude run stopped", "an AI run stopped"),
        ("The Claude approval list refused it", "The AI approval list refused it"),
        (
            "3 document(s) will be sent to Claude",
            "3 document(s) will be read by the AI",
        ),
        (
            "Text of this paper leaves this computer for Claude.",
            "Text of this paper is read by the AI.",
        ),
        ("no Claude API cost", "no paid AI service cost"),
        (
            "Answered by the Claude app on this computer.",
            "Answered by the AI.",
        ),  # never "on this computer": the text leaves it
        ("Engine: Claude", "Engine: AI"),
        (
            "Claude (claude-opus-4-8) through the Claude app",
            "the AI",
        ),  # a name in a list
        ("Claude", "AI"),
        ("Second reader (claude-opus-5-6) said yes", "Second reader said yes"),
        (
            "AI reviewer on Claude and the local model",
            "AI reviewer and the local model",
        ),
        (
            "claude_mcp: the Claude app did not answer in time",
            "the AI did not answer in time",
        ),
        (
            "Open Terminal, run claude, and sign in; then press Connect Claude.",
            "Sign in to it again on the app's computer; then press Connect the AI.",
        ),
        ("Anthropic may keep requests.", "The AI service may keep requests."),
    ],
)
def test_the_name_becomes_the_ai_in_a_whole_sentence(said, read):
    assert plain(said) == read
    assert plain(read) == read


@pytest.mark.parametrize(
    "kept",
    [
        "Claude Dupont signed it",
        "Dupont, Claude",
        "Claude DUPONT",
        "signed by Claude, Lead",
        "Mr. Claude asked",
        "Jean-Claude Martin",
        "claude",
        "claude-opus-4-8",
        "claude_mcp",
        'the paper says "Approved by Claude"',
        "It reads: \u201cClaude shall pay\u201d",
        "No name here",
    ],
)
def test_a_person_and_a_code_keep_their_name(kept):
    assert plain(kept) == kept


def test_a_documents_own_words_are_never_changed():
    given = {
        "quote": "Claude shall pay",
        "filename": "Claude.pdf",
        "note": "Claude found it",
        "rows": [{"question": "Is Claude in?", "why": "Claude is off"}],
        "n": 1.5,
        "none": None,
    }
    assert ai_words.clean(given) == {
        "quote": "Claude shall pay", "filename": "Claude.pdf", "note": "The AI found it", "rows": [{"question": "Is Claude in?", "why": "The AI is off"}], "n": 1.5, "none": None,
    }  # fmt: skip


def _served(path: str, kind: str, bodies: list[bytes], method: str = "GET"):
    async def inner(scope, receive, send):
        size = str(sum(map(len, bodies))).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", kind.encode()),
                    (b"content-length", size),
                ],
            }
        )
        for i, b in enumerate(bodies):
            await send(
                {
                    "type": "http.response.body",
                    "body": b,
                    "more_body": i < len(bodies) - 1,
                }
            )

    return TestClient(ai_words.PlainAiNames(inner)).request(method, path)


def test_every_json_answer_leaves_without_the_name_and_with_its_right_length():
    whole = json.dumps(
        {"note": "Claude\u2019s reading", "id": "claude"}, ensure_ascii=False
    ).encode()
    got = _served("/api/x", "application/json", [whole[:12], whole[12:]])
    assert got.json() == {"note": "The AI\u2019s reading", "id": "claude"}
    assert int(got.headers["content-length"]) == len(got.content)


def test_the_chat_stream_a_file_the_engine_setting_and_a_papers_own_pages():
    event = b'event: done\ndata: {"answer": "Claude could not check it"}\n\n'
    assert (
        b"The AI could not check it"
        in _served("/api/x", "text/event-stream", [event]).content
    )
    raw = b'{"note": "Claude read it"}'
    assert _served("/api/x", "application/pdf", [raw]).content == raw
    for path in (
        "/api/admin/review-model",
        "/api/documents/d1/pages",
        "/api/documents/d1/pages/3",
        "/api/documents/d1/chunks",
    ):
        assert _served(path, "application/json", [raw]).content == raw
    assert (
        b"The AI read it"
        in _served("/api/documents/d1", "application/json", [raw]).content
    )


def test_the_way_back(monkeypatch):
    monkeypatch.setattr(settings, "plain_names_enabled", False)
    raw = b'{"note": "Claude read it"}'
    assert _served("/api/x", "application/json", [raw]).content == raw
    assert ai_words.written("Claude") == "Claude"


def test_the_app_itself_answers_so_and_no_layer_stands_outside_it():
    from app.main import app

    assert app.user_middleware[0].cls is ai_words.PlainAiNames


def test_a_documents_words_stay_at_any_depth_and_a_reply_comes_back_as_stored():
    given = {
        "quote_paper": {"text": "Approved by Claude", "page": 2},
        "quotes": [{"text": "Claude shall pay"}],
        "evidence": [{"text": "Claude shall pay", "why": "Claude found it"}],
        "model": "claude-a, claude-b",
        "paper_says": "Inspector: Claude, on site",
        "rule_text": "Claude shall pay",
        "contractor_evidence_text": "Inspector: Claude, on site",
        "requirement_source_text": "Claude shall pay",
        "_rule_stored": "Claude shall pay",
        "field_value": "Claude",
    }
    assert ai_words.clean(given) == given | {
        "evidence": [{"text": "Claude shall pay", "why": "The AI found it"}]
    }
    raw = b'{"drafts":[{"answer":"Claude shall pay","sentence":"Claude is right","note":"Claude read it"}]}'
    got = _served("/api/technical-queries/q1", "application/json", [raw]).json()[
        "drafts"
    ][0]
    assert got == {
        "answer": "Claude shall pay",
        "sentence": "Claude is right",
        "note": "The AI read it",
    }
    assert _served(
        "/api/conversations/c1", "application/json", [b'{"answer":"Claude is right"}']
    ).json() == {"answer": "The AI is right"}


def test_a_comment_sheet_is_compared_with_the_same_words_it_was_written_from():
    """Review of 25 Dec 2026: cleaned after it was built, a sheet whose reasoning named the engine was refused for ever (409)."""
    from pathlib import Path

    app = Path(ai_words.__file__).parent
    said = ai_words.shown(
        (
            {"of": 1},
            [{"ai_reasoning": "Claude found no value", "paper_quote": "Claude"}],
            {},
        )
    )
    assert said == (
        {"of": 1},
        [{"ai_reasoning": "The AI found no value", "paper_quote": "Claude"}],
        {},
    )
    assert (
        ai_words.shown(said) == said
    )  # built from what is compared: once or twice cleaned, the same
    for name, times in {
        "aim_review_client_crs": 2,
        "aim_review_contractor": 1,
        "aim_review_completeness": 1,
        "crs_completeness": 2,
        "crs_one": 2,
        "crs_export": 2,
    }.items():
        assert (app / f"{name}.py").read_text().count("ai_words.shown(") == times, name


def test_the_engine_of_a_report():
    assert ai_words.engine("claude (through MCP) claude-opus-4-8") == "the AI"
    assert ai_words.engine("invented:9b") == "invented:9b"


def test_a_long_text_is_quick():
    """The cleaning runs inside the server: one long answer must not hold up everybody else."""
    for text in (
        "Claude (" * 12_000,
        "Claude" + " " * 100_000 + "x",
        "Ask Claude about the pump. " * 4_000,
    ):
        start = time.perf_counter()
        ai_words.plain(text)
        assert time.perf_counter() - start < 2


@pytest.mark.parametrize(("said", "shown"), [
    ("I'm built on Claude, a model made by Anthropic.", "I'm built on an AI model."),
    ("I am Sanad, powered by Anthropic's Claude.", "I am Sanad, powered by an AI model."),
    ("I'm based on Claude Opus 5.6, an AI model developed by Anthropic, and I read your papers.", "I'm based on an AI model, and I read your papers."),
    ("I'm Claude, an AI assistant made by Anthropic.", "I'm Sanad."),
    ("I run on Claude, made by Anthropic, and I read.", "I run on an AI model, made by an outside company, and I read."),
    ("I'm built on Anthropic's Claude.", "I'm built on an AI model."),
    # no verb is lost, and nothing that says "not"
    ("I was made by Anthropic.", "I was made by an outside company."),
    ("No, I was not built by Anthropic.", "No, I was not built by an outside company."),
    ("Claude is made by Anthropic.", "The AI is made by an outside company."),
    ("The model was trained by Anthropic on public text.", "The model was trained by an outside company on public text."),
    ("The pump was made by Flowserve, the software was made by Anthropic.", "The pump was made by Flowserve, the software was made by an outside company."),
    ("Which parts were made by Anthropic and which by the contractor?", "Which parts were made by an outside company and which by the contractor?"),
    ("The result is based on Claude review 3.", "The result is based on AI review 3."),
    ("The check was run on Claude through the Claude app.", "The check was run on the AI."),
    ("I am Claude, the site engineer.", "I am the AI, the site engineer."),
    ("I am Claude Dupont.", "I am Claude Dupont."),
    ("I'm an AI assistant made by Anthropic.", "I'm an AI assistant made by an outside company."),
    ("No, I'm not an AI assistant made by Anthropic.", "No, I'm not an AI assistant made by an outside company."),
    ("I am not a system built by Anthropic, I am Sanad.", "I am not a system built by an outside company, I am Sanad."),
    ("The check was run on Claude Opus 5.6 with two readers.", "The check was run on the AI with two readers."),
    ("I'm powered by Claude Opus 5.6 from Anthropic.", "I'm powered by the AI from The AI service."),
    ("I am Sanad, a system made by Anthropic and used by KJO.", "I am Sanad, a system made by an outside company and used by KJO."),
    ("I'm built on Claude and checked by engineers.", "I'm built on an AI model and checked by engineers."),
    ("I can neither confirm nor deny that I'm Claude.", "I can neither confirm nor deny that I'm the AI."),
    ("It is, as said, made by Anthropic.", "It is, as said, made by an outside company."),
])  # fmt: skip
def test_the_assistant_speaks_of_itself_in_plain_words(said, shown):
    """Live, 27 Dec 2026: "I'm built on the AI, a model made by The AI service." """
    assert plain(said) == shown

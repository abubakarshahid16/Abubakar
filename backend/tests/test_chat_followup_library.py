"""Owner's fault, live test of 2 Dec 2026 21:15 PKT: a follow-up in an EXISTING chat ("Who supplies raw water ...? Answer as COMPANY")
was answered as general knowledge and searched nothing. The owner's rule: "Any question about the project, contract, documents,
queries or standards must search the library, in new chats and follow-ups alike." Invented project words only; the connected
Claude app is played by a scripted answer; no model, no network.

  F1 a project question searches the library in a NEW chat and as a FOLLOW-UP alike (Claude through the app);
  F2 "Answer as COMPANY" is a voice: with or without it the library is searched;
  F3 a follow-up that leans on an earlier document turn ("and its curing time?") stays a library question, and the app is given
     the person's own earlier questions (never an earlier answer);
  F4 a truly general question stays general, in a new chat and in a document chat alike;
  F5 the Local engine stays local and still searches the library; Claude without the app searches it on the local model.
"""

from __future__ import annotations

import json

import pytest

from app import chat, chat_claude_first, claude_host
from app.config import settings
from tests.test_agentic_rag_chat import (  # noqa: F401 - library: the autouse invented library
    ALL,
    library,
)

RAW_WATER = "Who supplies raw water to the plant? Answer as COMPANY."
HONEST = "The documents read do not say who supplies the raw water."


@pytest.fixture
def app_lane(monkeypatch):
    """Chat's app lane on, the agentic loop on; the app answers every investigation with an honest answer; the Claude-first path
    and the local search are recorded stand-ins."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)
    seen = {"app": [], "general": [], "local": []}

    def reason(self, packet, cancel=None):
        seen["app"].append(json.dumps(packet.messages))
        call = {
            "type": "tool_use",
            "id": f"f{len(seen['app'])}",
            "name": "finish",
            "input": {"answer": HONEST, "points": []},
        }
        return self._response(
            "", packet, "tool_use", "claude (through MCP)", 0.1, (call,)
        )

    def general(question, **kw):
        if (
            kw.get("preference") != "claude"
        ):  # the real Claude-first path answers only when Claude is the engine
            return None
        seen["general"].append(question)
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "a general answer", "reason": None, "passages": [], "provider": "claude"}  # fmt: skip

    def local(conversation_id, resolved, understood, **kw):
        seen["local"].append(kw["model"])
        return {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
                "answer": "a local answer", "reason": None, "passages": [], "provider": "ollama"}, resolved  # fmt: skip

    monkeypatch.setattr(claude_host.HostProvider, "reason", reason)
    monkeypatch.setattr(chat_claude_first, "answer", general)
    monkeypatch.setattr(chat, "_document_answer", local)
    return seen


def ask(conversation: str, question: str, model: str = "claude") -> dict:
    return chat.ask(conversation, question, allowed_document_ids=ALL, model=model)


# ------------------------------------------------------------------ F1, F2


@pytest.mark.parametrize(
    "question",
    [
        RAW_WATER,
        "Who supplies raw water to the plant?",
        "As COMPANY, who is responsible for utilities?",
    ],
)
def test_f1_f2_a_project_question_searches_the_library_in_a_new_chat_and_as_a_follow_up(
    app_lane, question
):
    new = ask(chat.create_conversation()["id"], question)
    assert new["retrieval_mode"] == "agentic" and app_lane["general"] == []
    existing = chat.create_conversation()["id"]
    ask(existing, "what does the contract say about the flush plan?")
    follow = ask(
        existing, question
    )  # the owner's case: the same question in an existing chat
    assert follow["retrieval_mode"] == "agentic" and app_lane["general"] == []


# ------------------------------------------------------------------ F3


def test_f3_a_follow_up_of_a_document_turn_stays_a_library_question_with_the_persons_own_earlier_questions(
    app_lane,
):
    existing = chat.create_conversation()["id"]
    ask(existing, "what does the contract say about the flush plan?")
    before = len(app_lane["app"])
    follow = ask(existing, "and its curing time?")
    assert follow["retrieval_mode"] == "agentic"
    asked = app_lane["app"][before]
    assert (
        "THE PERSON'S EARLIER QUESTIONS IN THIS CHAT" in asked
        and "what does the contract say about the flush plan?" in asked
    )
    block = asked.split("THE PERSON'S EARLIER QUESTIONS IN THIS CHAT")[1].split(
        "THE QUESTION"
    )[0]
    assert (
        HONEST not in block
    )  # the earlier QUESTIONS are the person's own words, never an earlier answer


# ------------------------------------------------------------------ F4


@pytest.mark.parametrize(
    "question",
    [
        "what is a gate valve?",
        "What is the boiling point of water at sea level?",
        # review of #2099: a bare generic word is no project question
        "How do I schedule a meeting with my team?",
        "What is the standard deviation of a sample?",
        "How do I register a company in Pakistan?",
        "What is the scope of a variable in Python?",
        "How do I supply power to a Raspberry Pi?",
        "Write a project plan template",
        "what is a procedure for making tea",
        "What is a P&ID?",
        "What does a vendor do in general?",
    ],
)
def test_f4_a_truly_general_question_stays_general_in_a_new_chat_and_in_a_document_chat(
    app_lane, question
):
    ask(chat.create_conversation()["id"], question)
    existing = chat.create_conversation()["id"]
    ask(existing, "what does the contract say about the flush plan?")
    asked_app = len(app_lane["app"])
    ask(existing, question)
    assert (
        app_lane["general"] == [question, question]
        and len(app_lane["app"]) == asked_app
    )


# ------------------------------------------------------------------ F5


def test_f5_the_local_engine_stays_local_and_searches_the_library(app_lane):
    result = ask(chat.create_conversation()["id"], RAW_WATER, model="local")
    assert (
        result["answer"] == "a local answer"
        and app_lane["local"] == ["local"]
        and app_lane["app"] == []
    )


def test_f5_claude_without_the_app_searches_the_library_on_the_local_model(
    app_lane, monkeypatch
):
    monkeypatch.setattr(
        claude_host, "ready", lambda feature, root=None: (False, "not connected")
    )
    result = ask(chat.create_conversation()["id"], RAW_WATER)
    assert result["answer"] == "a local answer" and app_lane["local"] == ["local"]
    assert (
        app_lane["general"] == [] and app_lane["app"] == []
    )  # never answered from general knowledge


@pytest.mark.parametrize(
    "question",
    [
        "Who supplies raw water to the plant? Answer as COMPANY.",
        "What is the schedule for the tie-in?",
        "what is the scope of the contractor",
        "What does SAES-L-133 say about corrosion?",
        "what does API 610 require for seals?",
        "what is the design pressure in INV-SPEC-100?",
        "what does the datasheet say about the seal?",
        "what is the schedule of our project?",
        "who supplies utilities to the plant?",
    ],
)
def test_f6_a_specific_cue_or_a_generic_word_with_a_second_signal_is_a_library_question(question):
    from app import chat_agentic

    assert chat_agentic.library_question(question)


# ------------------------------------------------------------------ review of 555c178d


@pytest.mark.parametrize("question", ["and what is the boiling point of water?", "and how do I convert psi to bar?"])
def test_f7_an_and_opener_alone_does_not_make_a_self_contained_question_a_follow_up(app_lane, question):
    existing = chat.create_conversation()["id"]
    ask(existing, "what does the contract say about the flush plan?")
    asked_app = len(app_lane["app"])
    ask(existing, question)
    assert app_lane["general"] == [question] and len(app_lane["app"]) == asked_app


def test_f7_a_follow_up_that_points_back_still_searches(app_lane):
    existing = chat.create_conversation()["id"]
    ask(existing, "what does the contract say about the flush plan?")
    assert ask(existing, "and its curing time?")["retrieval_mode"] == "agentic" and app_lane["general"] == []


def test_f8_a_follow_up_in_a_chat_with_no_document_turn_stays_general(app_lane):
    existing = chat.create_conversation()["id"]
    ask(existing, "what is a gate valve?")
    ask(existing, "and its curing time?")
    assert app_lane["app"] == [] and app_lane["general"] == ["what is a gate valve?", "and its curing time?"]


@pytest.mark.parametrize(
    "question",
    [
        "How do I write a good contract for a freelance developer?",
        "i would like to implement FEED documentation for an EPC project, can you please help me with that?",
    ],
)
def test_f9_a_request_for_advice_stays_general_even_with_a_project_word(app_lane, question):
    ask(chat.create_conversation()["id"], question)
    assert app_lane["app"] == [] and app_lane["local"] == []  # never the library: the owner's order for advice

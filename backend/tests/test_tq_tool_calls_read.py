"""A look-up the Claude app asks for is read in the forms it really comes in, and a round whose calls cannot be read is asked once more."""

from __future__ import annotations

import json

import pytest

from app import agentic_rag, claude_host

TOOLS = [
    {"name": "find_clause", "input_schema": {"properties": {"query": {}, "document_ids": {}}}},
    {"name": "finish", "input_schema": {"properties": {"answer": {}}}},
]
WANTED = {"name": "find_clause", "input": {"query": "invented lid", "document_ids": ["d1"]}}
INPUT = WANTED["input"]


@pytest.mark.parametrize("call", [
    WANTED,
    {"tool": "find_clause", "arguments": INPUT},
    {"tool_name": "find_clause", "args": INPUT, "id": "7"},
    {"type": "function", "function": {"name": "find_clause", "arguments": json.dumps(INPUT)}},
    {"name": "find_clause", "input": {"query": "invented lid"}, "document_ids": ["d1"]},
    {"name": "find_clause", "input": {}, "arguments": INPUT},
    {"name": "find_clause", "query": "invented lid", "document_ids": ["d1"]},
])  # fmt: skip
def test_a_call_is_read_in_each_form_it_comes_in(call):
    assert claude_host.tool_answer({"text": "", "tool_calls": [call]}, TOOLS)[1] == [WANTED]


@pytest.mark.parametrize("call", [{"tool": "delete_all", "arguments": {}}, {"name": "find_clause", "input": "lid"}, {"name": "find_clause", "input": [1]}, "find_clause"])
def test_a_tool_not_offered_or_an_input_that_is_no_object_is_never_run(call):
    assert claude_host.tool_answer({"text": "words", "tool_calls": [call, WANTED]}, TOOLS) == ("words", [WANTED])


class _Answer:
    finish_reason = "stop"

    def __init__(self, text="", *calls):
        self.text = text
        self.content_blocks = [{"type": "tool_use", "id": str(n), **c} for n, c in enumerate(calls)]


def _run(monkeypatch, *answers, again=True):
    class Loop(agentic_rag.Loop):
        ASK_AGAIN = again

        def __init__(self):
            pass

        def first_message(self, start):
            return "q"

        def round_cap(self):
            return 9

    loop, left = Loop(), list(answers)
    loop.result = type("Result", (), {"rounds": 0, "stopped": "finished"})()
    loop.provider, loop.sources, loop.context, loop.last_text = object(), [], [], ""
    monkeypatch.setattr(loop, "_over", lambda _c: None)
    monkeypatch.setattr(loop, "_ask", lambda _m, _c: left.pop(0))
    monkeypatch.setattr(loop, "_progress", lambda: None)
    monkeypatch.setattr(loop, "on_finish", lambda _i: None)
    loop._loop([], None)
    return loop


def test_an_answer_without_a_readable_call_is_asked_once_more_and_then_said(monkeypatch):
    finish = {"name": "finish", "input": {}}
    loop = _run(monkeypatch, _Answer("I look further."), _Answer("", finish), _Answer("", finish))
    assert loop.result.stopped == "finished" and sum(m["content"] == agentic_rag.NO_CALL for m in loop.messages) == 1
    assert _run(monkeypatch, _Answer("words"), _Answer("words")).result.stopped == "the app answered without calling finish"


def test_chat_keeps_the_text_it_answered_with_and_is_never_asked_again(monkeypatch):
    from app import chat_agentic, technical_query_agent

    loop = _run(monkeypatch, _Answer("The whole answer."), again=False)
    assert loop.last_text == "The whole answer." and loop.result.stopped == "the app answered without calling finish"
    assert not chat_agentic.ChatInvestigation.ASK_AGAIN and technical_query_agent.Investigation.ASK_AGAIN

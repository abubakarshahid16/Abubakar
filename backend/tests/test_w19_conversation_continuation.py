"""W19: a chat keeps its conversation (chat_continuation). Invented documents and values only (ZQ packages); no model, no network.

  A  the trace's acceptance case: a document answer, then "show me a Gantt chart" in Claude mode with nothing picked, through the
     connected Claude app: the model sees both earlier turns (history_turns >= 2), works on the previous answer's own sources
     (non-empty scope), every document the history carries is declared and consented for the app, and nothing asks for @;
  B  a follow-up that needs more documents is investigated with the previous answer in the history and its documents declared;
  C  the Claude API lane keeps its rule: no document turn in the history, nothing declared, no intent step;
  D  a turn citing a document the person can no longer open stays hidden (counted, never named) and is never declared;
  E  a file blocked for the Claude app is never declared or sent, and its turn is hidden;
  F  the intent step fails -> the older word routes answer, and the turn says so;
  G  Local only: the intent step runs on the local model; nothing reaches the app or the Claude API;
  H  "show me the original drawing" -> the pages the previous answer cites, never the @ demand;
  I  the schema is validated strictly; the chart grammar is in the investigation's prompt, its correction and the sweep's synthesis;
  J  the way-back switch: off, Claude mode with nothing picked hides the document turn exactly as before.
"""

from __future__ import annotations

import json

import pytest

from app import (
    answer,
    answer_sections,
    chat,
    chat_agentic,
    chat_continuation,
    chat_contracts,
    chat_model,
    chat_tools,
    claude_app_lane,
    claude_approved,
    claude_host,
    db,
    intent,
)
from app import reasoning_provider as rp
from app.config import settings
from tests.test_chat import temp_storage  # noqa: F401 - the fixture

pytestmark = pytest.mark.usefixtures("temp_storage")

Q1 = "When do the ZQ packages start and finish?"
P1 = "Package ZQ-1 erection starts in week 4 and finishes in week 9 of the schedule."
P2 = "Package ZQ-2 erection starts in week 6 and finishes in week 12 of the schedule."
A1 = ('Package ZQ-1 runs from week 4 to week 9 [S1 "erection starts in week 4 and finishes in week 9"]. '
      'Package ZQ-2 runs from week 6 to week 12 [S2 "erection starts in week 6 and finishes in week 12"].')
GANTT = "show me a Gantt chart"
ALL = frozenset({"zq1", "zq2", "zq3"})


def _doc(conn, doc, name):
    sha = doc.encode().hex().ljust(64, "0")[:64]
    conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                 "VALUES (?,?,?,1,?,'ready','2026-12-07T00:00:00Z',1)", (doc, name, sha, name))
    conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)", (doc, f"{name} page", 9))
    return sha


@pytest.fixture
def library():
    with db.connect() as conn:
        return {d: _doc(conn, d, f"INV-{d.upper()}-100.pdf") for d in sorted(ALL)}


def _passage(doc, text):
    return {"chunk_id": f"{doc}-1", "document_id": doc, "filename": f"INV-{doc.upper()}-100.pdf", "page_start": 1, "page_end": 1,
            "section": None, "text": text, "score": 1.0}


def _document_turn(convo, docs=("zq1", "zq2")):
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text=Q1, resolved_question=Q1, carried_terms=[])
    passages = [_passage(docs[0], P1), _passage(docs[1], P2)]
    payload = {"route": "document", "retrieval_mode": "agentic", "input_kind": "document", "passages": passages, "cited": [1, 2],
               "claims": [{"n": 1, "quote": "erection starts in week 4 and finishes in week 9"},
                          {"n": 2, "quote": "erection starts in week 6 and finishes in week 12"}]}
    return chat._insert_message(conn, convo, role="assistant", text=A1, answer_type="generated", reason=None, explains_id=None,
                                payload=payload)


def _decision(uses=True, more=False, fmt="gantt", scope=""):
    return json.dumps({"objective": "show the package dates as a Gantt chart", "uses_previous_answer": uses,
                       "needs_more_documents": more, "format": fmt, "subject_scope": scope})


class FakeEngine:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.packets = text, error, []

    def reason(self, packet, cancel=None):
        self.packets.append(packet)
        if self.error:
            raise self.error
        return rp.Response(text=self.text, provider="claude", model_tag="claude (through MCP)", digest="d", finish_reason="stop",
                           prompt_sha256="p")


@pytest.fixture
def app_lane(monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)


@pytest.fixture
def seen(monkeypatch):
    """What reached a model: the rewrite's prompt and what it declared; the Claude-first lane (must not be reached)."""
    got = {"generate": [], "claude_first": []}

    def call_model(prompt, timeout=180.0):
        got["generate"].append({"prompt": prompt, "carried": claude_approved.carried(), "app": claude_app_lane._CHAT.get()})
        return {"response": ('Package ZQ-1 runs from week 4 to week 9 [S1 "erection starts in week 4 and finishes in week 9"].\n'
                             '```chart\n{"type": "bar", "title": "Package weeks", "x_label": "Package", "y_label": "Week", '
                             '"unit": "week", "labels": ["ZQ-1", "ZQ-2"], "series": [{"name": "Start", "values": [4, 6]}], '
                             '"sources": [1, 2]}\n```'), "model": "claude (through MCP)", "provider": "claude"}

    def claude_first(question, **kw):
        if kw.get("preference") == "local":
            return None  # as the real lane does: narrowed to local by the caller
        got["claude_first"].append({"history": kw.get("history"), "allowed": kw.get("allowed_document_ids"),
                                    "carried": claude_approved.carried()})
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "A general answer.", "reason": None, "passages": [], "provider": "claude",
                "steps": [{"label": chat_tools.NO_DOCUMENTS_LABEL, "count": 0, "done": True}]}

    monkeypatch.setattr(answer, "_call_model", call_model)
    from app import chat_claude_first

    monkeypatch.setattr(chat_claude_first, "answer", claude_first)
    return got


def _no_ask_for_documents(out):
    notices = " ".join(out.get("notices") or [])
    assert chat.NO_DOCUMENTS_NOTICE_APP not in notices and chat.NO_DOCUMENTS_NOTICE not in notices
    assert "@" not in (out.get("answer") or "")


# ---------------------------------------------------------------------------------------------------------------- A


def test_a_gantt_follow_up_works_on_the_previous_answer_through_the_app(library, app_lane, seen, monkeypatch):
    engine = FakeEngine(_decision())
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert out["history_turns"] >= 2  # the question AND the document answer reached the model
    assert out["rewrite_of"] == first["id"] and len(out["passages"]) == 2  # the previous answer's own sources: a non-empty scope
    assert not seen["claude_first"]  # never the empty-scope lane
    _no_ask_for_documents(out)
    sent = seen["generate"][0]
    assert {"zq1", "zq2"} <= sent["carried"] and {"zq1", "zq2"} <= sent["app"]  # declared and consented for the app
    assert "zq3" not in sent["carried"]  # a document the history does not carry is not declared
    assert "```chart" in sent["prompt"] and "Gantt" in sent["prompt"]  # the chart grammar and the form asked for
    asked = engine.packets[0]
    assert asked.json_schema == chat_continuation.SCHEMA and A1[:40] in asked.prompt  # the step read the earlier answer's text
    assert "```chart" in out["answer"] and "█" not in out["answer"]


def test_a_the_history_carries_the_documents_for_a_claude_first_turn_too(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(uses=False, fmt="text")))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "what is the boiling point of water?", allowed_document_ids=ALL, model="claude")
    call = seen["claude_first"][0]
    assert A1[:40] in call["history"] and {"zq1", "zq2"} <= call["carried"]
    assert set(out["context_document_ids"]) >= {"zq1", "zq2"}  # a revoked grant withholds this turn too
    gone = chat.get_messages(convo, allowed_document_ids=frozenset({"zq1"}))[-1]
    assert gone["text"] == chat.WITHHELD_TEXT


# ---------------------------------------------------------------------------------------------------------------- B


def test_b_needs_more_documents_is_investigated_with_the_previous_answer(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(more=True, fmt="table", scope="ZQ-2")))
    got = {}

    def for_turn(question, **kw):
        got.update(kw, history_text=kw["history"]())
        return chat_agentic.Turn(result={"retrieval_mode": "agentic", "reranked": False, "timings": {}, "answer_type": "generated",
                                         "answer": "ZQ-2 table.", "reason": None, "passages": [], "candidates_considered": 0})

    monkeypatch.setattr(chat.chat_agentic, "for_turn", for_turn)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "include the ZQ-3 dates as well", allowed_document_ids=ALL, model="claude")
    assert got["document_question"] is True and got["selected"] == frozenset()  # the person's whole readable library
    assert A1[:40] in got["history_text"] and {"zq1", "zq2"} <= got["history_ids"]
    assert out["history_turns"] >= 2 and not seen["claude_first"]
    _no_ask_for_documents(out)


def test_b_the_investigation_declares_the_history_documents_with_every_request():
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"zq3"}), selected=None, history="earlier",
                                         provider=object(), history_ids=frozenset({"zq1"}))
    with run.declared(frozenset({"zq3"})):
        assert claude_approved.carried() == frozenset({"zq1", "zq3"})
        assert claude_app_lane._CHAT.get() == frozenset({"zq1", "zq3"})
    no_history = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"zq3"}), selected=None, history="",
                                                provider=object(), history_ids=frozenset({"zq1"}))
    with no_history.declared(frozenset({"zq3"})):
        assert claude_approved.carried() == frozenset({"zq3"})  # no history sent, nothing of it declared


# ---------------------------------------------------------------------------------------------------------------- C


def test_c_the_claude_api_lane_keeps_its_rule(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "not connected"))
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a) or None)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    call = seen["claude_first"][0]
    assert A1[:20] not in (call["history"] or "")  # no document content from prior document-bearing history
    assert call["carried"] == frozenset() and call["allowed"] == frozenset()  # nothing declared, nothing in scope
    assert asked == []  # the previous answer is hidden on this lane: no intent step, nothing more sent


# ---------------------------------------------------------------------------------------------------------------- D


def test_d_a_turn_citing_a_revoked_document_stays_hidden_and_is_counted(library, app_lane, seen, monkeypatch):
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a) or None)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=frozenset({"zq1", "zq3"}), model="claude")  # zq2 withdrawn
    call = seen["claude_first"][0]
    assert A1[:20] not in (call["history"] or "") and "zq2" not in call["carried"] and "zq1" not in call["carried"]
    assert chat_continuation.HIDDEN_NOTICE.format(n=1) in out["notices"]
    assert "INV-ZQ2" not in json.dumps(out["notices"])  # counted, never named
    assert asked == []


# ---------------------------------------------------------------------------------------------------------------- E


def test_e_a_blocked_file_is_never_declared_or_sent(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(claude_approved, "blocked_hashes", lambda: frozenset({library["zq2"]}))
    engine = FakeEngine(_decision())
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert not engine.packets  # the turn citing the blocked file is hidden: nothing of it goes to the intent step either
    call = seen["claude_first"][0]
    assert "zq2" not in call["carried"] and A1[:20] not in (call["history"] or "")
    assert chat_continuation.HIDDEN_NOTICE.format(n=1) in out["notices"]
    assert chat_continuation.app_readable(ALL) == frozenset({"zq1", "zq3"})


def test_e_an_unreadable_block_file_hides_the_whole_history(library, monkeypatch):
    def unreadable():
        raise claude_approved.BlockListUnreadable("invented")

    monkeypatch.setattr(claude_approved, "blocked_hashes", unreadable)
    assert chat_continuation.app_readable(ALL) == frozenset()


# ---------------------------------------------------------------------------------------------------------------- F


def test_f_the_intent_step_fails_the_word_routes_answer_and_it_is_said(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(error=RuntimeError("app away")))
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    out = chat.ask(convo, "show me bar chart or gantt chart", allowed_document_ids=ALL, model="claude")
    assert chat_continuation.FALLBACK_NOTICE in out["notices"]
    assert out["rewrite_of"] == first["id"]  # the word route for another form of the previous answer
    _no_ask_for_documents(out)


def test_f_an_answer_outside_the_schema_is_a_failed_step(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine('{"uses_previous_answer": "yes"}'))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert chat_continuation.FALLBACK_NOTICE in out["notices"]


# ---------------------------------------------------------------------------------------------------------------- G


def test_g_local_only_sends_nothing(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)

    def refuse(*_a, **_k):
        raise AssertionError("nothing may go to Claude on Local")

    monkeypatch.setattr(claude_host.HostProvider, "reason", refuse)
    monkeypatch.setattr(rp.ClaudeProvider, "reason", refuse)
    local = []
    monkeypatch.setattr(rp.OllamaProvider, "reason", lambda self, packet: local.append(packet) or FakeEngine(_decision()).reason(packet))
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="local")
    assert len(local) == 1 and local[0].json_schema == chat_continuation.SCHEMA
    assert out["rewrite_of"] == first["id"] and not seen["claude_first"]
    assert claude_app_lane._CHAT.get() == frozenset()


# ---------------------------------------------------------------------------------------------------------------- H


def test_h_the_original_drawing_is_the_pages_the_previous_answer_cites(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(fmt="drawing")))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "show me the original drawing", allowed_document_ids=ALL, model="claude")
    assert [(p["document_id"], p["page"]) for p in out["page_pictures"]] == [("zq1", 1), ("zq2", 1)]
    assert not seen["claude_first"] and not seen["generate"]  # nothing sent: the pages come through the access-checked route
    _no_ask_for_documents(out)


# ---------------------------------------------------------------------------------------------------------------- I


@pytest.mark.parametrize("raw", [
    "not json",
    json.dumps({"objective": "x", "uses_previous_answer": True, "needs_more_documents": False, "format": "poster", "subject_scope": ""}),
    json.dumps({"objective": "x", "uses_previous_answer": 1, "needs_more_documents": False, "format": "chart", "subject_scope": ""}),
    json.dumps({"objective": "x", "uses_previous_answer": True, "needs_more_documents": False, "format": "chart", "subject_scope": "",
                "document_ids": ["zq3"]}),
    json.dumps(["chart"]),
])
def test_i_the_schema_is_strict(raw):
    assert chat_continuation.validate(raw) is None


def test_i_a_valid_answer_is_read():
    got = chat_continuation.validate("```json\n" + _decision(fmt="Timeline", scope="only ZQ-1") + "\n```")
    assert got == chat_continuation.Decision("show the package dates as a Gantt chart", True, False, "timeline", "only ZQ-1")


def test_i_the_chart_grammar_reaches_every_claude_chat_prompt(monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    assert "```chart" in run.system_prompt() and "never draw a chart" in run.system_prompt().lower()
    assert run.PROMPT_VERSION == "chat-investigation-v2"
    assert "```chart" in chat_agentic.CORRECTION_CHARTS and "characters" in chat_agentic.CORRECTION_CHARTS
    words = chat_contracts.synthesis_prompt("q", "f")
    assert "Gantt chart" in words and "characters" in words and words.index("Gantt chart") < words.index("FINDINGS:")


#: sha256 of the prompts on main without W19 (origin/main at the merge of #2223): the switch off must send exactly these
MAIN_SYSTEM = "5551ddc4c9851c289c0e375ee29530a54f5b32d30ec2b1f0d8768a0a02bccbd3"
MAIN_SYSTEM_PICTURES = "8aba157c83b8924763bba00fd3ac87c90d2a6e3e91d7dc3baa04bae1a0c2592a"
MAIN_CORRECTION = "f60eefad0eda0fd7fd3ae6e7c0a7ecea2dec519cec14cd08fa1576c16cfed393"
MAIN_SYNTHESIS = "66c0dc144ecdddd08705a9f449028c8a3dde9fb23afb42c2fc0e67b4e4125316"  # main at 3c5375d3 (merge of #2222)


def test_i_switch_off_the_prompts_are_main_s(monkeypatch):
    import hashlib

    def sha(text):
        return hashlib.sha256(text.encode()).hexdigest()

    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    monkeypatch.setattr(settings, "chat_calc_check_enabled", False)  # goal 6's own way back: main's prompts had no calc block
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    rule = answer_sections.writing()  # how to search and the answer first (25 Dec 2026): sent in every state of the switches, exactly once

    def as_it_was(prompt):
        """The prompt without the three changes of 25 Dec 2026, each standing in it exactly once: everything around them stays pinned."""
        for now, before in ((rule, ""), ("careful senior engineer would.\n", "careful senior engineer would. The question needs more than one document.\n"),
                            (" is marked as general knowledge; a limit, a figure or a requirement is\nnever given from general knowledge: say it was not found.", " is marked as general knowledge.")):
            assert prompt.count(now) == 1, now[:60]
            prompt = prompt.replace(now, before)
        return prompt

    assert sha(as_it_was(run.system_prompt())) == MAIN_SYSTEM and run.PROMPT_VERSION == "chat-investigation-v1"
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "pictures_offered", lambda self: True)
    assert sha(as_it_was(run.system_prompt())) == MAIN_SYSTEM_PICTURES
    assert sha(chat_agentic.CORRECTION) == MAIN_CORRECTION and sha(chat_contracts.SYNTHESIS_PROMPT) == MAIN_SYNTHESIS
    for once in ("", chat_contracts.ONCE_TEXT):
        assert chat_contracts.synthesis_prompt("q", "f", once) == chat_contracts.SYNTHESIS_PROMPT.format(question="q", findings="f", ONCE=once)
    sent = {}

    class Ask:
        def _ask(self, messages, cancel, final=False):
            sent["words"] = messages[-1]["content"]
            return rp.Response(text="again", provider="claude", model_tag="m", digest="d", finish_reason="stop", prompt_sha256="p")

    run.messages, run.cancel = [], __import__("threading").Event()
    run._ask = Ask()._ask
    run.correct("text", [{"text": "a point", "why": "not found"}])
    assert sent["words"] == chat_agentic.CORRECTION.format(n=1, points="- a point (not found)")


def test_i_word_styles_for_another_form(monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    assert intent.route(GANTT, has_previous_answer=True)["kind"] == intent.REWRITE
    assert intent.route("show me bar chart or gantt chart", has_previous_answer=True)["kind"] == intent.REWRITE
    assert "chart" not in intent.styles_in("show me the plot plan")
    assert intent.route("what does table 3 of the spec say about ZQ-1", has_previous_answer=True)["kind"] != intent.REWRITE
    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    assert intent.styles_in(GANTT) == []


# ---------------------------------------------------------------------------------------------------------------- J


def test_j_the_way_back_switch(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a) or None)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    call = seen["claude_first"][0]
    assert A1[:20] not in (call["history"] or "") and call["carried"] == frozenset() and asked == []
    assert chat_model.CLAUDE == "claude"


# ---------------------------------------------------------------------------------------------------------------- K (review A of #2223)


def test_k_the_app_switch_going_off_mid_turn_never_sends_the_app_history_to_the_api(library, app_lane, monkeypatch):
    # the Claude API would be open on this machine: key, egress flags, provider claude
    monkeypatch.setattr(settings, "reasoning_provider", "claude")
    monkeypatch.setenv("STANDARDS_READER_ENABLED", "true")
    monkeypatch.setenv("STANDARDS_READER_ALLOW_PUBLIC_EGRESS", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-invented-test-key")

    def api(*_a, **_k):
        raise AssertionError("the Claude API was asked during a turn bound to the app")

    monkeypatch.setattr(rp.ClaudeProvider, "reason", api)

    class Flip(FakeEngine):
        def reason(self, packet, cancel=None):  # the history is built and declared; now the app switch goes off
            monkeypatch.setattr(settings, "chat_mcp_enabled", False)
            monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "switched off"))
            return super().reason(packet, cancel)

    monkeypatch.setattr(chat_continuation, "_provider", lambda model: Flip(_decision()))
    chosen = []

    def generate(system, prompt, *, temperature, preference=None, timeout=180.0, engine=None):
        engine = engine or chat_model.provider(preference)
        chosen.append((type(engine), claude_approved.carried()))
        if isinstance(engine, rp.ClaudeProvider) and not isinstance(engine, claude_host.HostProvider):
            engine.reason(rp.Packet(prompt=prompt, num_ctx=1, num_predict=1))
        return {"response": 'Package ZQ-1 runs from week 4 to week 9 [S1 "erection starts in week 4 and finishes in week 9"].',
                "model": "local", "provider": "ollama"}

    monkeypatch.setattr(chat_model, "generate", generate)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert chosen and all(kind is rp.OllamaProvider for kind, _carried in chosen)  # the local model, never the API
    assert out["answer_type"]
    # the gate's backstop: inside a turn bound to the app, any request not to the app is refused
    with chat_continuation.app_turn(frozenset({"zq1"}), 0):
        assert claude_approved.refusal() is not None
        with claude_app_lane.app_request():
            assert claude_approved.refusal() is None
    assert chat_continuation.current_app_turn() is None


def test_k_only_the_turns_really_sent_are_declared(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_history_turns", 2)  # only the last question and answer reach the model
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision()))
    convo = chat.create_conversation()["id"]
    _document_turn(convo, docs=("zq3", "zq3"))
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    sent = seen["generate"][0]
    assert {"zq1", "zq2"} <= sent["carried"] and "zq3" not in sent["carried"] and "zq3" not in sent["app"]
    assert out["history_turns"] == 2 and "zq3" not in (out.get("context_document_ids") or [])


# ---------------------------------------------------------------------------------------------------------------- L (review A of f3be3d70)


def test_l_a_previous_answer_longer_than_the_history_budget_is_still_reworked(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_history_token_budget", 30)  # 90 characters: the answer itself is not in the history
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision()))
    gate = []
    real = answer._call_model

    def call_model(prompt, timeout=180.0):
        monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
        with claude_app_lane.app_request():
            gate.append(claude_approved.refusal())
        monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
        return real(prompt, timeout)

    monkeypatch.setattr(answer, "_call_model", call_model)
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert out["rewrite_of"] == first["id"] and out["answer"] and gate == [None]  # the app's gate lets the rework through
    sent = seen["generate"][0]
    assert sent["carried"] == frozenset({"zq1", "zq2"}) and sent["app"] == frozenset({"zq1", "zq2"})  # the previous's ids, nothing else
    assert A1 in sent["prompt"]  # the previous answer itself is the object of the rework


def test_l_a_huge_previous_answer_is_cut_and_said(monkeypatch):
    from app import chat_answers

    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    kept, said = chat_answers._within_budget({"id": "m", "text": "x" * (chat_answers.PREVIOUS_CHARS + 50)})
    assert len(kept["text"]) <= chat_answers.PREVIOUS_CHARS + 4
    assert said == "The previous answer is long, so its first 20,000 of 20,050 characters were reworked."
    assert chat_answers._within_budget({"id": "m", "text": "short"}) == ({"id": "m", "text": "short"}, None)


def test_l_a_turn_bound_to_the_app_never_counts_on_the_api(monkeypatch):
    monkeypatch.setattr(settings, "reasoning_provider", "claude")
    monkeypatch.setenv("STANDARDS_READER_ENABLED", "true")
    monkeypatch.setenv("STANDARDS_READER_ALLOW_PUBLIC_EGRESS", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-invented-test-key")
    monkeypatch.setattr(settings, "chat_mcp_enabled", False)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "switched off"))
    assert chat_model.claude_will_answer("claude") is True  # the API would answer an unbound turn
    with chat_continuation.app_turn(frozenset(), 0):
        assert chat_model.claude_will_answer("claude") is False


# ---------------------------------------------------------------------------------------------------------------- M (review B of 893ce0a8)


def _investigation(monkeypatch):
    got = []

    def for_turn(question, **kw):
        got.append({**kw, "history_text": kw["history"]()})
        return chat_agentic.Turn(result={"retrieval_mode": "agentic", "reranked": False, "timings": {}, "answer_type": "generated",
                                         "answer": "Investigated.", "reason": None, "passages": [], "candidates_considered": 0})

    monkeypatch.setattr(chat.chat_agentic, "for_turn", for_turn)
    return got


@pytest.mark.parametrize("message", ["why", "why?", "and?", "ok and the dates?"])
def test_m_a_short_follow_up_is_read_by_the_step_never_small_talk(library, app_lane, seen, monkeypatch, message):
    engine = FakeEngine(_decision(more=True, fmt="text"))
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    got = _investigation(monkeypatch)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, message, allowed_document_ids=ALL, model="claude")
    assert engine.packets and got and A1[:40] in got[0]["history_text"]
    assert out["answer"] == "Investigated." and not seen["claude_first"]
    _no_ask_for_documents(out)


def test_m_a_plain_ok_stays_small_talk_when_the_step_says_so(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(uses=False, fmt="text")))
    got = _investigation(monkeypatch)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    chat.ask(convo, "ok", allowed_document_ids=ALL, model="claude")
    assert not got and not seen["generate"]


@pytest.mark.parametrize("agentic_on", [False, True])
@pytest.mark.parametrize("message", ["now only the mechanical ones", "why?"])
def test_m_a_failed_step_after_a_document_answer_never_asks_for_documents(library, app_lane, seen, monkeypatch, agentic_on, message):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(error=TimeoutError("app slow")))
    got = _investigation(monkeypatch) if agentic_on else []
    local = []

    def document_answer(conversation_id, resolved, understood, **kw):
        local.append(kw)
        return {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
                "answer": "Searched.", "reason": None, "passages": [], "provider": "ollama"}, resolved

    monkeypatch.setattr(chat, "_document_answer", document_answer)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, message, allowed_document_ids=ALL, model="claude")
    assert chat_continuation.FALLBACK_NOTICE in out["notices"]
    if agentic_on:
        assert got and got[0]["document_question"] is True and A1[:40] in got[0]["history_text"] and not seen["claude_first"]
        _no_ask_for_documents(out)
    else:
        # owner, 15 Dec 2026: with the investigation off, the app's Claude-first lane answers with the history over the readable
        # library (never the empty-scope lane that asked for @)
        (first,) = seen["claude_first"]
        assert A1[:40] in first["history"] and first["allowed"] == ALL and not local
        assert "@" not in " ".join(out.get("notices") or []) and "@" not in (out.get("answer") or "")


def test_m_with_documents_picked_the_step_runs_only_for_another_form(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a[0]) or None)
    picked = frozenset({"zq1", "zq2"})
    for message in ("what does it say about the foundations?", GANTT):
        convo = chat.create_conversation()["id"]
        _document_turn(convo)
        chat.ask(convo, message, allowed_document_ids=ALL, model="local", document_ids=picked)
    assert asked == [GANTT]  # the plain question kept the picked scope with no step; the other form asked it


def test_m_a_later_declaration_adds_to_the_earlier_one():
    with chat_continuation.app_turn(frozenset({"zq1", "zq2", "zq3"}), 0) as turn:
        turn.declare({"zq1"})
        turn.declare({"zq2"})
        assert turn.ids == frozenset({"zq1", "zq2"})
        assert claude_approved.carried() == frozenset({"zq1", "zq2"})
        assert claude_app_lane._CHAT.get() == frozenset({"zq1", "zq2"})  # the history's documents are not lost
    assert claude_app_lane._CHAT.get() == frozenset() and chat_continuation.current_app_turn() is None


def test_m_the_cut_is_said_on_the_turn(library, app_lane, seen, monkeypatch):
    from app import chat_answers

    monkeypatch.setattr(chat_answers, "PREVIOUS_CHARS", 100)
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision()))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert f"The previous answer is long, so its first 100 of {len(A1)} characters were reworked." in out["notices"]
    assert "Previous answer:\n" + A1[:100].rstrip() + " ..." in seen["generate"][0]["prompt"]  # the object of the rework, cut


# ---------------------------------------------------------------------------------------------------------------- N (F3: the document
# answer is a turn or two back)


GENERAL_Q = "what is a gate valve in general?"
GENERAL_A = "A gate valve is a valve that opens by lifting a barrier out of the flow path."


def _general_turn(convo, text=GENERAL_A, payload=None):
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text=GENERAL_Q, resolved_question=GENERAL_Q, carried_terms=[])
    return chat._insert_message(conn, convo, role="assistant", text=text, answer_type="general", reason=None, explains_id=None,
                                payload=payload if payload is not None else {"route": "general", "input_kind": "general"})


def test_n_a_gantt_after_a_general_answer_continues_from_the_document_turn(library, app_lane, seen, monkeypatch):
    engine = FakeEngine(_decision())
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)  # turn 1: a document answer
    _general_turn(convo)  # turn 2: a general answer
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")  # turn 3: no @ picked
    assert out["rewrite_of"] == first["id"] and len(out["passages"]) == 2  # worked on the DOCUMENT answer's own sources
    _no_ask_for_documents(out)
    asked = engine.packets[0].prompt
    assert A1[:40] in asked and Q1 in asked and GENERAL_A[:30] in asked  # the step read from the document turn forward
    assert {"zq1", "zq2"} <= seen["generate"][0]["carried"]


def test_n_the_step_reads_from_the_document_turn_forward_not_before_it(library, app_lane, seen, monkeypatch):
    engine = FakeEngine(_decision())
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    convo = chat.create_conversation()["id"]
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text="an older ZQ-OLD question", resolved_question="x", carried_terms=[])
    chat._insert_message(conn, convo, role="assistant", text="an older ZQ-OLD answer", answer_type="general", reason=None,
                         explains_id=None, payload={"route": "general"})
    _document_turn(convo)
    _general_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert "ZQ-OLD" not in engine.packets[0].prompt and A1[:40] in engine.packets[0].prompt


def test_n_unreadable_documents_are_withheld_counted_and_never_named(library, app_lane, seen, monkeypatch):
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a) or None)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    _general_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=frozenset({"zq1", "zq3"}), model="claude")  # zq2 withdrawn
    assert asked == []  # the only document turn is hidden: nothing continues from it
    assert chat_continuation.HIDDEN_NOTICE.format(n=1) in out["notices"]
    assert "INV-ZQ2" not in json.dumps(out["notices"]) and all(A1[:20] not in (c["history"] or "") for c in seen["claude_first"])


def test_n_last_document_answer_skips_withheld_and_empty_turns_and_stops_at_max_back(library):
    convo = chat.create_conversation()["id"]
    older = _document_turn(convo, docs=("zq1", "zq3"))
    withheld = _document_turn(convo, docs=("zq1", "zq2"))  # newer, but zq2 may not be opened now
    _general_turn(convo, text="   ")  # empty
    allowed = frozenset({"zq1", "zq3"})
    got = chat.last_document_answer(convo, allowed_document_ids=allowed)
    assert got["id"] == older["id"] and got["id"] != withheld["id"]  # the newer one is skipped, not named
    assert chat.last_document_answer(convo, allowed_document_ids=allowed, max_back=2) is None  # older one is 3 turns back
    assert chat.last_document_answer(convo, allowed_document_ids=allowed, max_back=3)["id"] == older["id"]
    assert chat.last_document_answer(convo, allowed_document_ids=frozenset()) is None


def test_n_unchanged_when_the_newest_answer_is_a_document_turn(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat, "last_document_answer", lambda *a, **k: pytest.fail("walked back although the newest is a document turn"))
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision()))
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert out["rewrite_of"] == first["id"]


def test_n_a_new_general_question_after_a_general_answer_does_not_walk_back(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat, "last_document_answer", lambda *a, **k: pytest.fail("a plain question must not walk back"))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    _general_turn(convo)
    chat.ask(convo, "what is a globe valve in general?", allowed_document_ids=ALL, model="claude")


def test_n_the_step_saying_it_is_a_new_question_does_not_rework_the_document_answer(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(uses=False, fmt="text")))
    convo = chat.create_conversation()["id"]
    first = _document_turn(convo)
    _general_turn(convo)
    out = chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert out.get("rewrite_of") != first["id"]


def test_n_switch_off_keeps_todays_behaviour(library, app_lane, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    monkeypatch.setattr(chat, "last_document_answer", lambda *a, **k: pytest.fail("walked back with the switch off"))
    asked = []
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: asked.append(a) or None)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    _general_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert asked == []


def test_n_switch_off_never_walks_back_on_the_local_engine_either(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    monkeypatch.setattr(chat, "last_document_answer", lambda *a, **k: pytest.fail("walked back with the switch off"))
    real = intent.route
    # whatever the word route says, the visual style is there: only the switch can stop the walk
    monkeypatch.setattr(intent, "route", lambda *a, **k: {**real(*a, **k), "styles": ["chart", "gantt"]})
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    _general_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="local")


def test_n_a_document_turn_with_no_text_is_skipped_by_the_walk(library):
    convo = chat.create_conversation()["id"]
    older = _document_turn(convo)
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text=Q1, resolved_question=Q1, carried_terms=[])
    chat._insert_message(conn, convo, role="assistant", text="  ", answer_type="generated", reason=None, explains_id=None,
                         payload={"route": "document", "passages": [_passage("zq1", P1)]})
    assert chat.last_document_answer(convo, allowed_document_ids=ALL)["id"] == older["id"]


def test_n_the_walked_back_turns_documents_are_declared_before_the_step_reads_them(library, app_lane, seen, monkeypatch):
    # review A of #2234 (L1): with a small history budget the document turn falls outside the main history; its documents must
    # still be declared to the send gate before the intent step's request carries its text to the app
    monkeypatch.setattr(settings, "chat_history_token_budget", 30)
    at_step = []

    class Recording(FakeEngine):
        def reason(self, packet, cancel=None):
            at_step.append((claude_approved.carried(), claude_app_lane._CHAT.get()))
            return super().reason(packet, cancel)

    engine = Recording(_decision())
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: engine)
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    _general_turn(convo)
    chat.ask(convo, GANTT, allowed_document_ids=ALL, model="claude")
    assert engine.packets and A1[:40] in engine.packets[0].prompt  # the step did read the document turn
    carried, app = at_step[0]
    assert {"zq1", "zq2"} <= carried and {"zq1", "zq2"} <= (app or frozenset())

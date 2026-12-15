"""A weak retrieval match in Chat is read and labelled, never refused unread (owner, 6 Dec 2026: goals first, rules label a result).

Live fault (15 Dec 2026, invented equivalents only): with nothing picked and Claude chosen, three standards questions were refused in
about two seconds, "the closest matches were not a strong enough fit to answer confidently". The Claude app was not connected at
that moment, so the investigation did not run and said nothing; the normal search then refused at the credibility floor before
any model read a passage, and its best passages were contract rows, not the held standards.

Acceptance points, written before the change:
  W1 a generated chat answer whose best passage only misses the credibility floor goes to the model and carries the label
     (`answer.WEAK_MATCH_NOTICE`, `weak_match`); without the chat's flag the older refusal stands (other callers unchanged);
  W2 every other refusal stays: no lexical match, an extract-tier question;
  W3 chat passes the flag from its way-back switch (CHAT_WEAK_MATCH_ANSWER_ENABLED);
  W4 a question that would be investigated while the app is away says so (`chat_agentic.NOT_CONNECTED`); a lane switched off
     says nothing;
  W5 the investigation's search also searches the held standards by the same words when contract rows fill the ranking, only
     inside the readable set (an intersection), and its way-back switch restores the one search.
W1 and W2 live in `test_chat_weak_match_answer.py` (another invented library). Invented documents and values only (ZQ, TQ-90012).
"""

from __future__ import annotations

import time

import pytest

from app import chat, chat_agentic, claude_host
from app.config import settings
from tests.test_agentic_rag_chat import (  # noqa: F401 - autouse: an invented library
    ALL,
    App,
    library,
)

# ------------------------------------------------------------------ W3: chat passes its switch


@pytest.mark.parametrize("on", [True, False])
def test_w3_chat_passes_the_flag_from_its_way_back_switch(on, monkeypatch):
    got: dict = {}

    def fake(question, **kw):
        got.update(kw)
        return {"answer_type": "insufficient_evidence", "passages": [], "reason": "x"}

    monkeypatch.setattr(settings, "chat_weak_match_answer_enabled", on)
    monkeypatch.setattr(chat.answer_mod, "answer", fake)
    chat._document_answer("conv-x", "what does TQ-90012 ask?", None, tier="generated", document_id=None, selected_document=None,
                          limit=None, allowed_document_ids=frozenset({"ctr"}), progress_id=None, model="local", history="")
    assert got["label_weak_matches"] is on


# ------------------------------------------------------------------ W4: an app that is away is said, never silent


def _lane(monkeypatch, *, on: bool, why):
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: on)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (why is None, why))


def _turn(question="What testing do the standards we hold require for relief valves?"):
    return chat_agentic.for_turn(question, allowed_document_ids=ALL, selected=frozenset(), retrieval_allowed=ALL,
                                 history=lambda: "", key="k", document_question=True)


def test_w4_the_app_not_connected_is_said_beside_the_normal_search(monkeypatch):
    _lane(monkeypatch, on=True, why=claude_host.WHY["not_connected"])
    turn = _turn()
    # 15 Dec 2026: the notice also says what was done about it (a reconnection asked, or why none could be)
    assert turn.result is None and len(turn.notices) == 1 and turn.notices[0].startswith(chat_agentic.NOT_CONNECTED)


def test_w4_a_lane_switched_off_or_a_general_question_says_nothing(monkeypatch):
    _lane(monkeypatch, on=False, why=claude_host.WHY["switched_off"])
    assert _turn().notices == []
    _lane(monkeypatch, on=True, why=claude_host.WHY["not_connected"])
    general = chat_agentic.for_turn("what is a gate valve", allowed_document_ids=ALL, selected=frozenset(), retrieval_allowed=ALL,
                                    history=lambda: "", key="k", document_question=False)
    assert general.notices == []


# ------------------------------------------------------------------ W5: held standards searched by subject too


def _crowding_search(calls):
    """Contract rows fill every ranked search that may see the contract; the standards come back only when searched alone."""

    def search(query, *, limit=8, allowed_document_ids=frozenset(), **_kw):
        calls.append(frozenset(allowed_document_ids))
        if "ctr" in allowed_document_ids:
            return {"hits": [{"document_id": "ctr", "chunk_id": f"c{i}", "page_start": 1, "page_end": 1,
                              "text": f"contract row {i} relief valve", "rerank_score": 1.0} for i in range(limit)]}
        return {"hits": [{"document_id": d, "chunk_id": f"s-{d}", "page_start": 1, "page_end": 1,
                          "text": "relief valve testing clause", "rerank_score": 0.5} for d in sorted(allowed_document_ids)]}

    return search


def _run(readable=ALL):
    return chat_agentic.ChatInvestigation("k", "relief valve testing", readable=readable, selected=None, provider=App([]))


def test_w5_the_held_standards_join_a_search_that_contract_rows_filled(monkeypatch):
    calls: list = []
    monkeypatch.setattr("app.search.search", _crowding_search(calls))
    run = _run()
    hits = run._search("relief valve testing", run.readable)
    standards = {h["document_id"] for h in hits} - {"ctr"}
    assert standards and standards <= {"std", "blk"}  # held standards the person may read
    assert "secret" not in {h["document_id"] for h in hits}  # outside the grants: never searched
    assert all(c <= ALL for c in calls)  # every search inside the readable set (an intersection)
    assert len(calls) == 2 and "ctr" not in calls[1]
    assert len(hits) <= 8 + chat_agentic.STANDARD_HITS


def test_w5_narrowed_to_one_document_or_switched_off_it_is_one_search(monkeypatch):
    calls: list = []
    monkeypatch.setattr("app.search.search", _crowding_search(calls))
    run = _run()
    run._search("relief valve testing", frozenset({"ctr"}))  # the app narrowed the search to the contract: no standard in it
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(settings, "chat_standards_by_subject_enabled", False)
    run._search("relief valve testing", run.readable)
    assert len(calls) == 1


def test_w5_a_fault_listing_the_standards_leaves_the_one_search(monkeypatch):
    from app import technical_query_contracts as C

    calls: list = []
    monkeypatch.setattr("app.search.search", _crowding_search(calls))
    monkeypatch.setattr(C, "standard_ids", lambda allowed: (_ for _ in ()).throw(RuntimeError("x")))
    run = _run()
    assert len(run._search("relief valve testing", run.readable)) == 8 and len(calls) == 1


def test_no_new_regex_here_is_slow():
    """No new regex was added by this change; the routing words it now reaches still run fast on a long blank question."""
    q = " " * 50_000 + "x"
    t = time.perf_counter()
    chat_agentic.wants(q, 0)
    chat_agentic.library_question(q)
    assert time.perf_counter() - t < 1.0


# ------------------------------------------------------------------ R1: rule 1, no library text to the Claude API without a pick


@pytest.fixture
def either(monkeypatch):
    """An EITHER-route question; the Claude-first path declines; every document answer records the engine it was given."""
    from app import chat_claude_first, chat_model
    from app import intent as intent_mod

    models: list = []

    def route(message, **_kw):
        return {"kind": intent_mod.EITHER, "styles": [], "small_talk": None, "compliance": False, "command": None, "text": message}

    def answer(question, **kw):
        models.append(kw.get("model"))
        return {"question": question, "retrieval_mode": "hybrid", "reranked": False, "timings": {}, "candidates_considered": 1,
                "answer_type": "generated", "answer": "an answer [S1]", "reason": None, "passages": []}

    monkeypatch.setattr(chat.intent_mod, "route", route)
    monkeypatch.setattr(chat_claude_first, "answer", lambda *a, **k: None)
    monkeypatch.setattr(chat.answer_mod, "answer", answer)
    monkeypatch.setattr(chat_agentic, "library_question", lambda q: False)
    return models, chat_model


QUESTION = "what is the zq limit"


@pytest.mark.parametrize("spec_shaped", [True, False])  # the spec-shaped branch, and the EITHER fallback branch
@pytest.mark.parametrize("weak_on", [True, False])
def test_r1_api_lane_nothing_picked_writes_every_document_answer_on_the_local_model(either, spec_shaped, weak_on, monkeypatch):
    models, chat_model = either
    monkeypatch.setattr(chat.intent_mod, "is_spec_shaped", lambda q: spec_shaped)
    monkeypatch.setattr(settings, "chat_weak_match_answer_enabled", weak_on)
    monkeypatch.setattr(chat.chat_continuation, "app_lane", lambda model: False)  # the Claude API lane: no app bound
    chat.ask(chat.create_conversation()["id"], QUESTION, allowed_document_ids=ALL, model="claude")
    assert models and all(m == chat_model.LOCAL for m in models)


def test_r1_the_app_lane_and_picked_documents_are_unchanged(either, monkeypatch):
    models, chat_model = either
    monkeypatch.setattr(chat.intent_mod, "is_spec_shaped", lambda q: True)
    monkeypatch.setattr(chat.chat_continuation, "app_lane", lambda model: True)  # the connected Claude app bound to the turn
    chat.ask(chat.create_conversation()["id"], QUESTION, allowed_document_ids=ALL, model="claude")
    assert models and all(m == chat_model.CLAUDE for m in models)
    models.clear()
    monkeypatch.setattr(chat.chat_continuation, "app_lane", lambda model: False)
    chat.ask(chat.create_conversation()["id"], QUESTION, allowed_document_ids=ALL, document_ids=frozenset({"ctr"}), model="claude")
    assert models and all(m == chat_model.CLAUDE for m in models)  # picked: per-request consent for those files, as before


def test_r1_weak_match_label_survives_a_reload(monkeypatch):
    assert "weak_match" in chat._PAYLOAD_KEYS and "weak_match" in chat._LIFTED

# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A reply a person asks for takes minutes to an hour; the query may move meanwhile. The route's own reply wins cleanly, a decided query
is refused in words (409, never 500), and the background draft leaves a query alone while a person's request is writing. Invented values."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import db
from app import technical_queries as tq
from app import technical_query_auto as auto
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the autouse database fixture
from tests.test_u16_tq_ready import QUOTE, _run, query  # noqa: F401 - the ready-query fixture
from app import technical_query_jobs as J
from app.api import technical_queries as api

GOOD = "1. The contract requires the flange rating shall be class 300 [S1]."


def _answer(during):
    """A stand-in for the slow investigation: `during()` runs while it is 'thinking', then it returns a good, cited reply."""

    def slow(question, **kwargs):
        during()
        return {"answer_type": "generated", "answer": GOOD, "cited": [1], "model": "synthetic-local",
                "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}  # fmt: skip

    return slow


def _prepared(item, scope, monkeypatch) -> None:
    """The query's evidence prepared and its question found, with no draft written (the model 'finds nothing')."""
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {"answer_type": "insufficient_evidence", "answer": None})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    assert tq.get(item["id"], "u1", False, False)["drafts"] == []


def _system_draft(qid: str, scope) -> None:
    tq.add_draft(qid, "An older system reply.", [], [], None, scope.user_id, False, False, model="synthetic-system", question="old")


def test_a_model_draft_written_meanwhile_is_replaced_by_the_requested_reply(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    monkeypatch.setattr("app.answer.answer", _answer(lambda: _system_draft(item["id"], scope)))
    out = api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    got = tq.get(item["id"], "u1", False, False)
    assert got["status"] == "awaiting_review" and len(got["drafts"]) == 2 and got["drafts"][-1]["answer"].startswith("1. The contract")
    assert out is not None


def test_a_decided_query_is_refused_in_words_never_a_500(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)

    def approved_meanwhile():
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (item["id"],))

    monkeypatch.setattr("app.answer.answer", _answer(approved_meanwhile))
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert refused.value.status_code == 409 and "ask for it again" in str(refused.value.detail)
    assert tq.get(item["id"], "u1", False, False)["drafts"] == []  # nothing was overwritten


def test_an_engineers_own_reply_written_meanwhile_is_never_replaced(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)

    def typed_meanwhile():
        tq.add_draft(item["id"], "My own typed reply.", [], [], "u1", "u1", False, False)

    monkeypatch.setattr("app.answer.answer", _answer(typed_meanwhile))
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert refused.value.status_code == 409
    assert [d["answer"] for d in tq.get(item["id"], "u1", False, False)["drafts"]] == ["My own typed reply."]


def test_a_reply_with_an_engineers_decision_on_the_old_one_is_not_reopened(query):
    item, scope, _ = query
    _system_draft(item["id"], scope)
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) "
                     "SELECT 'dec1', ?, id, 'u1', 'request_changes', 'x', 'x' FROM query_drafts WHERE query_id=?", (item["id"], item["id"]))
    assert auto.reopen_for_new_draft(item["id"], "u1", False, False) is False


def test_the_background_draft_leaves_a_query_alone_while_a_person_is_writing(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    seen = {}

    def background_meanwhile():
        seen["note"] = auto.write_draft(item["id"], scope.readable_with_attachments, "u1", False, False)

    monkeypatch.setattr("app.answer.answer", _answer(background_meanwhile))
    with J.drafting_now(item["id"]):
        background_meanwhile()
    assert seen["note"] is None and tq.get(item["id"], "u1", False, False)["drafts"] == []
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert len(tq.get(item["id"], "u1", False, False)["drafts"]) == 1  # the background call during the request wrote no second draft

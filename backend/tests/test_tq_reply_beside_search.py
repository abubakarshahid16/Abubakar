"""The reply that opens the papers itself starts as soon as the question is known; the search for the page's sources goes on beside it (27 Dec 2026: the
writer waited 2.3 minutes for a search it does not read). Invented; no model, no network."""

from __future__ import annotations

import pytest

from app import technical_queries as tq
from app import technical_query_app_draft as line
from app import technical_query_direct, technical_query_items
from app import technical_query_jobs as J
from app.db import connect
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture

BODY = "Please confirm which seal plan is required for the invented pump P-0001."


@pytest.fixture
def asked(store, monkeypatch):  # noqa: F811
    happened = []

    def begun(query_id, caller):
        with connect() as conn:
            row = conn.execute("SELECT proposed_question, evidence_question, status FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        happened.append(("reply", "seal plan" in (row[0] or ""), row[1], row[2]))
        return True

    real = technical_query_items.search

    def search(*a, **k):
        happened.append(("search",))
        return real(*a, **k)

    monkeypatch.setattr(line, "after_preparation", begun)
    monkeypatch.setattr(technical_query_items, "search", search)
    monkeypatch.setattr(technical_query_direct, "enabled", lambda: True)

    def ask(subject=f"{PRE}CFC-00917 Pump", **more):
        happened.clear()
        item, _ = tq.import_message({"provider": "synthetic", "mailbox_id": "box", "provider_message_id": subject, "from_address": "sender@vendor.example",
                                     "subject": subject, "body": BODY}, "u1", False, True)  # fmt: skip
        job = J.enqueue(item["id"], set(), "u1", True, True, start_thread=False, **more)
        J.run_job(job, wait_for_review=False)
        with connect() as conn:
            return list(happened), dict(conn.execute("SELECT * FROM technical_queries WHERE id=?", (item["id"],)).fetchone()), J.latest(conn, item["id"])

    return ask


def test_the_reply_starts_with_the_question_and_the_search_follows(asked):
    happened, row, job = asked()
    assert happened == [("reply", True, None, "drafting"), ("search",)]  # once, with the question stored, before the search
    assert row["evidence_question"] == row["proposed_question"] and row["evidence_coverage"] and row["evidence_search_version"] and job["state"] == "done"


@pytest.mark.parametrize("case", ["another project's contractor", "nothing says who asks", "the way before", "a redraft"])
def test_the_others_wait_for_the_search_as_before(asked, monkeypatch, case):
    subject = {"another project's contractor": f"{PRE}IQ-00917 Pump", "nothing says who asks": "About the pump"}.get(case, f"{PRE}CFC-00917 Pump")
    if case == "the way before":
        monkeypatch.setattr(technical_query_direct, "enabled", lambda: False)
    happened, row, _job = asked(subject, **({"no_local_draft": True} if case == "a redraft" else {}))
    assert [h[0] for h in happened] == ["search", "reply"] and row["evidence_question"]


def test_a_search_that_fails_leaves_the_reply_going_and_says_so(asked, monkeypatch):
    monkeypatch.setattr(technical_query_items, "search", lambda *a, **k: 1 / 0)
    happened, row, job = asked()
    assert [h[0] for h in happened] == ["reply"] and "seal plan" in row["proposed_question"] and job["state"] == "failed"


def test_a_reply_that_exists_by_then_keeps_its_state(asked, monkeypatch):
    real = technical_query_items.search

    def search(*a, **k):
        with connect() as conn:
            conn.execute("UPDATE technical_queries SET status='awaiting_review', proposed_question='renewed meanwhile'")
        return real(*a, **k)

    monkeypatch.setattr(technical_query_items, "search", search)
    _happened, row, _job = asked()
    assert row["status"] == "awaiting_review" and row["proposed_question"] == "renewed meanwhile" and row["evidence_coverage"]


def test_no_second_search_while_the_first_one_runs(asked, monkeypatch):
    _happened, row, job = asked()
    calls = []
    monkeypatch.setattr(tq, "prepare_evidence", lambda *a, **k: calls.append(1))
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET evidence_library='older' WHERE id=?", (row["id"],))
    caller = {"allowed": [], "user_id": "u1", "is_admin": True, "unrestricted": True}
    J._set(job["id"], state="running")
    line._search_again(row["id"], caller)
    assert calls == []
    J._set(job["id"], state="done")
    line._search_again(row["id"], caller)
    assert calls == [1]


def _draft(query_id, question, model="claude-invented"):
    tq.add_draft(query_id, "Plan 53B is required.", [], [], "u1", "u1", False, True, model=model, question=question)


@pytest.mark.parametrize("model, now, again", [("claude-invented", "Is Plan 32 allowed?", True), ("claude-invented", None, False), (None, "Is Plan 32 allowed?", False)])
def test_a_question_corrected_meanwhile_gets_its_reply(asked, monkeypatch, model, now, again):
    _happened, row, _job = asked()
    line_up = []
    monkeypatch.setattr(line, "enqueue", lambda q, caller: line_up.append(caller))
    _draft(row["id"], row["proposed_question"], model)
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET edited_question=? WHERE id=?", (now, row["id"]))
    assert line.again_for_new_words(row["id"], {"user_id": "u1"}) is again and [c.get("reworded") for c in line_up] == [True] * again
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (row["id"],))
    assert not line.again_for_new_words(row["id"], {"user_id": "u1"})


def test_confirm_pressed_on_the_same_words_leaves_no_query_in_drafting(asked, monkeypatch):
    _happened, row, _job = asked()
    monkeypatch.setattr(line, "enqueue", lambda q, caller: pytest.fail("the reply answers these very words"))
    _draft(row["id"], row["proposed_question"])
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting', draft_note=NULL WHERE id=?", (row["id"],))
        conn.execute(f"UPDATE {J.TABLE} SET state='done' WHERE query_id=?", (row["id"],))
    with J.drafting_now(row["id"]):  # a person's press writes the next reply just now
        assert not line.again_for_new_words(row["id"], {"user_id": "u1"})
    with connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries WHERE id=?", (row["id"],)).fetchone()[0] == "drafting"
    assert not line.again_for_new_words(row["id"], {"user_id": "u1"})
    with connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries WHERE id=?", (row["id"],)).fetchone()[0] == "awaiting_review"

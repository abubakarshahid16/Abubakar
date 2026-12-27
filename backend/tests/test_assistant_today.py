"""The Dashboard's one press, "What should I decide today, and why?" (`assistant_today`). Invented queries; the Claude session is a stand-in.

  T1 one press asks once, through Chat with the presser's own rights; the answer stands with its time and the label;
  T2 a second press while it runs starts nothing;
  T3 only who may see every question sees or starts it;
  T4 a card whose question changed since goes, is counted, and takes the sentence over all with it;
  T5 no answer is said, and the older one is not passed off as new; a right taken away hides the answer.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import (
    access,
    assistant_today,
    chat_analyst,
    chat_continuation,
    claude_session,
    db,
)
from app.main import app
from tests.test_chat_analyst import (  # noqa: F401 - its fixture and stand-in
    SAID,
    ask,
    ready,
    storage,
)

REAL = chat_analyst.answer
SAID_TODAY = SAID | {"cards": [SAID["cards"][0], {"title": "Older revision", "text": "Two papers differ.", "tone": "info", "questions": ["TQ-9051"], "sources": []}]}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, ready):  # noqa: F811
    monkeypatch.setattr(assistant_today.TODAY, "running", None)
    monkeypatch.setattr(assistant_today.TODAY, "failed", None)
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, contextlib.ExitStack()))


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1")


def says(monkeypatch, said=None, **over):
    """The analyst with a stand-in session in place of Claude's."""
    monkeypatch.setattr(assistant_today.chat_model, "unavailable_words", lambda: None)
    monkeypatch.setattr(chat_analyst, "answer", lambda typed, **kw: ask(said or SAID_TODAY, answer=REAL, user_id=kw["user_id"], is_admin=kw["is_admin"], allowed=frozenset({"spec"}), **over))


def press(client):
    body = client.post("/api/assistant/today").json()
    if assistant_today.TODAY.running:
        assistant_today.TODAY.running.join(20)
    return body


def test_t1_claude_away_is_said_at_once(monkeypatch, client):
    says(monkeypatch)
    monkeypatch.setattr(assistant_today.chat_model, "unavailable_words", lambda: assistant_today.chat_model.APP_AWAY_WORDS)
    monkeypatch.setattr(assistant_today.chat, "ask", lambda *a, **k: 1 / 0)
    press(client)
    got = client.get("/api/assistant/today").json()
    assert got["state"] == "failed" and got["note"] == assistant_today.AWAY


def test_t1_one_press_one_answer(monkeypatch, client):
    says(monkeypatch)
    assert client.get("/api/assistant/today").json()["state"] == "none"
    assert press(client)["state"] in ("running", "ready")
    got = client.get("/api/assistant/today").json()
    assert got["state"] == "ready" and got["headline"] == SAID["headline"] and got["made_at"].endswith("+00:00") and got["dropped"] == 0
    assert [q["ref"] for q in got["cards"][0]["questions"]] == ["TQ-9052", "CFC-7"] and got["cards"][0]["proven"] and not got["cards"][1]["proven"]
    assert got["against"] == SAID["against"] and got["decide"]["what"] == SAID["decide"]["what"] and chat_analyst.LABEL in got["note"]


def test_t2_a_second_press_starts_nothing(monkeypatch, client):
    go, asked = threading.Event(), []
    monkeypatch.setattr(assistant_today, "_ask", lambda scope, about: (asked.append(1), go.wait(10)))
    assert client.post("/api/assistant/today").json()["state"] == "running" and client.post("/api/assistant/today").json()["state"] == "running"
    assert client.get("/api/assistant/today").json()["state"] == "running" and asked == [1]
    go.set()


def test_t3_not_for_a_person_who_sees_a_part():
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"spec"}))
    assert assistant_today.shown(scope) == {"allowed": False, "state": "none"}


def test_t3_the_press_is_refused_too(monkeypatch, client):
    monkeypatch.setattr(assistant_today, "allowed", lambda scope: False)
    assert client.post("/api/assistant/today").status_code == 403 and client.get("/api/assistant/today").json()["allowed"] is False


@pytest.mark.parametrize("change", ("UPDATE technical_queries SET status='approved' WHERE id='q02'", "UPDATE query_drafts SET version=version+5 WHERE query_id='q02'", "DELETE FROM technical_queries WHERE id='q02'"))
def test_t4_a_changed_question_takes_its_card_away(monkeypatch, client, change):
    says(monkeypatch)
    press(client)
    with db.connect() as conn:
        conn.execute(change)
    got = client.get("/api/assistant/today").json()
    if change.startswith("DELETE"):  # a question that is gone: the whole answer rests on it
        assert got["state"] == "none" and got["cards"] == []
        return
    assert [c["title"] for c in got["cards"]] == ["Older revision"] and got["dropped"] == 1
    assert got["headline"] is None and got["decide"] is None and assistant_today.CHANGED in got["note"]


@pytest.mark.parametrize("said", ({"headline": "TQ-9052 comes first.", "cards": []}, {"cards": [{"title": "Pipe", "text": "Look at TQ 9052.", "questions": [{"q": "TQ-9052", "words": "these are not its words"}]}]},
                                  {"cards": [], "against": "TQs 9051 and 9052 are still not approved."}))  # fmt: skip
@pytest.mark.parametrize("change", ("status='approved'", "due_at='2026-12-30'", "confirmed_question='Another one?'"))
def test_t4_a_question_named_in_any_sentence_counts(monkeypatch, client, said, change):
    says(monkeypatch, SAID | said | {"evidence": []})
    press(client)
    assert client.get("/api/assistant/today").json()["headline"]
    with db.connect() as conn:
        conn.execute(f"UPDATE technical_queries SET {change} WHERE id='q02'")
    got = client.get("/api/assistant/today").json()
    assert got["state"] == "ready" and not (got["headline"] or got["decide"] or got["against"] or got["limits"] or got["cards"]) and assistant_today.CHANGED in got["note"]


def test_t1_what_code_could_not_prove_stands_beside_it(monkeypatch, client):
    says(monkeypatch, SAID | {"headline": "4567 tonnes hang on 9 questions, TQ-9054 first."})
    press(client)
    note = client.get("/api/assistant/today").json()["note"]
    assert "Not proven, check before using: 4567, 9." in note and "answered by a KJO reply on record: TQ-9054." in note


def test_t5_no_answer_is_said(monkeypatch, client):
    says(monkeypatch)
    press(client)
    says(monkeypatch, ended=claude_session.USED_UP)
    press(client)
    got = client.get("/api/assistant/today").json()
    # the last good reading stays with its own time, and what went wrong is said beside it
    assert got["state"] == "ready" and got["cards"] and got["made_at"] and "allowance is used up" in got["trouble"]


def test_t5_a_paper_taken_away_hides_it(monkeypatch, client):
    says(monkeypatch)
    press(client)
    with db.connect() as conn:
        row = conn.execute("SELECT id, payload FROM messages WHERE role='assistant'").fetchone()
        conn.execute("UPDATE messages SET payload=? WHERE id=?", (json.dumps(json.loads(row["payload"]) | {"context_document_ids": ["gone"]}), row["id"]))
    assert client.get("/api/assistant/today").json()["state"] == "none"


def test_t5_a_fault_is_said_and_the_next_press_works(monkeypatch, client):
    monkeypatch.setattr(assistant_today.chat_model, "unavailable_words", lambda: None)
    monkeypatch.setattr(assistant_today.chat, "ask", lambda *a, **k: 1 / 0)
    press(client)
    time.sleep(0)
    got = client.get("/api/assistant/today").json()
    assert got["state"] == "failed" and got["note"] == assistant_today.NOT_GIVEN


def test_t4_a_question_behind_the_evidence_or_left_out_of_a_group_counts_too(monkeypatch, client):
    said = SAID | {"cards": [{"title": "Pipe", "text": "Read it.", "questions": ["CFC-7"], "sources": [2]}, {"title": "Coating", "text": "Read it.", "questions": [{"q": "TQ-9051", "words": "not its own words"}]}],
                   "evidence": [{"n": 2, "question": "TQ-9052", "quote": "status: Awaiting approval | came 2026-12-23 (days ago: 1)"}]}  # fmt: skip
    says(monkeypatch, said)
    press(client)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id='q02'")
    got = client.get("/api/assistant/today").json()
    assert [c["title"] for c in got["cards"]] == ["Coating"] and got["headline"] is None
    assert "1 contractor question has changed or come in since this reading." in got["note"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id='q01'")
    assert client.get("/api/assistant/today").json()["cards"] == []


def test_t4_an_approval_taken_back_is_not_said_to_stand(monkeypatch, client):
    says(monkeypatch, SAID | {"headline": "TQ-9054 is settled."})
    press(client)
    assert "on record: TQ-9054" in client.get("/api/assistant/today").json()["note"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='awaiting_review' WHERE id='q04'")
    assert "TQ-9054" not in client.get("/api/assistant/today").json()["note"]


@pytest.mark.parametrize("headline", ("NO-NUMBER-q02 waits.", "First:\nTQ-9052 waits.", "TQ-9051 and 9052 wait.", "TQs 9051, 9054, and 9052 wait.", "TQ-9051, 9054; 9052 wait", "TQ Nos. 9051/9052", "TQ\u20119051 (and 9052)"))
def test_t4_a_question_without_a_number_or_after_another_counts_too(monkeypatch, client, headline):
    with db.connect() as conn:
        if "NO-NUMBER" in headline:
            conn.execute("UPDATE technical_queries SET ref_key=NULL, ref_type=NULL, ref_number=NULL, title_short=NULL, subject='Invented letter' WHERE id='q02'")
    says(monkeypatch, SAID | {"headline": headline, "cards": [], "evidence": [], "counts": []})
    press(client)
    assert client.get("/api/assistant/today").json()["headline"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id='q02'")
    assert client.get("/api/assistant/today").json()["headline"] is None


def test_t4_a_question_the_answer_does_not_name_leaves_it_standing(monkeypatch, client):
    says(monkeypatch)
    press(client)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id='q03'")
    got = client.get("/api/assistant/today").json()
    assert got["headline"] and len(got["cards"]) == 2 and "1 contractor question has changed or come in since this reading." in got["note"]


@pytest.mark.parametrize("stored", ("with the card's own list", "an older reading"))
def test_t9_a_card_says_which_question_kjo_has_answered(monkeypatch, client, stored):
    """25 Dec 2026: a card told the owner to answer a question whose signed reply was on record."""
    from app import technical_query_records as R

    monkeypatch.setattr(chat_analyst, "_kept", lambda conn, r: (chat_analyst.KJO_REPLIED, "OUR DRAFT (KJO's own reply counts, not this)"))
    with db.connect() as conn:
        conn.execute("DELETE FROM query_decisions WHERE query_id='q06'")
        conn.execute("UPDATE technical_queries SET resolution_reason=? WHERE id='q06'", (R.HELD,))
    says(monkeypatch, SAID_TODAY | {"cards": [SAID["cards"][0] | {"text": "Answer it this week.", "questions": [{"q": "TQ-9056", "words": chat_analyst.KJO_REPLIED}]}, SAID_TODAY["cards"][1]]})
    if stored == "an older reading":
        real = chat_analyst.answer
        def older(*a, **k):
            got = real(*a, **k)
            for c in got["analysis"]["cards"]:
                del c["answered"]
            return got
        monkeypatch.setattr(chat_analyst, "answer", older)
    press(client)
    cards = client.get("/api/assistant/today").json()["cards"]
    assert [c["answered"] for c in cards] == [["TQ-9056"], []]


def test_t9_an_answered_question_the_card_does_not_show_is_not_named():
    card = {"title": "Letter of 6 March", "text": "Compare it with TQ-9051.", "tag": None, "questions": [{"ref": "TQ-9054/1d2c", "status": "Approved"}]}
    assert assistant_today._answered(card | {"answered": ["CFC-6", "TQ-6", "TQ-9051", "TQ-9054/1d2c"]}) == ["TQ-9051", "TQ-9054/1d2c"]
    assert assistant_today._answered(card | {"questions": [], "text": "Read our reply to TQ-9054/1d2c first.", "answered": ["TQ-9054/1d2c"]}) == ["TQ-9054/1d2c"]
    assert assistant_today._answered(card | {"answered": ["TQ-9051/9f00"]}) == []  # the second record of that number: the card means the first


def test_t10_the_two_short_lines_reach_the_screen_and_are_checked_like_the_text(monkeypatch, client):
    """A manager reads one line on what is at stake and one on what to do (owner, 25 Dec 2026); a reading without them has none."""
    card = SAID["cards"][0] | {"questions": [], "short": "It may cost us 7,777 dollars.", "do": "Compare our reply to TQ-9051 first."}
    says(monkeypatch, SAID_TODAY | {"cards": [card, SAID_TODAY["cards"][1]]})
    press(client)
    got = client.get("/api/assistant/today").json()
    assert [(c["short"], c["do"]) for c in got["cards"]] == [(card["short"], card["do"]), (None, None)]
    assert "7,777" in got["note"]  # no page prints it: said as not proven
    assert assistant_today._answered({"title": "A", "text": None, "do": card["do"], "questions": [], "answered": ["TQ-9051"]}) == ["TQ-9051"]


def test_t10_what_a_card_is_about_for_kjo_and_a_sum_only_when_proven(monkeypatch, client):
    """Loss, saving, delay or a right (owner, 25 Dec 2026: KJO's benefit); a sum that code did not find on a page is not named as one."""
    first = SAID["cards"][0] | {"side": "lose", "save": "Our reply to TQ-9051 may bring a credit.", "sum": "US$ 7,777"}
    says(monkeypatch, SAID_TODAY | {"cards": [first, SAID_TODAY["cards"][1] | {"side": "a side nobody asked for"}]})
    press(client)
    got = client.get("/api/assistant/today").json()
    assert [(c["side"], c["save"], c["sum"]) for c in got["cards"]] == [("lose", first["save"], None), (None, None, None)] and "7,777" in got["note"]
    assert got["cards"][0]["questions"][0]["about"]  # its subject, not only its number


@pytest.mark.parametrize(("said", "printed", "shown"), [
    ("US$ 500", "The sum is USD 500.00.", True), ("USD 1,500", "It pays 1500 US$ once.", True), ("$2.5 million", "at most US$ 2.5 million", True), ("EUR 5 mn", "EUR 5 millions", True), ("500 USD", "limited to 500 USD", True), ("US$ 500", "from day 5 US$ 500\n2. Next", True),
    ("US$ 5 million", "US$ 5", False), ("US$ 50", "US$ 500", False), ("SAR 500", "US$ 500", False), ("US$ 500", "within 500 days", False), ("AED 500", "AED 500", False), ("GBP 500", "JPY 500", False),
    ("USD 5", "USD 5 trillion", False), ("USD 5", "USD 5 MM", False), ("EUR 1,5 million", "EUR 15 million", False), ("USD 100 per day, capped at 10%", "USD 100", False), ("30 days", "30 days", False),
    ("USD 5", "USD 5 to 10 million", False), ("USD 5", "USD 5 to USD 10", False), ("10 USD", "5 to 10 USD", False), ("USD 5", "USD 5-million", False), ("USD 5", "USD 5 000 000", False), ("500 USD", "2 500 USD", False), ("a large amount", "a large amount", False), (None, "US$ 5", False),
])  # fmt: skip
def test_t10_a_sum_stands_only_as_a_found_quote_of_the_card_prints_it(said, printed, shown):
    """Another unit, currency or way of writing is no proof; nor is a quote of another card, or one that was not found."""
    card = {"proven": True, "sum": said, "sources": [1]}
    quote = {"n": 1, "found": True, "quote": printed}
    assert assistant_today._sum(card, {"evidence": [quote]}) == (said if shown else None)
    assert [assistant_today._sum(c, {"evidence": [q]}) for c, q in ((card | {"proven": False}, quote), (card, quote | {"found": False}), (card, quote | {"n": 2}))] == [None] * 3


def test_t10_the_money_question_asks_for_both_lines():
    from app import money_terms

    assert '"short"' in money_terms.QUESTION and '"do"' in money_terms.QUESTION

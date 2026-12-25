"""The assistant's opening (owner, 25 Dec 2026: "do you think it is static"): what is new since the last visit, the first step out of questions and
letters, questions that fit. Everything here is invented; the question rows are those of `test_chat_queries`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import access, assistant_opening, chat_queries, chat_quick, db, letters
from app.main import app
from tests.test_chat_queries import ask, mail, seed, storage  # noqa: F401 - the seeded store

ANYONE = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"mine"}), unrestricted=False)


def _letter(late: int = 0, kind: str = "technical", state: str = letters.OPEN, side: str = letters.IN, paper: str | None = None) -> dict:
    return {"side": side, "state": state, "days_late": late, "kind": kind, "reference": "INV-L-1", "document_id": paper, "due": None, "due_doubt": False, "subject": "Invented", "replies": []}


@pytest.fixture
def held(monkeypatch):
    rows: list = []
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": rows})
    return rows


def _open(page=None, since=None, scope=ANYONE):
    rows = chat_queries._rows("u1", False, frozenset())
    return assistant_opening.opening(rows, scope, page, since, chat_queries.brief(every=rows)["figures"])


def test_the_first_step_is_where_most_is_late_letters_included(held):
    late = next(f["count"] for f in chat_queries.brief(user_id="u1", readable=frozenset())["figures"] if f["key"] == "overdue")
    got = _open()
    assert got["first_ask"] == "What is overdue?" and "letter" not in str(got["also"]) + got["first_why"]
    held += [_letter(late=9, kind="contract"), *[_letter(late=2) for _ in range(late)], _letter(), _letter(late=4, state=letters.WRITTEN), _letter(late=99, state=letters.CONFIRM), _letter(side=letters.OUT)]
    got = _open()
    assert got["first"] == f"{late + 2} letters past their date still wait for an answer." and got["first_ask"] == "Which letters are late?" and got["first_late"]
    assert got["first_why"].startswith("More of these are late than anything else. The longest is 9 days late; 1 is about contract, money or claims; 1 has a reply that is written and not sent. Start there, and check first")
    assert got["also"][0]["ask"] == "What is overdue?" and got["also"][0]["late"]
    assert "Which letters are late?" not in got["asks"] and not {f["ask"] for f in chat_queries.brief(user_id="u1")["figures"]} & set(got["asks"])


def test_on_the_letters_page_the_letters_are_said_once(held):
    held += [_letter(late=9) for _ in range(20)]
    got = _open("letters")
    assert got["first_ask"] == "What is overdue?" and "letter" not in str(got["also"]) and got["asks"][0] == "Which letters are late?"


def test_with_nothing_late_it_says_so(held):
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at='2027-06-01'")
    rows = [r for r in chat_queries._rows("u1", False, frozenset()) if not chat_queries._has(chat_queries.OVERDUE, r) and r.line["days_left"] != 0]
    (step,) = assistant_opening.steps(rows, [], [])
    assert step["ask"] == "Which replies must an engineer check?" and step["why"].startswith("No contractor question is known to be past its date") and not step["late"]
    assert assistant_opening.steps([], [], []) == []


def test_what_is_new_since_the_last_visit(held, monkeypatch):
    now = datetime.now(UTC)
    since = (now - timedelta(minutes=40)).isoformat()
    old = (now - timedelta(days=30)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET created_at=?", (old,))
        conn.execute("UPDATE query_drafts SET created_at=?", (old,))
        for doc in ("mine", "hidden", "letter"):
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'x','ready',?)", (doc, doc, doc, now.isoformat()))
    assert _open(since=None)["changes"] is None and _open(since="no time")["changes"] is None
    assert _open(since=(now + timedelta(days=1)).isoformat())["changes"] is None
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET created_at=?", (old,))
    assert _open(since=since)["changes"] == ["1 paper added"]  # the hidden one is not counted
    with db.connect() as conn:
        seed(conn, "n1", "u1", "CFC", 7001, "received", "2026-12-24", None, None, "ELEC", False)
        seed(conn, "n2", "u1", "CFC", 7002, "received", "2026-12-24", None, None, "ELEC", False)
        conn.execute("UPDATE technical_queries SET created_at=? WHERE id IN ('n1','n2')", (now.isoformat(),))
    held.append(_letter(paper="letter"))
    both = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"mine", "letter"}), unrestricted=False)
    assert _open(since=since, scope=both)["changes"] == ["2 new CFCs", "1 new letter", "1 paper added"]
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET created_at=?", (old,))
        mail(conn, "q04", "2026-12-23")
        conn.execute("UPDATE query_messages SET created_at=? WHERE id='m-q04-2026-12-23'", (now.isoformat(),))
    assert _open(since=since, scope=both)["changes"] == ["2 new CFCs", "1 follow-up e-mail", "1 new letter", "1 paper added"]
    assert _open(since=now.isoformat(), scope=both)["changes"] == []


def test_past_its_date_since_then_counts_only_what_passed_in_between(held):
    today = chat_queries.inbox.today()
    noon = datetime(today.year, today.month, today.day, 9, tzinfo=UTC)
    held += [_letter(late=1), _letter(late=3), _letter(late=30)]
    assert assistant_opening.changes([], held, ANYONE, noon - timedelta(days=2), today) == ["1 more is past its date"]
    assert assistant_opening.changes([], held, ANYONE, noon - timedelta(days=3), today) == ["2 more are past their date"]
    assert assistant_opening.changes([], held, ANYONE, noon, today) == []


def test_every_question_it_offers_is_answered_without_the_ai_or_is_the_one_about_the_project(held):
    held += [_letter(late=9, kind="contract")]
    asks = {q for page in (None, "letters", "review", "documents", "standards", "ingestion") for q in _open(page)["asks"]}
    records_ = {"How many reviews are signed?", "How many documents do we have?", "How many contracts do we have?", "How many standards do we have?"}  # `chat_records`, tested there
    for q in asks - records_ - {assistant_opening.PROJECT}:
        assert ask(q) or chat_quick.answer(q, allowed=frozenset(), user_id="u1"), q


def test_the_open_paper_is_spoken_of_only_to_who_may_open_it():
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES ('mine','Invented pump.pdf','m',1,'x','ready',12,'2026-12-01')")
    here = assistant_opening.paper("mine", ANYONE)
    assert here["title"] == "Invented pump" and here["head"].startswith("It has 12 pages") and here["points"] == []
    assert assistant_opening.paper("mine", access.AccessScope("u2", frozenset())) is None and assistant_opening.paper("gone", access.unrestricted_scope()) is None
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/assistant/brief?page=documents&paper=mine").json()["here"]["title"] == "Invented pump"


def test_a_fault_in_it_leaves_the_figures_and_what_is_overdue(monkeypatch):
    monkeypatch.setattr(letters, "overview", lambda scope, today: 1 / 0)
    got = TestClient(app, base_url="http://127.0.0.1").get("/api/assistant/brief?since=2026-12-01T00:00:00Z").json()
    assert got["first_ask"] == "What is overdue?" and got["figures"] and got["changes"] is None and got["also"] == []

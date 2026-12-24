"""The side panel's answers from the records (owner, 24 Dec 2026): short first, the open query explained, what the questions tell the
business. Invented queries only; no model, no network.

  A1 "what needs my approval" names three to start with and why; the rest stay in the answer, behind one press;
  A2 every finding's number is worked out by hand here, and the question it offers lists the same queries;
  A3 a finding without enough behind it is not made, and an unknown figure is never 0;
  A4 a query or a paper the person may not open is neither counted nor named, and the open query gives only what its page gives.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import assistant_findings, chat_queries, db, technical_queries
from app.config import settings
from app.main import app
from tests.test_chat_queries import (  # noqa: F401 - the seeded queries are its fixture
    ask,
    seed,
    storage,
)


def got(user="u1", admin=False, readable=frozenset()):
    return {f["key"]: f for f in assistant_findings.findings(user_id=user, is_admin=admin, readable=readable)["findings"]}


def test_three_to_start_with_and_why():
    with db.connect() as conn:
        seed(conn, "w4", "u1", "TQ", 9060, "awaiting_review", "2026-12-14", None, None, "ELEC", True)
        seed(conn, "w5", "u1", "TQ", 9061, "awaiting_review", "2026-12-24", None, None, "ELEC", True)
    records = ask("what needs my approval today")["query_records"]
    assert records["start"] == 3 and [r["id"] for r in records["rows"]] == ["q03", "q07", "q02", "w4", "w5"]
    assert [r.get("why") for r in records["rows"]] == ["4 days overdue.", "1 day overdue.", "Due in 2 days.", None, None]
    assert "2 of them are overdue." in records["summary"]
    assert ask("which TQs are overdue")["query_records"]["start"] == 0


def test_no_start_when_three_or_fewer_wait():
    assert ask("what needs my approval today")["query_records"]["start"] == 0  # three in all: they are the list


def test_why_says_what_is_not_known():
    with db.connect() as conn:
        for n, day in enumerate(("2026-12-14", "2026-12-24", "2026-12-23", "2026-12-22")):
            seed(conn, f"n{n}", "u2", "CFC", 70 + n, "awaiting_review", day, None, None, "ELEC", True)
        conn.execute("UPDATE technical_queries SET status='received' WHERE id='q11'")
    rows = ask("what needs my approval", user="u2")["query_records"]["rows"]
    assert [r["why"] for r in rows[:3]] == ["No deadline is known. It has waited 10 days.", "No deadline is known. It has waited 2 days.", "No deadline is known. It has waited 1 day."]


def test_approved_but_not_sent():
    f = got()["unsent"]
    assert f["title"] == "2 replies approved, no sending recorded" and "3 days since its approval" in f["means"]  # q10 on 21 Dec, q04 on 22 Dec
    assert [q["id"] for q in f["queries"]] == ["q10", "q04"]
    assert {r["id"] for r in ask(f["ask"])["query_records"]["rows"]} == {"q04", "q10"}


def test_the_discipline_with_the_most_questions():
    assert "discipline" not in got()  # PIPING and CIVIL raised four each: no pattern
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code='PIPING' WHERE id='q03'")
    f = got()["discipline"]
    assert f["title"] == "PIPING raises the most questions: 5 of 10" and "discipline recorded" not in f["means"]


def test_too_few_with_a_known_discipline_make_no_pattern():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code=NULL WHERE id NOT IN ('q01','q02','q04','q03')")
    assert "discipline" not in got() and "source" not in got()


def paper(conn, doc="docA", title="Invented Schedule Q"):
    conn.execute("INSERT INTO documents(id,filename,size_bytes,sha256,stored_path,status,uploaded_at) VALUES (?,?,1,?,?,'indexed','2026-12-01T00:00:00Z')", (doc, f"{title}.pdf", doc, f"/x/{doc}"))


def cites(conn, query, *docs, page=7):
    conn.execute("UPDATE query_drafts SET citations_json=? WHERE query_id=?", (json.dumps([{"label": "S1", "document_id": d, "page": page} for d in docs]), query))


def test_the_paper_behind_the_most_questions():
    with db.connect() as conn:
        paper(conn)
        for query in ("q02", "q03", "q04", "q11"):  # q11 is another person's
            cites(conn, query, "docA", "docA")
    f = got(readable=frozenset({"docA"}))["source"]
    assert f["title"] == "One paper stands behind 3 questions: Invented Schedule Q" and "Page 7 is used most, by 3 of them" in f["means"]
    assert "source" not in got(readable=frozenset())  # a paper this person may not open is not mentioned
    assert "4 questions" in got(user=None, admin=True, readable=None)["source"]["title"]


def test_an_older_version_of_a_reply_is_not_counted():
    with db.connect() as conn:
        paper(conn)
        for query in ("q02", "q03", "q04"):
            cites(conn, query, "docA")
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES ('new','q02',2,'x','2026-12-24T00:00:00Z')")
    assert "source" not in got(readable=None)


def test_the_open_query_is_explained_from_its_record():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET proposed_question=? WHERE id='q03'", ("May the invented pipe be thinner? " * 30,))
    client = TestClient(app, base_url="http://127.0.0.1")
    one = client.get("/api/assistant/queries/q03").json()
    assert one["ref"].endswith("9053") and one["late"] and one["asks"].endswith(" ...") and one["asks_cut"] and one["reply"] == "secret reply words" and not one["reply_cut"]
    assert any("Nobody has confirmed the question" in m for m in one["missing"]) and one["missing"][-1] == "An engineer has not approved the reply."
    none = client.get("/api/assistant/queries/q09").json()
    assert none["reply"] is None and "No reply has been written yet." in none["missing"]
    assert client.get("/api/assistant/queries/nothing").status_code == 404
    sent = client.get("/api/assistant/queries/q05").json()
    assert not sent["late"] and sent["deadline"] is None and not any("approved" in m for m in sent["missing"])


def test_a_query_of_another_person_is_not_explained():
    item = technical_queries.get("q11", None, True, True)
    assert chat_queries.explain(item, user_id="u1", is_admin=False, readable=frozenset()) is None


def test_the_findings_have_their_route_and_no_cost(monkeypatch):
    client = TestClient(app, base_url="http://127.0.0.1")
    body = client.get("/api/assistant/findings").json()
    assert body["findings"] and "no cost figures" in body["boundary"]
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert client.get("/api/assistant/findings").json() == {"findings": [], "boundary": None}


@pytest.mark.parametrize("question", ("Which queries are approved but not sent?", "Queries per discipline"))
def test_the_questions_the_findings_offer_are_answered(question):
    assert ask(question) and "could not work out" not in ask(question)["answer"]

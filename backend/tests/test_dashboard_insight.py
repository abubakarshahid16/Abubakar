"""Who has the open questions and which clauses they name (owner, 24 Dec 2026, step 2 of the Dashboard). Invented numbers and names only."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import access, dashboard_brief, dashboard_insight, db
from app.main import app
from tests.test_dashboard_brief import _query, fixed_day  # noqa: F401 - `fixed_day` is the fixture
from tests.test_tq_inbox import _set, store  # noqa: F401 - `store` is the fixture

EVERYTHING = access.AccessScope(allowed_document_ids=frozenset(), unrestricted=True, capabilities=frozenset({"admin"}), user_id=None)


def _pages(q: str, text: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET attachment_context=?, updated_at=updated_at||'x' WHERE id=?", (json.dumps([{"filename": "form.pdf", "page": 1, "text": text}]), q))
        conn.commit()


def _code(q: str, code: str | None) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code=? WHERE id=?", (code, q))
        conn.commit()


def test_open_questions_stand_by_discipline_with_the_person_named_for_them():
    for n, code in ((1, "PRO"), (2, "PRO"), (3, None), (4, "ELE")):
        _code(_query(n, None), code)
    got = dashboard_insight.insight(EVERYTHING)["people"]
    assert [(r["discipline"], r["open"], r["name"], r["named"]) for r in got] == [("PRO", 2, None, 0), ("ELE", 1, None, 0), (None, 1, None, 0)]
    dashboard_insight.set_name("pro", "  A.   Example ", "u")
    got = dashboard_insight.insight(EVERYTHING)["people"]
    assert [(r["discipline"], r["name"], r["named"]) for r in got][0] == ("PRO", "A. Example", 2)
    dashboard_insight.set_name("PRO", " ", "u")
    assert dashboard_insight.insight(EVERYTHING)["people"][0]["name"] is None


def test_an_answered_question_is_not_open_work():
    _set(_query(1, None), status="resolved")
    _query(2, None)
    assert sum(r["open"] for r in dashboard_insight.insight(EVERYTHING)["people"]) == 1


def test_a_clause_counts_once_a_question_from_the_reference_lines_only():
    one, two, three = (_query(n, None) for n in (1, 2, 3))
    for q in (one, two):
        _pages(q, "REF.1 Schedule B clause 4.2 and Schedule B clause 4.2\n\nRaised in accordance with clause 9.9 of Schedule A.")
    _pages(three, "REF.1 clause 7.1 of a paper that is not named\nRef 2: Schedule C clause 1.1")
    got = dashboard_insight.insight(EVERYTHING)["clauses"]
    # one question alone is no cause, a clause of no named part cannot be placed, and the form's own procedure is not its subject
    assert [(r["clause"], {q["id"] for q in r["queries"]}) for r in got["rows"]] == [("Schedule B, clause 4.2", {one, two})]
    assert (got["naming"], got["of"]) == (3, 3)


def test_a_question_with_a_paper_the_reader_may_not_open_gives_no_clause():
    for q in (_query(1, None), _query(2, None)):
        _pages(q, "REF.1 Schedule B clause 4.2")
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM technical_queries")]
    assert len(dashboard_insight.clauses(db.connect(), rows, None)["rows"]) == 1
    assert dashboard_insight.clauses(db.connect(), rows, frozenset())["rows"] == []


def test_only_an_administrator_names_a_person_and_a_name_opens_nothing():
    client = TestClient(app)
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(allowed_document_ids=frozenset(), unrestricted=False, user_id="u")
    try:
        assert client.put("/api/dashboard/people", json={"discipline": "PRO", "name": "A. Example"}).status_code == 403
        assert client.get("/api/dashboard/insight").json()["may_name"] is False
        app.dependency_overrides[access.current_scope] = lambda: EVERYTHING
        assert client.put("/api/dashboard/people", json={"discipline": "PRO", "name": "A" * 90}).status_code == 422
        assert client.put("/api/dashboard/people", json={"discipline": None, "name": "A. Example"}).status_code == 200
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    with db.connect() as conn:
        assert dashboard_insight.names(conn) == {"": "A. Example"}
        assert conn.execute("SELECT COUNT(*) FROM technical_queries WHERE assignee_user_id IS NOT NULL").fetchone()[0] == 0


@pytest.mark.parametrize("recorded", ["2026-03-05", None])
def test_a_week_counts_a_reply_on_record_as_answered_on_its_day(monkeypatch, recorded):
    from app import technical_query_inbox as inbox

    q = _query(1, None)
    was = inbox.describe
    monkeypatch.setattr(inbox, "describe", lambda conn, rows, may=None: {
        k: {**v, "status": inbox.ON_RECORD, "on_record": {"state": "replied", "replied_on": recorded, "held": True, "source": "s"}} if k == q else v
        for k, v in was(conn, rows, may).items()})  # fmt: skip
    weeks = dashboard_brief.brief(EVERYTHING)["queries"]["weeks"]
    assert sum(w["answered"] for w in weeks) == (1 if recorded else 0)
    assert sum(w["approved"] for w in weeks) == 0

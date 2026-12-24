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
        _pages(q, "REF.1 Schedule B clause 4.2; Schedule B clause 4.2\n\nRaised in accordance with clause 9.9 of Schedule A.")
    _pages(three, "REF.1 clause 7.1 of a paper that is not named\nRef 2: Schedule C clause 1.1")
    got = dashboard_insight.insight(EVERYTHING)["clauses"]
    # one question alone is no cause, a clause of no named part cannot be placed, and the form's own procedure is not its subject
    assert [(r["clause"], {q["id"] for q in r["queries"]}) for r in got["rows"]] == [("Schedule B, clause 4.2", {one, two})]
    assert (got["naming"], got["of"]) == (3, 3)


B42 = "Schedule B, clause 4.2"


@pytest.mark.parametrize(("line", "said"), [
    # one part, nothing else in the entry
    ("REF.1 Schedule B clause 4.2", [B42]),
    ("| Ref 2: | Schedule B, Section 4.2 |", [B42]),
    ("Schedule \u201cB\u201d Rev. 07, Clause No. 4.2.", [B42]),
    ("Schedule B - Attachment V, Rev 6, Section 7.2", ["Schedule B, Attachment V, clause 7.2"]),
    ("Schedule C clause 1.1; Schedule B clause 4.2", ["Schedule C, clause 1.1", B42]),
    # anything else in the entry: whose clause it is would be a guess
    *((x, []) for x in (
        "Schedule B clause 4.2, Schedule C clause 1.1", "Schedule A and Schedule B clause 4.2", "Schedule B clause 4.2, Attachment V clause 1.1",
        "Schedule B clause 4.2 and Attachment V", "Attachment V, clause 4.2", "Schedule B clause 4.2, meeting minutes section 9.1",
        "Schedule B, clause 7.1 of the Agreement", "Schedule B, clause 7.1 (of the Agreement)", "Schedule B (see DS-100) clause 3.1", "clause 4.2 of Schedule B, Attachment V", "Section 7.2 of Schedule B,\nAttachment V", "Section 7.2 of Schedule B\nAttachment V, Rev 6",
        "Attachment V of\nSchedule B, Section 7.2", "Schedule B, Section 7.2,\n8.1 of Schedule C", "Section 7.2 of Schedule B; Attachment V", "SCHEDULE DELAY, CLAUSE 8.2", "SCHEDULE OF SECTION 4.2",
        "schedule of works, clause 4.2", "Clause 4.2, Schedule B, Clause 5.1, Schedule C", "Section 7.2 - Schedule B - Section 8.1 - Schedule C",
        "Attachment V of Schedule B, Rev 6, Section 7.2", "Attachment V, clause 4.2 of Schedule B", "Section 7.2 of Schedule B Scope of Work Attachment V",
        "clause 4.2 of Schedule B, Att. V", "Schedule B clause 4.2, 5.1 & 6.1 of Schedule C", "Schedule B clause 4.2 and clause 5.1, Schedule C",
        "Schedule B clause 4.2 and 3.5 m clearance", "Schedule B clause 4.2, 24.12.2026",
        "Schedule B (Attachment V), Section 7.2", "Section 7.2 of Schedule B (Attachment V)", "Schedule B (Scope of Work), Section 7.2", "Schedule B, Article 12, paragraph 2",
        "Schedule B, Section 7.2, 12.10.24", "Schedule B, clause 7.2, 1,000", "Schedule B, Section 7.2, 24", "Schedule B, clause 007")),
    ("Schedule B clause 4.2; Datasheet DS-100 section 3", [B42]),
    ("Schedule B; clause 7.1 of the Agreement", []),
])  # fmt: skip
def test_a_clause_is_never_given_to_a_part_its_line_does_not_write_beside_it(line, said):
    assert dashboard_insight.placed(line.split("\n")) == said


def test_a_closed_question_names_no_clause_and_a_changed_form_is_read_again():
    one, two = _query(1, None), _query(2, None)
    for q in (one, two):
        _pages(q, "REF.1 Schedule B clause 4.2")
    assert dashboard_insight.insight(EVERYTHING)["clauses"]["rows"]
    _pages(two, "REF.1 Schedule B clause 5.1")
    assert dashboard_insight.insight(EVERYTHING)["clauses"]["rows"] == []
    _pages(two, "REF.1 Schedule B clause 4.2")
    _set(two, status="resolved")
    assert dashboard_insight.insight(EVERYTHING)["clauses"]["rows"] == []


def test_a_question_with_a_paper_the_reader_may_not_open_gives_no_clause():
    for q in (_query(1, None), _query(2, None)):
        _pages(q, "REF.1 Schedule B clause 4.2")
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM technical_queries")]
    assert len(dashboard_insight.clauses(db.connect(), rows, None)["rows"]) == 1
    none = dashboard_insight.clauses(db.connect(), rows, frozenset())
    assert (none["rows"], none["of"], none["closed"]) == ([], 0, 2)


def test_only_an_administrator_names_a_person_and_a_name_opens_nothing():
    client = TestClient(app)
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(allowed_document_ids=frozenset(), unrestricted=False, user_id="u")
    try:
        assert client.put("/api/dashboard/people", json={"discipline": "PRO", "name": "A. Example"}).status_code == 403
        assert client.get("/api/dashboard/insight").json()["may_name"] is False
        app.dependency_overrides[access.current_scope] = lambda: EVERYTHING
        assert client.put("/api/dashboard/people", json={"discipline": "PRO", "name": "A" * 90}).status_code == 422
        assert client.put("/api/dashboard/people", json={"name": "A. Example"}).status_code == 422
        assert client.put("/api/dashboard/people", json={"discipline": None, "name": "A. Example"}).status_code == 200
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    with db.connect() as conn:
        assert dashboard_insight.names(conn) == {"": "A. Example"}
        assert conn.execute("SELECT COUNT(*) FROM technical_queries WHERE assignee_user_id IS NOT NULL").fetchone()[0] == 0


@pytest.mark.parametrize(("state", "day", "status", "answered"), [
    ("replied", "2026-03-05", None, 1), ("replied", "2026-03-05", "resolved", 1),  # closing it is what the app asks for: the week keeps its answer
    ("replied", None, None, 0), ("company_text", "2026-03-05", None, 0),  # text in the form, unsigned: nobody knows that it went out
])  # fmt: skip
def test_a_week_counts_a_reply_on_record_as_answered_on_its_day(monkeypatch, state, day, status, answered):
    from app import technical_query_records as records

    q = _query(1, None, status)
    with db.connect() as conn:  # the contractor wrote again after the reply: the week in which it was answered stays
        conn.execute("UPDATE query_messages SET received_at='2026-03-09T08:00:00Z' WHERE query_id=?", (q,))
        conn.commit()
    monkeypatch.setattr(records, "records", lambda: {"CFC-901": {"state": state, "replied_on": day, "held": True, "source": "s"}})
    weeks = dashboard_brief.brief(EVERYTHING)["queries"]["weeks"]
    assert (sum(w["answered"] for w in weeks), sum(w["approved"] for w in weeks), sum(w["received"] for w in weeks)) == (answered, 0, 1)


def test_a_question_from_a_loaded_paper_is_neither_come_nor_answered(monkeypatch):
    from app import technical_query_records as records

    q = _query(1, None)
    monkeypatch.setattr(dashboard_brief, "_from_library", lambda: {q})
    monkeypatch.setattr(records, "of", lambda row, last: {"state": "replied", "replied_on": "2026-03-05", "held": True, "source": "s"})
    weeks = dashboard_brief.brief(EVERYTHING)["queries"]["weeks"]
    assert sum(w["answered"] + w["received"] for w in weeks) == 0

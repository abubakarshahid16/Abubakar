"""Who has the open questions and which standards they name (owner, 24 Dec 2026, step 2 of the Dashboard). Invented numbers and names only."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import access, dashboard_brief, dashboard_insight, db
from app.main import app
from tests.test_dashboard_brief import _paper, _query, fixed_day  # noqa: F401 - `fixed_day` is the fixture
from tests.test_tq_inbox import _set, store  # noqa: F401 - `store` is the fixture

EVERYTHING = access.AccessScope(allowed_document_ids=frozenset(), unrestricted=True, capabilities=frozenset({"admin"}), user_id=None)


def _pages(q: str, text: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET attachment_context=?, updated_at=updated_at||'x' WHERE id=?", (json.dumps([{"filename": "form.pdf", "page": 1, "text": text}]), q))
        conn.commit()


def _standards(rows=None, may_open=None) -> dict:
    return dashboard_insight.insight(EVERYTHING)["standards"] if rows is None else dashboard_insight.standards(db.connect(), rows, may_open)


def test_a_person_is_named_for_a_kind_of_work_and_taken_away_again():
    dashboard_insight.set_name("CFC", "  A.   Example ", "u")
    dashboard_insight.set_name("submittal", "B. Example", "u")
    assert dashboard_insight.insight(EVERYTHING)["people"] == {"CFC": "A. Example", "submittal": "B. Example"}
    dashboard_insight.set_name("CFC", " ", "u")
    assert dashboard_insight.insight(EVERYTHING)["people"] == {"submittal": "B. Example"}


def test_who_may_name_somebody_chooses_from_the_people_with_an_account():
    with db.connect() as conn:
        for uid, name, active in (("u-1", "B. Example", 1), ("u-2", "", 1), ("u-3", "Gone Example", 0)):
            conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, is_active, created_at) VALUES (?,?,?,'x',?,'2026-01-01')",
                (uid, f"{uid}@company.example", name, active),
            )
        conn.commit()
    got = dashboard_insight.insight(EVERYTHING)["accounts"]
    assert "B. Example" in got and "u-2@company.example" in got and "Gone Example" not in got
    reader = access.AccessScope(allowed_document_ids=frozenset(), unrestricted=False, capabilities=frozenset(), user_id="u-1")
    assert dashboard_insight.insight(reader)["accounts"] == []


def test_a_standard_counts_once_a_question_however_it_is_spelt():
    one, two, three, four = (_query(n, None) for n in (1, 2, 3, 4))
    _pages(one, "The pump follows API 610 and API-610, 11th edition.")
    _pages(two, "Does API 610 govern, or ISO 13709?")
    _pages(three, "Please confirm the paint colour.")
    _set(four, status="resolved")
    _pages(four, "API 610")
    got = _standards()
    # one question alone is not shown, and an answered one is not open work
    assert [(r["standard"], {q["id"] for q in r["queries"]}) for r in got["rows"]] == [("API 610", {one, two})]
    assert (got["naming"], got["of"], got["closed"]) == (2, 3, 0)


@pytest.mark.parametrize(("thrice", "twice", "shown"), [(2, 7, 9), (2, 9, 2), (7, 3, 7)])
def test_the_list_is_never_cut_between_standards_named_equally_often(thrice, twice, shown):
    first, second = ([f"API {600 + n}" for n in range(thrice)], [f"ASTM A{100 + n}" for n in range(twice)])
    for n, named in ((1, first + second), (2, first + second), (3, first)):
        _pages(_query(n, None), ". ".join(named))
    assert len(_standards()["rows"]) == shown


def test_a_changed_form_is_read_again():
    one, two = _query(1, None), _query(2, None)
    for q in (one, two):
        _pages(q, "As API 610 says.")
    assert _standards()["rows"]
    _pages(two, "As API 682 says.")
    assert _standards()["rows"] == []


def test_companys_own_words_name_nothing_for_the_contractor(monkeypatch):
    from app import technical_query_company_words as words

    for q in (_query(1, None), _query(2, None)):
        _pages(q, "Is the seal right? COMPANY: follow API 682.")
    monkeypatch.setattr(words, "context", lambda pages, own: [{**p, "text": p["text"].split("COMPANY")[0]} for p in pages])
    assert (_standards()["rows"], _standards()["naming"]) == ([], 0)


def test_a_question_with_a_paper_the_reader_may_not_open_is_not_read():
    for q in (_query(1, None), _query(2, None)):
        _pages(q, "As API 610 says.")
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM technical_queries")]
    assert len(_standards(rows)["rows"]) == 1
    none = _standards(rows, frozenset())
    assert (none["rows"], none["of"], none["closed"]) == ([], 0, 2)


def _reads(may_open: frozenset[str]) -> dict:
    """What a signed-in person who may open `may_open` and is no administrator is told."""
    return dashboard_insight.insight(access.AccessScope(user_id="u", allowed_document_ids=may_open, capabilities=frozenset()))["standards"]


def test_a_person_is_told_only_of_their_own_questions_and_the_papers_they_may_open():
    mine, closed, theirs = (_query(n, None) for n in (1, 2, 3))
    for q in (mine, closed, theirs):
        _pages(q, "As API 610 says.")
    with db.connect() as conn:
        conn.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES ('u','u@example.com','U','x','2026-03-01')")
        conn.executemany("UPDATE technical_queries SET assignee_user_id='u' WHERE id=?", [(mine,), (closed,)])
        papers = {r["q"]: r["d"] for r in conn.execute("SELECT m.query_id AS q, a.document_id AS d FROM query_attachments a JOIN query_messages m ON m.id=a.message_id")}
        conn.commit()
    assert papers[mine] and papers[closed]
    got = _reads(frozenset({papers[mine]}))
    assert (got["naming"], got["of"], got["closed"], got["rows"]) == (1, 1, 1, [])
    both = _reads(frozenset({papers[mine], papers[closed]}))
    assert [{q["id"] for q in r["queries"]} for r in both["rows"]] == [{mine, closed}]
    assert both["rows"][0].get("held") is None  # a book they may not open is not called missing


def test_a_test_record_and_a_reply_on_record_are_not_open_questions(monkeypatch):
    from app import technical_query_records as records

    _pages(_query(1, None), "As API 610 says.")
    for n in (2, 3):
        _pages(_query(n, None), "As API 610 says.")
    assert _standards()["of"] == 3
    monkeypatch.setattr(records, "is_test", lambda row: records.key_of(f"{row['ref_type']}-{row['ref_number']}") == "CFC-902")
    assert _standards()["of"] == 2
    monkeypatch.setattr(records, "records", lambda: {"CFC-903": {"state": "replied", "replied_on": "2026-03-05", "held": True, "source": "s"}})
    assert _standards()["of"] == 1


def test_words_that_may_be_companys_are_not_read_and_a_question_without_a_form_is_said(monkeypatch):
    from app import technical_query_company_words as words

    for q in (_query(1, None), _query(2, None)):
        _pages(q, "As API 610 says.")
    _pages(_query(3, None), " ")
    got = _standards()
    assert (got["naming"], got["of"], got["unread"]) == (2, 2, 1)
    dashboard_insight._kept.clear()
    monkeypatch.setattr(words, "separate", lambda *a: None)  # nobody can tell whose words these are, and the answer box comes first
    monkeypatch.setattr(words, "before_the_boxes", lambda pages: [f"({words.NOT_GIVEN}.)" for _ in pages])
    assert (_standards()["of"], _standards()["unread"]) == (0, 3)
    dashboard_insight._kept.clear()
    monkeypatch.setattr(words, "for_the_app", lambda pages, own: ([{**p, "text": "The question."} for p in pages], {"form.pdf"}))
    assert _standards()["naming"] == 0


@pytest.mark.parametrize("role", ["COMPANY_STANDARD", None])
def test_a_standard_the_library_holds_is_never_called_missing_however_it_is_spelt(role):
    for q in (_query(1, None), _query(2, None)):
        _pages(q, "As API Std 610 and API 682 say.")
    assert {r["standard"]: r["held"] for r in _standards()["rows"]} == {"API Std 610": False, "API 682": False}
    _paper("book", role=role)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET document_number='API 610' WHERE document_id='book'")
        conn.commit()
    assert {r["standard"]: r["held"] for r in _standards()["rows"]} == {"API Std 610": True, "API 682": False}


def test_only_an_administrator_names_a_person_and_a_name_opens_nothing(monkeypatch):
    client = TestClient(app)
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(allowed_document_ids=frozenset(), unrestricted=False, user_id="u")
    try:
        assert client.put("/api/dashboard/people", json={"kind": "TQ", "name": "A. Example"}).status_code == 403
        assert client.get("/api/dashboard/insight").json()["may_name"] is False
        app.dependency_overrides[access.current_scope] = lambda: EVERYTHING
        assert client.put("/api/dashboard/people", json={"kind": "TQ", "name": "A" * 90}).status_code == 422
        assert client.put("/api/dashboard/people", json={"kind": "", "name": "A. Example"}).status_code == 422
        assert client.put("/api/dashboard/people", json={"kind": "TQ", "name": "A. Example"}).json()["people"] == {"TQ": "A. Example"}
        monkeypatch.setattr(dashboard_insight.technical_queries, "enabled", lambda: False)
        off = client.get("/api/dashboard/insight").json()  # the names stand without the questions
        assert (off["people"], off["standards"]) == ({"TQ": "A. Example"}, None)
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    with db.connect() as conn:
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

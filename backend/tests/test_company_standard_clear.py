"""A new standard with a clear number and edition comes into use by itself (`app/company_standard_clear.py`). Invented numbers only."""

import json

import pytest
from tests.test_620_company_standard_confirm import (  # noqa: F401 - the same small library
    _selectable,
    _standard,
    temp_storage,
)

from app import company_standard_clear as C
from app import company_standard_confirm as csc
from app import db, document_copies
from app.config import settings


@pytest.fixture(autouse=True)
def nothing_looked_at():
    C._LEFT.clear()


def _held(
    doc_id, number="ZZ-000001-002", revision="03", date=None, status="ready", words=True
):
    _standard(doc_id, uploader="u-eng")
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET document_number=?, revision=?, document_date=? WHERE document_id=?",
            (number, revision, date, doc_id),
        )
        conn.execute("UPDATE documents SET status=? WHERE id=?", (status, doc_id))
        if words:
            conn.execute(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash) VALUES (?, ?, 'x', 0, 1, 1, 'words', 1, 'h')",
                (f"k-{doc_id}", doc_id),
            )
    return doc_id


def test_a_clear_one_comes_into_use_once_and_the_log_says_who_and_why():
    _held("a")
    assert not _selectable("a")
    assert C.step() and _selectable("a") == {"a"}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT confirmed_by, confirmed_by_name FROM company_standard_confirmations"
        ).fetchone()
        events = conn.execute(
            "SELECT actor_username, resource_id, detail FROM audit_events WHERE action=?",
            (csc.CONFIRMED_ACTION,),
        ).fetchall()
    assert tuple(row) == (None, C.NAME)
    assert [(e[0], e[1], json.loads(e[2])) for e in events] == [
        (C.NAME, "a", {"number": "ZZ-000001-002", "edition": "03"})
    ]
    assert not C.step() and C.confirm_clear() == 0


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"number": None}, "its number is not known"),
        ({"number": "N/A"}, "its number is not known"),
        ({"revision": None}, "it shows no revision and no issue date"),
        ({"status": "ready_partial"}, "it is not read, or has no words to search"),
        ({"words": False}, "it is not read, or has no words to search"),
    ],
)
def test_an_unclear_one_waits_for_an_administrator(change, why):
    _held("a", **change)
    assert not C.step() and not _selectable("a")
    assert C.look()["a"]["why"] == why
    assert csc.confirm(
        "a", actor_user_id="u-admin", actor_username="admin"
    ) and _selectable("a") == {"a"}


def test_an_issue_date_is_an_edition():
    _held("a", revision=None, date="2024-05-06")
    assert C.step() and _selectable("a") == {"a"}


def test_two_files_of_one_number_stay_as_they_are_until_one_is_the_copy_of_the_other(
    monkeypatch,
):
    _held("new")
    _held("old", number="zz 000001 002", revision="02")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO company_standard_confirmations (document_id, confirmed_at) VALUES ('old', 'x')"
        )
    assert not C.step() and _selectable("new", "old") == {"old"}
    assert C.look()["new"]["why"] == "another file carries the same number"
    monkeypatch.setattr(document_copies, "aside", lambda conn: {"old": "new"})
    assert C.confirm_clear() == 1


def test_a_look_is_made_only_when_something_new_is_held(monkeypatch):
    _held("a", number=None)
    looks = []
    real = C.look
    monkeypatch.setattr(C, "look", lambda conn=None: looks.append(1) or real(conn))
    assert not C.step() and not C.step() and len(looks) == 1
    _held("b")
    assert C.step() and len(looks) == 2 and _selectable("a", "b") == {"b"}


def test_the_way_back_and_a_failed_look_leave_them_held(monkeypatch):
    _held("a")
    monkeypatch.setattr(settings, "company_standard_clear_by_itself", False)
    assert not C.step() and not _selectable("a")
    monkeypatch.setattr(settings, "company_standard_clear_by_itself", True)
    monkeypatch.setattr(C, "look", lambda conn=None: 1 / 0)
    assert not C.step() and not _selectable("a")

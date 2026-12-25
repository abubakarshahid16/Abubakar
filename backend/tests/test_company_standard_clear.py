"""A new standard with a clear number and edition comes into use by itself (`app/company_standard_clear.py`). Invented numbers only."""

import json
from datetime import UTC, datetime

import pytest

from app import company_standard_clear as C
from app import company_standard_confirm as csc
from app import (
    applicability,
    db,
    document_copies,
    document_register_shown,
    standards_lane,
)
from app.aim_review import kept_out_books
from app.config import settings
from tests.test_620_company_standard_confirm import (  # noqa: F401 - the same small library
    _selectable,
    _standard,
    temp_storage,
)


@pytest.fixture(autouse=True)
def nothing_looked_at():
    C._STATE.update(left=None, next=0.0)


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


def test_a_date_only_the_publishers_list_gives_is_no_edition_but_its_number_counts(
    monkeypatch,
):
    _held("a", number=None, revision=None)
    given = {
        "number": (
            "ZZ-000001-002",
            "publisher's list of 1 Jan 2030 (shown only, not stored)",
        ),
        "date": ("2029-12-31", "publisher's list of 1 Jan 2030"),
    }
    monkeypatch.setattr(
        document_register_shown, "for_documents", lambda *a, **k: {"a": given}
    )
    assert C.look()["a"] == {
        "clear": False,
        "why": "it shows no revision and no issue date",
        "number": "ZZ-000001-002",
        "edition": None,
    }
    given["date"] = ("2029-12-31", "printed on page 1")
    assert C.look()["a"]["clear"]


def test_a_paper_that_becomes_clear_later_is_looked_at_again_after_a_while():
    _held("a", words=False)
    assert not C.step()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash) VALUES ('k', 'a', 'x', 0, 1, 1, 'words', 1, 'h')"
        )
    assert not C.step()
    C._STATE["next"] = 0.0
    assert C.step() and _selectable("a") == {"a"}


def test_a_failed_look_is_not_repeated_at_once(monkeypatch):
    _held("a")
    looks = []
    monkeypatch.setattr(C, "look", lambda conn=None: looks.append(1) or 1 / 0)
    assert not any(C.step() for _ in range(5)) and len(looks) == 1


def test_a_standard_of_today_waits_for_its_other_edition():
    _held("a")
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET uploaded_at=? WHERE id='a'",
            (datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),),
        )
    assert not C.step() and C.look()["a"]["why"] == "it came in less than a day ago"


def test_a_replaced_file_is_no_second_file():
    _held("new")
    _held("old", revision="02")
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET superseded_by='new' WHERE document_id='old'"
        )
    assert C.step() and _selectable("new", "old") == {"new"}


def test_its_text_does_not_leave_the_mac_by_the_app_s_own_confirmation():
    _held("a")
    assert C.step()
    with db.connect() as conn:
        assert standards_lane._held_for_confirmation(conn, "a")
    assert csc.confirm("a", actor_user_id="u-admin", actor_username="admin")
    assert not csc.confirm("a", actor_user_id="u-admin", actor_username="admin")
    with db.connect() as conn:
        assert not standards_lane._held_for_confirmation(conn, "a")


def test_a_paper_is_answered_with_the_sheet_and_the_code_it_names():
    """25 Dec 2026: 152 of 181 cited numbers opened another sheet or another code of the same first letters and digits."""
    from app.aim_review import library as L

    files = [
        "SZ-7922-1.pdf",
        "SZ-7922-3.PDF",
        "ZN09SA0S01.PDF",
        "ZN09SD0S01.PDF",
        "SZ-8213-1A.pdf",
        "SZ-7919-2.pdf",
        "SZ-7919.PDF",
        "XY-ENG-210-01.pdf",
        "QX-6400-00-00.pdf",
        "QX-6400-11-01 Training.pdf",
        "QX-6400-11-02 Reporting.pdf",
    ]
    with db.connect() as conn:
        for i, name in enumerate(["paper.pdf", *files]):
            conn.execute(
                "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES (?,?,?,1,'x','ready',1,?)",
                (f"d{i}", name, f"s{i}", "2026-10-19T09:00:00Z"),
            )
            conn.execute(
                "INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?, 'test', ?)",
                (f"d{i}", "CONTRACTOR_SUBMITTAL" if i == 0 else "COMPANY_STANDARD"),
            )
        lib = L.library(conn)

        def cited(words):
            paper = f"p-{words}"  # a paper of its own: what a paper says is remembered
            conn.execute(
                "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES (?,?,?,1,'x','ready',1,'2026-10-19')",
                (paper, f"{paper}.pdf", paper),
            )
            conn.execute(
                "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, 1, 0)",
                (paper, f"in accordance with {words} and the drawings."),
            )
            conn.commit()
            return [
                (found and found["filename"])
                for found, _name in L.cited_rule_books(conn, paper, lib)
            ]

        assert cited("SZ-7922-3") == ["SZ-7922-3.PDF"]
        assert cited("SZ-7922-9") in ([], [None])
        assert cited("QX-6400-11-02") == ["QX-6400-11-02 Reporting.pdf"]
        assert cited("QX-6400-11-03") in ([], [None])
        assert cited("ZN09SD0S01") == ["ZN09SD0S01.PDF"]
        assert cited("SZ-8213-1A") == ["SZ-8213-1A.pdf"]
        assert cited("SZ-7922") == ["SZ-7922-1.pdf"]
        assert cited("SZ-7919") == ["SZ-7919.PDF"]
        assert cited("SZ-7919-2") == ["SZ-7919-2.pdf"]
        assert cited("SZ-7919-9") in ([], [None])
        assert cited("XY-ENG-210-02") == ["XY-ENG-210-01.pdf"]  # a revision, as before


def test_two_files_a_review_reads_as_one_number_wait_for_a_person():
    _held("a", number="ZZ-000001-002")
    _held("b", number="ZZ-000001-003")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET filename='ZQ-1200 old.pdf' WHERE id='a'")
        conn.execute("UPDATE documents SET filename='ZQ-1200 new.pdf' WHERE id='b'")
    assert (
        not C.step() and C.look()["a"]["why"] == "another file carries the same number"
    )


def test_a_number_with_a_grade_is_still_read():
    from app import standard_ids

    assert standard_ids.parse("ASTM A193B7M") is not None
    assert standard_ids.parse("DIN 2632C22N") is not None


def test_a_best_practice_is_guidance_nobody_confirms_and_no_review_judges_by():
    _held("practice", number="SABP-X-901")
    _held("other number", number="X-902")
    _held("rule", number="SAEX-X-901")
    _standard("by admin", uploader="u-admin", role="admin")
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET filename='SABP-X-902.pdf' WHERE id='other number'"
        )
        conn.execute(
            "UPDATE document_classification SET document_number='SABP-X-903' WHERE document_id='by admin'"
        )
    assert C.confirm_clear() == 1
    everything = frozenset({"practice", "other number", "rule", "by admin"})
    assert (
        csc.list_held() == csc.held_readable(everything) == []
    )  # nobody is asked, no review says it left one out
    csc.confirm("practice", actor_user_id="u-admin", actor_username="admin")
    assert _selectable(*everything) == {
        "rule"
    }  # not by an administrator's upload, and not by a confirmation
    out = kept_out_books.kept_out(db.connect())
    assert out == dict.fromkeys(everything - {"rule"}, kept_out_books.GUIDANCE)
    assert applicability.rule_names(["SABP-X-901", "SAEX-X-950"]) == ["SAEX-X-950"]  # what the counts are made of
    assert applicability.missing_references([], ["SABP-X-901", "SAEX-X-950"]) == [
        "SAEX-X-950"
    ]

"""WHOSE COMPANY STANDARD A HELD BOOK IS (`aim_review.book_owner`; 7 Dec 2026): another owner's company standard is said to the AI and on
the CRS basis line as reference practice, not governing; nothing is removed, relabelled or reworded by code. Invented owners and books."""

from __future__ import annotations

import json

import pytest

from app import aim_review_client_crs as CRS
from app import aim_review_store, evidence_authority
from app.aim_review import book_owner as BO
from app.aim_review import checklist as CL
from app.aim_review import library as L
from app.config import settings
from tests.test_aim_method_candidates import OWN, _company_book
from tests.test_aim_method_helpers import BOOK_A, PAPER, _doc, _hex, open_aim_db

MINE, THEIRS = (
    "doc_aimcompany1",
    "doc_aimtheirs01",
)  # the paper's own owner's book (family ZQ), another owner's book (family XW)
IDENT = {
    "kind": "datasheet",
    "equipment_type": None,
    "cited": [
        {"name": "ZQ-ENG-900 Part 2", "page": 1},
        {"name": "ISO 99101", "page": 1},
    ],
}


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _their_book(conn):
    with conn:
        _doc(
            conn,
            THEIRS,
            "XW-MECH-077.pdf",
            OWN,
            {3: "Section heading\n2.1 The item shall be marked.\n"},
        )
        conn.execute(
            "INSERT INTO standard_requirements (id, standard_document_id, clause, page, requirement_text, source_text, created_at,"
            " updated_at) VALUES ('req_xw', ?, '2.1', 3, 'The item shall be marked.', 'The item shall be marked.', 'x', 'x')",
            (THEIRS,),
        )
        conn.execute(
            "INSERT INTO rule_label (source, rule_ref, paper_kind, state, a_model, a_prompt, a_answer_sha256, b_model, b_prompt,"
            " b_answer_sha256, reading_json, quote_page, quote_sha256, labelled_at) VALUES ('requirement', 'req_xw', 'datasheet',"
            " 'ai_approved', 'm-a', 'p', ?, 'm-b', 'p', ?, ?, 3, ?, 'x')",
            (_hex("a"), _hex("b"), json.dumps({"subject": "marking"}), _hex("q")),
        )


def _by_id(conn):
    return {e["id"]: e for e in L.library(conn, exclude=frozenset({PAPER}))}


def test_family_reads_a_company_number_and_never_a_public_body():
    assert (
        BO.family_of("XW-MECH-077") == "XW"
        and BO.family_of("zq-eng-900 Part 2") == "ZQ"
    )
    for name in (
        "API RP 520",
        "ASME B31.3",
        "ISO-15156",
        "ASTM A216 WCB",
        "Pressure vessel",
        "WCB",
        "",
        None,
    ):
        assert BO.family_of(name) is None


def test_owner_families_come_from_the_standards_the_paper_cites(aim_db):
    assert BO.owner_families(BO.cited_names(IDENT)) == {"ZQ"}
    assert (
        BO.owner_families(["10-20-3004"]) == frozenset()
    )  # a project document is no standard
    assert BO.owner_families([]) == frozenset()


def test_another_owners_book_is_marked_the_papers_own_and_public_books_never(aim_db):
    _company_book(aim_db, OWN)  # family ZQ: the paper's own owner
    _their_book(aim_db)  # family XW
    ids = [
        MINE,
        THEIRS,
        BOOK_A,
    ]  # BOOK_A: a public ISO book held as a company standard by role
    assert BO.other_owner_ids(_by_id(aim_db), ids, IDENT) == {THEIRS}
    # PLANTED FAULTS, each must leave the book unmarked
    assert (
        BO.other_owner_ids(_by_id(aim_db), ids, IDENT, cited_ids={THEIRS})
        == frozenset()
    )  # the paper cites it
    assert (
        BO.other_owner_ids(_by_id(aim_db), ids, {"cited": [{"name": "ISO 99101"}]})
        == frozenset()
    )  # no owner family known
    assert BO.other_owner_ids(_by_id(aim_db), ids, {}) == frozenset()
    joint = {
        "cited": [*IDENT["cited"], {"name": "XW-MECH-012"}]
    }  # the paper names both families: both are its owner's
    assert BO.other_owner_ids(_by_id(aim_db), ids, joint) == frozenset()


class _State:
    paper_id, books, reference_ids, identity, cited = (
        PAPER,
        {MINE, THEIRS},
        set(),
        IDENT,
        frozenset(),
    )


def test_the_run_state_gives_its_other_owner_books(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    assert BO.of_run(aim_db, _State()) == [THEIRS]


def test_switch_off_marks_nothing(aim_db, monkeypatch):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert BO.other_owner_ids(_by_id(aim_db), [MINE, THEIRS], IDENT) == frozenset()
    assert BO.of_run(aim_db, _State()) == []


def test_the_catalog_and_the_books_line_say_it_and_off_they_do_not(aim_db, monkeypatch):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    listed = frozenset({MINE, THEIRS})

    def got():
        return CL._catalog(
            aim_db, PAPER, IDENT, listed, {"listed": {}}, lambda b: None
        )[0]

    cat = {c["book"]: c for c in got()}
    assert cat[THEIRS].get("other_owner") and not cat[MINE].get("other_owner")
    sel = {"books": [{**c, "identifier": c["identifier"]} for c in cat.values()]}
    line = CL._books_line(sel)
    assert (
        BO.REFERENCE_WORDS in line
        and BO.BOOKS_NOTE in line
        and line.count(BO.REFERENCE_WORDS) == 2
    )  # one book + the note
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert not any(c.get("other_owner") for c in got())
    plain = CL._books_line({"books": [{"alias": "B01", "identifier": "XW-MECH-077"}]})
    assert plain == "B01 = XW-MECH-077"  # as main, byte for byte


def test_the_choice_prompt_carries_the_note_only_when_a_book_is_marked(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    seen = []

    class Model:
        def ask(self, **kw):
            seen.append(kw["prompt"])
            return {"books": []}

    CL.s2_select(
        Model(), aim_db, PAPER, IDENT, frozenset({MINE, THEIRS}), lambda b: None, "lead"
    )
    assert BO.CATALOG_NOTE in seen[0] and '"other_owner"' in seen[0]
    seen.clear()
    CL.s2_select(
        Model(), aim_db, PAPER, IDENT, frozenset({MINE}), lambda b: None, "lead"
    )
    assert BO.CATALOG_NOTE not in seen[0]


def test_the_basis_line_says_reference_practice_and_nothing_else_changes():
    base = {"standard": "XW-MECH-077", "clause": "2.1", "source": "held standard"}
    assert (
        CRS.basis_line([base])
        == "Basis: XW-MECH-077 cl. 2.1 (contract applicability to be confirmed)"
    )
    assert (
        CRS.basis_line([{**base, "other_owner": True}])
        == f"Basis: XW-MECH-077 cl. 2.1 ({BO.BASIS_WORDS})"
    )
    contract = {
        **base,
        "other_owner": True,
        "source": "contract requirement",
    }  # a contract clause stays the contract's basis
    assert "project contract or specification" in CRS.basis_line([contract])
    assert (
        CRS.basis_line([{"standard": "", "source": "held standard"}])
        == CRS.PRACTICE_BASIS
    )


def test_the_run_record_carries_the_mark_and_points_read_it(aim_db):
    assert aim_review_store._books_with_why({"books": ["a", "b"], "book_why": {}}) == [
        "a",
        "b",
    ]  # nothing to say: as before
    kept = aim_review_store._books_with_why(
        {"books": ["a", "b"], "book_why": {"a": "x"}, "other_owner_books": ["b"]}
    )
    assert kept == [
        {"id": "a", "why": "x"},
        {"id": "b", "why": "", "other_owner": True},
    ]
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-1", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-1'", (json.dumps(kept),)
    )
    pts = [{"book_document_id": "a"}, {"book_document_id": "b"}, {}]
    BO.mark_points(aim_db, pts, "run-1")
    assert [bool(p.get("other_owner")) for p in pts] == [False, True, False]
    old = [
        {"book_document_id": "b"}
    ]  # a run stored before this record, or no run: nothing marked
    BO.mark_points(aim_db, old, "run-unknown")
    assert not old[0].get("other_owner")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-1'",
        (json.dumps(["a", "b"]),),
    )
    BO.mark_points(aim_db, old, "run-1")
    assert not old[0].get("other_owner")


def test_a_points_book_is_marked_from_the_runs_own_record(aim_db):
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-2", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-2'",
        (json.dumps([{"id": "b", "why": "", "other_owner": True}]),),
    )
    pts = [{"book_document_id": "b", "comment": "x"}]
    evidence_authority.label_points(aim_db, pts, PAPER)
    BO.mark_points(aim_db, pts, "run-2")
    assert pts[0]["other_owner"] is True


def test_the_plan_marks_a_listed_book_by_the_last_reviews_identity(aim_db):
    from app.aim_review import book_owner

    _company_book(aim_db, OWN)
    _their_book(aim_db)
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-3", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET status = 'done', identity_json = ? WHERE run_id = 'run-3'",
        (json.dumps(IDENT),),
    )
    books = [{"id": MINE, "why": "x"}, {"id": THEIRS, "why": "y"}]
    got = book_owner.mark_plan(aim_db, PAPER, books, _by_id(aim_db))
    assert got == [
        {"id": MINE, "why": "x"},
        {"id": THEIRS, "why": "y", "other_owner": True},
    ]
    assert (
        book_owner.mark_plan(aim_db, "doc_none", books, _by_id(aim_db)) == books
    )  # a first review: nothing marked


def test_plan_words_are_the_same_words():
    from app import review_leaving

    assert review_leaving.BASIS_WORDS_PLAN == BO.REFERENCE_WORDS

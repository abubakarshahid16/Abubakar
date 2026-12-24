"""A general review never chooses a company standard that waits for an administrator's confirmation, nor a replaced document, and says so:
"in the library, waiting for confirmation", never "not held" (owner's rule for standards loaded by a non-administrator, #620; until
24 Dec 2026 only the submittal check kept to it). Invented names and texts only."""

from __future__ import annotations

import json

import pytest

from app import access, aim_review, aim_review_to_confirm
from app import company_standard_confirm as csc
from app.aim_review import book_names as BN
from app.aim_review import cited_papers
from app.aim_review import engine as E
from app.aim_review import library as L
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    _doc,
    open_aim_db,
)

NEW, OLD = "doc_aimhold_new", "doc_aimhold_old"
NAME = "ZQEP-1142"


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _book(conn, doc_id: str, filename: str, *, held: bool) -> None:
    """A company standard the paper cites; `held`: a non-administrator uploaded it and nobody confirmed it."""
    with conn:
        _doc(conn, doc_id, filename, "COMPANY_STANDARD", {1: "Invented company procedure\n1.1 Invented rule text.\n"})
        conn.execute("UPDATE document_classification SET document_number = ? WHERE document_id = ?", (NAME, doc_id))
        if held:
            conn.execute("INSERT OR IGNORE INTO roles (id, name, description, created_at) VALUES ('r-t', 'Team T', 't', '2026-01-01')")
            conn.execute("INSERT OR IGNORE INTO users (id, email, display_name, password_hash, is_active, created_at)"
                         " VALUES ('u-t', 't@example.invalid', 't', 'x', 1, '2026-01-01')")
            conn.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at, granted_by)"
                         " VALUES (?, 'r-t', 'read', '2026-12-24T09:00:00Z', 'u-t')", (doc_id,))


def _cite(conn) -> None:
    with conn:
        conn.execute("UPDATE pages SET text = text || ? WHERE document_id = ? AND page_no = 1", (f"The work follows {NAME}.\n", PAPER))


def _confirm(conn, doc_id: str) -> None:
    with conn:
        conn.execute("INSERT INTO company_standard_confirmations (document_id, confirmed_by, confirmed_at) VALUES (?, 'u-t', '2026-12-24')", (doc_id,))


def _run(conn, *books: str):
    return aim_review.run(conn, run_id="run_hold", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B, *books}),
                          store=MemoryStore(), max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item"))


def _plan(conn, *books: str):
    return L.candidates(conn, PAPER, frozenset({PAPER, BOOK_A, BOOK_B, *books}), store=MemoryStore())


def test_a_standard_waiting_for_confirmation_is_not_chosen_and_the_plan_says_why(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    assert csc.held_ids(frozenset({NEW})) == {NEW}
    assert NEW not in {e["id"] for e in L.library(aim_db)}
    plan = _plan(aim_db, NEW)
    assert NEW not in {b["id"] for b in plan.books}
    assert {n["name"]: n["why"] for n in plan.not_held}[NAME] == f"cited by the paper; {L.WAITING}"
    hidden = _plan(aim_db)  # a reader who may not open it
    assert {n["name"]: n["why"] for n in hidden.not_held}[NAME] == f"cited by the paper; {L.NOT_AVAILABLE}"
    _confirm(aim_db, NEW)
    plan = _plan(aim_db, NEW)
    assert NEW in {b["id"] for b in plan.books} and NAME not in {n["name"] for n in plan.not_held}


def test_the_run_says_waiting_and_never_not_held_even_from_an_older_plan(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    r = _run(aim_db, NEW)  # the book was on a plan made before
    assert r.status == "done", r.stop_reason
    # what is stored names no held book to a reader who may not open it (rule 5)
    assert {n["name"]: n["why"] for n in r.not_held}[NAME] == f"cited by the paper; {L.NOT_AVAILABLE}"
    stored = {"not_held_json": json.dumps(r.not_held)}
    for readable, words in (({PAPER, NEW}, L.WAITING), ({PAPER}, L.NOT_AVAILABLE)):
        viewer = access.AccessScope(user_id=None, allowed_document_ids=frozenset(readable))
        shown = {n["name"]: n for n in aim_review_to_confirm.not_held_of(stored, None, viewer)}
        assert shown[NAME] == {"name": NAME, "why": f"cited by the paper; {words}"}
    (said,) = BN.cited_points([n for n in r.not_held if n["name"] == NAME])
    assert L.NOT_AVAILABLE in said["comment"] and "not held" not in said["comment"] + said["source"]
    (line,) = aim_review_to_confirm.cited_list([{**said, "n": 1}])
    assert line["words"] == f"Cited by the paper, {L.NOT_AVAILABLE}, not checked: {NAME}"


def test_the_confirmed_copy_is_used_while_a_newer_one_waits(aim_db):
    _book(aim_db, OLD, f"{NAME}.pdf", held=False)
    _book(aim_db, NEW, f"{NAME} _1_.pdf", held=True)
    _cite(aim_db)
    plan = _plan(aim_db, OLD, NEW)
    assert OLD in {b["id"] for b in plan.books} and NEW not in {b["id"] for b in plan.books}
    assert NAME not in {n["name"] for n in plan.not_held}


def test_a_replaced_document_serves_no_new_review_but_a_past_one_still_reads_its_name(aim_db):
    _book(aim_db, OLD, f"{NAME}.pdf", held=False)
    _cite(aim_db)
    with aim_db:
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (BOOK_A, OLD))
    assert OLD not in {e["id"] for e in L.library(aim_db)}
    assert {e["id"] for e in L.library(aim_db, within=frozenset({OLD}))} == {OLD}
    assert {n["name"]: n["why"] for n in _plan(aim_db, OLD).not_held}[NAME] == f"cited by the paper; {L.REPLACED}"


def test_a_book_kept_out_is_not_offered_for_ticking(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    assert cited_papers.offers(aim_db, PAPER, [NAME], {NEW}) == ([], 0)
    _confirm(aim_db, NEW)
    assert [o.doc_id for o in cited_papers.offers(aim_db, PAPER, [NAME], {NEW})[0]] == [NEW]


def test_a_name_the_library_does_not_hold_stays_not_held(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    rows = [{"name": "ZQEP-316", "why": "cited by the paper; not held"}]
    assert L.say_kept_out(aim_db, PAPER, rows) == rows


def test_a_replaced_project_document_is_not_said_to_be_missing_either():
    name = "999999X-9999-JSD-9999-0001"
    assert BN.reference_kind(name) != BN.STANDARD
    (said,) = BN.cited_points([{"name": name, "why": BN.WHY_CITED_KEPT_OUT, "page": 2}])
    assert L.NOT_AVAILABLE in said["comment"] and "not held" not in said["comment"] + said["source"]

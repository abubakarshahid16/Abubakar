"""U1: the plan's "rules of this kind" books for a paper with NO equipment type follow the paper's recorded scope (the run's own
rule, `scope_books.scope_names`), so the plan stops listing books the run's scope step drops. Invented values only."""

from __future__ import annotations

import json

import pytest

from app import aim_review, aim_review_store
from app.aim_review import book_names as BN
from app.aim_review import library as L
from app.aim_review import scope_books as SB
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, BOOK_C, PAPER, open_aim_db

ALLOWED = frozenset({BOOK_A, BOOK_B, BOOK_C})


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _as_procedure(conn, subjects):
    """Label every stored rule for procedures; each book's rules carry that book's subject."""
    with conn:
        conn.execute("UPDATE rule_label SET paper_kind = 'procedure'")
        for book, subject in subjects.items():
            conn.execute(
                "UPDATE rule_label SET reading_json = ? WHERE rule_ref IN (SELECT id FROM standard_requirements WHERE standard_document_id = ?)",
                (json.dumps({"subject": subject}), book),
            )


def _plan(conn, monkeypatch, kind, type_id=None, scope=""):
    monkeypatch.setattr(L, "stored_reading", lambda *_a: (kind, type_id, "test"))
    monkeypatch.setattr(SB, "last_scope", lambda *_a: scope)
    return L.candidates(conn, PAPER, ALLOWED, None)


def _ids(c):
    return {b["id"] for b in c.books}


SUBJECTS = {
    BOOK_A: "welding inspection",
    BOOK_B: "coating thickness",
    BOOK_C: "hazard study",
}


def test_procedure_without_type_lists_only_books_its_scope_names(aim_db, monkeypatch):
    _as_procedure(aim_db, SUBJECTS)
    c = _plan(
        aim_db, monkeypatch, "procedure", scope="the hazard study of the invented unit"
    )
    assert _ids(c) == {BOOK_C}
    assert [x["count"] for x in c.left_out] == [2] and c.left_out[0][
        "why"
    ] == SB.WHY_NOT_SCOPE


def test_a_first_review_with_no_recorded_scope_lists_rules_of_its_kind_unchanged(
    aim_db, monkeypatch
):
    _as_procedure(aim_db, SUBJECTS)
    c = _plan(aim_db, monkeypatch, "procedure", scope="")
    assert _ids(c) == ALLOWED and c.left_out == []


def test_never_widens_what_the_old_plan_listed(aim_db, monkeypatch):
    _as_procedure(aim_db, SUBJECTS)
    with aim_db:  # book C holds no rule labelled for procedures: not on the old list, yet its subject is named
        aim_db.execute(
            "UPDATE rule_label SET paper_kind = 'datasheet' WHERE rule_ref IN "
            "(SELECT id FROM standard_requirements WHERE standard_document_id = ?)",
            (BOOK_C,),
        )
    scope = "welding inspection and the hazard study of the unit"
    real = SB.narrow_plan
    monkeypatch.setattr(
        SB, "narrow_plan", lambda c, p, a, o, al=None, left=None: (o, left or [])
    )
    old = _ids(_plan(aim_db, monkeypatch, "procedure", scope=scope))
    monkeypatch.setattr(SB, "narrow_plan", real)
    new = _ids(_plan(aim_db, monkeypatch, "procedure", scope=scope))
    assert BOOK_C not in old and new <= old and new == {BOOK_A}


def test_a_paper_whose_first_page_names_equipment_is_left_to_plan_order(
    aim_db, monkeypatch
):
    _as_procedure(aim_db, SUBJECTS)
    monkeypatch.setattr(BN, "first_page_types", lambda *_a: ["relief_valve"])
    order = [(BOOK_A, aim_review.WHY_RULES), (BOOK_B, aim_review.WHY_RULES)]
    monkeypatch.setattr(SB, "last_scope", lambda *_a: "the hazard study")
    assert SB.narrow_plan(aim_db, PAPER, ("procedure", None), order) == (order, [])


def test_only_an_ended_runs_scope_is_used(aim_db, monkeypatch):
    seen = {}

    def latest(conn, paper, done_only=True, *, ended=False):
        seen["ended"] = ended
        return {"identity_json": json.dumps({"scope_quote": "the hazard study"})}

    monkeypatch.setattr(aim_review_store, "latest_run", latest)
    assert SB.last_scope(aim_db, PAPER) == "the hazard study" and seen["ended"] is True
    monkeypatch.setattr(aim_review_store, "latest_run", lambda *a, **k: None)
    assert SB.last_scope(aim_db, PAPER) == ""


def test_a_paper_with_an_equipment_type_is_unchanged(aim_db, monkeypatch):
    _as_procedure(aim_db, SUBJECTS)
    order = [(BOOK_A, aim_review.WHY_RULES), (BOOK_B, aim_review.WHY_RULES)]
    for t in ("relief_valve", "centrifugal_pump"):
        assert SB.narrow_plan(aim_db, PAPER, ("procedure", t), order) == (order, [])


def test_datasheet_and_contract_plans_are_unchanged(aim_db, monkeypatch):
    order = [(BOOK_A, aim_review.WHY_RULES), (BOOK_B, aim_review.WHY_RULES)]
    for kind in ("datasheet", "contract", "drawing", "calculation", None):
        assert SB.narrow_plan(aim_db, PAPER, (kind, None), order) == (order, [])


def test_other_reasons_stay_and_the_count_is_only_what_the_person_may_read(
    aim_db, monkeypatch
):
    _as_procedure(aim_db, SUBJECTS)
    order = [
        (BOOK_A, aim_review.WHY_CITED),
        (BOOK_B, aim_review.WHY_METHOD),
        (BOOK_C, aim_review.WHY_RULES),
    ]
    monkeypatch.setattr(SB, "last_scope", lambda *_a: "the invented gadget")
    kept, left = SB.narrow_plan(
        aim_db, PAPER, ("procedure", None), order, frozenset({BOOK_A})
    )
    assert (
        kept == order[:2] and left == []
    )  # the one dropped book is not readable by this person: not counted
    kept, left = SB.narrow_plan(aim_db, PAPER, ("procedure", None), order, ALLOWED)
    assert kept == order[:2] and left[0]["count"] == 1

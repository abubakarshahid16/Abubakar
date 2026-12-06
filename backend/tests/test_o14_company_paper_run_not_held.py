"""The review RUN discloses the same "not held" names its plan showed (owner's directive of 6 Dec 2026: rules may label a result,
never block it; a missing standard is always disclosed): an unheld number of a held company family the paper names is in the run's
own not-held list. And only a COMPANY STANDARD (recorded role) gives a family. Invented data only, the fake model, no paid call."""

from __future__ import annotations

import pytest

from app import aim_review, db, standard_ids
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

ZQ_BOOK = "doc_aimzqep01"


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _cite_family(conn, role: str = "COMPANY_STANDARD") -> None:
    with conn:
        _doc(
            conn,
            ZQ_BOOK,
            "ZQEP-1142.pdf",
            role,
            {1: "Invented company procedure\n1.1 Invented rule text.\n"},
        )
        conn.execute(
            "UPDATE document_classification SET document_number = 'ZQEP-1142' WHERE document_id = ?",
            (ZQ_BOOK,),
        )
        conn.execute(
            "UPDATE pages SET text = text || ? WHERE document_id = ? AND page_no = 1",
            ("The work follows ZQEP-1142 and ZQEP-316.\n", PAPER),
        )


def test_the_run_lists_an_unheld_number_of_a_held_company_family_as_not_held(aim_db):
    _cite_family(aim_db)
    r = aim_review.run(aim_db, run_id="run_zq_1", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B, ZQ_BOOK}),
                       store=MemoryStore(), max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item"))  # fmt: skip
    assert r.status == "done", r.stop_reason
    assert "ZQEP-316" in {nh["name"] for nh in r.not_held}
    assert standard_ids.readable() == frozenset()  # the scope ends with the run


def test_a_held_book_without_the_company_standard_role_gives_no_family(aim_db):
    _cite_family(aim_db, role="SUPPORTING_DOCUMENT")
    with standard_ids.readable_books({PAPER, ZQ_BOOK}), db.connect() as conn:
        names = {name for _e, name in L.cited_rule_books(conn, PAPER)}
    assert "ZQEP-316" not in names

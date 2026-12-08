# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The team-only note that a requested Schedule is the paper itself never reaches the contractor copy (invented data only)."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app import aim_review_contractor as C
from app import aim_review_view, db
from app.aim_review import contract_code as K
from tests.test_aim_sheet_rule import BOOK, LINES, PAPER, RUN, _doc, _line
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE
from tests.test_o14_hidden_points_confirm import BASE, _run, client

NOTE_WORDS = "Schedule Z is listed as a part of the contract"


def _note(i: int) -> dict:
    return _line(
        i, "Does not apply", "Does not apply", item_id="C6", field="listed Schedules held in the package",
        source=K.SOURCE, standard="", clause="", book_document_id=None,
        code_note="contract code: schedules", comment=f"{NOTE_WORDS} (page 1); {K.SELF_NOTE}, so it is not requested again (team note).",
    )  # fmt: skip


@pytest.fixture
def world(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _run(lines=[*LINES, _note(7)])
    return client(PAPER, BOOK)


def test_the_team_note_is_not_a_row_of_the_contractor_copy_and_still_counted(world):
    assert world.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    with db.connect() as conn:
        from app import aim_review_store

        view = aim_review_view.build(conn, aim_review_store.run(conn, RUN))
    data, counts = C.build(
        view, signed_by="Invented Engineer", signed_at="2026-12-08", code=CODE
    )
    cells = [
        str(v)
        for ws in load_workbook(io.BytesIO(data))
        for row in ws.iter_rows(values_only=True)
        for v in row
        if v
    ]
    assert not any(NOTE_WORDS in c or K.SELF_NOTE in c for c in cells)
    assert counts["in_file"] + counts["not_issued"] == counts["points"]
    assert counts["points"] == len(LINES) + 1
    assert (
        counts["not_issued"] == 2
    )  # the passed-by-code point and this note: counted, never a row

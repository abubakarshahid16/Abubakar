# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The AI scope reading (`book_scope.team_notes`) is a TEAM note only: the contractor copy and the client sheet are the same, cell for
cell, with and without it, and the completeness counts do not move (invented data only)."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app import aim_review_client_crs as X
from app import aim_review_contractor as C
from app import aim_review_store, aim_review_view, db
from app.aim_review import book_scope as BS
from tests.test_aim_sheet_rule import BOOK, LINES, PAPER, RUN, _doc, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
IDENT = {
    "location_side": "onshore",
    "location_page": 2,
    "location_quote": "installed at an invented onshore site",
}
OFFSHORE_ONLY = {
    "covered_equipment": [{"term": "invented offshore platforms", "quote": ""}]
}


def _cells(data: bytes) -> list:
    return [
        (ws.title, row)
        for ws in load_workbook(io.BytesIO(data))
        for row in ws.iter_rows(values_only=True)
    ]


def _files() -> tuple[list, list, dict, list]:
    with db.connect() as conn:
        view = aim_review_view.build(conn, aim_review_store.run(conn, RUN))
    data, counts = C.build(
        view, signed_by="Invented Engineer", signed_at="2026-12-08", code=CODE
    )
    client_data, _info = X.build_v2(view, {})
    notes = [p.get("code_note") for p in view.get("points") or []]
    return _cells(data), _cells(client_data), counts, notes


@pytest.fixture
def world(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(RUN, LINES, paper=PAPER)
    return client(PAPER, BOOK)


def test_the_contractor_copy_and_the_client_sheet_are_unchanged_by_the_note(world):
    assert world.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    before = _files()
    noted = BS.team_notes([dict(x) for x in LINES], IDENT, {BOOK: OFFSHORE_ONLY}.get)
    assert all(
        str(x["code_note"]).startswith(BS.AI_READING) for x in noted
    )  # every invented line rests on the book
    with db.connect() as conn:
        for i, x in enumerate(noted, 1):
            conn.execute(
                f"UPDATE {aim_review_store.LINES} SET code_note = ? WHERE run_id = ? AND line_no = ?",
                (x["code_note"], RUN, i),
            )
        conn.commit()
    after = _files()
    assert any(BS.AI_READING in str(n) for n in after[3])  # the team's points carry it
    assert (
        after[0] == before[0] and after[1] == before[1]
    )  # contractor copy, client sheet: cell for cell
    assert after[2] == before[2]  # completeness counts
    assert not any(
        BS.AI_READING in str(c) for _t, row in after[0] + after[1] for c in row
    )

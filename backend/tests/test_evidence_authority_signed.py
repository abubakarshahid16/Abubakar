# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The authority labels never change what a review SAYS (review of #2090, 2 Dec 2026): a comment whose rule book is the contractor's
own document gets its class and a TEAM-ONLY note in the Source cell, never a new sentence in the comment. So the contractor copy is
cell for cell what it was, and a signed review shows exactly the comments it was signed with. Invented papers and values only
(`test_aim_sheet_rule`'s run, `test_u13_signed_groups`' sign-off)."""

from __future__ import annotations

from io import BytesIO

import pytest
from openpyxl import load_workbook

from app import db
from app import evidence_authority as EA
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
SAID = "The invented rating shall be class 300."


@pytest.fixture
def signed(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-other-datasheet.pdf")
    with db.connect() as conn:  # the rule book cited is the contractor's own document
        conn.execute("INSERT INTO document_classification(document_id, document_role, suggested_by) VALUES (?, 'CONTRACTOR_SUBMITTAL', 'test')",
                     (BOOK,))  # fmt: skip
    make_run(RUN, lines=[_line(1, "Not met", "Fail, compared by code", comment=SAID),
                         _line(2, "Question", "Question", comment="The invented gasket must be spiral wound.")])  # fmt: skip
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    assert (
        c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}).status_code
        == 200
    )
    return c


def _cells(c, copy: str) -> list[list]:
    r = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": copy})
    assert r.status_code == 200, r.text
    wb = load_workbook(BytesIO(r.content))
    return [
        [cell.value for cell in row] for ws in wb.worksheets for row in ws.iter_rows()
    ]


def _off(monkeypatch):
    """The labels taken away (as before this change): nothing is classed."""
    monkeypatch.setattr(EA, "label_points", lambda conn, points, paper_id=None: None)
    monkeypatch.setattr(EA, "label_groups", lambda points, groups: None)


def test_a_signed_review_shows_exactly_the_comments_it_was_signed_with(
    signed, monkeypatch
):
    page = signed.get(f"{BASE}?run_id={RUN}").json()
    assert page["signoff"]["signed"] is not None  # a signed review
    labelled = [(c["comment"], c.get("we_ask")) for c in page["comments"]]
    assert [c["authority"] for c in page["comments"]] == [EA.CONTRACTOR] * len(
        page["comments"]
    )  # the groups were labelled
    assert any(
        c["authority_note"] == EA.RESTS_ON[EA.CONTRACTOR] for c in page["comments"]
    )  # the team note is there
    assert all(
        EA.RESTS_ON[EA.CONTRACTOR] not in (c["comment"] + str(c.get("we_ask") or ""))
        for c in page["comments"]
    )
    _off(monkeypatch)
    plain = signed.get(f"{BASE}?run_id={RUN}").json()
    assert [(c["comment"], c.get("we_ask")) for c in plain["comments"]] == labelled
    assert SAID in [c["comment"] for c in plain["comments"]]


def test_the_contractor_copy_is_cell_for_cell_unchanged_and_the_note_stays_in_the_team_file(
    signed, monkeypatch
):
    contractor = _cells(signed, "contractor")
    team = _cells(signed, "team")
    assert not any(
        EA.RESTS_ON[EA.CONTRACTOR] in str(v) for row in contractor for v in row
    )
    assert any(
        EA.RESTS_ON[EA.CONTRACTOR] in str(v) for row in team for v in row
    )  # in the Source cell of the team file
    _off(monkeypatch)
    assert _cells(signed, "contractor") == contractor

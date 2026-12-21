"""The sheet viewer's card slots (`frontend/src/components/viewer/sheetColumns.json`) against the headers the xlsx builders write.

A card puts a column in a named place ("page 2", "Paper says: ...") only by its exact header. So every header a builder writes must be
listed for its sheet kind, as a slot or as More, and nothing may be listed that no builder writes: a renamed backend header fails here
instead of silently moving to the wrong place on a CRS card. Invented data only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import (
    aim_review_contractor,
    aim_review_sheet,
    aim_round2_sheet,
    crs_export,
    sheet_view,
)
from tests.test_aim_sheet_rule import BOOK, PAPER, _doc, client, make_run
from tests.test_crs_endpoint import (
    temp_db,  # noqa: F401 - fixture (a fresh database per test)
)

COLUMNS = (
    Path(__file__).resolve().parents[2]
    / "frontend/src/components/viewer/sheetColumns.json"
)
KINDS = json.loads(COLUMNS.read_text(encoding="utf-8"))["kinds"]
SLOTS = {
    "no",
    "tag",
    "page",
    "where",
    "title",
    "comment",
    "rule",
    "standard",
    "clause",
    "quote",
}

#: kind -> the headers its builder writes (the builders' own constants)
WRITTEN = {
    "team_comments": tuple(aim_review_sheet.COMMENT_HEADERS),
    "team_points": tuple(aim_review_sheet.POINT_HEADERS),
    "contractor": tuple(aim_review_contractor.HEADERS),
    "client_crs": tuple(crs_export.HEADERS),
    "round2": tuple(aim_round2_sheet.HEADERS),
}


def _fold(header: str) -> str:
    return " ".join(header.casefold().split())


def _listed(kind: str) -> list[str]:
    return [*KINDS[kind]["slots"], *KINDS[kind]["more"]]


def test_every_kind_is_one_builder():
    assert set(KINDS) == set(WRITTEN)


@pytest.mark.parametrize("kind", sorted(WRITTEN))
def test_every_written_header_is_a_slot_or_more_and_nothing_else_is_listed(kind):
    listed = [_fold(h) for h in _listed(kind)]
    assert len(listed) == len(set(listed)), f"{kind}: a header listed twice"
    written = {_fold(h) for h in WRITTEN[kind]}
    assert set(listed) == written, (
        f"{kind}: not listed {sorted(written - set(listed))}; listed but not written {sorted(set(listed) - written)}"
    )
    assert set(KINDS[kind]["slots"].values()) <= SLOTS
    slots = list(KINDS[kind]["slots"].values())
    assert len(slots) == len(set(slots)), f"{kind}: two headers in one slot"


@pytest.fixture
def world(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(books=[BOOK])


@pytest.mark.parametrize("copy", ["team", "crs"])
def test_every_table_of_a_built_file_is_one_listed_kind(world, copy):
    """The files as the download builds them: each table's header row is wholly listed under one kind."""
    data = (
        client(PAPER, BOOK)
        .get(f"/api/reviews/papers/{PAPER}/general/sheet", params={"copy": copy})
        .content
    )
    tables = [
        s for s in sheet_view.view_of(data, "x.xlsx", copy)["sheets"] if s["headers"]
    ]
    assert tables
    for sheet in tables:
        mine = {_fold(str(h)) for h in sheet["headers"] if h is not None}
        fits = [k for k in KINDS if mine <= {_fold(h) for h in _listed(k)}]
        assert fits, (sheet["name"], sorted(mine))

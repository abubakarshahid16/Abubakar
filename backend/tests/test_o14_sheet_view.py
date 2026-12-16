""" "Open" beside each CRS download (owner, 17 Dec 2026: "I cannot open the CRS in the live app"). Invented data only.

The viewer's JSON comes from the SAME bytes the download gives (`aim_review.sheet_file`), so:
  - parity: every sheet's rows on screen == the rows of the downloaded xlsx, per tab, for the team file, the client sheet and the
    contractor copy;
  - every refusal of the download (not readable, wrong run, contractor copy for a non-administrator or before sign-off, unknown
    parameter) is the viewer's refusal too, same status and same words;
  - the completeness 409 reaches the viewer with its sentence.
"""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app import aim_review_completeness, aim_review_signoff, sheet_view
from tests.test_aim_sheet_rule import BOOK, PAPER, _doc, client, make_run
from tests.test_crs_endpoint import (
    temp_db,  # noqa: F401 - fixture (a fresh database per test)
)

EMPTY_PAPER = "doc_inv_empty"
EMPTY_RUN = "gen_run_empty"
SHEET = f"/api/reviews/papers/{PAPER}/general/sheet"


@pytest.fixture
def world(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _doc(EMPTY_PAPER, "invented-empty.pdf")
    make_run(books=[BOOK])
    make_run(EMPTY_RUN, [], status="done", paper=EMPTY_PAPER)


def _detail(response) -> dict:
    """The error detail without its time stamp ("at"): two calls may straddle a second."""
    return {k: v for k, v in response.json()["detail"].items() if k != "at"}


def _trim(row) -> list:
    out = list(row)
    while out and out[-1] in (None, ""):
        out.pop()
    return out


def _xlsx_rows(data: bytes) -> dict[str, list[list]]:
    """Every non-empty row of every sheet of the downloaded file, read independently of `sheet_view`."""
    wb = load_workbook(io.BytesIO(data))
    out = {}
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(values_only=True):
            cells = [
                None if v is None else (v if isinstance(v, int | float) else str(v))
                for v in r
            ]
            if any(c not in (None, "") for c in cells):
                rows.append(_trim(cells))
        out[ws.title] = rows
    return out


def _view_rows(view: dict) -> dict[str, list[list]]:
    return {
        s["name"]: [
            *s["lines"],
            *([s["headers"]] if s["headers"] else []),
            *(_trim(r) for r in s["rows"]),
        ]
        for s in view["sheets"]
    }


@pytest.mark.parametrize("copy", ["team", "crs"])
def test_the_view_holds_exactly_the_rows_of_the_download_per_tab(world, copy):
    c = client(PAPER, BOOK)
    file = c.get(SHEET, params={"copy": copy})
    view = c.get(f"{SHEET}/view", params={"copy": copy})
    assert file.status_code == 200 and view.status_code == 200, (file.text, view.text)
    assert view.headers["cache-control"] == "private, no-store"
    body = view.json()
    assert body["copy"] == copy
    assert body["filename"] in file.headers["content-disposition"]
    want, got = _xlsx_rows(file.content), _view_rows(body)
    assert list(got) == list(want)  # same tabs, same order
    for name in want:
        assert got[name] == want[name], name
    assert any(s["rows"] for s in body["sheets"])  # a real table, not only lines


def test_the_team_view_has_its_tabs_and_first_sheet_statement(world):
    body = client(PAPER, BOOK).get(f"{SHEET}/view").json()
    names = [s["name"] for s in body["sheets"]]
    assert names[0] == "Summary" and "Comments" in names and "All points" in names
    assert (
        body["statement"] and "6 points reviewed, 6 in this file" in body["statement"]
    )
    points = next(s for s in body["sheets"] if s["name"] == "All points")
    assert len(points["rows"]) == 6 and points["headers"][0] == "No."
    comments = next(s for s in body["sheets"] if s["name"] == "Comments")
    assert all(len(r) == len(comments["headers"]) for r in comments["rows"])
    assert comments["hidden"], "the file's hidden technical columns are marked"


def test_the_contractor_view_is_the_kept_copy_byte_for_byte(world, monkeypatch):
    """The contractor copy is the one kept at the sign-off: the view reads the same bytes the download gives."""
    kept = client(PAPER, BOOK).get(SHEET).content
    monkeypatch.setattr(aim_review_signoff, "issued_copy", lambda conn, run, view: kept)
    c = client(PAPER, BOOK, admin=True)
    file = c.get(SHEET, params={"copy": "contractor"})
    view = c.get(f"{SHEET}/view", params={"copy": "contractor"})
    assert file.status_code == view.status_code == 200
    assert file.content == kept
    assert _view_rows(view.json()) == _xlsx_rows(kept)


@pytest.mark.parametrize(
    ("allowed", "admin", "params"),
    [
        ((), False, {}),  # the paper is not readable: not found, never "forbidden"
        ((BOOK,), True, {"copy": "contractor"}),
        ((PAPER, BOOK), False, {"copy": "contractor"}),  # not an administrator
        ((PAPER, BOOK), True, {"copy": "contractor"}),  # not signed off
        ((PAPER, BOOK), False, {"run_id": "gen_run_unknown"}),
        ((PAPER, BOOK), False, {"nonsense": "1"}),
    ],
)
def test_every_refusal_of_the_download_is_the_views(world, allowed, admin, params):
    c = client(*allowed, admin=admin)
    file = c.get(SHEET, params=params)
    view = c.get(f"{SHEET}/view", params=params)
    assert file.status_code >= 400
    assert view.status_code == file.status_code
    assert _detail(view) == _detail(file)


def test_the_completeness_refusal_reaches_the_view_with_its_sentence(world):
    url = f"/api/reviews/papers/{EMPTY_PAPER}/general/sheet"
    c = client(EMPTY_PAPER, BOOK)
    file, view = c.get(url), c.get(f"{url}/view")
    assert file.status_code == view.status_code == 409
    assert (
        view.json()["detail"]["message"] == aim_review_completeness.NOTHING_TO_COMPARE
    )
    assert _detail(view) == _detail(file)


def test_a_sheet_without_a_table_is_lines_only():
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Summary"
    wb.active["A1"] = "Invented title"
    wb.active["A3"] = "4 points reviewed, 4 in this file"
    out = io.BytesIO()
    wb.save(out)
    view = sheet_view.view_of(out.getvalue(), "invented.xlsx", "team")
    assert view["statement"] == "4 points reviewed, 4 in this file"
    assert view["sheets"] == [
        {"name": "Summary", "lines": [["Invented title"], ["4 points reviewed, 4 in this file"]], "headers": [], "rows": [],
         "hidden": []}
    ]  # fmt: skip

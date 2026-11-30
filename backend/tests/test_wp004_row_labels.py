"""Two fields of ONE equipment item are not two items (work package 004, task 3): a finding that rests on two rows of one sheet
reached "All points" only, with the note `different_items`, because the judge named each row's own label as its item. Invented
paper; no paid call."""

from __future__ import annotations

from app import aim_review
from app.aim_review import items as I
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper

PAGES = {
    1: (
        "INVENTED SHEET\n"
        "12   Gadget type                    Plain, unbalanced\n"
        "INVENTED DUTY PART\n"
        "13   Outlet load  Steady/Changing     Changing\n"
        "INVENTED DRIVER BLOCK\n"
        "20   Speed                          1480\n"
    ),
    2: "INVENTED MAIN ITEM BLOCK\n31   Speed                          2950\n",
}
DOC = Paper(paper_id="doc_rows", pages=PAGES)


def _line(page, quote):
    return {
        "label": "Not met",
        "page": page,
        "quote": quote,
        "code": "",
        "code_compare": None,
    }


def test_two_row_labels_of_one_sheet_are_not_two_items_and_the_finding_is_sent():
    d = I.check(
        _line(1, "12   Gadget type                    Plain, unbalanced"),
        {
            "other": {
                "page": 1,
                "quote": "13   Outlet load  Steady/Changing     Changing",
            },
            "items": ["Gadget type", "Outlet load  Steady/Changing"],
        },
        DOC,
    )
    assert "different_items" not in d["code"]
    assert (
        "items not accepted: both names are the labels of the two value rows"
        in d["code"]
    )
    assert aim_review.sendable(to_line(1, d))


def test_a_quote_the_model_wrote_with_single_spaces_is_still_read_on_its_line():
    d = I.check(
        _line(1, "12 Gadget type Plain, unbalanced"),
        {
            "other": {"page": 1, "quote": "13 Outlet load Steady/Changing Changing"},
            "items": ["Gadget type", "Outlet load Steady/Changing"],
        },
        DOC,
    )
    assert "different_items" not in d["code"]


def test_items_named_by_their_headings_are_still_two_items():
    d = I.check(
        _line(1, "20   Speed                          1480"),
        {
            "other": {"page": 2, "quote": "31   Speed                          2950"},
            "items": ["INVENTED DRIVER BLOCK", "INVENTED MAIN ITEM BLOCK"],
        },
        DOC,
    )
    assert d["code"].startswith("different_items")
    assert not aim_review.sendable(to_line(1, d))


def test_one_row_label_against_a_heading_changes_nothing():
    d = I.check(
        _line(1, "12   Gadget type                    Plain, unbalanced"),
        {
            "other": {"page": 2, "quote": "31   Speed                          2950"},
            "items": ["Gadget type", "INVENTED MAIN ITEM BLOCK"],
        },
        DOC,
    )
    assert d["code"].startswith("different_items")

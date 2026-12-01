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


def _two(pages, q1, q2, names, p1=1, p2=2):
    return I.check(
        _line(p1, q1),
        {"other": {"page": p2, "quote": q2}, "items": names},
        Paper(paper_id="doc_two", pages=pages),
    )


def test_row_labels_under_headings_that_name_different_equipment_are_still_two_items():
    """The fresh reviewer's case: the judge names the row labels, but one row is the driver's and one the main item's."""
    pages = {
        1: "MOTOR DATA\n20   Driver speed                   1480\n",
        2: "PUMP DATA\n31   Rotor speed                    2950\n",
    }
    d = _two(
        pages,
        "20   Driver speed                   1480",
        "31   Rotor speed                    2950",
        ["Driver speed", "Rotor speed"],
    )
    assert d["code"].startswith("different_items") and aim_review.held_for_engineer(
        to_line(1, d)
    )
    one = {1: pages[1] + pages[2]}  # the two blocks on one page
    d = _two(
        one,
        "20   Driver speed                   1480",
        "31   Rotor speed                    2950",
        ["Driver speed", "Rotor speed"],
        1,
        1,
    )
    assert d["code"].startswith("different_items")


def test_two_tag_rows_are_two_items():
    pages = {
        1: "INVENTED LIST\nGX-1001     4     300\nINVENTED OTHER PART\nGX-1002     6     150\n"
    }
    d = _two(
        pages,
        "GX-1001     4     300",
        "GX-1002     6     150",
        ["GX-1001", "GX-1002"],
        1,
        1,
    )
    assert d["code"].startswith("different_items")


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
    assert aim_review.held_for_engineer(to_line(1, d))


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


def test_more_two_equipment_layouts_stay_two_items():
    """The fresh reviewer's second round (1 Dec 2026)."""
    a, b = (
        "20   Speed of this one              1480",
        "31   Speed of that one              2950",
    )
    for h1, h2 in (
        ("PUMP A DATA", "PUMP B DATA"),
        ("INLET VALVE", "OUTLET VALVE"),
        ("DRIVER DATA", "PUMP DATA"),
    ):
        d = _two(
            {1: f"{h1}\n{a}\n{h2}\n{b}\n"},
            a,
            b,
            ["Speed of this one", "Speed of that one"],
            1,
            1,
        )
        assert d["code"].startswith("different_items"), (h1, h2)
    for t1, t2 in (("3-GX-41", "3-GX-42"), ("E-1", "E-2")):
        d = _two({1: f"INVENTED LIST\n{t1}     4     300\nINVENTED OTHER PART\n{t2}     6     150\n"},
                 f"{t1}     4     300", f"{t2}     6     150", [t1, t2], 1, 1)  # fmt: skip
        assert d["code"].startswith("different_items"), (t1, t2)
    p, m = (
        "1   Feed pump speed                1480",
        "2   Drive motor speed              2950",
    )
    d = _two(
        {1: f"INVENTED PART\n{p}\nINVENTED OTHER PART\n{m}\n"},
        p,
        m,
        ["Feed pump speed", "Drive motor speed"],
        1,
        1,
    )
    assert d["code"].startswith("different_items")


def test_a_label_that_names_the_sheets_own_equipment_is_still_one_item():
    v, o = (
        "12   Valve type                     Plain, unbalanced",
        "13   Outlet load  Steady/Changing     Changing",
    )
    d = _two(
        {1: f"INVENTED PART\n{v}\nINVENTED DUTY PART\n{o}\n"},
        v,
        o,
        ["Valve type", "Outlet load  Steady/Changing"],
        1,
        1,
    )
    assert "different_items" not in d["code"] and aim_review.sendable(to_line(1, d))


def test_a_line_that_names_both_things_is_about_their_relation_and_the_finding_is_sent():
    """The value's own line names both: a finding about how two parts of one study relate stays a finding."""
    words = "Both the invented first layer and the invented second layer may be credited together"
    paper = Paper(
        paper_id="doc_rows", pages={1: f"Invented credit rules\n{words} | 100\n"}
    )
    judged = {
        "other": {"page": 1, "quote": "may be credited together | 100"},
        "items": ["invented first layer", "invented second layer"],
    }
    d = I.check(_line(1, words), judged, paper)
    assert (
        "different_items" not in d["code"]
        and "the value's own line names both" in d["code"]
    )
    assert aim_review.sendable(to_line(1, d))


def test_two_tags_on_one_line_are_still_two_items_and_no_finding():
    """A row that names a driver's tag and the main item's tag is not "about their relation": two tags are two items."""
    one = "INVENTED DRIVER BLOCK\n3-GX-41 coupled to 3-GX-42   Speed   1480 rpm\n"
    two = "INVENTED MAIN ITEM BLOCK\n3-GX-42   Speed   2950 rpm\n"
    paper = Paper(paper_id="doc_tags", pages={1: one, 2: two})
    judged = {
        "other": {"page": 2, "quote": "3-GX-42   Speed   2950 rpm"},
        "items": ["3-GX-41", "3-GX-42"],
    }
    d = I.check(
        _line(1, "3-GX-41 coupled to 3-GX-42   Speed   1480 rpm"), judged, paper
    )
    assert d["code"].startswith("different_items") and aim_review.held_for_engineer(
        to_line(1, d)
    )

"""A value belongs to its equipment item (owner, 18 Nov 2026 after live): a line that sets one item's value against another item's
is no finding when both items are verified on their pages and differ. Anything code cannot verify changes nothing, so a real
conflict of one item's values stays sent. Invented paper; no paid call."""

from __future__ import annotations

import json
import re

import pytest

from app import aim_review
from app.aim_review import engine as E
from app.aim_review import items as I
from app.aim_review import prompts as P
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    open_aim_db,
)

PAGES = {
    2: "INVENTED DRIVER BLOCK\nLube: grease, sealed for life\n",
    3: "INVENTED MAIN ITEM BLOCK\nLubrication: ring oil to the bearing housing\n",
}
DOC = Paper(paper_id="doc_items", pages=PAGES)
LINE = {
    "label": "Question",
    "page": 3,
    "quote": "Lubrication: ring oil to the bearing housing",
    "code": "",
    "code_compare": None,
}
OTHER = {"page": 2, "quote": "Lube: grease, sealed for life"}


def _j(items, other=OTHER):
    return {"other": other, "items": items}


def test_values_of_two_different_items_are_held_for_the_engineer_never_dropped_never_sent_by_themselves():
    d = I.check(
        dict(LINE), _j(["INVENTED MAIN ITEM BLOCK", "INVENTED DRIVER BLOCK"]), DOC
    )
    assert d["code"].startswith(
        'different_items_held: page 3 "INVENTED MAIN ITEM BLOCK" / page 2 "INVENTED DRIVER BLOCK"'
    )
    line = to_line(1, d)
    # package 007: the item names are the AI's; dropping the line lost real findings, so the engineer decides it
    assert aim_review.held_for_engineer(line) and aim_review.sendable(line)


@pytest.mark.parametrize(
    "j",
    [
        _j(
            ["INVENTED MAIN ITEM BLOCK", "INVENTED MAIN ITEM BLOCK"]
        ),  # the same item: a real conflict stays
        _j(
            ["INVENTED MAIN ITEM BLOCK", "BLOCK"]
        ),  # one name inside the other (both on their pages): the same item
        _j(
            ["INVENTED MAIN ITEM BLOCK", "AN ITEM NOT ON THAT PAGE"]
        ),  # an item code cannot find on its page
        _j(
            ["INVENTED MAIN ITEM BLOCK", "INVENTED DRIVER BLOCK"],
            {"page": 2, "quote": "words not on the page"},
        ),
        _j(["INVENTED MAIN ITEM BLOCK"]),  # not two items
        {
            "items": ["INVENTED MAIN ITEM BLOCK", "INVENTED DRIVER BLOCK"]
        },  # no second value
        None,
    ],
)
def test_anything_code_cannot_verify_changes_nothing(j):
    """Still sent, never "different items"; when the judge named two items code did not accept, the reason is recorded."""
    d = I.check(dict(LINE), j, DOC)
    assert "different_items" not in d["code"] and aim_review.sendable(to_line(1, d))
    named = (
        isinstance(j, dict)
        and isinstance(j.get("other"), dict)
        and len(j.get("items") or []) == 2
    )
    assert d["code"].startswith(I.ITEMS_NOT_ACCEPTED) if named else d["code"] == ""


def test_a_met_and_a_held_rule_comparison_are_never_touched():
    j = _j(["INVENTED MAIN ITEM BLOCK", "INVENTED DRIVER BLOCK"])
    assert I.check({**LINE, "label": "Met"}, j, DOC)["code"] == ""
    held = {**LINE, "code_compare": {"result": "fail", "read_from": "verified quotes"}}
    assert I.check(held, j, DOC)["code"] == ""
    paper_pair = {
        **LINE,
        "code_compare": {"result": "fail", "read_from": "verified paper quotes"},
    }
    assert I.check(paper_pair, j, DOC)["code"].startswith("different_items")


def test_the_judge_is_asked_for_the_item_of_each_value():
    assert (
        '"items": ["item of quote", "item of other"]' in P.S4_TASK
        and "SAME item" in P.S4_TASK
    )


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def test_a_run_keeps_a_cross_item_line_off_the_comments(aim_db, monkeypatch):
    from app.config import settings

    # this test is about the cross-item mark, not numbers: with code reading the numbers (2 Dec 2026), the quoted 12 bar is proven
    # within the rule's 20 bar and the line is no finding (`test_ds_compare`); the way back keeps the judge's Question
    monkeypatch.setattr(settings, "aim_code_reads_numbers_enabled", False)

    def judge(step, cached, prompt):
        ids = re.findall(r'"id": "([CG]\d+)"', prompt)
        first = {"id": ids[0], "label": "Question", "page": 1, "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
                 "field": "f", "comment": "c", "other": {"page": 2, "quote": "Body material of the test item: carbon steel to the buyer list"},
                 "items": ["Design pressure", "Body material"]}  # fmt: skip
        return {"judgments": [first] + [{"id": i, "label": "Met", "page": 1, "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
                                         "field": "f", "comment": "c"} for i in ids[1:]]}  # fmt: skip

    model = E.FakeModel(
        kind="datasheet", subject_key="test_item", answers={"aim_judge": judge}
    )
    r = aim_review.run(aim_db, run_id="run_items", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}),
                       store=MemoryStore(), max_usd=5.0, model=model)  # fmt: skip
    marked = [ln for ln in r.lines if "different_items" in (ln["code_note"] or "")]
    assert (
        r.status == "done"
        and marked
        and all(aim_review.held_for_engineer(ln) for ln in marked)
    )
    assert json.dumps(marked)  # stays a point (All points)


# A form printed in two columns side by side (invented): one line of the page holds a field of each block.
TWO_COL = {
    2: (
        "                 MAIN BLOCK (1.2)                                          SIDE BLOCK (3.4)\n"
        "\n"
        "   FLOW RATE          ____12____ m3/h                                Kind              ___ALPHA___\n"
        "\n"
        "   COAT               ____7_____                                     OILING            ___GREASE___\n"
    ),
    3: (
        "              BEARING AND OILING (6.1)\n"
        "\n"
        "   OILING :           (6.2)                ____RING OIL____\n"
    ),
}
COLS = Paper(paper_id="doc_cols", pages=TWO_COL)
GREASE = "OILING            ___GREASE___"
RING = "OILING :           (6.2)                ____RING OIL____"


def test_a_value_belongs_to_the_heading_of_its_own_column():
    assert (
        I.heading_of(TWO_COL[2], GREASE) == "side block"
    )  # not the heading at the start of the line
    assert I.heading_of(TWO_COL[2], "COAT               ____7_____") == "main block"
    assert I.heading_of(TWO_COL[3], RING) == "bearing and oiling"


def test_a_label_with_a_fill_in_or_a_figure_is_no_heading():
    page = "   FLOW RATE          ____12____ m3/h\n   COAT  ____7_____\n"
    assert I.heading_of(page, "COAT  ____7_____") == ""
    assert (
        I.heading_of("   12.5 @ 40 OC (OF)\n   COAT  ____7_____\n", "COAT  ____7_____")
        == ""
    )


def test_items_named_in_the_judges_words_are_checked_against_the_headings_code_finds():
    """The judge's names need not be printed word for word: a name that shares a word with the heading above its value counts."""
    line = {**LINE, "page": 3, "quote": RING}
    j = _j(
        ["Bearings of the main item", "Side block (invented)"],
        {"page": 2, "quote": GREASE},
    )
    d = I.check(dict(line), j, COLS)
    assert d["code"].startswith("different_items") and aim_review.held_for_engineer(
        to_line(1, d)
    )


def test_two_values_under_one_heading_are_one_item_whatever_the_names():
    pages = {2: TWO_COL[3], 3: TWO_COL[3].replace("RING OIL", "SPLASH")}
    line = {**LINE, "page": 3, "quote": RING.replace("RING OIL", "SPLASH")}
    d = I.check(
        dict(line),
        _j(["Bearing", "Oiling"], {"page": 2, "quote": RING}),
        Paper(paper_id="d", pages=pages),
    )
    assert d["code"].startswith(
        f"{I.ITEMS_NOT_ACCEPTED}: the same item"
    ) and aim_review.sendable(to_line(1, d))


def test_an_earlier_reviews_different_items_line_stays_where_it_was():
    """Old reviews unchanged: a line an earlier review marked "different_items" stays on All points, neither sent nor held."""
    old = {"label": "Not met", "code_note": 'different_items: page 3 "A" / page 2 "B"'}
    assert not aim_review.sendable(old) and not aim_review.held_for_engineer(old)
    new = {
        "label": "Not met",
        "code_note": 'different_items_held: page 3 "A" / page 2 "B"',
    }
    assert aim_review.sendable(new) and aim_review.held_for_engineer(new)


def test_a_held_two_items_line_with_a_value_left_open_is_still_held_not_sent():
    """Reviewer B, F2: a deferred (value left open) line marked held is a confirmation, never a sent comment."""
    line = {
        "label": "Question",
        "deferred": True,
        "code_note": 'different_items_held: page 3 "A" / page 2 "B"',
    }
    assert aim_review.held_for_engineer(line) and aim_review.two_items_held(line)


def test_a_held_two_items_line_never_takes_a_real_findings_place_or_slot():
    """Reviewer B, F3: the same place held first and found second keeps the real finding; the cap counts real findings only."""
    from app.aim_review import places as PL

    held = {
        "label": "Not met",
        "page": 2,
        "quote": "Invented value 12 bar",
        "code": 'different_items_held: page 2 "A" / page 3 "B"',
    }
    real = {"label": "Not met", "page": 2, "quote": "Invented value 12 bar", "code": ""}
    assert PL.one_per_place([dict(held), dict(real)]) == [dict(real, finding_no=1)]
    reals = [
        {"label": "Not met", "page": n, "quote": f"Invented value {n} bar", "code": ""}
        for n in range(1, 8)
    ]
    other = dict(held, page=9, quote="Invented other value 9 bar")
    out = PL.one_per_place([other, *reals])
    assert [d["page"] for d in out] == [
        1,
        2,
        3,
        4,
        5,
        6,
        9,
    ] and "1 more place(s)" in out[0]["code"]
    only_held = PL.one_per_place([dict(other)])
    assert len(only_held) == 1 and aim_review.two_items_held(only_held[0])


def test_a_checklist_written_through_the_connected_app_records_who_wrote_it(aim_db):
    """Reviewer B, F4: a saved checklist of an MCP run says which engine and model wrote and attacked it."""
    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    model.engine = "claude_mcp"
    model.names = lambda: ["invented-host-model"]
    store = MemoryStore()
    aim_review.run(aim_db, run_id="run_mcp_ck", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}),
                   store=store, max_usd=5.0, model=model)  # fmt: skip
    saved = [body for rows in store.saved.values() for _sha, body in rows]
    assert saved and all(
        b.get("made_with")
        == {"engine": "claude_mcp", "models": ["invented-host-model"]}
        for b in saved
    )

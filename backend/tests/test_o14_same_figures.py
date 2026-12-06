# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""ONE CARD FOR ONE FINDING SAID WITH THE SAME FIGURES ON THE SAME PAGE (W36, a live pump review, 6 Dec 2026: one sum said on three
cards, one pair of document numbers on two; `aim_review_one_finding.same_figures`, card rule `RULE_SAME_FIGURES`). A false join is
a wrong comment, a missed join a weak one: every near miss below stays apart. Invented papers, fields, numbers and words only."""

from __future__ import annotations

import pytest

from app import aim_review_card as K
from app import aim_review_completeness as AC
from app import aim_review_merge as M
from app import aim_review_one_finding as OF
from app import aim_review_store, aim_review_view, db
from app.aim_review_view import HIDDEN_BOOK_WORDS
from tests.test_aim_sheet_rule import BOOK
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client
from tests.test_o14_one_finding import (
    BASE,
    KNOWS,
    MARKERS,
    PAPER,
    RUN,
    _blank,
    _c,
    _files,
    _knows,
    _make,
    _p,
    _part,
    _said,
    _view,
)

FIELD = "Invented differential pressure vs head"
HEAD = "INVENTED HEAD m 50"
DP = "INVENTED DIFF PRESS bar 4.9"
#: One invented sum, said twice in other words (both state 50 m, SG 1.02, 5.0 bar and 4.9 bar).
SUM_A = "50 m at SG 1.02 gives about 5.0 bar, not 4.9 bar. Please reconcile head and pressure."
SUM_B = "At SG 1.02, 50 m gives about 5.00 bar, not the 4.9 bar stated. Reconcile head, pressure and SG."
#: Two invented document numbers that disagree, said twice.
DOCS_A = "The material class cites XY-AB-001 while note 2 cites XY-AC-001. Confirm the correct number."
DOCS_B = "XY-AB-001 is cited here but note 2 lists XY-AC-001. Confirm the intended document number."
CELL = "MATERIAL CLASS Q9, TABLE 4, XY-AB-001"
SAME_FIGURES = (*K.CARD_RULES,)


def _opinion(n: int, **over) -> dict:
    return _p(
        n, label="AI opinion", shown_label="AI opinion", source=KNOWS, ask="", **over
    )


def _apply(points: list[dict], rules=SAME_FIGURES, decided=()) -> list[list[int]]:
    out = OF.apply([_c(p) for p in points], {p["n"]: p for p in points}, rules, decided)
    return [c["lines"] for c in out]


def _pair(a: dict, b: dict, rules=SAME_FIGURES) -> bool:
    """Do two invented lines (an AI opinion, then a Question) become one card?"""
    base = {"field": FIELD, "page": 2, "comment": SUM_A}
    return _apply([_opinion(1, **{**base, "quote": HEAD, **a}), _p(2, **{**base, "quote": DP, "comment": SUM_B, **b})], rules) == [[1, 2]]  # fmt: skip


# ------------------------------------------------------------------------------------------------ the figures a text states


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "set to 7.6 bar and 40 °C",
            "40 °C, set to 7.60 bar",
        ),  # the number's spelling and the order do not count
        (
            "10 bar (g) and 3 mm",
            "3 mm and 10 bar(g)",
        ),  # only spaces dropped from the unit
        (
            "refers to API 610 and AB-001",
            "AB-001 per API 610",
        ),  # document and standard numbers
    ],
)
def test_the_same_figures_in_other_words_are_one_set(a, b):
    assert OF.figures(a) == OF.figures(b) and len(OF.figures(a)) == 2


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("7.6 bar and 40 °C", "7.6 barg and 40 °C"),  # bar is not barg
        ("7.6 bar and 40 °C", "7.6 bar(g) and 40 °C"),  # bar is not bar(g)
        ("-3 °C and 7.6 bar", "3 °C and 7.6 bar"),  # the sign counts
        ("< 5 bar and 40 °C", "5 bar and 40 °C"),  # a comparison mark counts
        ("5 MW and 40 °C", "5 mW and 40 °C"),  # the unit's case counts
        (
            "7.6 bar and 40 °C",
            "7.6 bar, 40 °C and 41 °C",
        ),  # one more figure is another set
        ("API 610 and AB-001", "API 610 and AB-002"),
    ],
)
def test_another_unit_sign_mark_or_figure_is_another_set(a, b):
    assert OF.figures(a) != OF.figures(b)


def test_in_before_a_word_is_the_preposition_and_a_clause_number_is_no_figure():
    assert OF.figures("see note 3 in Annex B, clause 5.3.2") == frozenset()
    assert OF.figures("nozzle 2 in, flange 3 in.") == frozenset({"2.0 in", "3.0 in"})


# ------------------------------------------------------------------------------------------------ what joins


def test_one_sum_said_twice_on_one_field_and_page_is_one_card_with_both_lines():
    points = [
        _opinion(1, field=FIELD, quote=HEAD, page=2, comment=SUM_A),
        _p(2, field=FIELD, quote=DP, page=2, comment=SUM_B),
    ]
    out = OF.apply([_c(p) for p in points], {p["n"]: p for p in points}, SAME_FIGURES)
    assert [c["lines"] for c in out] == [[1, 2]]
    c = out[0]
    assert c[OF.MARK] == OF.FIGURES and c["pages"] == [2]
    lead, also = c["comment"].split(f"\n{OF.ALSO_FIGURES}: ")
    assert (
        SUM_B in lead and SUM_A in also
    )  # the stronger class leads; every line keeps its own words


def test_two_document_numbers_said_twice_at_one_quoted_cell_under_two_fields_are_one_card():
    points = [
        _p(1, field="Invented material class", quote=CELL, page=3, comment=DOCS_A),
        _opinion(
            2,
            field="Invented material class reference",
            quote=CELL,
            page=3,
            comment=DOCS_B,
        ),
    ]
    assert _apply(points) == [[1, 2]]


@pytest.mark.parametrize(("a", "b"), [(None, 7), (7, None), (7, 7)])
def test_no_editor_mark_joins_a_mark(a, b):
    assert _pair({"same_point_as": a}, {"same_point_as": b})


# ------------------------------------------------------------------------------------------------ the near misses that never join


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ({"page": 2}, {"page": 3}),  # the same figures on another page
        (
            {"comment": "Head 50 m is low; confirm."},
            {"comment": "Head 50 m is high; confirm."},
        ),  # one shared figure only
        ({}, {"comment": SUM_B + " It needs about 51 m."}),  # one figure more
        (
            {"comment": "Set 7.6 bar at 40 °C."},
            {"comment": "Set 7.6 barg at 40 °C."},
        ),  # bar is not barg
        (
            {"field": "Invented head"},
            {"field": "Invented differential pressure"},
        ),  # another field AND another quote
        (
            {"same_point_as": 7},
            {"same_point_as": 8},
        ),  # the editor judged them two points
        (
            {},
            {
                "compare_kind": "max",
                "compared": "4.9 bar <= 5.0 bar",
                "compare_result": "pass",
            },
        ),  # code compared it
        ({}, {"label": "Not met", "shown_label": "Fail, compared by code"}),
        (
            {},
            {"ask": "open", "deferred": True},
        ),  # a value left blank: the card of blanks, never this one
        (
            {},
            {"standard": HIDDEN_BOOK_WORDS},
        ),  # a rule book the viewer may not open: its words never decide
        ({}, {"page": None}),
    ],
)
def test_a_near_miss_stays_two_cards(a, b):
    assert not _pair(a, b)


def test_a_qualifier_in_the_field_with_another_quote_never_joins_but_the_same_quoted_cell_does():
    """Pinned: "minimum" in one field name and not the other, each line quoting its own cell, is two findings even with the same
    figures; the SAME quoted cell with the same figures is one finding, whatever the two fields are called."""
    text = "The range -5 °C to 60 °C is not the design basis; confirm."
    mini = {
        "field": "Invented minimum design temperature",
        "quote": "MIN DESIGN TEMP -5",
        "comment": text,
    }
    norm = {
        "field": "Invented design temperature",
        "quote": "DESIGN TEMP 60",
        "comment": text,
    }
    assert not _pair(mini, norm)
    cell = "DESIGN TEMP MIN / MAX -5 / 60"
    assert _pair({**mini, "quote": cell}, {**norm, "quote": cell})


def test_nothing_joins_without_the_rule():
    assert not _pair({}, {}, rules=(K.RULE_ONE_FINDING, K.RULE_BLANK_CARD))


# ------------------------------------------------------------------------------------------------ cut parts, decisions


def test_two_parts_of_a_cut_group_with_the_same_figures_join_and_the_part_left_is_counted_again():
    points = [
        _opinion(1, field=FIELD, quote=HEAD, page=2, comment=SUM_A),
        _opinion(2, field=FIELD, quote=DP, page=2, comment=SUM_B),
        _opinion(
            3,
            field="Invented other field",
            quote="other",
            page=2,
            comment="Another point; confirm.",
        ),
    ]
    by_n = {p["n"]: p for p in points}
    out = OF.apply(
        [_part(p, i, 3) for i, p in enumerate(points, 1)], by_n, SAME_FIGURES
    )
    assert [c["lines"] for c in out] == [[1, 2], [3]]
    assert out[0][OF.MARK] == OF.FIGURES and "issue_group" not in out[1]


def test_a_decided_comment_never_joins_and_deciding_one_card_never_reshapes_another():
    pairs = [
        _opinion(1, field=FIELD, quote=HEAD, page=2, comment=SUM_A),
        _p(2, field=FIELD, quote=DP, page=2, comment=SUM_B),
        _opinion(3, field="Invented class", quote=CELL, page=3, comment=DOCS_A),
        _p(4, field="Invented class", quote="other cell", page=3, comment=DOCS_B),
    ]
    assert _apply(pairs) == [[1, 2], [3, 4]]
    assert _apply(pairs, decided=[[3, 4]]) == [
        [1, 2],
        [3, 4],
    ]  # the other card keeps its lines
    assert _apply(pairs, decided=[[1, 2]]) == [[1, 2], [3, 4]]
    assert _apply(pairs, decided=[[1]]) == [
        [1],
        [2],
        [3, 4],
    ]  # decided alone: never joined to another


def _two_pairs() -> list[dict]:
    return [
        _knows(1, field=FIELD, quote=HEAD, page=2, comment=SUM_A),
        _knows(2, "Question", field=FIELD, quote=DP, page=2, comment=SUM_B),
        _knows(3, field="Invented class", quote=CELL, page=3, comment=DOCS_A),
        _knows(
            4,
            "Question",
            field="Invented class",
            quote="other cell",
            page=3,
            comment=DOCS_B,
        ),
        _knows(
            5,
            field="Invented lone field",
            quote="lone cell",
            page=4,
            comment="A lone invented point at 9 bar.",
        ),
    ]


@pytest.mark.parametrize("marker", MARKERS)
def test_deciding_one_card_on_the_page_keeps_every_other_card(temp_db, marker):
    _make(_two_pairs(), marker)
    c = client(PAPER, BOOK)
    before = [(x["n"], x["lines"]) for x in _view()["comments"]]
    assert [lines for _, lines in before] == [[1, 2], [3, 4], [5]]
    for n, _ in reversed(before):
        r = c.post(
            f"{BASE}/decision", json={"run_id": RUN, "comment": n, "state": "accept"}
        )
        assert r.status_code == 200, r.text
        assert [(x["n"], x["lines"]) for x in _view()["comments"]] == before
    assert {x["decision"]["state"] for x in _view()["comments"]} == {"accept"}


# ------------------------------------------------------------------------------------------------ completeness and signed reviews


@pytest.mark.parametrize("marker", MARKERS)
def test_completeness_holds_with_the_same_figures_card(temp_db, marker):
    _make(_two_pairs() + [_blank(i, page=6) for i in range(6, 9)], marker)
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    v = aim_review_view.build(conn, run)
    assert [c["lines"] for c in v["comments"]] == [[1, 2], [3, 4], [5], [6, 7, 8]]
    assert len(v["points"]) == 8  # every line stays a point
    rep = AC.checked(conn, run, v)[1]
    assert rep["ok"], rep["sentence"]
    assert (
        rep["page"] == rep["database"] == rep["file_rows"] == 8
        and rep["comment_rows"] == 4
    )


@pytest.mark.parametrize("marker", MARKERS)
def test_a_review_signed_before_the_rule_keeps_its_comments_and_both_files_byte_for_byte(
    temp_db, monkeypatch, marker
):
    _make(_two_pairs(), marker)
    c = client(PAPER, BOOK)
    with (
        monkeypatch.context() as before_rule
    ):  # signed, and downloaded, while the rule did not exist
        old = tuple(r for r in K.CARD_RULES if r != K.RULE_SAME_FIGURES)
        before_rule.setattr(K, "CARD_RULES", old)
        before_rule.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
        assert r.status_code == 200, r.text
        before = _files(c)
        seen = [_said(x) for x in _view()["comments"]]
    assert [x[0] for x in seen] == [
        [1],
        [2],
        [3],
        [4],
        [5],
    ]  # the grouping it was signed with
    after = _view()
    assert K.RULE_SAME_FIGURES not in after["signoff"]["signed"]["counts"]["card_rules"]
    assert [_said(x) for x in after["comments"]] == seen
    assert (
        _files(c) == before
    )  # today's code: the team file and the contractor copy, byte for byte


def test_a_review_signed_under_the_rule_gives_the_same_bytes_at_every_download(temp_db):
    _make(_two_pairs(), M.PER_ISSUE)
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(c)
    assert [x["lines"] for x in _view()["comments"]] == [[1, 2], [3, 4], [5]]
    assert _files(c) == first

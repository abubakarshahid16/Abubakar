"""Two general fixes of 1 Dec 2026. Invented values only.
1. A Question about a value the AI says the paper states, whose quote code could not find, is held for the engineer (an item to
   confirm), never sent to the contractor as "we could not find this value" by itself. New reviews only.
2. A citation with a part that is no number ("Part XX") reads no part and never raises."""

from __future__ import annotations

from app import aim_review, aim_review_view, standard_ids
from app.aim_review import steps as S
from app.aim_review.paper import Paper

BOOKS = {"B01": {"alias": "B01", "book": "doc_b", "identifier": "QX-STD-101"}}
ITEM = {"id": "C001", "book": "B01", "clause": "4.1", "source": S.HELD, "topic": "t", "kind": "presence",
        "rule_quote": "The invented sheet shall state the design pressure of the item."}  # fmt: skip
PAPER = Paper(
    paper_id="doc_p",
    pages={
        1: "Design pressure of the invented item: 12 bar gauge\nNoise level: to be advised\n"
    },
)


def _judge(quote: str, **more) -> dict:
    return S._decide(ITEM, {"label": "Question", "quote": quote, "page": 1, "ask": "confirm", "comment": "Please confirm.", **more},
                     PAPER, BOOKS, "")  # fmt: skip


def test_a_question_whose_quote_code_cannot_find_is_marked_and_a_found_quote_or_an_open_value_is_not():
    unfound = _judge(
        "Design pressure of the item is twelve bar"
    )  # the AI's quote is not on the page
    assert (
        unfound["label"] == "Question"
        and aim_review.STATED_NOT_VERIFIED in unfound["code"]
    )
    found = _judge("Design pressure of the invented item: 12 bar gauge")
    assert aim_review.STATED_NOT_VERIFIED not in found["code"]
    left_open = _judge(
        "Noise level is to be advised by the vendor", deferred=True
    )  # a value left open is a real question
    assert aim_review.STATED_NOT_VERIFIED not in left_open["code"]
    assert (
        aim_review.STATED_NOT_VERIFIED not in aim_review.NOT_SENT_NOTES
    )  # it is held for the engineer, not dropped


def _point(n, note="", **more):
    return {"n": n, "label": "Question", "shown_label": "Question", "ask": "concern", "quote": "", "quote_unverified": True,
            "deferred": False, "code_note": note, "field": f"Field {n}", "page": 1, "item_id": f"C{n:03d}", "comment": "x", **more}  # fmt: skip


def test_the_marked_line_is_an_item_to_confirm_and_an_older_reviews_line_stays_a_comment():
    marked = _point(1, aim_review.STATED_NOT_VERIFIED)
    older = _point(2)  # an older review wrote no mark: its line stays where it was
    open_value = _point(3, aim_review.STATED_NOT_VERIFIED, deferred=True)
    assert aim_review_view._confirm_only(marked) is True
    assert aim_review_view._confirm_only(older) is False
    assert aim_review_view._confirm_only(open_value) is False
    comments, confirmations = aim_review_view.comments_and_confirmations(
        [marked, older, open_value]
    )
    assert [c["n"] for c in confirmations] == [1] and sorted(
        c["n"] for c in comments
    ) == [2, 3]


def test_a_part_that_is_no_number_reads_no_part_and_never_raises():
    assert standard_ids._arabic("XX") is None and standard_ids._arabic("A") is None
    assert (
        standard_ids._arabic("II") == "2"
        and standard_ids._arabic("3") == "3"
        and standard_ids._arabic(None) is None
    )


def test_a_finding_or_a_request_for_a_missing_value_is_never_held_back():
    """The fresh reviewer's cases (1 Dec 2026): only the AI's OWN question about a stated value is held for the engineer."""
    loose = "Design pressure of the item is twelve bar"  # not on the page
    not_met = S._decide(
        ITEM,
        {"label": "Not met", "quote": loose, "page": 1, "comment": "Too low."},
        PAPER,
        BOOKS,
        "",
    )
    assert (
        not_met["label"] == "Question"
        and aim_review.STATED_NOT_VERIFIED not in not_met["code"]
    )
    missing = S._decide(ITEM, {"label": "Question", "quote": loose, "page": 1, "ask": "", "comment": "Please state it."},
                        PAPER, BOOKS, "")  # fmt: skip
    assert aim_review.STATED_NOT_VERIFIED not in missing["code"]

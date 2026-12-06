"""A comment that rests on a picture-only page shows the PICTURE READING as its evidence (owner's permanent directive of 6 Dec 2026:
"rules may label a result, never block it"). Its quote stands in the AI's reading of the page's picture, not in the text layer: the
line keeps that quote, labelled "AI reading of the picture, to be checked", takes the reading's page, and is never held, blanked or
dropped for it. It is never a verdict: Pass or Fail by code still needs a value code compared on the paper's own text. Invented
pages; no model, no socket."""

from __future__ import annotations

from app import aim_review
from app.aim_review import parts as PA
from app.aim_review import steps as S
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper

READING = "Pump P-901 design flow 25 m3/h at the inlet nozzle N1, seal plan 53B shown on the invented sketch"
PAGES = {
    1: "INVENTED DRAWING SHEET 1 OF 2\n",  # a picture-only page: its text layer is the title block alone
    2: "Design pressure of the invented vessel: 12 bar gauge at the inlet\n",
}
IN_READING = "design flow 25 m3/h at the inlet nozzle N1"
ON_TEXT = "Design pressure of the invented vessel: 12 bar gauge"
NOWHERE = "words that stand on no page and in no reading at all"
ITEM = {"id": "C01", "clause": "", "source": "not from a held standard", "topic": "invented topic", "book": "", "kind": "check",
        "what_to_check": "invented", "rule_quote": ""}  # fmt: skip


def _paper() -> Paper:
    p = Paper(paper_id="doc_pic", pages=dict(PAGES))
    p.read_spans = [(1, READING, PA.AI_READ)]
    return p


def _line(quote, label="Question", page=1, ask="concern", **j):
    judged = {"label": label, "quote": quote, "page": page, "comment": "Invented concern. Please state it.", "ask": ask,
              "field": "invented field", **j}  # fmt: skip
    (line,) = S._lines_of(ITEM, [judged], _paper(), {}, "", False)
    return line


def _held(d) -> bool:
    return aim_review.held_for_engineer(to_line(1, d))


def test_a_quote_found_only_in_the_picture_reading_is_kept_labelled_and_never_held():
    d = _line(IN_READING)
    assert (
        d["quote"] == PA.READING_LABEL[PA.AI_READ] + IN_READING
        and d["quote_unverified"] == ""
    )
    assert d["page"] == 1 and PA.AI_READ in d["code"]
    assert "paper quote not found by code" not in d["code"]
    assert aim_review.STATED_NOT_VERIFIED not in d["code"] and not _held(d)
    assert aim_review.sendable(to_line(1, d))


def test_the_label_says_ai_reading_of_the_picture_to_be_checked():
    assert PA.READING_LABEL[PA.AI_READ].startswith(
        "AI reading of the picture, to be checked"
    )


def test_a_reading_is_never_a_verdict_by_code():
    for label in ("Not met", "Met"):
        d = _line(IN_READING, label=label, numbers={"paper_value": "25", "paper_unit": "m3/h", "operator": "<=",
                                                    "rule_value": "20", "rule_unit": "m3/h"})  # fmt: skip
        assert d["label"] == "Question" and not d.get("code_compare")


def test_the_reading_page_wins_over_a_wrong_hint():
    d = _line(IN_READING, page=2)
    assert d["page"] == 1


def test_a_quote_on_the_text_layer_is_untouched():
    d = _line(ON_TEXT, page=2)
    assert d["quote"] == ON_TEXT and PA.AI_READ not in d["code"]


def test_a_quote_on_neither_the_text_nor_a_reading_is_as_before():
    d = _line(NOWHERE)
    assert d["quote"] == "" and d["quote_unverified"] == NOWHERE
    assert "paper quote not found by code" in d["code"]
    assert (
        aim_review.STATED_NOT_VERIFIED in d["code"]
    )  # unchanged: nothing shows the value anywhere


def test_qualify_is_idempotent():
    d = _line(IN_READING)
    again = PA.qualify({**d, "quote_unverified": IN_READING, "quote": ""}, _paper())
    assert again["code"].count(PA.AI_READ) == 1 and again["quote"] == d["quote"]


def test_an_equation_reading_carries_its_own_label():
    p = Paper(paper_id="doc_pic", pages=dict(PAGES))
    p.read_spans = [(2, "Q = Cv * sqrt(dP / SG) for the invented valve", PA.EQUATION)]
    out = PA.qualify(
        {
            "label": "Question",
            "quote": "",
            "quote_unverified": "Q = Cv * sqrt(dP / SG)",
            "code": "",
            "page": None,
        },
        p,
    )
    assert out["quote"].startswith(PA.READING_LABEL[PA.EQUATION]) and out["page"] == 2


def test_the_second_reader_agrees_on_a_quote_in_the_reading():
    from app.aim_review import second_read as R

    read = {"label": "AI opinion", "page": 1, "quote": IN_READING}
    assert R.agrees(read, _paper())
    assert not R.agrees({**read, "quote": NOWHERE}, _paper())


def test_the_quote_support_retry_accepts_words_from_the_reading_with_the_label():
    from app.aim_review import support as Q

    nots = {
        1: {"quote": "an older quote of the invented line", "comment": "c", "page": 1}
    }
    got = Q._new_words({"n": 1, "page": 1, "quote": IN_READING}, nots, _paper())
    assert got == (PA.READING_LABEL[PA.AI_READ] + IN_READING, 1)
    assert (
        Q._new_words({"n": 1, "page": 2, "quote": IN_READING}, nots, _paper()) is None
    )  # the reading is on page 1


def test_the_sheet_sends_it_as_a_comment_with_the_labelled_quote():
    from app import aim_review_view as V

    d = _line(IN_READING)
    point = V.line_view(to_line(1, d), 1)
    comments, confirm = V.comments_and_confirmations([point])
    assert [c["n"] for c in comments] == [1] and confirm == []
    assert comments[0]["quote"].startswith("AI reading of the picture, to be checked")


def test_qualify_itself_never_lets_a_reading_stand_as_a_verdict():
    """The judge's own path makes a Met or Not met with an unfound quote a Question first; qualify holds the same rule by itself."""
    for label in ("Met", "Not met"):
        out = PA.qualify(
            {
                "label": label,
                "quote": "",
                "quote_unverified": IN_READING,
                "code": "",
                "page": None,
            },
            _paper(),
        )
        assert out["label"] == "Question" and out["ask"] == "concern"


def _judged(quote):
    return {"label": "Question", "quote": "", "quote_unverified": quote, "page": None, "code": "paper quote not found by code",
            "comment": "c", "field": "f", "code_compare": None}  # fmt: skip


def test_the_two_items_check_never_reads_a_reading_line_against_the_page_text():
    """`items.check` returns a reading line as `qualify` left it: its two-items check reads the page's text, where these words are
    not (review of #2129)."""
    from app.aim_review import items as I

    j = {
        "other": {"page": 2, "quote": ON_TEXT},
        "items": ["pump P-901", "invented vessel"],
    }
    assert I.check(_judged(IN_READING), j, _paper()) == PA.qualify(
        _judged(IN_READING), _paper()
    )


def test_a_reading_point_is_a_clarification_question_never_check_a_value():
    """The reading holds figures ("25 m3/h"), but code compared nothing: the page, the file and the contractor copy (all read the
    card's class) say "Clarification question", basis "AI reading of the picture" (honesty review of #2129)."""
    from app import aim_review_card as C
    from app import aim_review_view as V

    point = V.line_view(to_line(1, _line(IN_READING)), 1)
    assert point["from_reading"] and not point["number_at_stake"]
    assert C.point_class(point) == (C.CLARIFY, C.BASIS_READING)
    comments, confirm = V.comments_and_confirmations([point])
    C.add(comments, confirm, [point], (C.RULE_VALUE_NOT_SHOWN, C.RULE_CLASSES_V2))
    assert (
        comments[0]["severity"] == C.CLARIFY and comments[0]["basis"] == C.BASIS_READING
    )
    text = V.line_view(to_line(1, _line(ON_TEXT, page=2)), 1)
    assert not text["from_reading"]  # a quote on the text layer keeps its own class


def test_a_reading_is_matched_word_for_word_never_loosely():
    """The local model's loose match (words in order, punctuation ignored) never applies to a reading (`reading_of`)."""
    from app.aim_review import budget

    p = Paper(paper_id="doc_pic", pages=dict(PAGES))
    p.read_spans = [(1, "Flow: 25 m3/h at nozzle N1 of the invented pump", PA.AI_READ)]
    with budget.using(budget.LOCAL):
        assert PA.reading_of("Flow: 25 m3/h at nozzle N1", p) == (1, PA.AI_READ)
        assert (
            PA.reading_of("Flow 25 m3/h at nozzle N1", p) is None
        )  # found only by the loose match


def test_a_quote_in_two_readings_takes_the_hinted_page():
    p = Paper(paper_id="doc_pic", pages=dict(PAGES))
    p.read_spans = [(1, READING, PA.AI_READ), (2, READING, PA.AI_READ)]
    assert PA.reading_of(IN_READING, p, 2) == (2, PA.AI_READ)
    assert PA.reading_of(IN_READING, p, 1) == (1, PA.AI_READ)
    assert PA.reading_of(IN_READING, p) == (1, PA.AI_READ)

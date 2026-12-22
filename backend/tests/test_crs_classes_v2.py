"""PROFESSIONAL CRS CLASSIFICATION (owner's corrective action 5, 2 Dec 2026): six classes and a basis, decided by code from a point's
stored state only, never from its words. Invented points, papers and values only; no model, no network."""

from __future__ import annotations

import json

import pytest

from app import aim_review_card as C
from app import aim_review_store as ST
from app.aim_review import MAY_BE_UNREAD, TWO_READERS_AGREE
from app.config import settings


def _p(label="Question", shown=None, **over) -> dict:
    """An invented point as the page serves it (`aim_review_view.line_view`), on a held rule with a verified quote and no number."""
    shown = shown or {"Not met": "AI opinion: not met", "AI opinion": "AI opinion"}.get(
        label, label
    )
    return {"n": 1, "label": label, "shown_label": shown, "code_note": "", "deferred": False, "ask": "", "source": C.HELD,
            "compare_result": "", "compare_kind": "", "topic": "invented topic", "field": "Invented field",
            "quote": "the invented part is made of invented material", "quote_unverified": False, "comment": "Invented comment.",
            "standard": "STD-X", "clause": "4.1", "compared": "", "page": 2, "numbers": None, "readers": None, **over}  # fmt: skip


def _nm(shown=None, **over) -> dict:
    """The AI's non-compliance finding ("Not met") that the SECOND READER agreed with (its recorded mark), plus any other note."""
    note = "; ".join(x for x in (TWO_READERS_AGREE, over.pop("code_note", "")) if x)
    return _p("Not met", shown, code_note=note, **over)


V2 = C.CARD_RULES
#: every rule but the six classes (the points to confirm, owner 6 Dec 2026, are under both: only the class words differ)
V1 = tuple(r for r in C.CARD_RULES if r != C.RULE_CLASSES_V2)


# ---------------------------------------------------------------------------------------------------- each class from its state


def test_codes_own_fail_is_must_fix_verified_by_code():
    p = _p(
        "Not met",
        ST.FAIL_BY_CODE,
        compare_kind="verified quotes",
        numbers={"paper_value": "25", "rule_value": "20"},
    )
    assert C.point_class(p) == (C.MUST_FIX, C.BASIS_CODE)


def test_a_non_numeric_ai_finding_on_a_held_rule_with_a_verified_quote_is_must_fix_ai_judgment():
    assert C.point_class(_nm()) == (C.MUST_FIX, C.BASIS_AI)


@pytest.mark.parametrize(
    "over",
    [
        {
            "readers": {"first": "Not met", "second": "Met", "reason": ""}
        },  # the two readers differ
        {
            "code_note": "readers differ: first Not met, second Met"
        },  # ... as an older run recorded it
        {"quote_unverified": True},  # code could not find the quote on the page
        {"quote": ""},  # no quote
        {
            "quote": "Invented field"
        },  # the quote is only the field's own label: the paper states no value
        {"clause": ""},  # no clause of the rule
        {"code_note": "provisional_unchecked"},  # a provisional figure
        {
            "code_note": MAY_BE_UNREAD
        },  # the answer may be in a part of the paper that was not read
        {"source": "held contract paper (same package)"},  # not a held rule book
    ],
)
def test_an_ai_finding_short_of_the_proof_is_never_must_fix(over):
    got = C.point_class(_nm(**over))
    assert got[0] != C.MUST_FIX
    assert got[0] in (
        C.CLARIFY,
        C.CHECK,
    )  # a question to settle (or a value, for a provisional figure), never a demand


def test_with_a_number_at_stake_an_ai_finding_is_check_a_value():
    for over in (
        {
            "numbers": {"paper_value": "25", "paper_unit": "bar", "rule_value": "20"}
        },  # the judge's numbers
        {
            "compare_kind": "verified paper quotes"
        },  # code compared two paper values the AI paired
        {
            "quote": "design pressure 25 barg"
        },  # a number with a unit in the verified quote
    ):
        assert C.point_class(_nm(**over)) == (C.CHECK, C.BASIS_AI), over


def test_a_number_without_a_unit_and_an_unverified_number_are_not_at_stake():
    assert not C.number_at_stake(
        _p(quote="the invented rating is class 300")
    )  # no unit the unit reader knows
    assert not C.number_at_stake(
        _p(quote="design pressure 25 barg", quote_unverified=True)
    )  # not on the page


def test_an_engineering_knowledge_finding_is_a_recommendation():
    for source in sorted(C.ADVICE_SOURCES):
        assert C.point_class(_p("AI opinion", source=source, clause="")) == (
            C.RECOMMEND,
            C.BASIS_ADVICE,
        )
    # ... with a number at stake it is a value to check, still on engineering advice
    got = C.point_class(
        _p(
            "AI opinion",
            source="not from a held standard",
            quote="invented speed 1450 rpm",
        )
    )
    assert got == (C.CHECK, C.BASIS_ADVICE)


def test_a_question_without_a_number_is_a_clarification_question():
    for ask in ("concern", "confirm", ""):
        assert C.point_class(_p("Question", ask=ask)) == (C.CLARIFY, C.BASIS_QUESTION)
    assert (
        C.point_class(
            _p(
                "Question",
                ask="concern",
                source="engineering knowledge (book not held)",
            )
        )[0]
        == C.CLARIFY
    )


def test_a_question_on_a_value_is_check_a_value_and_an_open_value_is_missing():
    assert C.point_class(_p("Question", quote="invented flow 25 m3/h")) == (
        C.CHECK,
        C.BASIS_QUESTION,
    )
    assert C.point_class(_p("Question", ask="open", deferred=True))[0] == C.MISSING
    assert C.point_class(_p("Question", code_note="not_on_any_page"))[0] == C.MISSING
    # a value left open stays Missing information even with numbers (it is asked for, not checked)
    assert (
        C.point_class(_p("Question", deferred=True, numbers={"paper_value": "TBA"}))[0]
        == C.MISSING
    )


def test_a_provisional_fail_by_code_is_check_a_value_verified_by_code():
    p = _nm(ST.FAIL_BY_CODE, code_note="provisional_fails")
    assert C.point_class(p) == (C.CHECK, C.BASIS_CODE)


def test_the_class_is_never_decided_by_the_words():
    """The same state with alarming or mild words keeps its class; only the stored state moves it."""
    for words in (
        "This is a serious failure, shall be rejected.",
        "Minor; please confirm.",
    ):
        assert C.point_class(_p("Question", comment=words)) == (
            C.CLARIFY,
            C.BASIS_QUESTION,
        )
        assert C.point_class(_nm(comment=words)) == (C.MUST_FIX, C.BASIS_AI)


# ---------------------------------------------------------------------------------------------------- the card


def test_a_comment_takes_its_most_severe_point_in_the_owners_order():
    assert C.SEVERITIES == (
        C.MUST_FIX,
        C.SHOULD_FIX,  # the AI's own stored "should fix" (`RULE_STORED_SEVERITY`)
        C.CHECK,
        C.MISSING,
        C.CLARIFY,
        C.RECOMMEND,
        C.CONFIRM,
    )
    members = [
        {**_p("AI opinion", source="not from a held standard"), "n": 1},
        {**_p("Question"), "n": 2},
        {**_p("Question", quote="invented flow 25 m3/h"), "n": 3},
    ]
    got = C.card({"n": 1}, members, rules=V2)
    assert (got["severity"], got["basis"]) == (C.CHECK, C.BASIS_QUESTION)
    got = C.card({"n": 1}, members[:2], rules=V2)
    assert (got["severity"], got["basis"]) == (C.CLARIFY, C.BASIS_QUESTION)


def test_a_recommendation_asks_as_advice_never_shall_and_quotes_keep_their_words():
    p = _p("AI opinion", source="engineering knowledge (book not held)", clause="",
           comment='The invented cover shall be vented; the paper says "the vent shall be closed".')  # fmt: skip
    got = C.card({"n": 1}, [p], rules=V2)
    assert got["severity"] == C.RECOMMEND
    assert (
        got["we_ask"]
        == 'The invented cover should be vented; the paper says "the vent shall be closed".'
    )
    # a finding on a held rule keeps its words
    held = C.card(
        {"n": 1},
        [_nm(comment="The invented cover shall be vented.")],
        rules=V2,
    )
    assert held["we_ask"] == "The invented cover shall be vented."


#: Every quotation form as (opening, closing) mark, by code point: straight double and single, curly double and single, low double
#: closed by a curly one, double and single angle.
QUOTE_FORMS = [('"', '"'), ("'", "'"), (chr(0x201C), chr(0x201D)), (chr(0x2018), chr(0x2019)), (chr(0x201E), chr(0x201C)),
               (chr(0xAB), chr(0xBB)), (chr(0x2039), chr(0x203A))]  # fmt: skip


@pytest.mark.parametrize(("opening", "closing"), QUOTE_FORMS)
def test_the_advice_rewrite_never_touches_a_quote_of_any_form(opening, closing):
    quoted = f"{opening}the vent shall close{closing}"
    assert (
        C.as_advice(f"It shall be vented; {quoted}.")
        == f"It should be vented; {quoted}."
    )
    # an opening or a closing mark that does not pair: nothing is rewritten
    assert (
        C.as_advice(f"It shall be vented; {opening}the vent shall close.")
        == f"It shall be vented; {opening}the vent shall close."
    )
    if closing != opening:
        once = f"It shall be vented; the vent shall close{closing}."
        assert C.as_advice(once) == once


def test_the_advice_rewrite_reads_apostrophes_and_inch_marks():
    assert (
        C.as_advice("The contractor's vent shall be fitted.")
        == "The contractor's vent should be fitted."
    )
    assert C.as_advice(f"The contractor{chr(0x2019)}s vent shall be fitted.").endswith(
        "should be fitted."
    )
    inch = 'A 2" vent shall be fitted; "the vent shall close".'  # the inch mark breaks the pairing: nothing is rewritten
    assert C.as_advice(inch) == inch
    assert C.as_advice("Shall it be vented?") == "Should it be vented?"


def test_an_ai_finding_with_no_second_reader_mark_is_never_must_fix():
    """A failed or skipped second read, or an older run, leaves no reader mark: one AI reader is never enough (review A, item 1)."""
    single = _p("Not met")  # every other condition of Must fix (b) holds
    assert C.point_class(single) == (C.CLARIFY, C.BASIS_AI)
    assert C.point_class(_nm()) == (C.MUST_FIX, C.BASIS_AI)


def test_an_ai_opinion_on_a_held_rule_with_a_verified_quote_is_never_must_fix():
    for note in ("", TWO_READERS_AGREE):
        got = C.point_class(_p("AI opinion", code_note=note))
        assert got == (
            C.CLARIFY,
            C.BASIS_AI,
        )  # a concern the clause does not decide: a question to settle, never a demand


@pytest.mark.parametrize(
    ("numbers", "at_stake"),
    [
        ({"paper_value": "N/A"}, False),
        ({"paper_value": "invented alloy A", "rule_value": "invented alloy B"}, False),
        ({"paper_value": "not stated"}, False),
        ({"paper_value": "25"}, True),
        ({"rule_value": "<= 20"}, True),
    ],
)
def test_the_judges_numbers_are_at_stake_only_with_a_digit(numbers, at_stake):
    assert C.number_at_stake(_p(numbers=numbers)) is at_stake


@pytest.mark.parametrize(
    ("quote", "at_stake"),
    [
        (
            "see Note 3 in Annex B of the invented sheet",
            False,
        ),  # "in" is the preposition
        ("as shown on page 4 in the invented table", False),
        ("invented nozzle size 2 in", True),  # inches
        ("invented nozzle 2 in, flanged", True),
        ("invented nozzle 2 in x 3 in", True),
    ],
)
def test_in_is_inches_only_when_no_word_follows(quote, at_stake):
    assert C.number_at_stake(_p(quote=quote)) is at_stake


def test_the_four_classes_of_a_review_signed_before_the_rule():
    members = [_p("Question")]
    got = C.card({"n": 1}, members, rules=V1)
    assert got["severity"] == C.CHECK and got["basis"] is None
    assert C.card({"n": 1}, [_nm()], rules=V1)["severity"] == C.CHECK
    counts = C.add([{"n": 1}], [], [{**_p("Question"), "n": 1}], V1)
    assert list(counts) == list(
        C.SEVERITIES_V1
    )  # no new tile (a missing class renders as nothing, never 0)


def test_the_tiles_count_six_classes_with_their_boundary():
    from app import aim_review_sheet as S

    points = [
        {**_nm(), "n": 1},
        {**_p("Question"), "n": 2},
        {**_p("AI opinion", source="not from a held standard"), "n": 3},
        {**_p("Question", quote="invented flow 25 m3/h"), "n": 4},
    ]
    comments = [{"n": n} for n in (1, 2, 3, 4)]
    counts = C.add(comments, [], points, V2)
    assert counts == {
        C.MUST_FIX: 1,
        C.SHOULD_FIX: 0,
        C.CHECK: 1,
        C.MISSING: 0,
        C.CLARIFY: 1,
        C.RECOMMEND: 1,
        C.CONFIRM: 0,
    }
    assert sum(counts.values()) == len(comments)  # every comment counted once
    words = S.severity_words(counts, "this paper, this review")
    assert words.startswith(
        "Must fix 1 · Should fix 0 · Check a value 1 · Missing information 0 · Clarification question 1 · Recommendation 1"
    )
    assert words.endswith("(counted over the comments of this paper, this review)")
    assert set(S.SEVERITY_FILLS) == set(C.SEVERITIES)  # one colour per class
    assert len(set(S.SEVERITY_FILLS.values())) == len(C.SEVERITIES)


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_way_back_switch_gives_the_four_classes(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "crs_classes_v2_enabled", False)
    assert C.RULE_CLASSES_V2 not in C.rules_in_force()
    assert C.point_severity(_nm()) == C.CHECK
    assert C.card({"n": 1}, [_p("Question")])["basis"] is None
    monkeypatch.setattr(settings, "crs_classes_v2_enabled", True)
    assert C.rules_in_force() == C.CARD_RULES
    assert C.point_severity(_nm()) == C.MUST_FIX


def test_every_viewer_sees_the_same_class_when_a_book_is_hidden():
    """The class facts are read from the STORED line before a hidden book's clause and numbers are masked (rule 5)."""
    from app import aim_review_view as V

    row = {"label": "Not met", "shown_label": "AI opinion: not met", "field": "Invented field", "page": 2,
           "quote": "the invented part is made of invented material", "quote_unverified": "", "comment": "Invented.",
           "standard": "STD-X", "book_document_id": "doc_x", "clause": "4.1", "source": C.HELD, "topic": "t",
           "code_note": TWO_READERS_AGREE, "numbers": None, "code_compare": None, "ask": None, "deferred": 0,
           "item_id": "C01"}  # fmt: skip
    seen, hidden = V.line_view(row, 1, False), V.line_view(row, 1, True)
    assert hidden["clause"] == "" and seen["clause"] == "4.1"
    assert C.point_class(seen) == C.point_class(hidden) == (C.MUST_FIX, C.BASIS_AI)
    # a point found on no page: its note is not served to a hidden-book viewer, its class is the same (review A, item 3)
    nowhere = {
        **row,
        "label": "Question",
        "shown_label": "Question",
        "code_note": "not_on_any_page: invented words",
    }
    seen, hidden = V.line_view(nowhere, 1, False), V.line_view(nowhere, 1, True)
    assert "not_on_any_page" not in hidden["code_note"]
    assert C.point_class(seen)[0] == C.point_class(hidden)[0] == C.MISSING
    with_numbers = {**row, "numbers": {"paper_value": "25", "rule_value": "20"}}
    seen, hidden = (
        V.line_view(with_numbers, 1, False),
        V.line_view(with_numbers, 1, True),
    )
    assert hidden["numbers"] is None
    assert C.point_class(seen)[0] == C.point_class(hidden)[0] == C.CHECK


# ---------------------------------------------------------------------------------------------------- signed reviews and the contractor copy

from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, make_run  # noqa: E402
from tests.test_crs_endpoint import temp_db  # noqa: E402,F401 - fixture
from tests.test_g_signoff import CODE, client  # noqa: E402

BASE = f"/api/reviews/papers/{PAPER}/general"


@pytest.fixture
def review(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(
        RUN
    )  # a code Fail, a Question with no number, an AI opinion with an unverified quote (and lines never sent)
    return client(PAPER, BOOK)


def _classes(c) -> list[tuple]:
    page = c.get(f"{BASE}?run_id={RUN}").json()
    return [
        (cm["n"], cm["severity"], cm.get("basis")) for cm in page["comments"]
    ], page["counts"]["by_severity"]


def _sign(c):
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    assert (
        c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}).status_code
        == 200
    )


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_an_unsigned_review_takes_the_six_classes(review):
    classes, tiles = _classes(review)
    assert [s for _n, s, _b in classes] == [C.MUST_FIX, C.CLARIFY, C.CLARIFY]
    assert [b for _n, _s, b in classes] == [C.BASIS_CODE, C.BASIS_QUESTION, C.BASIS_AI]
    assert list(tiles) == list(C.SEVERITIES)


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_page_gives_must_fix_to_a_substantiated_ai_finding_and_not_to_one_the_readers_differ_on(
    temp_db,  # noqa: F811
):
    from tests.test_aim_sheet_rule import _line

    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    rows = [
        _line(1, "Not met", "AI opinion: not met", quote_unverified="", code_note=TWO_READERS_AGREE),
        _line(2, "Not met", "AI opinion: not met", quote_unverified="", code_note="readers differ: first Not met, second Met"),
        _line(3, "Not met", "AI opinion: not met", quote_unverified="", quote="invented pressure 25 barg",
              code_note=TWO_READERS_AGREE),
        _line(4, "Not met", "AI opinion: not met", quote_unverified=""),  # one reader only: no second-reader mark
    ]  # fmt: skip
    make_run("gen_classes", rows)
    page = client(PAPER, BOOK).get(f"{BASE}?run_id=gen_classes").json()
    got = {cm["lines"][0]: (cm["severity"], cm["basis"]) for cm in page["comments"]}
    assert got == {
        1: (C.MUST_FIX, C.BASIS_AI),
        2: (C.CLARIFY, C.BASIS_AI),
        3: (C.CHECK, C.BASIS_AI),
        4: (C.CLARIFY, C.BASIS_AI),
    }


def test_a_review_signed_before_the_six_classes_keeps_its_four(review, monkeypatch):
    with (
        monkeypatch.context() as before
    ):  # signed while the six classes did not exist yet
        before.setattr(C, "CARD_RULES", V1)
        before.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        _sign(review)
        old = _classes(review)
    assert [s for _n, s, _b in old[0]] == [C.MUST_FIX, C.CHECK, C.CHECK]
    assert (
        _classes(review) == old
    )  # the rule now exists: the signed review keeps its classes and its tiles
    assert list(old[1]) == list(C.SEVERITIES_V1)


def _team_cells(c) -> dict:
    from io import BytesIO

    from openpyxl import load_workbook

    r = c.get(f"{BASE}/sheet", params={"run_id": RUN})
    assert r.status_code == 200, r.text
    wb = load_workbook(BytesIO(r.content), read_only=True)
    return {
        n: [list(x) for x in wb[n].iter_rows(values_only=True)] for n in wb.sheetnames
    }


def test_the_team_file_of_a_review_signed_before_the_six_classes_does_not_change(
    review, monkeypatch
):
    """Review A, item 6: no Basis column and no new words on the first sheet for a review signed with the four classes; every cell of
    its team file is the one built before the six classes existed. (The file's bytes also carry the time it was written, so the
    stored sha256 of the signed file is compared cell by cell here, never byte for byte.)"""
    from app import aim_review_sheet as S

    with monkeypatch.context() as before:
        before.setattr(C, "CARD_RULES", V1)
        before.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        _sign(review)
        old = _team_cells(review)
    new = _team_cells(review)
    assert new == old
    header = next(r for r in new[S.COMMENTS] if r and r[0] == S.FIRST_HEADER)
    assert "Basis" not in header and tuple(x for x in header if x) == tuple(
        h for h in S.COMMENT_HEADERS if h != "Basis"
    )
    summary = "\n".join(str(x) for r in new[S.SUMMARY] for x in r if x)
    assert (
        "Comments by severity" in summary and "counted over the comments" not in summary
    )


def test_a_review_signed_under_the_six_classes_records_them_and_keeps_them(review):
    from app import aim_review_signoff, db

    before = _classes(review)
    _sign(review)
    with db.connect() as conn:
        recorded = json.loads(aim_review_signoff.latest(conn, RUN)["counts_json"])[
            "card_rules"
        ]
    assert C.RULE_CLASSES_V2 in recorded
    assert _classes(review) == before


def test_the_contractor_copy_selects_the_same_comments_under_both_classes(
    review, monkeypatch
):
    """The classes change a card's class word only: which comments and confirmations the contractor copy issues, its counts and
    every other cell are the same under the four classes and the six."""
    from io import BytesIO

    from openpyxl import load_workbook

    from app import access, aim_review_contractor, aim_review_view, db

    assert review.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    scope = access.AccessScope(
        user_id="eng", allowed_document_ids=frozenset({PAPER, BOOK})
    )
    built = {}
    for name, rules in (("v1", V1), ("v2", V2)):
        monkeypatch.setattr(C, "rules_in_force", lambda rules=rules: rules)
        with db.connect() as conn:
            view = aim_review_view.build(conn, aim_review_store_run(conn), scope)
        data, counts = aim_review_contractor.build(
            view, signed_by="Invented Engineer", signed_at="2026-12-02", code=CODE
        )
        wb = load_workbook(BytesIO(data), read_only=True)
        sheets = {
            n: [list(r) for r in wb[n].iter_rows(values_only=True)]
            for n in wb.sheetnames
        }
        built[name] = (counts, sheets, view)
    (c1, s1, v1), (c2, s2, v2) = built["v1"], built["v2"]
    assert (
        c1 == c2
    )  # N points reviewed, M in this file, K not issued with their reasons
    assert [c["lines"] for c in v1["comments"]] == [c["lines"] for c in v2["comments"]]
    assert [c["lines"] for c in v1["confirmations"]] == [
        c["lines"] for c in v2["confirmations"]
    ]
    assert s1.keys() == s2.keys()
    sev = aim_review_contractor.HEADERS.index("Severity")
    changed = 0
    for name in s1:
        assert len(s1[name]) == len(s2[name])
        for r1, r2 in zip(s1[name], s2[name], strict=True):
            if r1 != r2:  # only the class word of a comment row may differ
                assert [x for i, x in enumerate(r1) if i != sev] == [
                    x for i, x in enumerate(r2) if i != sev
                ]
                changed += 1
    assert (
        changed > 0
    )  # the fixture's classes differ: the comparison measured something
    assert (
        "Basis" not in aim_review_contractor.HEADERS
    )  # the basis (which may say "AI") stays in the team file


def aim_review_store_run(conn) -> dict:
    return ST.run(conn, RUN)

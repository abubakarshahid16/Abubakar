"""CRS row quality (16 Dec 2026, independent score of a live review of a contract's job specification on the connected Claude app):
(1) one point issued twice by the writer and the checking engineer stayed two rows: the editor pass skipped a paper the COMPANY
issued, and its field rule refused joins of rows whose free field names differ on a written paper; (2) rows rested on a held book
whose verified scope is the other side of the paper's (offshore book, onshore paper) with nothing said; (3) editorial points of a
contract were held off the sheet as observations. Every value here is invented."""

from __future__ import annotations

import json

import pytest

from app.aim_review import book_judgement as BJ
from app.aim_review import book_owner as BO
from app.aim_review import book_scope as BS
from app.aim_review import comment_bar as CB
from app.aim_review import crs_editor as E
from app.aim_review import focused_prompts as FP
from app.aim_review.host_model import parse_json
from app.aim_review.prompts import ANSWER_KEYS


def _row(i: int, field: str, page: int = 7, **over) -> dict:
    base = {"id": f"R{i}", "part": "comment", "key": [i], "class": "Recommendation", "compared": False, "fields": [field],
            "pages": [page], "request": f"Invented request {i}.", "blank_list": False,
            "lines": [{"n": i, "field": field, "page": page, "ask": ""}]}  # fmt: skip
    return {**base, **over}


#: The writer's and the checking engineer's names for one invented place of a written paper.
WRITER = _row(1, "4.2 vs 8.1 invented notice period")
CHECKER = _row(2, "4.2 invented notice / 8.1 invented demobilisation")


def _app_answer(obj: dict) -> dict:
    """The editor's answer as the connected Claude app writes it (a sentence, fenced JSON, a closing line), read by the lane's reader."""
    text = (
        "Here are the groupings I am sure of.\n```json\n"
        + json.dumps(obj)
        + "\n```\nNothing else needs joining."
    )
    out = parse_json(text, ANSWER_KEYS.get(E.STEP))
    assert isinstance(out, dict)
    return out


# ------------------------------------------------------------------ (1) the editor joins one point under two names on a written paper


@pytest.mark.parametrize("kind", ["contract", "specification", "procedure"])
def test_on_a_written_paper_an_ai_join_of_one_point_under_two_field_names_is_applied(
    kind,
):
    answer = _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []})
    changes, refused = E.checked(answer, [WRITER, CHECKER], None, kind)
    assert refused == {} and [c["lines"] for c in changes] == [[1, 2]]


@pytest.mark.parametrize(
    "kind", [None, "", "datasheet", "other", "drawing", "calculation"]
)
def test_on_a_datasheet_or_an_unknown_kind_rows_of_different_fields_still_never_join(
    kind,
):
    answer = _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []})
    assert E.checked(answer, [WRITER, CHECKER], None, kind) == ([], {E.FIELDS: 1})


def test_code_never_joins_by_itself_only_what_the_ai_proposed():
    assert E.checked(
        _app_answer({"joins": [], "moves": []}), [WRITER, CHECKER], None, "contract"
    ) == ([], {})


@pytest.mark.parametrize(
    ("other", "why"),
    [
        (
            {"pages": [40], "lines": [{"n": 2, "field": "x", "page": 40, "ask": ""}]},
            E.NO_PAGE,
        ),  # never across pages
        ({"class": "Missing information"}, E.CLASS),  # one class family
        ({"compared": True}, E.CODE),  # never a value code compared
        ({"fields": []}, E.FIELDS),  # a row with no field joins nothing
    ],
)
def test_every_other_check_still_holds_on_a_written_paper(other, why):
    answer = _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []})
    assert E.checked(answer, [WRITER, {**CHECKER, **other}], None, "contract") == (
        [],
        {why: 1},
    )


def test_a_generic_field_of_either_row_still_refuses_the_join_on_a_written_paper():
    held = {
        **E.held_by([WRITER, CHECKER]),
        E.field_key(CHECKER["fields"][0]): E.GENERIC_AT,
    }
    answer = _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []})
    assert E.checked(answer, [WRITER, CHECKER], held, "contract") == (
        [],
        {E.GENERIC: 1},
    )


def test_the_editor_is_told_of_two_names_only_on_a_written_paper_and_a_datasheets_request_is_unchanged():
    rows = [WRITER, CHECKER]
    datasheet = E.prompt(rows, "datasheet")
    assert E.prompt(rows, None) == datasheet
    assert (
        "exactly\n   the same fields" in datasheet and E.WRITTEN_NOTE not in datasheet
    )
    written = E.prompt(rows, "contract")
    assert (
        E.WRITTEN_NOTE in written
        and "the same fields" not in written
        and E.WRITTEN_RULE in written
    )


# ------------------------------------------------------------------ (2) a book whose verified scope is the other side of the paper's

OFFSHORE_BOOK = {
    "covered_equipment": [
        {
            "term": "invented offshore platforms",
            "quote": "welding of invented offshore platforms",
        }
    ]
}
BOTH_BOOK = {
    "covered_equipment": [{"term": "onshore and offshore invented plant", "quote": ""}]
}
ONSHORE_PAPER = {
    "service": "Onshore invented gas plant",
    "subject": "Invented job specification",
}
RECORDS = {
    "B1": OFFSHORE_BOOK,
    "B2": BOTH_BOOK,
    "B3": None,
    "B4": {"covered_equipment": [{"term": "invented offshoreish deck"}]},
}


def test_a_book_of_the_other_scope_is_marked_with_fixed_words_and_nothing_else_is():
    got = BS.marks(ONSHORE_PAPER, ["B1", "B2", "B3", "B4"], RECORDS.get)
    assert got == {
        "B1": "scope differs: offshore book, onshore paper"
    }  # both sides, no record, a longer word: no mark
    said = BJ.words(got["B1"])
    assert "offshore book, onshore paper" in said and "to be confirmed" in said
    assert BJ.why(got["B1"]).startswith("see also: ") and BO.words(got["B1"]) == said


@pytest.mark.parametrize(
    "paper",
    [
        {},
        {"service": "Invented plant"},
        {"service": "Onshore and offshore invented works"},
        {"subject": "Offshore invented"},
    ],
)
def test_no_mark_without_a_paper_of_only_the_other_side(paper):
    assert BS.marks(paper, ["B1"], RECORDS.get) == {}


def test_the_scope_mark_has_a_way_back(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_book_scope_mark_enabled", False)
    assert BS.marks(ONSHORE_PAPER, ["B1"], RECORDS.get) == {}


def test_a_scope_mark_adds_to_the_other_marks_and_never_replaces_one(monkeypatch):
    monkeypatch.setattr(
        BS,
        "marks",
        lambda identity, ids, record_of=None: dict.fromkeys(
            ids, "scope differs: offshore book, onshore paper"
        ),
    )
    out = BO._with_scope(
        {"B9": BJ.REFERENCE}, {"B8"}, ONSHORE_PAPER, ["B1", "B8", "B9"]
    )
    assert out == {
        "B9": BJ.REFERENCE,
        "B1": "scope differs: offshore book, onshore paper",
    }


def test_the_basis_line_says_the_scope_words_for_a_point_on_such_a_book():
    from app import aim_review_client_crs as X

    point = {"standard": "XQ-W-900", "clause": "7.1", "source": "held standard", "other_owner": True,
             BO.BY: "scope differs: offshore book, onshore paper"}  # fmt: skip
    assert "offshore book, onshore paper" in X.basis_line([point])


# ------------------------------------------------------------------ (3) an editorial point of a contract or specification is issued


def _decided(bar: str) -> dict:
    return {"bar": bar, "quote": "invented words", "quote_unverified": ""}


@pytest.mark.parametrize("kind", ["contract", "specification", "Contract"])
def test_an_editorial_point_of_a_contract_or_specification_is_labelled_never_held(kind):
    from app.aim_review import OBSERVATION

    note, why = CB.reason_of(_decided(FP.BAR_EDITORIAL), kind)
    assert (
        note == CB.EDITORIAL_ISSUED
        and note != OBSERVATION
        and why == CB.EDITORIAL_ISSUED_REASON
    )
    assert not CB.is_observation(f"{note}: {why}")


@pytest.mark.parametrize("kind", [None, "datasheet", "procedure", "drawing"])
def test_an_editorial_point_of_any_other_kind_stays_an_observation(kind):
    from app.aim_review import OBSERVATION

    assert CB.reason_of(_decided(FP.BAR_EDITORIAL), kind) == (
        OBSERVATION,
        CB.REASONS[FP.BAR_EDITORIAL],
    )


@pytest.mark.parametrize("bar", [FP.BAR_CHECKLIST, FP.BAR_OWNER, FP.BAR_NOT_RAISED])
def test_every_other_observation_bar_is_held_as_before_on_a_contract(bar):
    from app.aim_review import OBSERVATION

    assert CB.reason_of(_decided(bar), "contract")[0] == OBSERVATION


# ------------------------------------------------------------------ review of #2273 (reviewer A)


def test_a_same_page_join_of_two_points_of_one_clause_is_applied_when_the_ai_proposes_it_but_marked_and_kept_whole():
    """AI-first: code does not judge the words. A join of '7.2 invented test pressure' and '7.2 invented hold time' that the AI
    proposes is applied, but the row says it was joined by the AI, to be checked, and both requests stay whole."""
    from app import aim_review_editor_pass as EP

    a = _row(
        1, "7.2 invented test pressure", request="State the invented test pressure."
    )
    b = _row(2, "7.2 invented hold time", request="State the invented hold time.")
    changes, refused = E.checked(
        _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []}),
        [a, b],
        None,
        "procedure",
    )
    assert refused == {} and changes[0]["free"] is True
    note = EP.team_words({"editor": {"kind": "join", "from": [[1], [2]], "free": True}})
    assert EP.FREE_WORDS in note
    assert EP.FREE_WORDS not in EP._with_also(
        [a["request"], b["request"]]
    )  # never in the comment's words
    assert (
        EP._with_also([a["request"], b["request"]])
        == "State the invented test pressure.\nAlso: State the invented hold time."
    )


def test_a_join_of_identical_fields_carries_no_ai_mark():
    same = _row(2, WRITER["fields"][0])
    changes, _ = E.checked(
        _app_answer({"joins": [{"rows": ["R1", "R2"]}], "moves": []}),
        [WRITER, same],
        None,
        "contract",
    )
    assert "free" not in changes[0]


def test_a_chain_across_pages_is_refused_on_a_written_paper():
    rows = [
        _row(1, "3.1 invented a", 3),
        _row(2, "3.2 invented b", 3, pages=[3, 4]),
        _row(3, "4.1 invented c", 4),
    ]
    answer = _app_answer({"joins": [{"rows": ["R1", "R2", "R3"]}], "moves": []})
    assert E.checked(answer, rows, None, "contract") == ([], {E.NO_PAGE: 1})


def test_an_editorial_point_whose_quote_code_did_not_find_is_issued_and_flagged():
    from app.aim_review import OBSERVATION, QUOTE_NOT_FOUND

    line = {
        "bar": FP.BAR_EDITORIAL,
        "quote": "",
        "quote_unverified": "invented misspelt word",
    }
    note, why = CB.reason_of(line, "contract")
    assert note == QUOTE_NOT_FOUND and why == CB.NO_QUOTE_REASON and note != OBSERVATION


@pytest.mark.parametrize(
    "term",
    [
        "invented non-offshore yard",
        "invented non offshore yard",
        "not offshore invented works",
        "invented works other than offshore",
    ],
)
def test_a_negated_scope_word_names_nothing(term):
    assert BS.book_sides({"covered_equipment": [{"term": term, "quote": ""}]}) == set()
    assert (
        BS.marks(
            ONSHORE_PAPER, ["X"], {"X": {"covered_equipment": [{"term": term}]}}.get
        )
        == {}
    )


def test_a_book_listing_both_scopes_in_separate_terms_is_never_marked():
    rec = {
        "covered_equipment": [
            {"term": "invented offshore jackets"},
            {"term": "invented onshore plant"},
        ]
    }
    assert BS.marks(ONSHORE_PAPER, ["X"], {"X": rec}.get) == {}

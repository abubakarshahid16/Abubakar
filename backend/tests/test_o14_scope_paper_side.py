"""The paper's side for the scope mark has a real source (16 Dec 2026, independent score of release af20da95: an onshore paper whose
S1 "service" was empty and whose subject named no side got no "scope differs" mark although 11 lines rested on an offshore-only book).
S1 now answers "location" (onshore / offshore / both / not stated) with a quote and page; code finds the quote on the paper and only a
found quote sets the side. Every value here is invented."""

from __future__ import annotations

import json

import pytest

from app.aim_review import book_scope as BS
from app.aim_review import engine as E
from app.aim_review import prompts as P
from app.aim_review import steps as S
from app.aim_review.host_model import parse_json
from app.aim_review.paper import Paper

PAGES = {
    1: "Invented job specification STD-A-001 for the invented gas plant.\nGeneral requirements of the invented works.\n",
    2: "The invented compressor station shall be installed at an onshore desert site near the invented town.\n",
    3: "Welding of invented piping shall follow the listed rule books.\n",
    4: "This invented specification is not applicable to offshore installations.\n",
    5: "It applies to onshore plants and offshore platforms alike.\n",
    6: "Equipment located at Site Alpha gas plant.\n",
    7: "The invented skid serves a non-offshore duty; it isn't for offshore use, except onshore terminals.\n",
}
PAPER = Paper(paper_id="doc_side", pages=PAGES)
ONSHORE_QUOTE = "shall be installed at an onshore desert site"
OFFSHORE_BOOK = {
    "covered_equipment": [
        {
            "term": "invented offshore platforms",
            "quote": "welding of invented offshore platforms",
        }
    ]
}
ONSHORE_BOOK = {"covered_equipment": [{"term": "invented onshore plants", "quote": ""}]}
RECORDS = {"B1": OFFSHORE_BOOK, "B2": ONSHORE_BOOK}


class _Model:
    def __init__(self, answer):
        self.answer = answer

    def ask(self, **kw):
        return self.answer


def _app_text(location) -> str:
    """S1's answer as the connected Claude app writes it: a sentence, fenced JSON, a closing line. The bug's own shape: empty service,
    a subject naming no side."""
    obj = {"kind": "specification", "equipment_type": None, "subject": "Invented job specification", "subject_key": "job_spec",
           "service": "", "evidence": [], "cited": [], "scope": None}  # fmt: skip
    if location is not None:
        obj["location"] = location
    return (
        "I read the whole paper; here is what it is.\n```json\n"
        + json.dumps(obj)
        + "\n```\nThat is all I found."
    )


def _named(location) -> dict:
    """The run identity as the engine records it: the app's text through the lane's reader, S1, then the run record."""
    out = parse_json(_app_text(location), P.ANSWER_KEYS.get("aim_identify"))
    assert isinstance(out, dict)
    return E._identity_record(S.s1_identify(_Model(out), PAPER, [], "claude-test"))


def test_the_prompt_asks_for_the_location_with_a_quote():
    assert (
        '"location": {"side": "onshore", "offshore", "both" or "not stated"'
        in P.S1_TASK
    )
    assert P.S1_TASK % {
        "kinds": "[]",
        "types": "",
        "known": "[]",
    }  # the template still formats


def test_an_onshore_paper_and_an_offshore_only_book_is_marked():
    ident = _named({"side": "onshore", "page": 2, "quote": ONSHORE_QUOTE})
    assert ident["location_side"] == "onshore" and ident["location_page"] == 2
    assert ident["location_quote"] == ONSHORE_QUOTE
    assert BS.marks(ident, ["B1", "B2"], RECORDS.get) == {
        "B1": "scope differs: offshore book, onshore paper"
    }


def test_the_quote_found_on_another_page_sets_the_side_on_the_page_it_stands():
    ident = _named({"side": "onshore", "page": 3, "quote": ONSHORE_QUOTE})
    assert ident["location_side"] == "onshore" and ident["location_page"] == 2


def test_an_offshore_paper_is_not_marked_for_an_offshore_book():
    paper = Paper(
        paper_id="doc_off",
        pages={
            1: "The invented module shall be installed on the offshore invented platform.\n"
        },
    )
    out = parse_json(_app_text(None), P.ANSWER_KEYS.get("aim_identify"))
    out["location"] = {
        "side": "offshore",
        "page": 1,
        "quote": "installed on the offshore invented platform",
    }
    ident = E._identity_record(S.s1_identify(_Model(out), paper, [], "claude-test"))
    assert ident["location_side"] == "offshore"
    assert BS.marks(ident, ["B1"], RECORDS.get) == {}
    assert BS.marks(ident, ["B2"], RECORDS.get) == {
        "B2": "scope differs: onshore book, offshore paper"
    }


@pytest.mark.parametrize(
    "location",
    [
        {"side": "not stated", "page": None, "quote": ""},
        None,  # the field not answered (a local model may leave it out)
        "onshore",  # not an object
        {"side": "onshore", "page": 2, "quote": ""},  # no quote
        {
            "side": "onshore",
            "page": 2,
            "quote": "installed at an onshore invented coastal site",
        },  # not on the paper
        {"side": "inland", "page": 2, "quote": ONSHORE_QUOTE},  # not a side
        {
            "side": "offshore",
            "page": 2,
            "quote": ONSHORE_QUOTE,
        },  # the quote names only the other side
        {
            "side": "both",
            "page": 2,
            "quote": ONSHORE_QUOTE,
        },  # "both" with a one-side quote
        # a negation or exclusion: the quote may say where the paper is NOT
        {
            "side": "onshore",
            "page": 4,
            "quote": "not applicable to offshore installations",
        },
        {
            "side": "offshore",
            "page": 4,
            "quote": "not applicable to offshore installations",
        },
        {"side": "onshore", "page": 7, "quote": "serves a non-offshore duty"},
        {"side": "offshore", "page": 7, "quote": "it isn't for offshore use"},
        {"side": "onshore", "page": 7, "quote": "except onshore terminals"},
        # no side word at all (a site name): the AI's guess, not the paper's words
        {"side": "onshore", "page": 6, "quote": "located at Site Alpha gas plant"},
        {"side": "offshore", "page": 6, "quote": "located at Site Alpha gas plant"},
    ],
)
def test_no_side_no_mark(location):
    ident = _named(location)
    assert "location_side" in ident
    assert BS.marks(ident, ["B1", "B2"], RECORDS.get) == {}


def test_an_unverified_location_is_recorded_as_not_stated_with_nothing_of_the_paper():
    ident = _named(
        {
            "side": "onshore",
            "page": 2,
            "quote": "installed at an onshore invented coastal site",
        }
    )
    assert (
        ident["location_side"],
        ident["location_page"],
        ident["location_quote"],
    ) == (BS.NOT_STATED, None, "")


def test_with_the_field_recorded_only_the_verified_location_sets_the_side():
    # S1's free "service" text names onshore, but no verified location: no side (only a found quote sets it)
    ident = {
        "service": "Onshore invented gas plant",
        "subject": "x",
        "location_side": BS.NOT_STATED,
    }
    assert BS.marks(ident, ["B1"], RECORDS.get) == {}


def test_an_identity_recorded_before_the_field_is_read_as_before():
    old = {
        "service": "Onshore invented gas plant",
        "subject": "Invented job specification",
    }
    assert BS.marks(old, ["B1"], RECORDS.get) == {
        "B1": "scope differs: offshore book, onshore paper"
    }
    assert (
        BS.marks(
            {"service": "", "subject": "Invented job specification"},
            ["B1"],
            RECORDS.get,
        )
        == {}
    )
    # the run record of an identity without the field adds no key, so it stays an "old" identity
    rec = E._identity_record(
        {"kind": "specification", "service": "Onshore invented gas plant"}
    )
    assert "location_side" not in rec and BS.marks(rec, ["B1"], RECORDS.get)


def test_the_way_back_switch_still_turns_the_mark_off(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_book_scope_mark_enabled", False)
    ident = _named({"side": "onshore", "page": 2, "quote": ONSHORE_QUOTE})
    assert BS.marks(ident, ["B1"], RECORDS.get) == {}


@pytest.mark.parametrize("side", ["onshore", "offshore", "both"])
def test_a_quote_naming_both_sides_is_both_never_one_side(side):
    ident = _named(
        {
            "side": side,
            "page": 5,
            "quote": "onshore plants and offshore platforms alike",
        }
    )
    assert ident["location_side"] == "both" and ident["location_page"] == 5
    assert BS.marks(ident, ["B1", "B2"], RECORDS.get) == {}


@pytest.mark.parametrize(
    "quote",
    [
        "not applicable to offshore installations",
        "serves a non-offshore duty",
        "Not for nonoffshore use",
        "isn\u2019t for offshore use",
        "without offshore works",
        "other than offshore sites",
        "exclusive of offshore sites",
        "excluding offshore sites",
        "neither offshore",
    ],
)
def test_every_negation_or_exclusion_sets_no_side(quote):
    pages = {1: f"Invented clause: {quote}.\n"}
    assert (
        BS.read_location({"side": "offshore", "page": 1, "quote": quote}, pages)[
            "location_side"
        ]
        == BS.NOT_STATED
    )

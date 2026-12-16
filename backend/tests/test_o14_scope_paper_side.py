"""The paper's side for the scope mark has a real source (16 Dec 2026, independent score of release af20da95: an onshore paper whose
S1 "service" was empty and whose subject named no side got no "scope differs" mark although 11 lines rested on an offshore-only book).
S1 now answers "location" (onshore / offshore / both / not stated) with a quote and page; code only proves the quote is on the paper
(two review rounds showed code cannot judge a quote's meaning by word lists). A line resting on a book whose verified scope names only
the other side gets a labelled AI reading in its TEAM note, the quote shown; never a book mark, a label, a verdict or a contractor or
client file. Every value here is invented."""

from __future__ import annotations

import json

import pytest

from app.aim_review import book_scope as BS
from app.aim_review import engine as E
from app.aim_review import host_model
from app.aim_review import prompts as P
from app.aim_review import steps as S
from app.aim_review.host_model import parse_json
from app.aim_review.paper import Paper

PAGES = {
    1: "Invented job specification STD-A-001 for the invented gas plant.\nGeneral requirements of the invented works.\n",
    2: "The invented compressor station shall be installed at an onshore desert site near the invented town.\n",
    3: "Welding of invented piping shall follow the listed rule books.\n",
    8: "Some intro. Never to be installed offshore. More text.\n",
    9: "The invented unit is unsuitable for offshore installation; gas received from the offshore wells.\n",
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


@pytest.fixture(autouse=True)
def _app_lane():
    """The location is asked and read on the connected Claude app's lane (`book_scope.asks_location`)."""
    with host_model.host_run():
        yield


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


def _line(book: str | None = "B1", note: str | None = "severity: should fix") -> dict:
    return {"line_no": 1, "label": "AI opinion", "comment": "Invented comment.", "standard": "STD-A-001", "book_document_id": book,
            "code_note": note}  # fmt: skip


class _Asked(_Model):
    def ask(self, **kw):
        self.prompt = kw["prompt"]
        return self.answer


def test_s1_asks_for_the_location_only_on_the_app_lane_with_the_switch_on(monkeypatch):
    """The Claude API and the local model send S1 byte for byte as main (switch on) and record no location; the app lane asks."""
    from app.config import settings

    assert (
        '"location": {"side": "onshore", "offshore", "both" or "not stated"'
        in P.S1_LOCATION
    )
    assert '"location":' not in P.S1_TASK  # S1's own task is main's
    answer = {
        "kind": "specification",
        "location": {"side": "onshore", "page": 2, "quote": ONSHORE_QUOTE},
    }
    main = P.S1_TASK % {
        "kinds": S._dumps(list(S.L.KINDS)),
        "types": "\n".join(f"{t['id']}: {t['name']}" for t in S.L.taxonomy()),
        "known": S._dumps([]),
    }
    assert settings.aim_book_scope_mark_enabled
    with host_model.host_run():
        app = _Asked(answer)
        got = S.s1_identify(app, PAPER, [], "claude-test")
    assert app.prompt == main + P.S1_LOCATION and got["location_side"] == "onshore"
    api_or_local = _Asked(
        answer
    )  # outside the app's run: the API lane and the local model
    token = host_model._HOST_RUN.set(
        False
    )  # this module's fixture runs every test on the app lane
    try:
        got = S.s1_identify(api_or_local, PAPER, [], "claude-test")
    finally:
        host_model._HOST_RUN.reset(token)
    assert (
        api_or_local.prompt == main and "location_side" not in got
    )  # main's bytes; the older rule
    monkeypatch.setattr(settings, "aim_book_scope_mark_enabled", False)
    with host_model.host_run():
        off = _Asked(answer)
        got = S.s1_identify(off, PAPER, [], "claude-test")
    assert (
        off.prompt == main and "location_side" not in got
    )  # off: asked and recorded as before


def test_an_onshore_reading_beside_an_offshore_only_book_is_a_labelled_team_note_with_the_quote():
    ident = _named({"side": "onshore", "page": 2, "quote": ONSHORE_QUOTE})
    assert (
        ident["location_side"],
        ident["location_page"],
        ident["location_quote"],
    ) == ("onshore", 2, ONSHORE_QUOTE)
    lines = BS.team_notes(
        [_line("B1"), _line("B2"), _line(None), _line("B9")], ident, RECORDS.get
    )
    want = (
        f'{BS.AI_READING}: this paper\'s scope reads onshore (page 2: "{ONSHORE_QUOTE}"), rule book STD-A-001 applies to offshore. '
        "Use as basis, to be confirmed."
    )
    assert lines[0]["code_note"] == "severity: should fix; " + want
    assert [ln["code_note"] for ln in lines[1:]] == [
        "severity: should fix"
    ] * 3  # same side, no book, no record
    assert all(
        ln["label"] == "AI opinion" and ln["comment"] == "Invented comment."
        for ln in lines
    )  # never the verdict or text
    assert (
        BS.marks(ident, ["B1"], RECORDS.get) == {}
    )  # never a book mark (plan, writer, basis line, client file)


@pytest.mark.parametrize(
    ("side", "page", "quote"),
    [
        ("offshore", 4, "not applicable to offshore installations"),
        ("offshore", 8, "Never to be installed offshore."),
        ("offshore", 9, "unsuitable for offshore installation"),
        ("offshore", 9, "gas received from the offshore wells"),
        ("onshore", 6, "located at Site Alpha gas plant"),
    ],
)
def test_code_judges_no_meaning_the_ai_reading_is_shown_with_its_quote_for_the_engineer(
    side, page, quote
):
    ident = _named({"side": side, "page": page, "quote": quote})
    assert ident["location_side"] == side and ident["location_page"] == page
    book = "B2" if side == "offshore" else "B1"  # the book of the other side
    note = BS.team_notes([_line(book, None)], ident, RECORDS.get)[0]["code_note"]
    assert (
        note.startswith(BS.AI_READING + ": ")
        and f'(page {page}: "{quote.replace(";", ",")}")' in note
    )


def test_the_quote_is_found_on_another_page_and_shown_with_the_page_it_stands_on():
    ident = _named({"side": "onshore", "page": 3, "quote": ONSHORE_QUOTE})
    assert ident["location_page"] == 2


def test_an_offshore_reading_and_an_offshore_book_get_nothing():
    ident = _named(
        {
            "side": "offshore",
            "page": 4,
            "quote": "not applicable to offshore installations",
        }
    )
    assert (
        BS.team_notes([_line("B1", None)], ident, RECORDS.get)[0]["code_note"] is None
    )


@pytest.mark.parametrize(
    "location",
    [
        {"side": "not stated", "page": None, "quote": ""},
        None,  # the field not answered (a local model may leave it out)
        "onshore",  # not an object
        [{"side": "onshore"}],
        {"side": "onshore", "page": 2, "quote": ""},  # no quote
        {
            "side": "onshore",
            "page": 2,
            "quote": "installed at an onshore invented coastal site",
        },  # not on the paper
        {"side": "inland", "page": 2, "quote": ONSHORE_QUOTE},  # not a side
        {
            "side": "both",
            "page": 5,
            "quote": "onshore plants and offshore platforms alike",
        },  # both: no one side
    ],
)
def test_no_one_verified_side_no_note(location):
    ident = _named(location)
    assert "location_side" in ident
    lines = BS.team_notes([_line("B1", None), _line("B2", None)], ident, RECORDS.get)
    assert [ln["code_note"] for ln in lines] == [None, None]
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


def test_a_book_naming_both_sides_gets_no_note_and_a_semicolon_never_splits_the_note():
    both = {
        "X": {
            "covered_equipment": [
                {"term": "onshore and offshore invented plant", "quote": ""}
            ]
        }
    }
    ident = {
        "location_side": "onshore",
        "location_page": 2,
        "location_quote": "an onshore site; phase two",
    }
    assert BS.team_notes([_line("X", None)], ident, both.get)[0]["code_note"] is None
    note = BS.team_notes([_line("B1", None)], ident, RECORDS.get)[0]["code_note"]
    assert ";" not in note and "an onshore site, phase two" in note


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
    assert (
        BS.team_notes([_line("B1", None)], old, RECORDS.get)[0]["code_note"] is None
    )  # no note for an old run
    rec = E._identity_record(
        {"kind": "specification", "service": "Onshore invented gas plant"}
    )
    assert "location_side" not in rec and BS.marks(rec, ["B1"], RECORDS.get)


def test_the_way_back_switch_turns_the_note_off(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_book_scope_mark_enabled", False)
    ident = _named({"side": "onshore", "page": 2, "quote": ONSHORE_QUOTE})
    assert (
        BS.team_notes([_line("B1", None)], ident, RECORDS.get)[0]["code_note"] is None
    )


def test_a_fault_reading_a_book_changes_nothing():
    def broken(_bid):
        raise RuntimeError("invented")

    ident = {
        "location_side": "onshore",
        "location_page": 2,
        "location_quote": ONSHORE_QUOTE,
    }
    assert (
        BS.team_notes([_line("B1")], ident, broken)[0]["code_note"]
        == "severity: should fix"
    )


def test_a_long_quote_is_kept_whole_and_shown_shortened_only_with_a_mark():
    long_quote = "The invented station is onshore " + "and its invented yard " * 20
    pages = {4: "Intro. " + long_quote + " end.\n"}
    ident = BS.read_location(
        {"side": "onshore", "page": 4, "quote": long_quote.strip()}, pages
    )
    assert ident["location_quote"] == long_quote.strip()  # the record keeps it whole
    note = BS.team_notes([_line("B1", None)], ident, RECORDS.get)[0]["code_note"]
    assert "[quote shortened, full quote on page 4]" in note and ";" not in note
    short = BS.team_notes(
        [_line("B1", None)], {**ident, "location_quote": ONSHORE_QUOTE}, RECORDS.get
    )[0]["code_note"]
    assert "shortened" not in short and ONSHORE_QUOTE in short


def test_a_line_whose_note_is_its_whole_content_is_never_extended():
    from app.aim_review.verify import _whole_notes

    ident = {
        "location_side": "onshore",
        "location_page": 2,
        "location_quote": ONSHORE_QUOTE,
    }
    whole = list(_whole_notes())
    lines = BS.team_notes([_line("B1", n) for n in whole], ident, RECORDS.get)
    assert [ln["code_note"] for ln in lines] == whole

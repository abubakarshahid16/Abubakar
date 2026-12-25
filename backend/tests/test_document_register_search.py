"""The find box of the Documents page takes ordinary words in any order, best match first (24 Dec 2026). INVENTED papers only."""

from __future__ import annotations

import json

import pytest

from app import access, drawing_tags
from app import document_register_list as L
from app import document_register_search as search
from app.db import connect
from tests.test_document_register_shown import (  # noqa: F401 - the fixture is used by every test
    CON,
    FEED,
    FEED_PAGE,
    STD,
    _doc,
    temp_db,
)


def _paper(doc_id: str, number: str, title: str) -> None:
    page = FEED_PAGE.replace("INVENTED WIDGET\nSPECIFICATION", title).replace(
        FEED, number
    )
    _doc(doc_id, f"{number}_00.pdf", page, role=CON)


@pytest.fixture(autouse=True)
def library(temp_db):  # noqa: F811
    _paper("one", "999999X-1234-SP-0001-0031", "MECHANICAL DATASHEET\nMAIN FIRE WATER (DIESEL) PUMPS")  # fmt: skip
    _paper("two", "999999X-1234-SP-0001-0782", "PROCESS DATA SHEET MAIN FIREWATER\nPUMPS")  # fmt: skip
    _paper("calc", "999999X-1234-CN-0001-0772", "FIREWATER DEMAND CALCULATIONS")
    _doc("comment", "Comments on the fire water pump datasheet.pdf", "")
    _paper("oil", "999999X-1234-SP-0002-0025", "MECHANICAL DATASHEET\nHOT OIL PUMP")
    _doc("std", "SAES-Z-004.pdf", "", role=STD)
    _doc("query", "99999-ABC-XYZ-TQ-00046.pdf", "")


ALL = ("one", "two", "calc", "comment", "oil", "std", "query")


def _find(q: str, *ids: str, **more) -> list[str]:
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids or ALL))
    page = L.listing(scope, q=q, sort="best", **more)
    assert page["total"] == len(page["rows"]) == page["buttons"][0]["count"]
    assert page["partial_match"] is False
    return [r["document_id"] for r in page["rows"]]


@pytest.mark.parametrize(
    "q",
    [
        "fire water pump datasheet",
        "datasheet pump water fire",
        "Firewater pumps data sheet",
        "the data sheets for the firewater pump",
    ],
)
def test_ordinary_words_in_any_order_find_the_paper_and_what_it_is_counts_most(q):
    found = _find(q)
    assert set(found) == {"one", "two", "comment"}
    assert found[2] == "comment", "a comment on a datasheet comes after the datasheets"


@pytest.mark.parametrize(
    ("q", "first"),
    [
        ("TQ-46", "query"),
        ("tq 46", "query"),
        ("tq 00046", "query"),
        ("saes z 004", "std"),
        ("SAES-Z-4", "std"),
        ("saes z 4", "std"),
        ("xyz-tq-46", "query"),
        ("TQ00046", "query"),
        ("0001-0782", "two"),
        ("999999x 1234 sp 0002", "oil"),
    ],
)
def test_a_number_is_found_as_people_write_it(q, first):
    assert _find(q) == [first]


def test_when_no_paper_has_every_word_the_nearest_are_given_and_it_is_said():
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(ALL))
    page = L.listing(scope, q="hot oil turbine datasheet", sort="best")
    assert [r["document_id"] for r in page["rows"]] == ["oil"]
    assert page["partial_match"] is True
    # a number is never the word left out, and one word of two is too little to go by
    for q in (
        "hot oil datasheet 7777",
        "turbine datasheet",
        "fic pump",
        "turbine a 101",
    ):
        page = L.listing(scope, q=q, sort="best")
        assert (page["total"], page["partial_match"]) == (0, False), q


def test_a_small_word_never_decides_and_an_emptied_list_says_nothing_of_near_ones():
    _paper("pump", "999999X-1234-SP-0003-0001", "MECHANICAL DATASHEET\nPUMP 101")
    _paper("parts", "999999X-1234-SP-0003-0002", "DATASHEET\nPUMP 101 ACCESSORIES")
    ids = (*ALL, "pump", "parts")
    assert set(_find("datasheet for a pump 101", *ids)) == {"pump", "parts"}
    assert _find("datasheet for a pump 101", "pump") == ["pump"]  # and not "partial"
    assert _find("a 101 pump datasheet", "pump") == ["pump"]
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids))
    page = L.listing(scope, q="hot oil turbine datasheet", button="standard")
    assert (page["total"], page["partial_match"]) == (0, False)


@pytest.mark.parametrize(
    ("typed", "title", "found"),
    [
        ("seal", "Propose alternatives", False),
        ("heat", "Notes on the atrium", False),
        ("API", "Area A Piping Layout", False),
        ("ASME", "Thickness as measured", False),
        ("seat", "Sea temperature report", False),
        ("P-1001B", "P-1001 Bearing report", False),
        ("API 6D", "API 6 Datasheet", False),
        ("2B", "Unit 2 Boiler", False),
        ("P-1001B", "Pumps 99-P-1001 A/B/C", True),
        ("99-P-1001C", "Pumps 99-P-1001A/B/C", True),
        ("P-1001D", "Pumps 99-P-1001 A/B/C", False),
        ("P-1001", "Pumps 99-P-1001 A/B/C", True),
        ("P-1001 A/B", "Pumps 99-P-1001 A/B/C", True),
        ("P-10", "P-1001 Bearing report", True),
        ("firewat", "Firewater ring", True),
        ("SAES-Z-00", "SAES-Z-004", True),
        ("valves and piping", "Piping/valves", True),
        ("piping, valves", "Valves on piping", True),
        ("show me the oil pump", "Oil pumps", True),
        ("switches", "Pressure switch list", True),
        ("boxes", "Junction box list", True),
        ("process", "Processes", True),
        ("resume", "Résumé of the works", True),
        ("water", "Firewater ring", True),
        ("valv", "Gate valve", True),
        ("P&ID", "Piping: P&IDs", True),
        ("0782", "AB-1207-8200", False),
        ("1234", "AB-12-34", False),
    ],
)
def test_a_word_is_found_in_a_word_and_never_across_two(typed, title, found):
    row = {"document_id": "x", "title": title}
    assert bool(search.rank(connect(), [row], typed, {})[0]) is found


def test_a_paper_the_reader_may_not_open_is_not_found_and_leaves_no_trace():
    assert _find("fire water pump datasheet", "two", "oil") == ["two"]
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset({"two"}))
    page = L.listing(scope, q="diesel fire pump datasheet")
    assert (page["total"], page["partial_match"]) == (1, True), "one has every word"


def _tag(doc: str, tag: str, sha: str | None = None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO drawing_tags(document_id,file_sha256,page_no,tag,norm,kind,x0,y0,x1,y1,how)"
            " VALUES (?,?,1,?,?,'equipment',0,0,1,1,'invented')",
            (doc, sha or f"sha-{doc}", tag, drawing_tags.norm(tag)),
        )


def test_an_equipment_tag_finds_its_datasheet_and_the_drawings_that_print_it():
    with connect() as c:
        c.execute(
            "UPDATE document_classification SET equipment_tags = ? WHERE document_id = 'oil'",
            (json.dumps(["ZZ-9901 A/B"]),),
        )
    assert _find("zz-9901") == ["oil"], "with no table of drawing tags yet"
    drawing_tags.ensure(connect())
    _tag("calc", "ZZ-9901")
    _tag("std", "ZZ-9901", sha="an earlier file of this paper")
    _tag("one", "ZZ-99012")
    for q in ("ZZ-9901", "zz 9901", "zz9901"):
        assert set(_find(q)) == {"oil", "calc"}, q
    assert _find("ZZ-9901", "oil", "one") == ["oil"]


def test_the_columns_order_the_list_unless_best_match_is_asked_for():
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(ALL))
    q = "fire water pump datasheet"
    by_number = L.listing(scope, q=q, sort="number", direction="desc")["rows"]
    assert [r["document_id"] for r in by_number] == [
        "two",
        "one",
        "comment",
    ]  # no number: last
    alone = [L.listing(scope, sort=s)["rows"] for s in ("best", "number")]
    assert [r["document_id"] for r in alone[0]] == [r["document_id"] for r in alone[1]]


def test_marks_alone_do_not_stop_the_page():
    assert _find("&") == [] and _find("-") != []
    assert search.words_of(" / ") == []


def test_one_form_with_every_word_does_not_hide_the_standard_on_the_subject():
    """Live, 25 Dec 2026: after 3,500 forms came in, one of them held all the words and the standard was gone."""
    rows = [{"document_id": d, "name": f"{d}.pdf", "title": t, "number": None, "button": "standard", "type_words": "Standard"} for d, t in (
        ("standard", "Boat Water System Design"), ("form", "Boat water pumps inspection requirements"), ("other", "Rope store"), ("far", "Rope engines"))]
    found = search.rank(connect(), rows, "boat water pumps", {}, {"standard": "This standard covers boat water systems.", "far": "Engines of a boat, of water makers and of pumps."})
    assert sorted(found.scores, key=lambda d: -found.scores[d]) == ["form", "standard", "far"] and not found.partial
    assert set(search.rank(connect(), rows, "boat water pumps", {}).scores) == {"form"}  # the Documents page keeps to every word

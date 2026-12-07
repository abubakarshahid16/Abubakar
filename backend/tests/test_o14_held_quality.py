"""THE CRS ON HELD-RULE POINTS (owner order of 7 Dec 2026; `app.aim_review_held_quality`, card rule `RULE_HELD_QUALITY`).

U7: a finding about the paper's words whose quote stands on a reading that may be garbled is labelled and held for the engineer; a
garbled standard name is never listed by name. U8: a held-clause finding that is not about its clause is read as engineering
judgment. Every word, number and name here is invented."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from openpyxl import load_workbook

from app import aim_review, aim_review_store, aim_review_view, db
from app import aim_review_card as K
from app import aim_review_contractor as C
from app import aim_review_held_quality as HQ
from app import aim_review_to_confirm as TC
from app.aim_review import book_names as BN
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"

#: An invented reading full of recognition damage: dropped and changed letters, and a letter O read between two digits.
GARBLED = "WTH CORROSON PROTECION AS PER THE OWNR STANDARDS XYZH4O02"
CLEAN_TYPO = "DESIGN PRESURE 15 BARG AS PER THE PROJECT STANDARD"
CLEAN = "Shell material carbon steel as per the project standard"
#: An invented clause about something else (attaching the book to purchase orders) and the item the run stored for it.
ITEM_UNRELATED = {
    "id": "C05", "topic": "Book attached to purchase orders",
    "rule_quote": "This standard shall be attached to every purchase order for lining materials.",
    "what_to_check": "The purchase order for lining materials attaches this standard.", "clause": "4.5",
}  # fmt: skip
ITEM_RELATED = {
    "id": "C06", "topic": "Lining thickness",
    "rule_quote": "The lining thickness shall be at least the value of the lining table.",
    "what_to_check": "The stated lining thickness is not below the table's value.", "clause": "4.6",
}  # fmt: skip


def _held(i: int, **over) -> dict:
    return _line(i, "Question", "Question", **over)


#: 1 a citation finding on a garbled quote; 2 a spelling finding on a clean quote with one slip; 3 a content finding on a clean
#: quote; 4 a Pass by code; 5 a held-clause finding about something else than its clause; 6 one about its clause.
LINES = [
    _held(1, quote=GARBLED, field="Coating note",
          comment="The paper cites XYZH4O02, which is not a recognisable standard: correct the citation."),
    _held(2, quote=CLEAN_TYPO, field="Design pressure", comment="Correct the spelling of PRESURE in the design pressure line."),
    _held(3, quote=CLEAN, field="Shell material", comment="Confirm the shell material grade against the material table."),
    _line(4, "Met", "Pass, compared by code"),
    _held(5, quote="Section 3 includes the cathodic works", field="Scope of cathodic works",
          comment="Section 3 includes the cathodic works while clarification 12 excludes them; resolve the contradiction."),
    _held(6, quote="Lining 2 mm", field="Lining thickness", comment="The lining thickness is thinner than the table's value."),
]  # fmt: skip
NOT_HELD = [
    {"name": "Invented Public Standard", "why": "cited, not held"},
    {"name": "INV-PUB 1234", "why": BN.WHY_CITED_NOT_HELD, "page": 4, "quote": "as per INV-PUB 1234"},
    {"name": "XYZ B31A", "why": BN.WHY_CITED_NOT_HELD, "page": 9, "quote": "PIPNG AS PER XYZ B31A WTH SUPORTS SPACNG"},
    {"name": "XYZH4O02", "why": BN.WHY_CITED_NOT_HELD, "page": 10, "quote": "as per XYZH4O02"},
    # a clean quote on a page the paper's own text layer gave, though another quote on page 3 (line 1's) is garbled: the name
    # is the paper's own words, listed as written (another quote on the page never puts it in doubt)
    {"name": "XYZ 77B", "why": BN.WHY_CITED_NOT_HELD, "page": 3, "quote": "as per XYZ 77B"},
]  # fmt: skip


def _placeholder(i: int, name: str, page: int, quote: str) -> dict:
    return _line(
        i, "Question", "Question", item_id=f"CNH{i:02d}", field=name, standard=name, page=page, book_document_id=None, clause="",
        source="cited by the paper (book not held)", topic=f"Cited standard {name}", code_note=aim_review.CITED_NOT_HELD,
        quote=quote, comment="Cited by the paper; the book is not held, so its requirements were not checked.",
    )  # fmt: skip


def _store(lines=None, run_id: str = RUN) -> None:
    make_run(run_id, LINES if lines is None else lines)
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET not_held_json = ? WHERE run_id = ?",
            (json.dumps(NOT_HELD), run_id),
        )
        conn.execute(
            f"INSERT OR REPLACE INTO {aim_review_store.CHECKLISTS} (key, sha256, current, built_from, body_json, made_at)"
            " VALUES ('invented-key', 'sha-x', 1, 'invented', ?, '2026-12-07T00:00:00Z')",
            (json.dumps({"items": [ITEM_UNRELATED, ITEM_RELATED]}),),
        )


@pytest.fixture
def world(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _store()
    return client(PAPER, BOOK)


def _view(run_id: str = RUN) -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, run_id))


def _point(v: dict, n: int) -> dict:
    return next(p for p in v["points"] if p["n"] == n)


def _comment(v: dict, n: int) -> dict:
    return next(c for c in v["comments"] if n in (c.get("lines") or [c["n"]]))


# ------------------------------------------------------------------------------------------------ the measures, by code


def test_a_garbled_quote_is_told_from_a_clean_one_with_one_slip():
    assert HQ.garbled(GARBLED)
    assert HQ.broken_numbers(GARBLED) == ["XYZH4O02"]
    assert not HQ.garbled(
        CLEAN_TYPO
    )  # one damaged word: a slip of the paper, not a damaged reading
    assert not HQ.garbled(CLEAN)
    assert HQ.garbled(
        CLEAN_TYPO, recognised=True
    )  # read by the local recognition: one damaged word is enough
    # an abbreviation or a name is no damaged word; a number as written has no letter between its digits
    assert not HQ.garbled("ABCD WXYZ pressure as per INV-PUB 1234 rev 02 and tag P-101")
    # on the paper's own text layer, words the app does not know never make a quote garbled, however many
    assert not HQ.garbled("DESIGN PRESURE AND TEMPRATURE OF THE VESSLE")
    # engineering words, units and British spellings are known words, even on a page of the recognition
    for word in ("barg", "blowdown", "licensor", "fibre", "aluminium", "programme", "calibre", "economiser", "superheater",
                 "radiographed"):  # fmt: skip
        assert HQ.known(word) and not HQ.damaged(word), word
    assert not HQ.garbled(
        "BLOWDOWN VALVE 49.6 BARG PER LICENSOR FIBRE PROGRAMME", recognised=True
    )
    # a damage sign makes a quote garbled on any page: a letter between digits, a body run into its series letter
    assert HQ.garbled("as per XYZ 1O2") and HQ.damaged_tokens(
        "COATING TO SPEC1234 AND ISOQ12944"
    ) == ["ISOQ12944"]


def test_a_finding_about_the_papers_words_is_told_from_one_about_its_content():
    assert HQ.about_words(
        {
            "quote": GARBLED,
            "comment": "Correct the citation XYZH4O02 to the right number.",
            "field": "",
        }
    )
    # a number or code of its own quote, questioned as a citation, a designation or a format
    assert HQ.about_words(
        {
            "quote": "as per INV-PUB 1234",
            "comment": "Correct the citation of INV-PUB 1234.",
            "field": "",
        }
    )
    # a citation spoken of without naming any token of the quote: about what the paper states, never held for its reading
    assert not HQ.about_words(
        {
            "quote": CLEAN,
            "comment": "Correct the citation of the standard.",
            "field": "",
        }
    )
    assert not HQ.about_words(
        {
            "quote": GARBLED,
            "comment": "Confirm the shell material grade.",
            "field": "Shell",
        }
    )
    # "the note cites the standard but ..." states what the paper says: a substantive finding, not one about its words
    assert not HQ.about_words(
        {"quote": GARBLED, "comment": "The coating note cites the standard but does not limit coating to listed products.",
         "field": "Coating note"}
    )  # fmt: skip
    assert not HQ.about_words(
        {"quote": "Coating per XYZ-100 for all buried lines", "field": "Coating note",
         "comment": "The note cites XYZ-100 but does not limit coating to listed products."}
    )  # fmt: skip
    # a value finding that repeats words the vocabulary lacks is about the value, never the words (the reviewer's probe)
    assert not HQ.about_words(
        {"quote": "Design pressure 49.6 barg", "field": "Design pressure",
         "comment": "Design pressure 49.6 barg is below 51 barg; confirm."}
    )  # fmt: skip
    # a typo finding on a clean text-layer quote with genuine typos: no number or code of the quote is questioned, never held
    typo = {"quote": "DESIGN PRESURE AND TEMPRATURE 15 BARG", "field": "Design pressure", "label": "Question",
            "shown_label": "Question", "page": 2, "comment": "Correct the spelling of PRESURE and TEMPRATURE."}  # fmt: skip
    assert not HQ.about_words(typo) and not HQ.reading_doubt(typo, set(), set())
    # a damaged word repeated only in the FIELD (the reader's label of the place) is no question of the paper's words
    assert not HQ.about_words(
        {
            "quote": GARBLED,
            "comment": "State who owns the protection works.",
            "field": "CORROSON note",
        }
    )


def test_the_clause_subject_is_compared_by_whole_words_never_by_containment():
    row = {
        "source": K.HELD,
        "label": "Question",
        "shown_label": "Question",
        "standard": "STD-X",
        "clause": "4.5",
    }
    unrelated = {
        **row,
        "field": "Scope of cathodic works",
        "comment": LINES[4]["comment"],
    }
    assert HQ.not_about_clause(unrelated, ITEM_UNRELATED)
    related = {
        **row,
        "field": "Lining material",
        "comment": "Attach the standard to the purchase orders of the linings.",
    }
    assert not HQ.not_about_clause(
        related, ITEM_UNRELATED
    )  # "orders"/"order", "linings"/"lining": one plural ending folded
    # a word inside a longer word is no shared word ("lining" in "linings" folds; "line" never joins "lining")
    part = {
        **row,
        "field": "Line routing",
        "comment": "The line routing drawing misses the route of the drain line.",
    }
    assert HQ.not_about_clause(part, ITEM_UNRELATED)
    # too few words of its own, a code comparison, a confirmation-only label, no item: never judged
    assert not HQ.not_about_clause(
        {**row, "field": "", "comment": "the paper does not show this on any page"},
        ITEM_UNRELATED,
    )
    assert not HQ.not_about_clause(
        {**unrelated, "code_compare_json": json.dumps({"result": "fail"})},
        ITEM_UNRELATED,
    )
    assert not HQ.not_about_clause(
        {**unrelated, "label": "Met", "shown_label": "AI opinion: met"}, ITEM_UNRELATED
    )
    assert not HQ.not_about_clause(unrelated, None)
    assert not HQ.not_about_clause(
        {**unrelated, "source": "not from a held standard"}, ITEM_UNRELATED
    )


# ------------------------------------------------------------------------------------------------ U7 on the page and the files


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_garbled_quote_citation_finding_is_labelled_and_held(world):
    v = _view()
    p1 = _point(v, 1)
    assert HQ.READING_NOTE in p1["code_note"]  # the team note on "All points"
    c1 = _comment(v, 1)
    assert c1["to_confirm"] == HQ.READING
    assert (
        HQ.READING_WORDS in c1["basis"]
    )  # the shown words, while no engineer decided it
    assert c1 in TC.waiting(v)
    assert (
        c1["we_ask"] == LINES[0]["comment"]
    )  # the point is kept whole: nothing dropped, nothing reworded


def test_a_clean_quote_typo_finding_is_not_labelled(world):
    v = _view()
    for n in (2, 3):
        assert HQ.READING_NOTE not in (_point(v, n)["code_note"] or "")
        c = _comment(v, n)
        assert not c.get("to_confirm") and HQ.READING_WORDS not in (
            c.get("basis") or ""
        )


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_low_confidence_recognised_page_labels_a_wording_finding(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _store(
        [
            _held(1, page=3, quote="Shell line tag AB-1234 carbon steel", field="Tag format",
                  comment="The tag number format of AB-1234 is wrong."),
            # a finding about what the paper states, on the same page: the team note only, never held
            _held(2, page=3, quote="Shell line tag AB-1234 carbon steel", field="Shell material",
                  comment="Confirm the shell material grade against the material table."),
            # a wording finding on a clean quote of a page the paper's own text gave (page 5), although a garbled quote stands on it:
            # another quote on the page never holds it
            _held(3, page=5, quote="Design pressure 15 barg per tag CD-5678", field="Tag format",
                  comment="The tag number format of CD-5678 does not follow the project format."),
            _held(4, page=5, quote=GARBLED, field="Coating note", comment="State who owns the protection works."),
            # a wording finding on a CLEAN quote of a page the recognition read with GOOD confidence: never in doubt
            _held(5, page=6, quote="Shell line tag EF-9012 carbon steel", field="Tag format",
                  comment="The tag number format of EF-9012 is wrong."),
        ]
    )  # fmt: skip
    _recognised(3, 0.71)
    _recognised(6, 0.96)
    v = _view()
    c = _comment(v, 1)
    assert c["to_confirm"] == HQ.READING and HQ.READING_WORDS in c["basis"]
    # substantive findings whose own reading is in doubt: the team note, never held
    for n in (2, 4):
        assert HQ.READING_NOTE in _point(v, n)["code_note"] and not _point(v, n).get(
            "reading_doubt"
        )
        assert not _comment(v, n).get("to_confirm") and HQ.READING_WORDS not in (
            _comment(v, n).get("basis") or ""
        )
    # a wording finding whose own quote is clean, on a page not read by the recognition or read with good confidence: nothing
    for n in (3, 5):
        assert HQ.READING_NOTE not in (
            _point(v, n)["code_note"] or ""
        ) and not _comment(v, n).get("to_confirm")
    assert TC.reason_waiting(v) == TC.REASON_WAITING_READING


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_held_comment_is_not_issued_until_an_engineer_decides_and_counts_still_agree(
    world,
):
    v = _view()
    counts = C.counts_of(v)
    assert counts["points"] == counts["in_file"] + counts["not_issued"]  # N = M + K
    assert counts["reasons"][TC.REASON_WAITING_READING] == 1  # line 1, held
    assert TC.REASON_WAITING not in counts["reasons"]
    issued = [c for _part, c in C._issued(v)[0]]
    assert all(1 not in (c.get("lines") or [c["n"]]) for c in issued)
    # the engineer checks the page and accepts it: it is issued, without the label words
    r = world.post(
        f"{BASE}/decision",
        json={
            "run_id": RUN,
            "comment": _comment(v, 1)["n"],
            "part": "comment",
            "state": "accept",
        },
    )
    assert r.status_code == 200, r.text
    after = _view()
    c1 = _comment(after, 1)
    assert c1["decision"] and HQ.READING_WORDS not in (c1.get("basis") or "")
    assert any(1 in (c.get("lines") or [c["n"]]) for _p, c in C._issued(after)[0])
    counts = C.counts_of(after)
    assert counts["points"] == counts["in_file"] + counts["not_issued"]
    assert (
        TC.REASON_WAITING_READING not in counts["reasons"]
        and TC.REASON_WAITING not in counts["reasons"]
    )


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_team_file_says_how_many_comments_are_held_and_the_client_file_holds_none(
    world,
):
    team = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert team.status_code == 200, team.text
    cells = [
        str(x)
        for row in load_workbook(io.BytesIO(team.content))["Summary"].iter_rows(
            values_only=True
        )
        for x in row
        if x
    ]
    assert HQ.TEAM_WORDS.format(n=1, decided=0, waiting=1) in cells
    crs = world.get(f"{BASE}/sheet?run_id={RUN}&copy=crs")
    assert crs.status_code == 200, crs.text
    text = " ".join(
        str(x)
        for ws in load_workbook(io.BytesIO(crs.content))
        for row in ws.iter_rows(values_only=True)
        for x in row
        if x
    )
    assert (
        "correct the citation" not in text and HQ.READING_WORDS not in text
    )  # the held comment is in no row


def test_a_garbled_standard_name_is_never_listed_by_name(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _store(
        [
            *LINES,
            _placeholder(7, "XYZ B31A", 9, NOT_HELD[2]["quote"]),
            _placeholder(8, "INV-PUB 1234", 4, "as per INV-PUB 1234"),
        ]
    )
    _recognised(9, 0.95)  # page 9 was read by the local recognition
    v = _view()
    names = [d["name"] for d in v["not_held"]]
    assert "XYZ B31A" not in names and "XYZH4O02" not in names
    assert {
        HQ.unreadable_words(9, "XYZ B31A"),
        HQ.unreadable_words(10, "XYZH4O02"),
    } <= set(names)
    assert not any("page 3" in n for n in names)
    assert 'is not readable (read as "XYZ B31A")' in HQ.unreadable_words(
        9, "XYZ B31A"
    )  # the name as read is never lost
    assert (
        "INV-PUB 1234" in names
        and "Invented Public Standard" in names
        and "XYZ 77B" in names
    )  # a clean reading keeps its name
    cited = {c["n"]: c for c in v["cited_not_held"]}
    assert cited[7]["name"] == HQ.unreadable_words(9, "XYZ B31A")
    assert cited[7]["words"] == TC.CITED_WORDS.format(
        name=HQ.unreadable_words(9, "XYZ B31A")
    )
    assert cited[8]["name"] == "INV-PUB 1234"
    # the team file's first sheet lists the placeholders as the page does: the completeness check agrees
    team = client(PAPER, BOOK).get(f"{BASE}/sheet?run_id={RUN}")
    assert team.status_code == 200, team.text
    assert sorted(cited) == [
        7,
        8,
    ]  # every placeholder stays listed: every line still counted


def test_a_standard_name_is_unreadable_only_on_a_damage_sign():
    # real shapes the families' numbering reads, on a page of the recognition at good and at low confidence: kept as written
    for name in ("IEC 60079-10-1", "EN 10204 3.1", "EN 10204-3.1", "ASTM A106 Gr. B", "ASTM A105N", "ASTM A193 B7",
                 "ASME B36.10M", "SSPC-SP 10", "ABC-G-007", "B31.8", "B16.5", "API 5L", "ISO 15156", "NACE MR0175",
                 "XYZ 77B", "INV-PUB 1234"):  # fmt: skip
        assert not HQ.unreadable_name(
            name, f"AS PER {name}", page_low=False, recognised=True
        ), name
        assert not HQ.unreadable_name(
            name, f"AS PER {name}", page_low=True, recognised=True
        ), name
    # a damage sign on a page of the recognition: a number run into a letter, a body run into its series letter
    for name in ("IEC B77A", "ASMEB16.5", "ISOQ12944"):
        assert HQ.unreadable_name(
            name, f"PIPE {name}", page_low=False, recognised=True
        ), name
    # on a page the paper's own text gave, with a clean quote, a malformed name is the paper's own words: listed as written
    assert not HQ.unreadable_name(
        "IEC B77A", "pipe to IEC B77A", page_low=False, recognised=False
    )
    # a letter read between two digits is never readable
    assert HQ.unreadable_name(
        "XYZ 1O2", "as per XYZ 1O2", page_low=False, recognised=False
    )


def test_a_body_run_into_its_series_letter_counts_only_where_the_reading_is_in_doubt():
    """#2175 follow-up: "ASMEB16.5" on the paper's OWN text (its text layer, a Word file's text) is the paper's words (quote and name);
    on a page of the recognition, a picture reading or a page not known it is a damage sign. A letter between two digits is a slip
    on any page."""
    quote = "pipe flanges to ASMEB16.5 class 150"
    assert not HQ.garbled(quote, own_text=True)  # own text
    assert HQ.garbled(quote, recognised=True)  # recognition
    assert HQ.garbled(quote)  # a picture reading or an unknown page: in doubt
    assert HQ.garbled("as per XYZ 1O2", own_text=True)  # a slip on own text too
    assert not HQ.unreadable_name(
        "ASMEB16.5", quote, page_low=False, recognised=False, own_text=True
    )
    assert HQ.unreadable_name("ASMEB16.5", quote, page_low=False, recognised=False)
    assert HQ.unreadable_name("ASMEB16.5", quote, page_low=False, recognised=True)
    row = {
        "label": "Not met",
        "quote": quote,
        "comment": "Correct the citation ASMEB16.5 to the right number.",
        "page": 3,
    }
    assert HQ.about_words(row)
    assert not HQ._in_doubt(row, set(), set(), {3})  # own text
    assert HQ._in_doubt(row, set(), set(), set())  # a picture page (not in own text)
    assert HQ._in_doubt(row, {3}, set(), {3})
    # a spelling finding on a plain word (no number or code of its quote repeated) is never held
    plain = {
        "quote": "the vessle is painted",
        "comment": "Correct the spelling of vessle.",
    }
    assert not HQ.about_words(plain)


def test_only_a_text_layer_or_word_text_page_is_the_papers_own_text(monkeypatch):
    """A page read as a picture (AI picture reading), by the recognition or not known is never the paper's own text."""
    from app import aim_review_pages as AP

    monkeypatch.setattr(AP, "_library", lambda conn, paper: {})
    how = {
        1: AP.TEXT_LAYER,
        2: AP.TEXT_ONLY,
        3: AP.PICTURE,
        4: AP.RECOGNISED,
        5: AP.NOT_READ,
    }
    monkeypatch.setattr(AP, "_how", lambda n, lib: how[n])
    assert HQ.own_text_pages(None, "doc_inv", [1, 2, 3, 4, 5, None, 1]) == {1, 2}
    # decided: the picture page releases nothing, the text-layer page does
    quote = "pipe flanges to ASMEB16.5 class 150"
    base = {
        "label": "Not met",
        "quote": quote,
        "comment": "Correct the citation ASMEB16.5 to the right number.",
    }
    own = HQ.own_text_pages(None, "doc_inv", [1, 3])
    assert not HQ.reading_doubt({**base, "page": 1}, set(), set(), own)
    assert HQ.reading_doubt({**base, "page": 3}, set(), set(), own)


def _recognised(page: int, mean: float) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, needs_ocr, batch_no) VALUES (?, ?, '', 0, 1, 1)", (PAPER, page))  # fmt: skip
        conn.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, mean_conf, min_conf, box_count, seconds,"
            " recognised_at, batch_no, low_conf_boxes) VALUES (?, ?, ?, ?, 'inv-ocr', 'inv', 300, ?, 0.2, 40, 1.0, 'now', 1, 2)",
            (PAPER, page, CLEAN * 3, len(CLEAN) * 3, mean),
        )


def test_a_readable_name_on_a_recognised_page_is_kept_and_its_line_never_held(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _store([
        *LINES,
        _placeholder(7, "B31.8", 6, "PIPNG TO B318"),
        _placeholder(8, "IEC B77A", 7, "PIPE IEC B77A"),
    ])  # fmt: skip
    _recognised(6, 0.70)  # low confidence
    _recognised(7, 0.95)  # read by the recognition, confidence not low
    names = [
        {"name": "B31.8", "why": BN.WHY_CITED_NOT_HELD, "page": 6, "quote": "PIPNG TO B318"},
        {"name": "IEC B77A", "why": BN.WHY_CITED_NOT_HELD, "page": 7, "quote": "PIPE IEC B77A"},
    ]  # fmt: skip
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET not_held_json = ? WHERE run_id = ?",
            (json.dumps(names), RUN),
        )
    v = _view()
    listed = [d["name"] for d in v["not_held"]]
    assert (
        "B31.8" in listed
        and "IEC B77A" not in listed
        and HQ.unreadable_words(7, "IEC B77A") in listed
    )
    cited = {c["n"]: c["name"] for c in v["cited_not_held"]}
    assert cited == {7: "B31.8", 8: HQ.unreadable_words(7, "IEC B77A")}
    with db.connect() as conn:
        d = HQ.decide(
            conn, aim_review_store.run(conn, RUN), aim_review_store.lines(conn, RUN)
        )
    assert (
        7 not in d["reading"] and 8 in d["reading"]
    )  # the cited line is held only for a name that is not readable


def test_the_waiting_reason_speaks_of_a_garbled_reading_only_where_one_is_held():
    confirm = {"n": 1, "to_confirm": "not_applying"}
    assert (
        TC.reason_waiting({"confirmations": [confirm], "comments": []})
        == TC.REASON_WAITING
    )
    held = {"n": 2, "to_confirm": HQ.READING}
    assert (
        TC.reason_waiting({"confirmations": [confirm], "comments": [held]})
        == TC.REASON_WAITING_READING
    )
    decided = {**held, "decision": {"state": "accept"}}
    assert (
        TC.reason_waiting({"confirmations": [confirm], "comments": [decided]})
        == TC.REASON_WAITING
    )


# ------------------------------------------------------------------------------------------------ U8


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_an_unrelated_held_clause_is_resourced_as_engineering_judgment(world):
    v = _view()
    p5 = _point(v, 5)
    assert p5["source"] == K.JUDGMENT_SOURCE
    assert (
        p5["standard"] == "" and p5["clause"] == "" and p5["book_document_id"] is None
    )
    assert (
        f"{HQ.NOT_ABOUT_NOTE}: STD-X clause 4.5" in p5["code_note"]
    )  # the book and clause: team note only
    c5 = _comment(v, 5)
    assert c5["rule_says"] == K.JUDGMENT_RULE_SAYS
    assert "STD-X" not in c5["rule_says"] and "4.5" not in c5["rule_says"]
    assert (
        c5["severity"] == K.CLARIFY and c5["basis"] == K.BASIS_QUESTION
    )  # a Question stays one; never "Must fix" on the clause
    # the same finding raised as an AI opinion is engineering advice, never the clause's verdict
    as_opinion = {**_point(v, 5), "label": "AI opinion", "shown_label": "AI opinion"}
    assert K.point_class({k: x for k, x in as_opinion.items() if k != "missing"}) == (
        K.RECOMMEND,
        K.BASIS_ADVICE,
    )
    assert (
        c5["title"] == "Scope of cathodic works"
    )  # never the unrelated clause's topic


def test_a_related_held_clause_is_kept(world):
    v = _view()
    p6 = _point(v, 6)
    assert (
        p6["source"] == K.HELD and p6["standard"] == "STD-X" and p6["clause"] == "4.6"
    )
    assert "STD-X clause 4.6" in _comment(v, 6)["rule_says"]
    assert HQ.NOT_ABOUT_NOTE not in (p6["code_note"] or "")


def test_a_run_whose_checklist_is_not_stored_is_not_judged(temp_db):  # noqa: F811
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(RUN, LINES)  # no checklist row for its key and sha256
    assert _point(_view(), 5)["source"] == K.HELD


# ------------------------------------------------------------------------------------------------ the way back, signed reviews


def _main_view(monkeypatch) -> dict:
    """The view as main builds it: the rule does not exist."""
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_HELD_QUALITY)
    with monkeypatch.context() as m:
        m.setattr(K, "CARD_RULES", old)
        m.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        m.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        return _view()


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_switch_off_is_main(world, monkeypatch):
    main = _main_view(monkeypatch)
    monkeypatch.setattr(settings, "aim_held_quality_enabled", False)
    off = _view()
    assert json.dumps(off, sort_keys=True, default=str) == json.dumps(
        main, sort_keys=True, default=str
    )
    assert not any(c.get("to_confirm") for c in off["comments"])
    assert _point(off, 5)["source"] == K.HELD and "XYZ B31A" in [
        d["name"] for d in off["not_held"]
    ]
    assert TC.reason_waiting(off) == TC.REASON_WAITING
    assert HQ.RULE not in K.rules_in_force()


def _files(c) -> tuple[dict, bytes]:
    team = c.get(f"{BASE}/sheet?run_id={RUN}")
    copy = c.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert team.status_code == 200 and copy.status_code == 200, (team.text, copy.text)
    with zipfile.ZipFile(
        io.BytesIO(team.content)
    ) as z:  # every part but the download time
        parts = {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}
    return parts, copy.content


def test_a_review_signed_before_this_rule_gives_the_same_bytes(world, monkeypatch):
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_HELD_QUALITY)
    with (
        monkeypatch.context() as before
    ):  # signed, and downloaded, while this rule did not exist
        before.setattr(K, "CARD_RULES", old)
        before.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        before.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        assert (
            world.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        )
        r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
        assert r.status_code == 200, r.text
        first = _files(world)
        seen = _view()
    assert _point(seen, 5)["source"] == K.HELD
    after = _view()  # today's code
    assert HQ.RULE not in after["signoff"]["signed"]["counts"]["card_rules"]
    assert _point(after, 5)["source"] == K.HELD and not any(
        c.get("to_confirm") for c in after["comments"]
    )
    assert (
        _files(world) == first
    )  # the team file and the contractor copy, byte for byte


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_review_signed_under_this_rule_gives_the_same_bytes_at_every_download(world):
    assert world.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(world)
    v = _view()
    assert HQ.RULE in v["signoff"]["signed"]["counts"]["card_rules"]
    assert (
        _comment(v, 1)["to_confirm"] == HQ.READING
        and HQ.READING_WORDS not in _comment(v, 1)["basis"]
    )
    assert _files(world) == first
    copy = load_workbook(io.BytesIO(first[1]))
    text = " ".join(
        str(x)
        for ws in copy
        for row in ws.iter_rows(values_only=True)
        for x in row
        if x
    )
    assert (
        HQ.READING_WORDS not in text
        and "STD-X clause 4.5" not in text
        and K.JUDGMENT_RULE_SAYS in text
    )

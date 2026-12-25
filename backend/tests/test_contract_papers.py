"""The contract's papers in the contract's own order, with the names its own index gives them, and an older revision marked (walk as a manager,
25 Dec 2026). INVENTED papers only."""

from __future__ import annotations

import pytest

from app import access
from app import contract_papers as C
from app import document_register_list as L
from tests.test_document_register_shown import CON, _doc, temp_db  # noqa: F401 - the fixture is used below

INDEX = """Invented Widget Project
CONTRACT No. AB001CD99
Contract Index
Page 1 of 2
CONTRACT INDEX \u2013 CONTRACT NO. AB001CD99
Schedule \u201cA\u201d General Terms
Appendix 1 \u2013 Insurances
Schedule \u201cB\u201d Job Specification and its Attachments
Attachment IA - Offices
Attachment II \u2013 Critical Milestones
Schedule \u201cC\u201d Price
Attachment I & II \u2013 Proposal Form
Attachment IIIC \u2013 Rates for Equipment
Annexure 1 to Att. V \u2013 Sample Guarantee"""


@pytest.mark.parametrize(("name", "page", "words"), [
    ("08c - SCHEDULE A - Att II - Manpower - Rev 04.pdf", "", "Schedule A, Attachment II"),
    ("10a - SCHEDULE C - Att I _ II - Proposal Form.pdf", "", "Schedule C, Attachment I & II"),
    ("09a - SCHEDULE B - Att I A - Offices.pdf", "", "Schedule B, Attachment I A"), ("X - SCHEDULE B - Attachment IA.pdf", "", "Schedule B, Attachment I A"),
    ("SCHEDULE K - ATTACHMENT III C-Rev 01.pdf", "", "Schedule K, Attachment III C"), ("SCHEDULE K - ATTACHMENT III C- Rates.pdf", "", "Schedule K, Attachment III C"),
    ("SCHEDULE K - Attachment II-Boats.pdf", "", "Schedule K, Attachment II"),
    ("SCHEDULE K - ATTCHMENT IV.pdf", "", "Schedule K, Attachment IV"), ("SCHEDULE M - Attachment V Exhibit III.pdf", "", "Schedule M, Attachment V, Exhibit III"),
    ("SCHEDULE A - APPENDIX 1.pdf", "", "Schedule A, Appendix 1"), ("Schedule E - Choice of Law.pdf", "", "Schedule E"),
    ("Widget Project.pdf", 'Widget Project\nTender No. AB001CD99\nSCHEDULE "C"\nATTACHMENT III C\nRates', "Schedule C, Attachment III C"),
    ("ANNEXURE I.pdf", "ANNEXURE I\nSCHEDULE C- ATTACHMENT V\nSAMPLE", "Schedule C, Attachment V, Annexure 1"),
    ("Widget Project.pdf", "The rates follow Paragraph 9 of SCHEDULE \u201cA\u201d and are inclusive.", None), ("Widget list.pdf", "", None),
])
def test_which_part_a_file_is(name, page, words):
    part = C.part_of([name], None, page)
    assert (part and part.words) == words


def test_a_part_named_at_the_foot_of_its_pages():
    foot = "Widget Project\nTender No. AB001CD99\nHourly rate\n1 Boat\n%s\nPage 1 of 9"
    assert C.part_of(["Widget Project.pdf"], None, foot, [foot % "ATTACHMENT III B TO SCHEDULE K", foot % "Attachment III B to Schedule \u201cK\u201d"]).words == "Schedule K, Attachment III B"
    assert C.part_of(["Widget list.pdf"], None, "", ["See Attachment I of Schedule K and Schedule M, Attachment II."]) is None  # points to others
    assert C.part_of(["Widget list.pdf"], None, "", ["See Attachment I of Schedule K.", "a", "b"]) is None  # on one page only


def test_the_contracts_own_index_names_its_parts():
    names = {part.words: name for part, name in C.index_names([INDEX, "Invented Widget Project\nContract Index\nPage 2 of 2\nSchedule \u201cD\u201d Safety"]).items()}
    assert names == {
        "Schedule A": "General Terms", "Schedule A, Appendix 1": "Insurances", "Schedule B": "Job Specification", "Schedule B, Attachment I A": "Offices",
        "Schedule B, Attachment II": "Critical Milestones", "Schedule C": "Price", "Schedule C, Attachment I & II": "Proposal Form",
        "Schedule C, Attachment III C": "Rates for Equipment", "Schedule C, Attachment V, Annexure 1": "Sample Guarantee", "Schedule D": "Safety"}
    assert C.index_names(["Schedule A General Terms"]) == {}


def _rows(ids, **more):
    return {r["document_id"]: r for r in _page(ids, **more)["rows"]}


def _page(ids, **more):
    return L.listing(access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids)), button="contract", **{"sort": "title", **more})


@pytest.fixture()
def contract(temp_db):  # noqa: F811
    _doc("b6", "09 - SCHEDULE B - Job Specification- Rev 06.pdf", "", role=CON)
    _doc("b7", "Schedule B - Job Specification- Rev 07.pdf", "", role=CON)
    _doc("b7x", "SCHEDULE B JOB SPECIFICATION - Rev 07.pdf", "", role=CON)
    _doc("b2", "SCHEDULE B - Attachment II - Rev 01.pdf", "", role=CON)
    _doc("b9", "09k - SCHEDULE B - Att IX - Matrix of duties - Rev 00.pdf", "", role=CON)
    _doc("a1", "SCHEDULE A - APPENDIX 1 - Rev 03.pdf", "", role=CON)
    _doc("index", "Widget Project - Contract Index.pdf", INDEX, role=CON)
    return ["b6", "b7", "b7x", "b2", "b9", "a1", "index"]


def test_the_newest_revision_first_and_the_older_one_marked(contract):
    page = _page(contract)
    assert [r["document_id"] for r in page["rows"] if r["part"]] == ["a1", "b7", "b7x", "b6", "b2", "b9"]
    rows = _rows(contract)
    assert rows["b6"]["older_than"] == {"document_id": "b7", "revision": "07"} and rows["b6"]["also_held"] == []
    assert rows["b7"]["older_than"] is None and rows["b7"]["also_held"] == ["b7x"]
    assert rows["b6"]["state"] is None  # nothing says which one governs
    assert rows["b7"]["title"] == "Schedule B: Job Specification" and rows["a1"]["title"] == "Schedule A, Appendix 1: Insurances"
    assert rows["b9"]["title"] == "Schedule B, Attachment IX: Matrix of duties"  # not in the index: its own words
    assert rows["a1"]["where"]["title"] == C.WHERE_INDEX


def test_a_search_never_puts_the_older_revision_first_and_finds_a_part_by_its_name_in_the_index(contract):
    found = [r["document_id"] for r in _page(contract, q="job specification", sort="best")["rows"]]
    assert found.index("b6") > max(found.index("b7"), found.index("b7x"))
    assert [r["document_id"] for r in _page(contract, q="insurance", sort="best")["rows"]] == ["a1"]


def test_different_papers_are_never_one_part(contract):
    more = {"n1": "SCHEDULE B - Attachment 1 - Offices - Rev 01.pdf", "n2": "SCHEDULE B - Attachment 2 - Fencing - Rev 03.pdf", "n13": "SCHEDULE B - Attachment XIII - Paint - Rev 01.pdf",
            "xa": "SCHEDULE B - Appendix A - Rev 01.pdf", "xb": "SCHEDULE B - Appendix B - Rev 02.pdf", "ea": "SCHEDULE B - Exhibit A - Rev 01.pdf", "eb": "SCHEDULE B - Exhibit B - Rev 01.pdf",
            "hc": "SCHEDULE B - ATTACHMENT VIII-C - Rates for Boats - Rev 01.pdf", "hd": "SCHEDULE B - ATTACHMENT VIII-D - Rates for Cranes - Rev 02.pdf",
            "s1": "SCHEDULE B - Section 1.1 - Rev 01.pdf", "s2": "SCHEDULE B - Section 1.2 - Rev 02.pdf",
            "d1": "SCHEDULE B - Attachment 4.1 - Rev 01.pdf", "d2": "SCHEDULE B - Attachment 4.2 - Rev 02.pdf", "no5": "SCHEDULE B - Attachment No. 5 - Rev 01.pdf", "ie": "SCHEDULE B - Attachment VII E - Rev 01.pdf",
            "if": "SCHEDULE B - Attachment VII F - Rev 02.pdf", "open": "SCHEDULE B - Attachment (new) - Rev 01.pdf", "p1": "SCHEDULE B - Part 1 - Scope - Rev 01.pdf", "am": "Amendment 2 to SCHEDULE B - Rev 01.pdf", "pay": "Payment schedule a summary.pdf", "hire": "Schedule B - Rope hire - Rev 01.pdf"}
    for i, name in more.items():
        _doc(i, name, "", role=CON)
    rows = _rows([*contract, *more])
    assert [rows[i]["part"] for i in more] == [
        "Schedule B, Attachment I", "Schedule B, Attachment II", "Schedule B, Attachment XIII", "Schedule B, Appendix A", "Schedule B, Appendix B",
        "Schedule B, Exhibit A", "Schedule B, Exhibit B", "Schedule B, Attachment VIII C", "Schedule B, Attachment VIII D",
        "Schedule B, Section 1.1", "Schedule B, Section 1.2", "Schedule B, Attachment 4.1", "Schedule B, Attachment 4.2", "Schedule B, Attachment V", "Schedule B, Attachment VII E", "Schedule B, Attachment VII F", None, "Schedule B, Part 1", "Schedule B, Amendment 2", None, "Schedule B"]
    assert all(rows[i]["older_than"] is None and rows[i]["also_held"] == [] for i in more)
    assert rows["hire"]["title"] == "Schedule B: Rope hire" and rows["n13"]["title"] == "Schedule B, Attachment XIII: Paint"


def test_a_second_contract_with_the_same_part_leaves_a_paper_without_a_number_alone(contract):
    _doc("other", "Schedule B - Rev 09.pdf", "CONTRACT No. ZZ777YY55\nBoats", role=CON)
    rows = _rows([*contract, "other"])
    assert rows["other"]["title"] == "Schedule B" and rows["other"]["older_than"] is None  # this index does not name it
    assert rows["b7"]["older_than"] is None and rows["b6"]["older_than"] is None  # nothing says whose they are
    assert rows["a1"]["title"] == "Schedule A, Appendix 1: Insurances"  # only one contract holds an Appendix 1


def test_a_word_file_shows_the_revision_of_its_name_and_a_shortened_name_is_the_same_paper(contract):
    _doc("g0", "21 - SCHEDULE K - Furn_r  Boats - Rev 00.docx", role=CON)
    _doc("g2", "SCHEDULE K - Furniture and Boats - Rev 02.pdf", "CONTRACT No. AB001CD99", role=CON)
    rows = _rows([*contract, "g0", "g2"])
    assert rows["g0"]["revision"] == "00" and "revision" not in rows["g0"]["flags"]
    assert rows["g0"]["older_than"] == {"document_id": "g2", "revision": "02"}


def test_papers_of_two_contracts_are_never_compared(temp_db):  # noqa: F811
    _doc("one", "SCHEDULE C - Attachment V - Rev 02.pdf", "CONTRACT No. AB001CD99\nRates", role=CON)
    _doc("two", "ZZ777YY55 SCHEDULE C - Attachment V - Rev 00.pdf", "", role=CON)
    _doc("unknown", "Schedule C Attachment V - Rev 01.pdf", "", role=CON)
    assert all(r["older_than"] is None for r in _rows(["one", "two", "unknown"]).values())  # two contracts held: one without a number is neither's
    assert _rows(["one", "unknown"])["unknown"]["older_than"] == {"document_id": "one", "revision": "02"}


def test_the_contracts_parts_stand_before_the_papers_beside_it(contract):
    _doc("minutes", "Boat minutes.pdf", "", role=CON)
    ids = [r["document_id"] for r in _page([*contract, "minutes"])["rows"]]
    assert ids[0] == "a1" and set(ids[-2:]) == {"minutes", "index"}


def test_two_files_of_an_older_revision_are_one_paper_too(contract):
    _doc("b6x", "SCHEDULE B JOB SPECIFICATION - Rev 06.pdf", "", role=CON)
    rows = _rows([*contract, "b6x"])
    assert rows["b6"]["also_held"] == ["b6x"] and rows["b6x"]["also_held"] == ["b6"] and rows["b6x"]["older_than"]["revision"] == "07"


def test_a_scanned_page_is_read_from_its_recognised_words(contract):
    _doc("scan", "Widget Project.pdf", "", role=CON)
    with L.connect() as c:
        c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no) VALUES ('scan',1,?,1,'e','m',150,1,1.0,'x',0)", ('SCHEDULE "C"\nATTACHMENT III C\nRates',))
    assert _rows([*contract, "scan"])["scan"]["part"] == "Schedule C, Attachment III C"


def test_a_paper_the_person_may_not_open_neither_marks_nor_names(contract):
    rows = _rows(["b6", "a1"])
    assert rows["b6"]["older_than"] is None and rows["a1"]["title"] == "Schedule A, Appendix 1"


def test_a_search_says_which_word_is_missing(contract):
    page = _page(contract, q="job specification bananas", sort="best")
    assert page["partial_match"] and page["missing_words"] == [{"word": "bananas", "papers": page["total"]}]


def test_a_copy_set_aside_is_said_once(contract):
    from app import db, document_copies

    with db.connect() as conn:
        assert document_copies.set_aside(conn, "b7x", "b7", difference="none", actor=(None, "admin"))
    seen = {r["document_id"]: r for r in L.all_rows(access.AccessScope(user_id=None, allowed_document_ids=frozenset(contract)), with_kept_apart=True)}
    assert seen["b7"]["also_held"] == [] and seen["b7"]["part"] and [c["id"] for c in seen["b7"]["copies"]] == ["b7x"]
    assert seen["b7x"]["part"] is None and seen["b6"]["older_than"]["document_id"] == "b7"

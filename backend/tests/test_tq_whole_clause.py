"""A clause that runs over a page is given whole (23 Dec 2026: only the first half of the contract's order of precedence was ever read, and which paper
controls stood in the second). Invented words only; no model, no network."""

from __future__ import annotations

import pytest

from app import technical_query_cited as TC

FIRST = """INVENTED AGREEMENT
11 PAPERS
11.1 Order of Papers
The invented papers are read together. If they differ, and subject to Sub-
Article 2.2 of this BOOK, the order of the invented papers is
Page 28 of 40"""
SECOND = """INVENTED AGREEMENT
29
as follows:
11.1.1 This BOOK
11.1.2 Drawing list
11.1.3 Pump papers of the shed
If they differ within one invented paper, the stricter one controls.
11.2 Notices
Invented notices are sent by post."""
PAGES = [(27, "10.4 Invented Tools\nTools are kept dry."), (28, FIRST), (29, SECOND), (30, "12 END\nNothing more.")]


def test_the_whole_clause_with_its_list_and_its_last_sentence():
    assert "stricter one controls" not in TC.find_clause(PAGES, "11.1")["text"]
    got = TC.whole_clause(PAGES, "11.1")
    assert got["text"].startswith("11.1 Order of Papers") and got["text"].endswith("the stricter one controls.")
    assert "Article 2.2 of this BOOK" in got["text"] and "11.1.2 Drawing list" in got["text"] and "Notices" not in got["text"]
    assert (got["page"], got["page_end"], got["shortened"]) == (28, 29, False)
    assert " ".join(got["text"].split()) in " ".join(f"{FIRST} {SECOND}".split())  # word for word as the pages print it


def test_a_neighbour_goes_on_over_the_page_but_without_its_sub_clauses_and_a_long_one_says_it_is_cut():
    near = TC.whole_clause(PAGES, "11.1", inside=False)
    assert near["text"].endswith("as follows:") and near["page_end"] == 29
    cut = TC.whole_clause(PAGES, "11.1", 150)
    assert cut["shortened"] and len(cut["text"]) <= 151
    assert TC.whole_clause(PAGES, "11.2")["text"] == "11.2 Notices\nInvented notices are sent by post." and TC.whole_clause(PAGES, "17.3") is None


@pytest.fixture
def paged(monkeypatch):
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: PAGES)


def _found(text, page=28, **kw):
    return {"document_id": "d", "page_start": page, "page_end": page, "text": text, **kw}


def test_a_found_passage_that_stops_inside_a_sentence_at_the_foot_of_its_page_gets_its_rest(paged):
    half = "If they differ, and subject to Sub- Article 2.2 of this BOOK, the order of the invented papers is"
    got = TC.run_on(None, _found(half))
    assert got["page_end"] == 29 and got["text"].startswith(half) and got["text"].endswith("the stricter one controls.")
    assert got["text"] in " ".join(f"{FIRST} {SECOND}".split())


@pytest.mark.parametrize("passage", [
    _found("The invented papers are read together."),  # a whole sentence
    _found("INVENTED"),  # it stops at the top of the page: the next passage is there to be found
    _found("12 END", page=30),  # the last page
    _found("words that are not there"),
    _found("| cell | order of the invented papers is"),
    _found("the order of the invented papers is", cited="11.1"),
])  # fmt: skip
def test_any_other_passage_stays_as_it_was_found(paged, passage):
    assert TC.run_on(None, passage) == passage


RATE = [
    (52, "INVENTED BOOK\n24.3 Late Sheds\nThis part speaks of late sheds.\nPage 52 of 60"),
    (53, "INVENTED BOOK\n24.3.1 Rate\nFor each late week the maker pays:\n1 % in the first two weeks.\nPage 53 of 60"),
    (54, "INVENTED BOOK\n2 % in the next three weeks.\n3 % after that, and no more than 9 % in all.\n24.3.2 Notice\nOTHER words of a notice."),
]


@pytest.mark.parametrize("found", [_found("2 % in the next three weeks. 3 % after that, and no more than 9 % in all.", page=54), _found("3 % after that, and no more than 9 % in all.", page=54)])
def test_a_passage_from_the_second_half_of_a_clause_gets_its_beginning(monkeypatch, found):
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: RATE)
    got = TC.begun(None, found)
    assert got["page_start"] == 53 and got["page_end"] == 54 and got["text"].startswith("24.3.1 Rate For each late week") and got["text"].endswith("9 % in all.")
    assert got["text"] in " ".join(" ".join(t for _n, t in RATE).split())  # word for word as the pages print it


def test_a_first_half_that_ends_with_a_full_stop_gets_the_next_page_too(monkeypatch):
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: RATE)
    got = TC.run_on(None, _found("For each late week the maker pays: 1 % in the first two weeks.", page=53))
    assert got["page_end"] == 54 and got["text"].endswith("9 % in all.") and "OTHER" not in got["text"]


@pytest.mark.parametrize("found", [
    _found("24.3.2 Notice OTHER words of a notice.", page=54), _found("OTHER words of a notice.", page=54), _found("24.3.1 Rate For each late week", page=53),
    _found("words that are not there", page=54), _found("2 % in the next three weeks.", page=54, cited="24.3.1"), _found("| 2 % in the next", page=54)])  # fmt: skip
def test_a_passage_that_opens_its_own_clause_gets_nothing_in_front(monkeypatch, found):
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: RATE)
    assert TC.begun(None, found) == found


@pytest.mark.parametrize("second", ["New words of a page that shows no number.", "9.9 Other Part\nNew words of a page.", "APPENDIX A PUMPS\nNew words of a page."])
def test_a_page_not_shown_to_be_the_clauses_gets_nothing_of_it(monkeypatch, second):
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: [(1, "4.1 Paint\nSheds are painted."), (2, second)])
    found = _found("New words of a page", page=2)
    assert TC.begun(None, found) == found


HEADS = ["INVENTED BOOK", "INVENTED BOOK\nOF THE YARD\nPART TWO\nIssue of spring"]


@pytest.mark.parametrize("head", HEADS)
@pytest.mark.parametrize("second", [
    "4.2 Bolts\nBolts are dry.", "APPENDIX A PUMPS\nPumps are green here.\n1.1 Scope\nOTHER", "APPENDIX A PUMPS\nPumps are green here.\n4.2 Bolts\nOTHER", "GENERAL NOTES\nPumps are green here.\n4.2 Bolts\nOTHER",
    "TABLE 7 - LOADS\nPumps are green here.\n4.2 Bolts\nOTHER", "Pumps are green here.", "ATTACHMENT 2\nPumps are green here.\n4.1.1 Bolts are blue\nOTHER"])  # fmt: skip
def test_under_a_running_header_nothing_of_another_part_is_taken(monkeypatch, head, second):
    pages = [(1, f"{head}\n4.1 Paint\nSheds of the yard are painted twice.\nPage 1 of 9"), (2, f"{head}\n{second}\nPage 2 of 9"), (3, f"{head}\n4.3 Nuts\nNuts are dry.\nPage 3 of 9")]
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: pages)
    for found, give in ((_found("Sheds of the yard are painted twice.", page=1), TC.run_on), (_found("Pumps are green here.", page=2), TC.begun)):
        assert give(None, found) == found


@pytest.mark.parametrize("head", HEADS)
def test_a_running_header_of_any_height_does_not_hide_the_clauses_other_half(monkeypatch, head):
    pages = [(no, "\n".join([head, *said.split("\n")[1:]])) for no, said in RATE]
    monkeypatch.setattr(TC, "_part_pages", lambda _c, _d: pages)
    assert TC.run_on(None, _found("1 % in the first two weeks.", page=53))["text"].endswith("9 % in all.")
    assert TC.begun(None, _found("3 % after that, and no more than 9 % in all.", page=54))["text"].startswith("24.3.1 Rate")


@pytest.mark.parametrize("after", [
    "4.2 Rules for Zone 2\nOTHER", "4.2 Valves of Class 150\nOTHER", "6.1 Steel\nOTHER", "APPENDIX A PUMPS\n1.1 Scope\nOTHER", "1.1 Scope of Forms\nOTHER",
    "Attachment 2\nOTHER", "5 NOTICES\nOTHER words are here."])  # fmt: skip
@pytest.mark.parametrize("over", ["\n", None])
def test_nothing_of_another_clause_or_part_is_ever_taken(monkeypatch, after, over):
    body = "4.1 Paint of Sheds\nSheds are painted, and the paint is kept by his"
    pages = [(1, body + "\n" + after)] if over else [(1, body), (2, after)]
    got = TC.whole_clause(pages, "4.1")
    assert over and after.startswith("Attachment") or "OTHER" not in got["text"] and got["page_end"] == 1  # a bare title on its own page may be a list's
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: pages)
    assert over or "OTHER" not in TC.run_on(None, _found("the paint is kept by his", page=1))["text"]


def test_a_running_part_title_and_a_page_number_do_not_end_a_clause():
    pages = [(1, "SCHEDULE A\n4.1 Paint of Sheds\nThe paint is kept by the\n12"), (2, "SCHEDULE A\n13\nInvented Works\nowner in the shed.\n4.2 Tools\nOTHER")]
    got = TC.whole_clause(pages, "4.1")
    assert got["text"].endswith("owner in the shed.") and got["page_end"] == 2


def test_the_rest_is_kept_only_where_nothing_found_is_lost(monkeypatch):
    from app import technical_queries as tq

    found = {"document_id": "d", "page_start": 1, "page_end": 2, "text": "first half second half"}
    monkeypatch.setattr(tq, "_titled", lambda _c, _p, where: where)
    monkeypatch.setattr(tq, "_matched_clause", lambda *_a: "4.1")
    monkeypatch.setattr(tq, "_begin_write", lambda _c: None)
    monkeypatch.setattr(tq, "_store_row", lambda _c, _q, passage, quote, *_a: (passage["page_end"], quote))
    for name in ("technical_query_tables.joined", "technical_query_entries.widened"):
        monkeypatch.setattr(f"app.{name}", lambda _c, p: p)
    monkeypatch.setattr(TC, "run_on", lambda _c, p: {**p, "text": p["text"] + " and its rest", "page_end": 3})
    monkeypatch.setattr(TC, "begun", lambda _c, p: p)
    for whole, kept in (("second half and its rest", (2, "first half")), ("first half second half and its rest", (3, "first half second half and its rest"))):
        monkeypatch.setattr(tq, "_verbatim_quote", lambda _c, _d, _s, end, _t, whole=whole: whole if end == 3 else "first half")
        assert tq.store_found(None, "q", found, terms=[], found_for=None) == kept


LISTS = [
    "11.1 Order of Papers\nThese papers apply in descending order:\nSchedule A\nSchedule B\nThe stricter one controls.",
    "11.1 Order of Papers\nPaint is given by the colours of\nATTACHMENT 5 and it is used unless COMPANY agrees.",
    '11.1 Order of Papers\nPaint is given by Sub-Article 10.7 of this\nSCHEDULE "A" and it is used unless COMPANY agrees.',
    "11.1 Order of Papers\nThe thickness is as below and\n1.5\nCarbon Steel Plate\n20\n2.0\nStainless Steel Plate\n30\nfor all sheds, only when approved.",
    "11.1 Order of Papers\nValues:\n3.5\nMaximum Shed Pressure\nand they are kept.",
]


@pytest.mark.parametrize("body", LISTS)
@pytest.mark.parametrize("cut", [None, 2, 3])
def test_a_list_a_table_or_a_wrapped_sentence_inside_the_clause_does_not_end_it(body, cut):
    lines = body.splitlines()
    after = ["11.2 Notices of Works", "Invented notices."]
    pages = [(1, "\n".join([*lines, *after]))] if cut is None else [(1, "\n".join(lines[:cut])), (2, "\n".join([*lines[cut:], *after]))]
    assert TC.whole_clause(pages, "11.1")["text"] == body


def test_numbers_and_titles_on_lines_of_their_own_are_its_list():
    second = "11.1.1\nSchedule A\n11.1.2\nSchedule B\nThe stricter one controls.\n11.2\nNotices of Works\nOTHER"
    got = TC.whole_clause([(1, "11.1 Order of Papers\nThey apply in this order:"), (2, second)], "11.1")
    assert got["text"].endswith("The stricter one controls.")


@pytest.mark.parametrize("nxt", [
    ["APPENDIX B\nOTHER one.", "APPENDIX B\nOTHER two."], ["Appendix B - Pump List\nOTHER"], ["6 NOTICES\nOTHER"], ["1 GENERAL\nOTHER"], ["5. Notices\nOTHER"],
    ["1. INTRODUCTION\nOTHER"], ["TABLE OF CONTENTS\nOTHER"], ["GENERAL NOTES\nOTHER is fine."], ["7 PAINTING\nOTHER"], ["APPENDIX-A\nOTHER"]])  # fmt: skip
def test_a_finished_clause_takes_nothing_from_a_page_that_is_not_shown_to_be_its_own(nxt):
    pages = [(1, "4.1 Paint of Sheds\nSheds are painted in the invented colour."), *enumerate(nxt, 2)]
    got = TC.whole_clause(pages, "4.1")
    assert "OTHER" not in got["text"] and got["page_end"] == 1


def test_a_finished_paragraph_goes_on_where_the_next_number_shows_that_the_page_is_the_same_clauses():
    pages = [(1, "4.1 Paint of Sheds\nSheds are painted."), (2, "They are painted twice, and\n4.2 Tools of the shed\nOTHER")]
    assert TC.whole_clause(pages, "4.1")["text"].endswith("painted twice, and")


def test_a_clause_is_never_shorter_than_it_was_found():
    for body in LISTS:
        page = [(1, body + "\n11.2 Notices of Works\nInvented notices.")]
        assert TC.whole_clause(page, "11.1")["text"].startswith(TC.find_clause(page, "11.1")["text"])


STEEL = "The invented steel shall be kept dry and painted in the shed of the works"


@pytest.mark.parametrize("body,number,text", [
    (f"SCHEDULE A\n5.1 Tools\nTools are dry.\n5.2 {STEEL}.\n5.3 {STEEL}.", "5.2", f"5.2 {STEEL}."),
    (f"5.1 {STEEL} of Grade A\n5.2 {STEEL}.\n5.3 {STEEL}.", "5.2", f"5.2 {STEEL}."),
    ("5.1 Steel of Sheds\nThe steel shall be Grade A\n5.2 Paint of Sheds\nOTHER", "5.1", "5.1 Steel of Sheds\nThe steel shall be Grade A"),
    ("5.1 Papers of Sheds\n- Schedule C\n- Schedule A\n5.2 Tools of Sheds\nOTHER", "5.1", "5.1 Papers of Sheds\n- Schedule C\n- Schedule A"),
    ("5.1 Papers of Sheds\nThe shed is dry; and\n5.2 Painting\nOTHER", "5.1", "5.1 Papers of Sheds\nThe shed is dry; and"),
    ("5.9 Papers of Sheds\nThe shed is dry; and\n6.1 Painting of Sheds\nOTHER", "5.9", "5.9 Papers of Sheds\nThe shed is dry; and"),
    ("5.1 Papers of Sheds\nBolts are in accordance with GI\n2.710 (Invented Bolts) and are dry.\n5.2 Tools of Sheds", "5.1",
     "5.1 Papers of Sheds\nBolts are in accordance with GI\n2.710 (Invented Bolts) and are dry."),
])  # fmt: skip
def test_a_capital_a_a_paper_number_and_a_short_title(body, number, text):
    assert TC.whole_clause([(1, body)], number)["text"] == text


def test_a_passage_that_stops_at_a_colon_gets_its_list_also_when_the_last_line_is_short_or_the_page_has_a_long_foot(monkeypatch):
    foot = "\n".join(f"Frame line {n}" for n in range(9))
    pages = [(28, f"11.1 Order of Papers\nThey apply in the following order of\nthe list:\n{foot}"), (29, SECOND)]
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: pages)
    got = TC.run_on(None, _found("They apply in the following order of the list:"))
    assert got["page_end"] == 29 and got["text"].endswith("the stricter one controls.")
    assert got["text"] in " ".join(" ".join(t for _n, t in pages).split())


def test_a_book_that_numbers_its_clauses_above_99_is_read_like_any_other(monkeypatch):
    pages = [(1, "302.3 Invented Limits\nThe limits of the shed are as follows:\n302.3.5 Limits of Bolts\nBolts are dry.\n302.3.6 Limits of Lids\nLids are dry.\n302.4 Tools of Sheds\nOTHER")]
    assert TC.whole_clause(pages, "302.3.5")["text"] == "302.3.5 Limits of Bolts\nBolts are dry."
    assert TC.whole_clause(pages, "302.3")["text"].endswith("Lids are dry.")
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: pages)
    assert TC.run_on(None, _found("The limits of the shed are as follows:", page=1))["text"].endswith("Lids are dry.")
    for above in ("", "3 DESIGN RULES\n"):  # no clause, or only a chapter, stands above the passage on its page
        later = [(2, f"{above}The loads are limited as follows:\n(a) one,\n(b) two.\n302.3.6 Limits of Lids\nOTHER\n303 TOOLS\nOTHER")]
        monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc, later=later: later)
        assert TC.run_on(None, _found("The loads are limited as follows:", page=2))["text"].endswith("(b) two.")


@pytest.mark.parametrize("first,second", [("250.102", "250.104"), ("4.101", "4.102"), ("6.101.1", "6.101.2"), ("6.99", "6.100"), ("22.101", "22.102"), ("302.3.5", "302.3.6")])
@pytest.mark.parametrize("own_words", ["Bolts of Sheds\nBolts are dry.", "Bolts of the shed are kept dry and are painted in\nthe invented colour of the works."])
def test_clause_numbers_above_99_end_a_clause_like_any_other(monkeypatch, first, second, own_words):
    pages = [(1, f"{first} {own_words}\n{second} Lids of Sheds\nOTHER")]
    assert TC.whole_clause(pages, first)["text"] == f"{first} {own_words}"
    colon = [(1, f"{first} Bolts of Sheds\nBolts are as follows:\n(a) one.\n{second} Lids of Sheds\nOTHER")]
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: colon)
    assert TC.run_on(None, _found("Bolts are as follows:", page=1))["text"].endswith("(a) one.")

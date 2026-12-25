"""The register finds title, issue date, revision and kind on the paper itself or in the contract's own document list, and tells copies,
editions and real questions apart. Invented names and numbers."""

from __future__ import annotations

import time

import pytest

from app import access, db
from app import document_index as X
from app import document_register_list as L
from app import document_register_shown as shown
from app import document_same_number as N
from app.config import settings
from app.db import connect

CON, STD, SUP = "CONTRACT_DOCUMENT", "COMPANY_STANDARD", "SUPPORTING_DOCUMENT"


def _n(code: str, i: int, sheet: str = "") -> str:
    return f"999999X-9999-{code}-9999-{i:04d}{sheet}"


LIST_PAGE = "Discipline\nTitle\nDocument Reference\n" + "".join(
    f"Widgets\nWIDGET DATASHEET PART {i}\nFOR STATION Z\n{_n('SP', i)}\n" for i in range(1, 6)) + "Page 4 of 9\nWidgets\nWIDGET STORY\n" + _n("SP", 6)


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "reads.sqlite")
    monkeypatch.setattr(settings, "document_register_enabled", True)
    for module, name in ((shown, "_READ"), (X, "_CACHE"), (N, "_CACHE")):
        monkeypatch.setattr(module, name, {})
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _doc(doc_id: str, filename: str, role: str | None, *pages: str, status: str = "ready") -> str:
    with connect() as c:
        c.execute("INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, indexed_at)"
                  " VALUES (?, ?, ?, 1, 'x.pdf', ?, '2026-01-01T00:00:00Z', ?)",
                  (doc_id, filename, doc_id, status, "2026-01-02T00:00:00Z" if status == "ready" else None))
        for n, page in enumerate(pages, 1):
            c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)", (doc_id, n, page, len(page)))
        c.execute("INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, ?, 'test')", (doc_id, role))
    return doc_id


def _rows(*ids: str) -> dict[str, dict]:
    return {r["document_id"]: r for r in L.all_rows(access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids)))}


def test_the_contracts_own_list_names_a_paper_that_cannot_be_read_yet():
    _doc("list", "SCHEDULE Z.pdf", CON, "", LIST_PAGE)
    _doc("p", f"{_n('SP', 2)}_00.pdf", CON, status="queued")
    row = _rows("list", "p")["p"]
    assert (row["title"], row["button"]) == ("WIDGET DATASHEET PART 2 FOR STATION Z", "datasheet")
    assert "document list, page 2" in row["where"]["title"]
    # a person who may not open the list is told nothing from it (rule 5), in the list and in the one-document answer alike
    alone = _rows("p")["p"]
    assert (alone["title"], alone["button"], alone["flags"]["title"]["state"]) == (None, "other", "waiting")
    assert L.kind_of("p", {"p"}) == "design" and L.kind_of("p", {"p", "list"}) == "datasheet"


def test_a_paper_that_prints_its_own_title_keeps_it():
    _doc("list", "SCHEDULE Z.pdf", CON, LIST_PAGE)
    _doc("p", f"{_n('SP', 2)}_00.pdf", CON, f"Rev. 00\nUncontrolled When Printed\nWIDGET PHILOSOPHY\nCONTRACTOR DOC NO: {_n('SP', 2)}\n")
    assert _rows("list", "p")["p"]["title"] == "WIDGET PHILOSOPHY"


def test_lists_that_disagree_or_run_over_furniture_name_nothing():
    other = LIST_PAGE.replace("WIDGET DATASHEET PART 3", "GADGET CALCULATION")
    got = X.merge([("a", 1, LIST_PAGE), ("b", 1, other)])
    assert X.key(_n("SP", 3)) not in got and got[X.key(_n("SP", 4))][0] == "WIDGET DATASHEET PART 4 FOR STATION Z"
    assert got[X.key(_n("SP", 6))][0] == "WIDGET STORY"  # the page line before it is not part of the title
    assert X.merge([("a", 1, "\n".join(LIST_PAGE.splitlines()[:12]))]) == {}  # too few numbers to be a list


def test_an_index_sheet_names_its_drawings_by_the_words_after_the_number():
    page = "INDEX\nDWG. No.\nDESCRIPTION\nREVISION\n" + "".join(f"{_n('PID', i)}\nWIDGET DRUM {i}\n00\n" for i in range(1, 7))
    got = X.merge([("a", 1, page)])
    assert X.lookup(got, _n("PID", 3, "-001"))[0] == "WIDGET DRUM 3" and X.lookup(got, _n("PID", 9, "-001")) is None
    assert X.index_rows(page.replace("INDEX\n", "NOTES\n")) == []


@pytest.mark.parametrize(("page", "title"), [
    ("Document Responsibility: Widgets\n99-SAMSS-999\nIssue Date: 14 December 2021\nNext Planned Update: 14 December 2026\nWidget Valves: Flanged\n©Co, 2021.", "Widget Valves: Flanged"),
    ("99-SAMSS-999\nIssue Date: 09 April 2023\nNext Revision: 06 June 2028 Instructions for Widgets\nand Gadgets\n© Co", "Instructions for Widgets and Gadgets"),
    ("99-SAMSS-999\nWidget Valves\n© Co", None),  # no issue line: not a running head
    ("99-SAMSS-999\nIssue Date: 14 December 2021\nThe valve shall be flanged.\n© Co", None),
])
def test_a_standards_running_head_gives_its_title(page, title):
    assert shown.head_title("99-SAMSS-999", page) == title


@pytest.mark.parametrize(("pages", "date"), [
    (["Previous Issue: 1 May 2014\nNext Revision: 2 May 2029\nSAES-Z-999\n05 April 2023\nWidgets"], "2023-04-05"),
    (["SAES-Z-999\nMarch 10th, 2024\nWidgets"], "2024-03-10"),
    (["Previous Issue:\n1 May 2014\nSAES-Z-999\nWidgets", "Issue Date: 5 April 2023"], "2023-04-05"),
    (["SAES-Z-999\n5 May 2029\nNext Revision\nWidgets", "Issue Date: 5 April 2023"], "2023-04-05"),
    (["Previous Issue:\nNext Revision:\n1 May 2014\n2 May 2029\nSAES-Z-999", "Issue Date: 5 April 2023"], "2023-04-05"),
    (["Previous Revision: 9 March 2021\nEngineering Standard 17 September 2023\nSAES-Z-999", "Issue Date: 9 March 2021"], "2023-09-17"),
    # a new cover over an inside heading left from the edition before: the cover is what was issued
    (["Previous Issue Date: 1 October 2020\nSAES-Z-999\n17 September 2023\nWidgets", "SAES-Z-999\nIssue Date: 1 October 2020"], "2023-09-17"),
    (["SAES-Z-999\n17 September 2023\nWidgets", "Issue Date: 1 October 2020", "Issue Date: 2 October 2020"], "2023-09-17"),
    (["x\nIssue Date: 14 December 2021", "Issue Date: 14 December 2021"], "2021-12-14"),
    (["Issue Date: 14 December 2021", "Issue Date: 15 December 2022"], None),  # two dates: no guess
    (["Previous Issue: 1 May 2014\nNext Revision: 2 May 2029\nSAES-Z-999\nWidgets"], None),
    (["04/2017\nA", "04/2017\nB"], "2017-04"),
    (["04/2017\nA", "05/2017\nB"], None),
])
def test_the_issue_date_is_the_papers_own(pages, date):
    got = shown.printed_issue("SAES-Z-999", list(enumerate(pages, 1)))
    assert (got[0] if got else None) == date


def test_a_cover_and_an_inside_heading_that_differ_are_both_said():
    got = shown.read("SAES-Z-999.pdf", [(1, "SAES-Z-999\n17 September 2023\nWidgets"), (2, "Issue Date: 1 October 2020")])
    assert got["date"][0] == "2023-09-17" and "page 2 says 2020-10-01" in got["date"][1]


def test_a_very_long_line_does_not_hold_the_page_up():
    start = time.monotonic()
    assert shown.printed_issue("SAES-Z-999", [(1, "issued" + " " * 60_000 + "x")]) is None
    assert time.monotonic() - start < 1


def test_a_revision_line_counts_only_when_every_page_says_the_same():
    assert shown.page_revision([(1, "a\nRev. No. 02\nb"), (2, "Rev. 02")]) == ("02", 1)
    assert shown.page_revision([(1, "BY\nREVISIONS\nDATE")]) is None  # the heading of the revision table, not revision "S"
    assert shown.page_revision([(1, "Revision S")]) == ("S", 1) == shown.page_revision([(1, "Rev.S")])
    assert shown.page_revision([(1, "Rev 00\nRev 01")]) is None and shown.page_revision([(1, "see Rev 02 of it")]) is None
    assert shown.page_revision([(1, "a"), (2, "b"), (3, "Rev. A")]) is None  # one page of three: another paper's sheet
    assert "revision" not in shown.read("Part 9 - merged pages 1-2.pdf", [(1, "Rev. A")])


def _paper(text: str, ext: str = "pdf", heads=(), **more) -> dict:
    return {**N.paper(text.split(), heads=heads), "ext": ext, "revision": None, "date": None, "name": "p", **more}


BASE = " ".join(f"w{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(300))


@pytest.mark.parametrize(("papers", "how"), [
    ([_paper(BASE), _paper(BASE)], "same_text"),
    ([_paper(BASE, "docx"), _paper(BASE + " head foot")], "word_pdf"),
    ([_paper(BASE, "docx"), _paper(" ".join(BASE.split()[:200]) + " other" * 100)], "look"),
    ([_paper(BASE + " to the coordinator", date="2021"), _paper(BASE + " to the manager", date="2021")], "near_text"),
    ([_paper("contact jane " + BASE), _paper("contact john " + BASE)], "near_text"),
    ([_paper(BASE + " parts in contact with carbon steel"), _paper(BASE + " parts in contact with stainless steel")], "look"),
    ([_paper(BASE + " the responsible operator keeps it open"), _paper(BASE + " the responsible operator keeps it closed")], "look"),
    ([_paper(BASE + " normally open", "docx"), _paper(BASE + " normally closed")], "look"),
    ([_paper(BASE, "docx"), _paper(BASE + " contract no 9999", heads=["contract", "no", "9999"])], "word_pdf"),  # the PDF's page head
    ([_paper(BASE, "docx"), _paper(BASE + " there is no need")], "look"),
    ([_paper(BASE + " normally open"), _paper(BASE + " normally closed")], "look"),
    ([_paper(BASE + " contact jane " + "x " * 30 + "carbon"), _paper(BASE + " contact jane " + "x " * 30 + "stainless")], "look"),
    # a paper that prints no revision joins one issue, never two
    ([_paper(BASE), _paper(BASE, revision="00"), _paper(BASE, revision="01")], "revisions"),
    ([_paper(BASE), _paper(BASE, date="2021"), _paper(BASE, date="2024")], "editions"),
    ([_paper(BASE, "docx"), _paper(BASE + " head", revision="00"), _paper(BASE + " head", revision="01")], "revisions"),
    ([_paper(BASE, "docx"), _paper(BASE + " head", revision="00"), _paper(BASE + " foot", revision="00")], "word_pdf"),
    ([_paper(BASE + " it shall be used", "docx"), _paper(BASE + " it shall not be used")], "look"),
    ([_paper(BASE + " inlet at 40 outlet at 45", "docx"), _paper(BASE + " inlet at 45 outlet at 40")], "look"),
    ([_paper(BASE + " limit 40 then limit 40", "docx"), _paper(BASE + " limit 40 then limit 45")], "look"),
    ([_paper(BASE + " 40"), _paper(BASE + " 45")], "look"),  # a number changed: a person looks
    ([_paper(BASE + " coordinator", date="2021"), _paper(BASE + " manager", date="2024")], "editions"),
    ([_paper(BASE, revision="00"), _paper(BASE + " x" * 90, revision="01")], "revisions"),
    ([_paper(BASE), _paper("attached words", name="p Attachment_1.pdf")], "attachment"),
    # different issues, a changed value, a turned round requirement, swapped values: never a harmless copy
    ([_paper(BASE, revision="00"), _paper(BASE, revision="01")], "revisions"),
    ([_paper(BASE + " rev a", revision="A"), _paper(BASE + " rev b", revision="B")], "revisions"),
    ([_paper(BASE, "docx", revision="00"), _paper(BASE, revision="01")], "revisions"),
    ([_paper(BASE, "docx", date="2021"), _paper(BASE, date="2022")], "editions"),
    ([_paper(BASE + " limit 40", "docx"), _paper(BASE + " limit 45")], "look"),
    ([_paper(BASE + " inlet 40 outlet 45", "docx"), _paper(BASE + " inlet 45 outlet 40")], "look"),
    ([_paper(BASE + " inlet 40 outlet 45"), _paper(BASE + " inlet 45 outlet 40")], "look"),
    ([_paper(BASE + " it shall be used"), _paper(BASE + " it shall not be used")], "look"),
    ([_paper(BASE + " it shall not be used", "docx"), _paper(BASE + " it shall be used")], "look"),
    ([_paper(BASE, date="2021"), _paper(" ".join("z" + w for w in BASE.split()), date="2022")], "look"),  # another paper
    ([_paper("6 may 2021"), _paper("6 may 2021")], "look"),  # a scan with a date line says nothing about its pages
    ([_paper(BASE), _paper("")], "look"), ([_paper(""), _paper("")], "look"),
])
def test_why_papers_share_a_number(papers, how):
    assert N.relation(papers)[0] == how


def test_only_a_shared_number_that_needs_a_person_stays_on_the_list():
    for i, (name, page) in enumerate([("SAES-Z-901.pdf", BASE), ("SAES-Z-901 _1_.pdf", BASE),
                                      ("SAES-Z-902.pdf", BASE + " limit is 40"), ("SAES-Z-902 _1_.pdf", BASE + " limit is 45")]):
        _doc(f"d{i}", name, STD, page)
    rows = _rows("d0", "d1", "d2", "d3")
    assert [rows[f"d{i}"]["same_number_open"] for i in range(4)] == [False, False, True, True]
    assert rows["d0"]["same_number_why"] == N.WORDS["same_text"] and [o["document_id"] for o in rows["d0"]["same_number"]] == ["d1"]


def test_a_paper_without_a_role_gets_a_suggestion_a_person_confirms():
    _doc("s", "14c - SCHEDULE Z - Att III.docx", None, "SCHEDULE Z")
    _doc("w", "Widget photo.pdf", None, "x")
    _doc("r", "SCHEDULE Y.pdf", CON, "x")
    rows = _rows("s", "w", "r")
    assert rows["s"]["role"] is None and rows["s"]["role_suggestion"]["role"] == CON
    assert rows["w"]["role_suggestion"] is None and rows["r"]["role_suggestion"] is None


def test_a_field_not_on_a_read_paper_says_so():
    _doc("d", "SAES-Z-999.pdf", STD, "words")
    flag = _rows("d")["d"]["flags"]["title"]
    assert (flag["state"], flag["words"]) == ("not_found", "not found on the paper")


def _listed():
    _doc("list", "SCHEDULE Z.pdf", CON, "", LIST_PAGE)
    _doc("p", _n("SP", 1) + "_00.pdf", CON, status="queued")


def test_a_title_from_a_list_never_reaches_a_person_who_may_not_open_the_list(monkeypatch):
    _listed()
    assert _rows("p", "list")["p"]["title"] == "WIDGET DATASHEET PART 1 FOR STATION Z"
    assert _rows("p")["p"]["title"] is None and L.kinds(frozenset({"p"}))["p"] != "datasheet"  # the kept reading is not theirs

    class Busy(dict):
        """Another person's request writes its own reading in the moment between this one's write and its answer."""

        def __setitem__(self, k, v):
            super().__setitem__(k, (*v[:2], ("SECRET LIST TITLE", "list", 1), {"title": ("SECRET LIST TITLE", ""), "contract_kind": ("datasheet", "")}))

    monkeypatch.setattr(shown, "_READ", Busy())
    assert _rows("p")["p"]["title"] is None
    monkeypatch.setattr(shown, "_READ", Busy())
    assert L.kinds(frozenset({"p"}))["p"] != "datasheet"


def test_a_paper_read_again_shows_its_new_words():
    _doc("s", "SAES-Z-999.pdf", STD, "SAES-Z-999\n05 April 2023\nWidgets")
    assert _rows("s")["s"]["date"] == "2023-04-05"
    with connect() as c:
        c.execute("UPDATE pages SET text = 'SAES-Z-999\n06 May 2024\nWidgets' WHERE document_id = 's'")
        c.execute("UPDATE documents SET indexed_at = '2026-02-02T00:00:00Z' WHERE id = 's'")
    assert _rows("s")["s"]["date"] == "2024-05-06"


@pytest.mark.parametrize("heading", [
    "References\n", "Document Number\nTitle\n", "Doc. No.\nRev.\nDescription\n", "WIDGET PROJECT\nPAPERS\n",
    "Deliverable Number\nDeliverable Title\nWidgets\nall\n", "Document Reference\nTitle\nWidgets\nall\n",
    "Doc No\nRev\nStatus\nTitle\nWidgets\nall\n", "Title\nDocument No.\nDescription\n",
    "Document No.\nTitle\nContractor Document No.\n", "Document No.\nTitle\nWidgets\nQuote the document number\n",
])
@pytest.mark.parametrize("gap", [None, 3, 7])
def test_a_list_written_number_first_never_gives_a_paper_its_neighbours_title(heading, gap):
    page = heading + "".join(f"{_n('SP', i)}\n" + ("" if i == gap else f"TITLE OF WIDGET {chr(65 + i)}\n") for i in range(8))
    assert X.merge([("a", 1, page)]) == {}


@pytest.mark.parametrize("end", ["", "Widget Co footer\n", "THE FIRST LINE OF THE NEXT\n"])
def test_a_title_first_list_is_read_on_its_later_pages_too(end):
    def page(a, b):
        return "".join(f"TITLE OF WIDGET {chr(65 + i)}\n{_n('SP', i)}\n" for i in range(a, b)) + end

    got = X.merge([("a", 1, "Title\nDocument No.\n" + page(0, 6)), ("a", 2, page(6, 12)), ("b", 1, page(12, 18))])
    assert {k[-4:] for k in got} == {f"{i:04d}" for i in range(12)}  # the second paper's list has no heading: nothing
    assert got[X.key(_n("SP", 7))][0] == "TITLE OF WIDGET H"


@pytest.mark.parametrize(("one", "other"), [("design at -29 degrees", "design at 29 degrees"), ("pressure \u2264 40 bar", "pressure \u2265 40 bar")])
def test_a_sign_belongs_to_its_value(one, other):
    _doc("a", "SAES-Z-904.pdf", STD, BASE + " " + one)
    _doc("b", "SAES-Z-904 _1_.pdf", STD, BASE + " " + other)
    assert _rows("a", "b")["a"]["same_number_open"]


def test_two_long_papers_are_compared_in_a_moment():
    long = "the valve and the pipe of the plant " * 12_000
    start = time.monotonic()
    assert N.relation([_paper(long + " coordinator"), _paper(long + " manager")])[0] == "near_text"
    assert time.monotonic() - start < 2


def test_linked_revisions_are_not_called_unlinked():
    _doc("r0", "SAES-Z-903.pdf", STD, BASE)
    _doc("r1", "SAES-Z-903 _1_.pdf", STD, BASE + " more 12")
    with connect() as c:
        c.execute("UPDATE document_classification SET superseded_by = 'r1' WHERE document_id = 'r0'")
    rows = _rows("r0", "r1")
    assert not rows["r0"]["same_number_open"] and rows["r0"]["same_number_why"] == N.LINKED


def test_papers_all_replaced_by_another_number_have_no_current_one():
    _doc("r0", "SAES-Z-903.pdf", STD, BASE)
    _doc("r1", "SAES-Z-903 _1_.pdf", STD, BASE + " more 12")
    _doc("new", "SAES-Z-905.pdf", STD, BASE + " other 13")
    with connect() as c:
        c.execute("UPDATE document_classification SET superseded_by = 'new' WHERE document_id IN ('r0', 'r1')")
    for seen in (("r0", "r1", "new"), ("r0", "r1")):  # also when the reader may not open the paper that replaced them
        rows = _rows(*seen)
        assert not rows["r0"]["same_number_open"] and rows["r0"]["same_number_why"] == rows["r1"]["same_number_why"] == N.REPLACED


def test_a_list_kept_only_as_a_merged_original_still_names_the_papers(monkeypatch):
    """The person may open the list, but it is no row of its own (its parts are): the title and the kind both still come from it."""
    _listed()
    real = L.library_ids
    monkeypatch.setattr(L, "library_ids", lambda allowed: real(allowed) - {"list"})
    row = _rows("p", "list")["p"]
    assert row["title"] == "WIDGET DATASHEET PART 1 FOR STATION Z" and row["button"] == "datasheet"


def _rows_page(a: int, b: int, number_first: bool = False) -> str:
    pair = "{1}\n{0}\n" if number_first else "{0}\n{1}\n"
    return "".join(pair.format(f"TITLE OF WIDGET {chr(65 + i)}", _n("SP", i)) for i in range(a, b))


def test_a_heading_holds_for_the_pages_straight_after_it_only():
    head = "Title\nDocument No.\n"
    got = X.merge([("a", 1, head + _rows_page(0, 3)), ("a", 2, _rows_page(3, 9)), ("a", 7, _rows_page(10, 16, True))])
    assert {k[-4:] for k in got} == {f"{i:04d}" for i in range(3, 9)}  # a short first page still says how the next one is written
    assert X.merge([("a", 1, head + _rows_page(0, 6) + "Document No.\nTitle\n" + _rows_page(6, 12, True))]) == {}


def _list_out_of_step(role: str) -> tuple[str, frozenset[str]]:
    """A list whose rows are one out of step under a good heading, and four of its papers with `role`, three printing their own title."""
    page = "Title\nDocument No.\nWIDGET ZERO\n" + "".join(f"{_n('SP', i)}\nPUMP {w} STATION\n" for i, w in enumerate(
        ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT"]))
    _doc("list", "SCHEDULE Z.pdf", CON, page)
    ids = frozenset({"list", *(f"p{i}" for i in range(4))})
    own = {0: "GATE VALVE", 1: "HEAT EXCHANGER", 2: "FLARE TIP"}
    for i in range(4):
        text = f"Uncontrolled When Printed\n{own[i]}\nCONTRACTOR DOC NO: {_n('SP', i)}\n" if i in own else ""
        assert i not in own or shown.page_title(_n("SP", i), text) == own[i]
        _doc(f"p{i}", _n("SP", i) + "_00.pdf", role, text)
    return page, ids


def test_a_list_page_its_own_papers_contradict_is_not_trusted():
    page, ids = _list_out_of_step(CON)
    assert X.merge([("list", 1, page)]) != {}  # the heading alone would let it through
    assert X.titles(connect(), ids) == {}
    assert _rows(*ids)["p3"]["title"] is None


@pytest.mark.parametrize("role", [CON, STD])
def test_a_list_answers_each_reader_the_same_whoever_asked_first(role):
    """The papers that speak against a list are part of what an answer is kept under: no answer rests on papers its reader may not open."""
    _page, everyone = _list_out_of_step(role)
    few = frozenset({"list", "p3"})
    fresh = {}
    for who in (few, everyone):
        X._CACHE.clear()
        fresh[who] = X.titles(connect(), who)
    for order in ((few, everyone), (everyone, few)):
        X._CACHE.clear()
        assert [X.titles(connect(), who) for who in order] == [fresh[who] for who in order]
    assert fresh[few] and bool(fresh[everyone]) == (role == STD)  # a paper that is not the contract's own has no say


def test_many_small_changes_are_not_one_changed_name():
    text = " ".join(f"ask the coordinator about part {w}" for w in BASE.split()[:7])
    assert N.relation([_paper(text), _paper(text.replace("coordinator", "manager"))])[0] == "look"


def test_the_contract_s_list_gives_the_discipline_of_a_paper():
    rows = "DISCIPLINE\nDeliverable Title\nDocument Reference\n" + "".join(
        f"{'Process (Example Firm)' if i % 2 else 'PROCESS'}\nWIDGET SHEET {i}\n{_n('SP', i)}\n" for i in range(1, 12)) + f"One Line Only\n{_n('SP', 99)}\n"
    got = X.merge([("a", 1, rows)])
    assert {X.lookup(got, _n("SP", i))[3] for i in range(1, 12)} == {("Process", 1)}
    assert X.lookup(got, _n("SP", 99))[3] is None  # a title alone is no group
    other = rows.replace("Process (Example Firm)", "Civil").replace("PROCESS", "Civil")
    assert X.lookup(X.merge([("a", 1, rows), ("b", 1, other)]), _n("SP", 1))[3] is None  # two lists disagree: neither is taken
    row = shown.read(f"{_n('SP', 1)}_00.pdf", [(1, "")], X.lookup(got, _n("SP", 1)))
    assert row["discipline"][0] == "Process" and "document list, page 1" in row["discipline"][1]


INDEX = "Index\nDiscipline\nDrawing number\nTitle\nRevision\n" + "".join(f"Civil\n{_n('DW', i, '-001')}\nWIDGET PLAN\nPART {i}\n{'02' if i % 3 else '00'}\n" for i in range(1, 8))


def test_an_index_with_disciplines_and_revisions():
    got = X.merge([("a", 3, INDEX)])
    assert X.lookup(got, _n("DW", 2, "-001")) == ("WIDGET PLAN PART 2", "a", 3, ("Civil", 3), ("02", 3))
    older = shown.read(f"{_n('DW', 2, '-001')}_01.pdf", [(1, "")], X.lookup(got, _n("DW", 2, "-001")))
    assert older["revision"][0] == "01" and "page 3, names revision 02" in older["revision"][1]
    for held in ("02", "03"):
        same = shown.read(f"{_n('DW', 2, '-001')}_{held}.pdf", [(1, "")], X.lookup(got, _n("DW", 2, "-001")))
        assert same["revision"][0] == held and "names revision" not in same["revision"][1]
    whole = X.merge([("a", 3, INDEX.replace("-001\n", "\n"))])
    assert X.lookup(whole, _n("DW", 2, "-001"))[4] is None  # the drawing's revision is not its sheet's


@pytest.mark.parametrize(("name", "number", "revision"), [
    ("999999X-1234-DW-1960_0852-001_01.pdf", "999999X-1234-DW-1960-0852-001", "01"),
    ("999999X-1234-DW-1402-2060_02.pdf", "999999X-1234-DW-1402-2060", "02"),
    ("999999X-1234-DW-1402_02.pdf", "999999X-1234-DW-1402", "02"),
    ("999999X-1234-DW-1402-2024_02.pdf", None, None),  # it may be a year
])
def test_a_drawing_s_number_from_its_file_name(name, number, revision):
    assert (shown.name_number(name), shown.name_revision(name)) == (number, revision)


def _all(pages, code="SP", upto=9):
    got = X.merge(pages)
    return {X.lookup(got, _n(code, i))[3] for i in range(1, upto) if X.lookup(got, _n(code, i))}


def test_words_of_a_title_and_remarks_are_never_a_discipline():
    titles = "".join(f"PIPING AND INSTRUMENT DIAGRAM\nWIDGET UNIT {i}\n{_n('SP', i)}\n" for i in range(1, 9))
    assert _all([("a", 1, "Title\nDocument Reference\n" + titles)]) == {None}  # the list has no such column
    once = "Discipline\nTitle\nDocument Reference\nProcess\n" + "".join(f"PLOT PLAN\nWIDGET UNIT {i}\n{_n('SP', i)}\n" for i in range(1, 21))
    assert _all([("a", 1, once)], upto=21) == {None}  # printed once for a whole group
    unit = "Unit\nDiscipline\nTitle\nDocument Reference\n" + "".join(f"Unit A\nCivil\nWIDGET {i}\n{_n('SP', i)}\n" for i in range(1, 21))
    assert _all([("a", 1, unit)]) == {None}  # the first column is another one
    safety = "Title\nDocument Reference\n" + "".join(f"SAFETY\nWIDGET UNIT {i}\n{_n('SP', i)}\n" for i in range(1, 9))
    other = "Discipline\nTitle\nDocument Reference\n" + "".join(f"Safety\nWIDGET {i}\n{_n('CN', i)}\n" for i in range(1, 9))
    both = [("a", 1, other), ("b", 1, safety)]
    assert (_all(both), _all(both, "CN")) == ({None}, {("Safety", 1)})  # another list's label is no label here


@pytest.mark.parametrize("page", [
    "Index\nDrawing number\nTitle\nRevision\nDiscipline\n" + "".join(f"{_n('DW', i)}\nWIDGET PLAN {i}\n00\n{'Civil' if i < 4 else 'Piping'}\n" for i in range(1, 9)),
    "Index\nDiscipline\nDrawing number\nTitle\nRevision\nRemarks\nCivil\n" + "".join(f"{_n('DW', i)}\nWIDGET PLAN {i}\n00\nFor information\n" for i in range(1, 9)),
])
def test_an_index_in_another_order_gives_no_discipline(page):
    assert _all([("a", 1, page)], "DW") == {None}


def test_one_title_that_starts_with_a_discipline_does_not_spoil_a_long_list():
    rows = "Discipline\nTitle\nDocument Reference\n" + "".join(f"{'HVAC' if i % 2 else 'Safety'}\nWIDGET {i}\n{_n('SP', i)}\n" for i in range(1, 300))
    rows = rows.replace("HVAC\nWIDGET 7\n", "HVAC\nHVAC\nWIDGET 7\n")
    got = X.merge([("a", 1, rows)])
    assert (X.lookup(got, _n("SP", 7))[3], X.lookup(got, _n("SP", 8))[3]) == (("HVAC", 1), ("Safety", 1))


def test_a_remark_beside_an_index_row_is_no_discipline():
    page = INDEX.replace("PART 3\n00\n", "PART 3\n00\nOn hold\n")
    assert X.lookup(X.merge([("a", 1, page)]), _n("DW", 4, "-001"))[3] is None


def test_the_page_that_names_the_discipline_is_the_one_told_and_a_doubtful_row_gives_no_revision():
    title = "Title\nDocument Reference\n" + "".join(f"WIDGET PLAN PART {i}\n{_n('DW', i, '-001')}\n" for i in range(1, 8))
    got = X.lookup(X.merge([("a", 1, title), ("b", 9, INDEX)]), _n("DW", 2, "-001"))
    assert (got[2], got[3], got[4]) == (1, ("Civil", 9), ("02", 9))
    got = X.lookup(X.merge([("a", 1, title.replace("WIDGET PLAN PART", "GADGET STORY")), ("b", 9, INDEX)]), _n("DW", 2, "-001"))
    assert got[4] is None


def test_a_discipline_is_a_label_and_a_person_can_clear_it():
    from app import document_register_store as store
    _doc("list", "SCHEDULE Z.pdf", CON, "Discipline\nTitle\nDocument Reference\n" + "".join(f"Process\nWIDGET {i}\n{_n('SP', i)}\n" for i in range(1, 9)))
    _doc("p", f"{_n('SP', 2)}_00.pdf", CON, "")
    tables = ("document_role_access", "document_classification")
    before = [connect().execute(f"SELECT * FROM {t}").fetchall() for t in tables]
    row = _rows("list", "p")["p"]
    assert row["discipline"] == "Process" and _rows("p")["p"]["discipline"] is None  # rule 5: nothing for who may not open the list
    assert [tuple(map(tuple, r)) for r in before] == [tuple(map(tuple, connect().execute(f"SELECT * FROM {t}").fetchall())) for t in tables]
    store.set_field("p", "discipline", "", None)
    assert _rows("list", "p")["p"]["discipline"] is None


def test_the_number_of_a_row_is_never_a_revision():
    rows = "".join(f"{_n('CN', i)}\nWIDGET CALCULATION {i}\n{i + 9}\n" for i in range(1, 9))
    for step in (-1, 2):
        many = "".join(f"{_n('CN', i)}\nWIDGET CALCULATION {i}\n{40 + step * i}\n" for i in range(1, 9))
        assert X.lookup(X.merge([("a", 1, "INDEX\nDocument No.\nTitle\nRevision\n" + many)]), _n("CN", 3))[4] is None
    for head in ("INDEX\n", "INDEX\nDocument No.\nTitle\nPage\n", "INDEX\nDocument No.\nTitle\nRev\n"):
        got = X.merge([("a", 1, head + rows)])
        assert X.lookup(got, _n("CN", 3))[0] == "WIDGET CALCULATION 3" and X.lookup(got, _n("CN", 3))[4] is None


@pytest.mark.parametrize(("code", "title", "kind"), [
    ("DW", "FLOOR PLAN WIDGET WORKSHOP", "drawing"),
    ("DW", "FOUNDATION SCHEDULE WIDGETS", "drawing"),
    ("DW", "STEEL WIDGET RACK DETAIL", "drawing"),
    ("STD", "TYPICAL WIDGET FOUNDATION", "drawing"),
    ("DW", None, "drawing"),
    ("PP", "WIDGET EXECUTION PLAN", "procedure"),
    ("NM", "WIDGET SCHEDULE", "list"),
    ("JSS", "WIDGET BOOKLET", "design"),
])
def test_the_number_of_a_drawing_says_that_it_is_one(code, title, kind):
    assert shown.contract_kind(f"{_n(code, 2)}_00.pdf", title, [(1, "")]) == kind


def test_an_index_row_names_the_firm_behind_its_discipline():
    page = INDEX.replace("Civil\n", "Civil (Example Firm)\n")
    assert X.lookup(X.merge([("a", 1, page)]), _n("DW", 4, "-001"))[3] == ("Civil", 1)


def test_a_drawing_filed_without_its_sheet_takes_the_words_of_the_only_sheet():
    one = X.merge([("a", 1, INDEX)])
    assert X.lookup(one, _n("DW", 4))[0] == "WIDGET PLAN PART 4"
    assert X.lookup(one, _n("DW", 4))[4] is None
    two = X.merge([("a", 1, INDEX.replace(_n("DW", 5, "-001"), _n("DW", 4, "-002")))])
    assert X.lookup(two, _n("DW", 4)) is None  # two sheets: which one it is, nothing says


def test_a_discipline_printed_once_above_a_key_sheet_is_not_taken_from_the_titles_below():
    rows = f"Discipline\nTitle\nDocument Reference\nProcess\nLEGEND\nSHEET 1\n{_n('SP', 1)}\n"
    rows += "".join(f"PLOT PLAN\nWIDGET UNIT {i}\n{_n('SP', i)}\n" for i in range(2, 21))
    assert _all([("a", 1, rows)], upto=20) == {None}


def test_a_number_that_ends_like_a_year_counts_only_when_the_contract_lists_it():
    year = _n("SP", 1)[:-4] + "2001"
    name, listed = f"{year}_02.pdf", X.lookup(X.merge([("a", 1, INDEX.replace(_n("DW", 4, "-001"), year))]), year)
    got = shown.read(name, [(1, "")], listed)
    assert (got["number"][0], got["revision"][0], got["title"][0]) == (year, "02", "WIDGET PLAN PART 4")
    assert "number" not in shown.read(name, [(1, "")], None)
    assert shown.like_a_year(f"{year}_24.01.2024.pdf") is None

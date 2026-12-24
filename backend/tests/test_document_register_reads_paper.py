"""The register finds title, issue date, revision and kind on the paper itself or in the contract's own document list, and tells copies,
editions and real questions apart. Invented names and numbers."""

from __future__ import annotations

from collections import Counter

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
    assert (alone["title"], alone["button"], alone["flags"]["title"]["state"]) == (None, "design", "waiting")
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
    (["x\nIssue Date: 14 December 2021", "Issue Date: 14 December 2021"], "2021-12-14"),
    (["Issue Date: 14 December 2021", "Issue Date: 15 December 2022"], None),  # two dates: no guess
    (["Previous Issue: 1 May 2014\nNext Revision: 2 May 2029\nSAES-Z-999\nWidgets"], None),
    (["04/2017\nA", "04/2017\nB"], "2017-04"),
    (["04/2017\nA", "05/2017\nB"], None),
])
def test_the_issue_date_is_the_papers_own(pages, date):
    got = shown.printed_issue("SAES-Z-999", list(enumerate(pages, 1)))
    assert (got[0] if got else None) == date


def test_a_revision_line_counts_only_when_every_page_says_the_same():
    assert shown.page_revision([(1, "a\nRev. No. 02\nb"), (2, "Rev. 02")]) == ("02", 1)
    assert shown.page_revision([(1, "Rev 00\nRev 01")]) is None and shown.page_revision([(1, "see Rev 02 of it")]) is None
    assert shown.page_revision([(1, "a"), (2, "b"), (3, "Rev. A")]) is None  # one page of three: another paper's sheet
    assert "revision" not in shown.read("Part 9 - merged pages 1-2.pdf", [(1, "Rev. A")])


def _paper(text: str, ext: str = "pdf", **more) -> dict:
    return {"ext": ext, "words": Counter(text.split()), "print": text, "revision": None, "date": None, "name": "p", **more}


BASE = " ".join(f"w{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(300))


@pytest.mark.parametrize(("papers", "how"), [
    ([_paper(BASE), _paper(BASE)], "same_text"),
    ([_paper(BASE, "docx"), _paper(BASE + " head foot")], "word_pdf"),
    ([_paper(BASE, "docx"), _paper(" ".join(BASE.split()[:200]) + " other" * 100)], "look"),
    ([_paper(BASE + " coordinator", date="2021"), _paper(BASE + " manager", date="2021")], "near_text"),
    ([_paper(BASE + " 40"), _paper(BASE + " 45")], "look"),  # a number changed: a person looks
    ([_paper(BASE + " coordinator", date="2021"), _paper(BASE + " manager", date="2024")], "editions"),
    ([_paper(BASE, revision="00"), _paper(BASE + " x" * 90, revision="01")], "revisions"),
    ([_paper(BASE), _paper("attached words", name="p Attachment_1.pdf")], "attachment"),
    ([_paper(BASE), _paper("")], "look"), ([_paper(""), _paper("")], "look"),
])
def test_why_papers_share_a_number(papers, how):
    assert N.relation(papers)[0] == how


def test_only_a_shared_number_that_needs_a_person_stays_on_the_list():
    for i, (name, page) in enumerate([("SAES-Z-901.pdf", "same words"), ("SAES-Z-901 _1_.pdf", "same words"),
                                      ("SAES-Z-902.pdf", "limit is 40"), ("SAES-Z-902 _1_.pdf", "limit is 45")]):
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

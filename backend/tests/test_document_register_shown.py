"""The register SHOWS the number, title and revision of a contract or a standard from its file name and title block, and stores none
of them (owner, 24 Dec 2026). INVENTED numbers and titles only, of the client's shapes."""

from __future__ import annotations

import json

import pytest

from app import access, db
from app import document_register as R
from app import document_register_list as L
from app import document_register_shown as shown
from app import document_register_store as S
from app import document_same_number as N
from app.config import settings
from app.db import connect

NOW = "2026-12-24T00:00:00Z"
STD, CON, SUB = "COMPANY_STANDARD", "CONTRACT_DOCUMENT", "CONTRACTOR_SUBMITTAL"
FEED = "999999X-1234-JSS-0001-0002"
STD_PAGE = ("Previous Revision: 01 May 2019\nNext Revision: 02 May 2028\nEngineering Standard\nSAES-Z-999 \nInvented Widgets for\n"
            "Test Plants\n03 May 2023\nDocument Responsibility: Widget Standards Committee\n")
FEED_PAGE = f"SOME PROJECT\nRev. 01\nUncontrolled When Printed \nINVENTED WIDGET\nSPECIFICATION\nCONTRACTOR DOC NO: {FEED}\n01\n"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "document_register_enabled", True)
    monkeypatch.setattr(shown, "_READ", {})
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _doc(doc_id: str, filename: str, *pages: str, role: str | None = None) -> None:
    with connect() as c:
        c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at,indexed_at)"
                  " VALUES (?,?,?,1,?,'ready',?,?)", (doc_id, filename, f"sha-{doc_id}", f"/x/{doc_id}", NOW, NOW))
        for n, text in enumerate(pages, 1):
            c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?,?,?,?,0)", (doc_id, n, text, len(text)))
        c.execute("INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?,?,'none')", (doc_id, role))


def _rows(*ids: str) -> dict[str, dict]:
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids))
    return {r["document_id"]: r for r in L.all_rows(scope)}


@pytest.mark.parametrize(("name", "number", "revision"), [
    (f"{FEED}_01.pdf", FEED, "01"),
    ("999999X-1234-PP-9999_00.pdf", "999999X-1234-PP-9999", "00"),
    ("999999X-1234-SOW-9999 Rev 07 - WIDGETS.pdf", "999999X-1234-SOW-9999", "07"),
    ("999999X-1234-DW-0001-0001-001_02.pdf", "999999X-1234-DW-0001-0001-001", "02"),
    ("SAES-Z-999.PDF", "SAES-Z-999", None),
    ("SAES-Z-999V _ Editorial Revision_.pdf", "SAES-Z-999V", None),
    ("SAEP-9999 _1_.pdf", "SAEP-9999", None),
    ("99-SAMSS-001.pdf", "99-SAMSS-001", None),
    (f"{FEED}_02_Widget Interface Plan.pdf", FEED, "02"),
    (f"{FEED}_02_Rev 03.pdf", FEED, None),
    (f"{FEED}_02_Jan_2024.pdf", FEED, None),
    (f"{FEED}_24_Inch Line.pdf", FEED, None),
    (f"{FEED}_02_Marine Separator Plan.pdf", FEED, "02"),
    (f"{FEED}_02_Interface Plan Rev 03.pdf", FEED, None),
    (f"{FEED}_01_Sheet 2.pdf", FEED, None),
    (f"{FEED}_01_Copy.pdf", FEED, None),
    (f"{FEED}_01_Pages 1-4.pdf", FEED, None),
    (f"{FEED}_02_Appendix B.pdf", FEED, None),
    (f"{FEED}_02_Interface Plan_R03.pdf", FEED, None),
    (f"{FEED}_02_Interface Plan Revision 03.pdf", FEED, None),
    (f"{FEED}_05_INCH LINE.pdf", FEED, None),
    # a copy mark, a date, a size or the title's own words is no revision; two statements that differ give none
    (f"{FEED}_1_.pdf", FEED, None),
    (f"{FEED}_24.01.2024.pdf", FEED, None),
    (f"{FEED}_24 Jan 2024.pdf", FEED, None),
    (f"{FEED}_24 Inch Line.pdf", FEED, None),
    (f"{FEED}_A Widget Study.pdf", FEED, None),
    (f"{FEED}_01 Rev 02.pdf", FEED, None),
    (f"{FEED}_01-Rev 02.pdf", FEED, None),
    (f"{FEED} 01 Rev 02.pdf", FEED, None),
    (f"{FEED}_A_Rev B.pdf", FEED, None),
    ("SAES-Z-999_01 Rev 02.pdf", "SAES-Z-999", None),
    ("SAES-Z-999 Rev 02.pdf", "SAES-Z-999", "02"),
    ("SAES-Z-999 Rev 24.01.2024.pdf", "SAES-Z-999", None),
    ("SAES-Z-999 Revision 12 May 2019.pdf", "SAES-Z-999", None),
    ("SAES-Z-999 superseded by Rev 04.pdf", "SAES-Z-999", None),
    ("SAES-Z-999 vs SAES-Z-998 Rev 03.pdf", "SAES-Z-999", None),
    ("Comments_on_SAES-Z-999_Rev 03.pdf", None, None),
    ("Review of SAES-Z-999 Rev 03.pdf", None, None),
    (f"{FEED}_Reply_to_Comments_Rev 03.pdf", FEED, None),
    (f"{FEED} - comments on Rev 07.pdf", FEED, None),
    ("Comments on SAES-Z-999 Rev 03.pdf", None, None),
    # not certainly this paper's number
    ("SEC 12 General Requirements.pdf", None, None),
    ("999999X-1234-SOW-9999-02.pdf", None, None),
    ("999999X-1234-SOW-9999-2024.pdf", None, None),
    ("IMG-0231.pdf", None, None),
    ("MAY-1225 Widget Report.pdf", None, None),
    # never cut from a longer number, never taken from the middle of a name, never invented
    ("999999X-1234-DW-0001-0001-001-ABC.pdf", None, None),
    ("SAES-Z-9999.pdf", None, None),
    ("Comments on SAES-Z-999.pdf", None, None),
    ("Schedule Z - Widgets - Rev 08.pdf", None, "08"),
    ("Widgets Rev 01 and Rev 02.pdf", None, None),
    ("scan0001.pdf", None, None),
])
def test_number_and_revision_from_the_file_name(name, number, revision):
    assert (shown.name_number(name), shown.name_revision(name)) == (number, revision)


def test_title_only_between_its_two_framing_lines():
    assert shown.page_title("SAES-Z-999", STD_PAGE) == "Invented Widgets for Test Plants"
    assert shown.page_title(FEED, FEED_PAGE) == "INVENTED WIDGET SPECIFICATION"
    # another paper's title block is never this paper's title
    assert shown.page_title("SAES-Z-998", STD_PAGE) is None
    assert shown.page_title("999999X-1234-JSS-0001-0003", FEED_PAGE) is None
    assert shown.page_title("SAES-Z-999", "SAES-Z-999\nInvented Widgets\n") is None


@pytest.mark.parametrize("page", [
    "SAES-Z-999\nPage 2 of 10\nDocument Responsibility: W",
    "SAES-Z-999\nIssue Date: 3 May 2023\nNext Planned Update: 3 May 2028\nInvented Widgets\nDocument Responsibility: W",
    "SAES-Z-999\nInvented Widgets\nPrevious Revision: 3 May 2019\nDocument Responsibility: W",
    *(f"SAES-Z-999\n{between}\nDocument Responsibility: W" for between in (
        "Issue Date\n3 May 2023\nInvented Widgets", "Issue Date 2023-05-03\nInvented Widgets", "Invented Widgets\nCompany General Use",
        "Invented Widgets\nMay 2023", "Invented Widgets\n03-May-23", "Contents\nScope\nConflicts", "2.1 The widget is blue",
        "It shall be invented", "Invented Widgets\nISSUED FOR CONSTRUCTION", "Invented Widgets\nSCALE: NTS",
        "Invented Widgets\nPAGE\n1 OF 9")),
])
def test_page_furniture_is_never_a_title(page):
    assert shown.page_title("SAES-Z-999", page) is None


@pytest.mark.parametrize("day", ["3 May 2023", "May 3, 2023", "2023-05-03", "03/05/2023"])
def test_a_date_standing_alone_is_left_out(day):
    assert shown.page_title("SAES-Z-999", f"SAES-Z-999\n{day}\nInvented Widgets\nDocument Responsibility: W") == "Invented Widgets"


def test_the_number_on_the_page_must_be_exactly_this_papers():
    top = "Uncontrolled When Printed\nOTHER PAPER\nCONTRACTOR DOC NO:"
    for longer in ("-0001", "/0001", " -0001", " 0001"):
        assert shown.page_title("999999X-1234-PP-9999", f"{top} 999999X-1234-PP-9999{longer}\n") is None
    assert shown.page_title(FEED, f"{top} 999999X-1234-JSS-0001-0009\nREF {FEED}\n") is None
    assert shown.page_title(FEED, f"{top}\n{FEED}\n") == "OTHER PAPER"


def test_title_after_a_comment_sheet_and_from_the_file_name():
    got = shown.read(f"{FEED}_01.pdf", [(1, "Review Code\nTypical Comment"), (3, FEED_PAGE)])
    assert got["title"] == ("INVENTED WIDGET SPECIFICATION", shown.WHERE_PAGE.format(n=3))
    assert shown.read("SAF-99 Widget Yard Rules..pdf", [])["title"] == ("Widget Yard Rules", shown.WHERE_NAME)
    assert shown.read("Widget Yard Rules _2_.pdf", [])["title"][0] == "Widget Yard Rules"
    for name in ("SAES-Z-999 Editorial Revision.pdf", "scan0001.pdf", "SAES-Z-9999.pdf", "Comments on SAES-Z-999 Widgets.pdf",
                 f"{FEED}_Reply_to_Comments_Rev 03.pdf"):
        assert "title" not in shown.read(name, []), name


def test_the_list_shows_them_and_nothing_is_stored_or_linked():
    _doc("std", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    _doc("std2", "SAES-Z-999 _1_.pdf", STD_PAGE, role=STD)
    _doc("a", f"{FEED}_00.pdf", FEED_PAGE, role=CON)
    _doc("b", f"{FEED}_01.pdf", FEED_PAGE, role=CON)
    for d in ("std", "std2", "a", "b"):
        S.on_indexed(d)
    before = [tuple(r) for r in connect().execute("SELECT * FROM document_classification ORDER BY document_id")]
    rows = _rows("std", "std2", "a", "b")
    assert (rows["std"]["number"], rows["std"]["title"]) == ("SAES-Z-999", "Invented Widgets for Test Plants")
    assert (rows["b"]["number"], rows["b"]["revision"]) == (FEED, "01")
    assert rows["b"]["where"]["number"] == shown.WHERE_NAME and "number" not in rows["b"]["flags"]
    assert "revision" in rows["std"]["flags"]  # not in the name: still blank and flagged
    assert all(r["state"] is None and r["superseded_by"] is None for r in rows.values())  # no copy is called old or replaced
    after = [tuple(r) for r in connect().execute("SELECT * FROM document_classification ORDER BY document_id")]
    assert before == after
    assert connect().execute("SELECT count(*) FROM document_classification WHERE document_number IS NOT NULL OR title IS NOT NULL"
                             " OR revision IS NOT NULL OR superseded_by IS NOT NULL").fetchone()[0] == 0


def test_a_person_and_other_papers_are_left_alone():
    _doc("set", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    _doc("sub", "SAES-Z-997.pdf", "", role=SUB)
    with connect() as c:
        c.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES ('u','u@example.invalid','U','x',?)", (NOW,))
    S.set_field("set", "title", "The Engineer's Title", "u")
    assert _rows("set")["set"]["number"] == "SAES-Z-999"
    assert S.set_field("set", "number", "", "u")["changed"]  # a value only SHOWN, cleared on purpose: never shown again
    assert not S.set_field("set", "number", "", "u")["changed"]  # recorded once
    assert not S.set_field("sub", "number", "", "u")["changed"]  # nothing is shown on another kind of paper: nothing to clear
    rows = _rows("set", "sub")
    assert (rows["set"]["title"], rows["set"]["number"]) == ("The Engineer's Title", None)
    assert rows["sub"]["number"] is None


def test_the_number_is_found_by_the_search_and_a_changed_name_is_read_again():
    _doc("std", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset({"std"}))
    assert L.listing(scope, q="invented widgets")["total"] == 1
    assert L.listing(scope, filters={"number": "z-999"})["total"] == 1
    with connect() as c:
        c.execute("UPDATE documents SET filename = 'SAES-Z-998.pdf' WHERE id = 'std'")
    assert L.listing(scope, filters={"number": "z-999"})["total"] == 0


def test_papers_sharing_a_number_name_each_other_and_none_is_called_current():
    _doc("old", f"{FEED}_00.pdf", role=CON)
    _doc("new", f"{FEED}_01.pdf", role=CON)
    _doc("sub", "Widget sheet.pdf", role=SUB)
    _doc("other", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    _doc("blank", "scan0001.pdf", role=CON)
    with connect() as c:  # a stored number written another way is the same number
        c.execute("UPDATE document_classification SET document_number = ? WHERE document_id = 'sub'", (FEED.lower().replace("-", " "),))
    rows = _rows("old", "new", "sub", "other", "blank")
    assert [(o["document_id"], o["revision"]) for o in rows["new"]["same_number"]] == [("sub", None), ("old", "00")]
    assert {o["document_id"] for o in rows["sub"]["same_number"]} == {"old", "new"}
    assert rows["other"]["same_number"] == rows["blank"]["same_number"] == []
    assert all(r["state"] is None for r in rows.values())
    # a paper the person may not open is never named, nor hinted at (rule 5)
    assert _rows("new")["new"]["same_number"] == []


def test_each_needs_count_is_the_list_it_opens():
    _doc("old", f"{FEED}_00.pdf", role=CON)
    _doc("new", f"{FEED}_01.pdf", role=CON)
    _doc("std", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    _doc("blank", "scan0001.pdf")
    _doc("read", "scan0002.pdf", role=SUB)
    _doc("letter", "Widget letter.pdf", role="SUPPORTING_DOCUMENT")
    with connect() as c:
        c.execute("UPDATE document_classification SET document_role = NULL WHERE document_id = 'letter'")
        c.execute("UPDATE documents SET status = 'queued' WHERE id = 'blank'")
        c.execute("UPDATE documents SET status = 'failed' WHERE id = 'read'")
        c.execute("UPDATE document_classification SET register_kind = 'tq', register_evidence = ? WHERE document_id = 'letter'",
                  (json.dumps({R.FIELDS["type"]: {"where": "file name"}}),))
    ids = frozenset({"old", "new", "std", "blank", "read", "letter"})
    scope = access.AccessScope(user_id=None, allowed_document_ids=ids)
    for on in ({}, {"q": "scan"}, {"filters": {"number": "z-999"}}):
        plain = L.listing(scope, **on)["needs"]
        assert [n["id"] for n in plain] == list(L.NEEDS)
        for need in plain:
            opened = L.listing(scope, needs=need["id"], **on)
            assert opened["total"] == need["count"] <= need["of"], (need, on)
            assert next(b for b in opened["buttons"] if b["id"] == "all")["count"] == opened["total"]
            # neither the need nor the button chosen changes the counts beside the others
            assert opened["needs"] == L.listing(scope, button="contract", needs=need["id"], **on)["needs"] == plain

    def opened_ids(need):
        return {r["document_id"] for r in L.listing(scope, needs=need)["rows"]}

    assert opened_ids("role") == {"blank"}  # a query is known by its kind: no role is missing
    assert opened_ids("number") == {"blank", "read", "letter"}
    assert opened_ids("revision") == {"std", "blank", "read"}  # a letter has no revision
    assert opened_ids("same_number") == {"old", "new"}
    assert opened_ids("not_read_yet") == {"blank", "read"}  # waiting or failed; a read contract with an empty field is not here
    by_id = {n["id"]: n for n in L.listing(scope)["needs"]}
    assert (by_id["revision"]["of"], by_id["role"]["of"], by_id["same_number"]["of"]) == (5, 5, 3)
    assert (by_id["same_number"]["numbers"], by_id["title"]["numbers"]) == (1, None)
    narrow = L.listing(access.AccessScope(user_id=None, allowed_document_ids=frozenset({"new"})))["needs"]
    assert next(n for n in narrow if n["id"] == "same_number") == {"id": "same_number", "count": 0, "of": 1, "numbers": 0, "suggested": None}  # rule 5


def _need(scope_ids, need):
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset(scope_ids))
    return next(n for n in L.listing(scope)["needs"] if n["id"] == need)


def test_a_file_stored_without_reading_is_not_waiting_to_be_read():
    _doc("book", "Widget form.xlsx", role=SUB)
    _doc("wait", "Widget sheet.pdf", role=SUB)
    with connect() as c:
        c.execute("UPDATE documents SET status = 'stored_not_indexed' WHERE id = 'book'")
        c.execute("UPDATE documents SET status = 'queued' WHERE id = 'wait'")
    assert (_need(("book", "wait"), "not_read_yet")["count"], _need(("book", "wait"), "not_read_yet")["of"]) == (1, 1)


def test_linked_revisions_and_a_placeholder_are_not_a_shared_number_to_look_at():
    for doc_id, number in (("r1", FEED), ("r2", FEED), ("n1", "N/A"), ("n2", "N/A")):
        _doc(doc_id, f"{doc_id}.pdf", role=SUB)
        with connect() as c:
            c.execute("UPDATE document_classification SET document_number = ? WHERE document_id = ?", (number, doc_id))
    ids = ("r1", "r2", "n1", "n2")
    assert (_need(ids, "same_number")["count"], _need(ids, "same_number")["numbers"]) == (2, 1)
    with connect() as c:
        c.execute("UPDATE document_classification SET superseded_by = 'r2' WHERE document_id = 'r1'")
    assert (_need(ids, "same_number")["count"], _need(ids, "same_number")["numbers"]) == (0, 0)
    rows = _rows(*ids)
    assert [o["document_id"] for o in rows["r2"]["same_number"]] == ["r1"]  # still named on the row
    for doc_id in ("r3", "r4"):  # the same number again under another role, linked in itself: two papers are current
        _doc(doc_id, f"{doc_id}.pdf", role="SUPPORTING_DOCUMENT")
        with connect() as c:
            c.execute("UPDATE document_classification SET document_number = ?, superseded_by = ? WHERE document_id = ?",
                      (FEED, "r4" if doc_id == "r3" else None, doc_id))
    assert _need((*ids, "r3", "r4"), "same_number")["count"] == 4
    assert rows["n1"]["same_number"] == []


@pytest.mark.parametrize(("where", "asked"), [
    ("file name", False), ("file name and first page (correspondence form)", False), ("set by hand", False),
    ("first page", True), (None, True)])
def test_only_a_paper_that_is_itself_a_query_needs_no_role_or_revision(where, asked):
    _doc("d", "Widget data sheet.pdf")
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO document_classification (document_id, register_kind, register_evidence, suggested_by) VALUES ('d', 'tq', ?, 'test')",
                  (json.dumps({R.FIELDS["type"]: {"where": where}} if where else {}),))
    for need in ("role", "revision"):
        got = _need(("d",), need)
        assert (got["count"], got["of"]) == ((1, 1) if asked else (0, 0)), need


def test_the_role_count_says_how_many_have_a_suggestion():
    _doc("a", "Schedule Z invented.pdf")
    _doc("b", "Widget paper.pdf")
    rows = _rows("a", "b")
    assert _need(("a", "b"), "role")["suggested"] == sum(1 for r in rows.values() if r["role_suggestion"]) == 1


def test_a_type_code_no_list_knows_is_never_shown_as_a_word():
    _doc("d", "Widget paper.pdf")
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO document_classification (document_id, register_kind, suggested_by) VALUES ('d', 'g999', 'test')")
    assert _rows("d")["d"]["type_words"] == "Unknown"


def test_revisions_that_are_linked_are_never_called_not_linked():
    _doc("old", "SAES-Z-901.pdf", STD_PAGE, role=STD)
    _doc("new", "SAES-Z-901 rev.pdf", STD_PAGE, role=STD)
    with connect() as c:
        for doc_id, rev, later in (("old", "01", "new"), ("new", "02", None)):
            c.execute(f"UPDATE document_classification SET {R.FIELDS['number']} = 'SAES-Z-901', {R.FIELDS['revision']} = ?, superseded_by = ? WHERE document_id = ?",
                      (rev, later, doc_id))
    rows = _rows("old", "new")
    assert [(r["same_number_open"], r["same_number_why"]) for r in rows.values()] == [(False, N.LINKED)] * 2


def test_an_issue_date_stands_in_for_a_revision():
    """Many papers print an issue date and no revision number: that is no gap (owner, 24 Dec 2026: "why 1,074 have no revision")."""
    for doc_id, date in (("dated", "2026-03-02"), ("bare", None)):
        _doc(doc_id, f"Widget paper {doc_id}.pdf")
        with connect() as c:
            c.execute(f"INSERT OR REPLACE INTO document_classification (document_id, {R.FIELDS['date']}, suggested_by) VALUES (?, ?, 'test')", (doc_id, date))
    got = _need(("dated", "bare"), "revision")
    assert (got["count"], got["of"]) == (1, 2)


def test_a_standard_with_a_date_and_no_revision_is_known_by_its_date():
    _doc("d1", "SAES-Z-999.pdf", "SAES-Z-999\nInvented words", role="COMPANY_STANDARD")
    assert _rows("d1")["d1"]["flags"]["revision"]["state"] == "not_found"
    connect().execute("UPDATE document_classification SET document_date='2024-05-06' WHERE document_id='d1'")
    row = _rows("d1")["d1"]
    assert row["revision"] is None and row["flags"]["revision"]["state"] == "by_date"


def test_a_date_from_the_publishers_list_is_no_edition_and_its_title_makes_no_company_paper(monkeypatch):
    from app import document_issuer_list as I

    listed = {I.key(n): I.Entry(n, "Instructions for Posts", kind, "Civil", "2024-05-06")
              for n, kind in (("PIP QQQXX001", "Industry Practices"), ("ZZ-000001-002", "Library Drawings"))}
    monkeypatch.setattr(I, "held", lambda: ("of an invented day", listed))
    _doc("d1", "QQQXX001.PDF", "Invented words", role="COMPANY_STANDARD")
    _doc("d2", "ZZ-000001-002.pdf", "Invented words", role="COMPANY_STANDARD")
    rows = _rows("d1", "d2")
    for row in rows.values():
        assert row["title"] == "Instructions for Posts" and row["date"] == "2024-05-06" and row["button"] == "standard"
        assert row["flags"]["revision"]["state"] == "not_found"
    assert rows["d2"]["type_words"] == "Library drawing"
    connect().execute("UPDATE document_classification SET document_date='2024-05-06' WHERE document_id IN ('d1', 'd2')")
    states = {k: r["flags"]["revision"]["state"] for k, r in _rows("d1", "d2").items()}
    assert states == {"d1": "by_date", "d2": "not_found"}  # a drawing has a revision, read or not


def test_a_kind_the_app_did_not_work_out_is_on_a_list_of_its_own():
    for doc_id, kind in (("known", "datasheet"), ("unclear", None)):
        _doc(doc_id, f"{doc_id}.pdf")
        with connect() as c:
            c.execute("INSERT OR REPLACE INTO document_classification (document_id, register_kind, suggested_by) VALUES (?, ?, 'test')", (doc_id, kind))
    got = _need(("known", "unclear"), "kind")
    assert (got["count"], got["of"]) == (1, 2)


def test_the_route_takes_needs_and_refuses_an_unknown_one():
    from fastapi.testclient import TestClient

    from app.main import app

    _doc("std", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    client = TestClient(app)
    page = client.get("/api/register", params={"needs": "revision"})
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 1
    assert {n["id"]: n for n in page.json()["needs"]}["revision"] == {"id": "revision", "count": 1, "of": 1, "numbers": None, "suggested": None}
    assert client.get("/api/register", params={"needs": "anything"}).status_code == 422


def test_field_names_are_the_registers():
    assert set(shown.FIELDS) <= set(R.FIELDS)


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("WIDGET MANAGEMENT PROGRAM (WMP) FOR TEST SITES", "procedure"),
        ("CROWD DENSITY INDEX (CDI) FOR TEST LINES", "study"),
        ("ANYCO - MAJOR PROCESS HAZARDS AND SAFETY SYSTEM", "study"),
        ("ANYCO - PERFORMANCE TEST AND PROCESS GUARANTEE DATA", "specification"),
        ("POWER CONSUMPTION - TEST SITE", "calculation"),
        ("WIDGET BOOKLET", "specification"),
        # an earlier, surer word still decides, and a project's own name decides nothing
        ("DATA SHEET BOOKLET", "datasheet"),
        ("INVENTED FIELD DEVELOPMENT PROGRAM", None),
    ],
)
def test_titles_that_named_no_kind_before(title, kind):
    assert shown.contract_kind(f"{FEED}_00.pdf", title, [(1, "")]) == (kind or "design")


@pytest.mark.parametrize("title", ["WIDGET PRICE BOOKLET", "GUARANTEE DATA AND LIQUIDATED DAMAGES"])
def test_a_paper_with_no_project_number_gets_no_kind_from_the_last_words(title):
    assert shown.named_kind("x.pdf", title) is None


def _piece(child: str, first: int, last: int) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
            " VALUES ('whole',?,?,?,'gap','x','written',?)",
            (first, first, last, child),
        )


def test_loose_sheets_of_a_merged_contract_are_the_contracts_and_miss_nothing():
    _doc("whole", "all.pdf", "x")
    _doc("sheet", "Part 9 - merged pages 5-6.pdf", "3 widgets, 40 mm", role=CON)
    _doc(
        "other", "Widget sheet.pdf", "3 widgets, 40 mm", role=CON
    )  # the same words, but not cut from a merged file
    _doc(
        "sent", "Part 8 - merged pages 1-4.pdf", "3 widgets, 40 mm", role=SUB
    )  # a contractor's merged file is no contract
    _doc(
        "known", f"{FEED}_01.pdf", FEED_PAGE, role=CON
    )  # a piece whose own title says what it is keeps its kind and revision
    for child, first, last in (("sheet", 5, 6), ("sent", 1, 4), ("known", 7, 9)):
        _piece(child, first, last)
    rows = _rows("sheet", "other", "sent", "known")
    assert rows["sheet"]["button"] == "contract"
    assert not {"kind", "revision"} & set(rows["sheet"]["needs"])
    assert rows["sheet"]["flags"]["revision"]["state"] == "piece"
    assert (
        "pages 5 to 6 of one merged contract file"
        in rows["sheet"]["flags"]["revision"]["why"]
    )
    assert {"kind", "revision"} <= set(rows["other"]["needs"]) and rows["other"][
        "piece"
    ] is None
    assert "revision" in rows["sent"]["needs"] and rows["sent"]["piece"] is None
    # who may open a paper is decided as before: a loose sheet is of unknown kind there
    plain = L._kinds(connect(), {"sheet", "known"}, sheets=False)
    assert plain == {"sheet": "design", "known": "specification"}
    assert (rows["known"]["button"], rows["known"]["revision"]) == (
        "specification",
        "01",
    )


def test_one_page_quoting_another_revision_does_not_hide_the_running_foot():
    foot = [(n, "Some words\nRev 01") for n in range(1, 7)]
    quoting = [*foot, (7, "Rev 00\nas the bidder wrote\nRev 01")]
    assert shown.page_revision(quoting) == ("01", 1)
    # a cover with only the other one: the foot may be an older paper's
    assert shown.page_revision([(0, "Rev 02"), *foot]) is None
    # a cover that carries the old foot and a NEWER revision
    assert shown.page_revision([(0, "Rev 02\nRev 01"), *foot]) is None
    # two pages with the other one, a third revision, or a short paper: nothing is decided
    assert shown.page_revision([*quoting, (8, "Rev 00")]) is None
    assert shown.page_revision([*quoting, (8, "Rev 02")]) is None
    assert shown.page_revision([*foot[:3], (4, "Rev 00")]) is None


def test_a_revision_beside_the_page_count_is_the_running_foot():
    assert shown.page_revision([(n, f"Some words\nPage {n} of 3 / Rev 07") for n in (1, 2, 3)]) == ("07", 1)
    assert shown.page_revision([(1, "Page 1 of 1 / see drawing 5 Rev 07")]) is None


def test_loose_sheets_that_name_a_schedule_are_not_that_schedule():
    _doc("whole", "all.pdf", "x")
    _doc("comments", "Remarks 3.pdf", "Item\nComment\nWidgets, see Schedule Z Attachment II\nNoted", role=CON)
    _doc("real", "SCHEDULE Z - Attachment II.pdf", "SCHEDULE Z\nAttachment II\nInvented widgets", role=CON)
    before = _rows("real")["real"]
    _piece("comments", 5, 6)
    _piece("real", 7, 9)
    rows = _rows("comments", "real")
    assert rows["comments"]["button"] == "contract" and rows["comments"]["part"] is None
    assert rows["real"]["part"] == before["part"] is not None and not rows["real"]["also_held"]

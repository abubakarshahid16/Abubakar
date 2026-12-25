"""Every kind of contractor work on one board (owner, 24 Dec 2026): the kinds come from the data, each count is the number of rows its own
page lists, a kind nobody has sent yet is said to be empty, and only what the caller may open is counted. Invented values only."""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app import access, dashboard_brief, dashboard_work, db, deliverables, submittal_review, technical_queries, technical_query_hold, technical_query_records
from app import document_register_list as L
from app.config import settings
from app.main import app
from tests.test_dashboard_brief import TODAY, _brief, _draft, _paper, _query, fixed_day, store  # noqa: F401 - fixtures


def _kinds(brief: dict | None = None) -> dict[str, dict]:
    return {k["id"]: k for k in (brief or _brief())["work"]["kinds"]}


def _type(doc: str, kind: str, status: str | None = None) -> None:
    with db.connect() as c:
        c.execute("UPDATE document_classification SET register_kind = ?, issue_status = ? WHERE document_id = ?", (kind, status, doc))


def test_an_empty_app_names_what_a_contractor_sends_and_counts_nothing():
    kinds = _kinds()
    assert set(kinds) == {"submittal", "transmittal"}
    assert all(k["total"] == 0 and k["items"] == [] and k["since"] is None for k in kinds.values())


def test_questions_stand_where_their_own_page_puts_them():
    late = _query(1, "05 Mar 2026", "approved")
    waits = _query(2, "12 Mar 2026", "awaiting_review")
    _draft(waits, "2026-03-02T08:00:00Z")
    _query(3, None)
    _query(4, "02 Mar 2026", "resolved")
    brief = _brief()
    cfc = _kinds(brief)["CFC"]
    assert cfc["stages"] == {"app": 1, "engineer": 1, "send": 1, "record": 0, "done": 1} and cfc["total"] == 4
    assert (cfc["late"], cfc["late_to_send"], cfc["dated"]) == (1, 1, 2)
    assert cfc["soon"] == {"app": 0, "engineer": 1, "send": 0, "first": "2026-03-12"}
    assert [i["id"] for i in cfc["items"]][:2] == [late, waits]
    # every open one with a date, the late one first; the answered one is not drawn
    assert cfc["days"] == [i["days_left"] for i in cfc["items"][:2]] and cfc["days"][0] < 0 < cfc["days"][1]
    assert cfc["items"][0]["came"] == cfc["since"] == "2026-03-01"
    assert cfc["late"] == brief["queries"]["late"]["count"] and cfc["stages"]["engineer"] == brief["queries"]["waiting"]["count"]
    assert cfc["search"] == "?kind=CFC"


@pytest.fixture()
def record_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)

    def write(*records: dict) -> None:
        (tmp_path / technical_query_records.FILE_NAME).write_text(json.dumps({"records": list(records)}))

    return write


def test_a_reply_recorded_outside_the_app_is_to_be_closed_and_is_neither_waiting_nor_late(record_file):
    """The list check of 24 Dec 2026: 47 questions stood as waiting although a register records their reply."""
    answered = _query(1, "05 Mar 2026", "awaiting_review")
    _draft(answered, "2026-03-02T08:00:00Z")
    unsigned = _query(2, "05 Mar 2026", "approved")
    closed = _query(3, "05 Mar 2026", "resolved")
    replied = {"state": "replied", "replied_on": "2026-03-04", "held": False, "source": "invented log of 6 Mar"}
    before = _brief()
    record_file({"number": "CFC-901", **replied}, {"number": "CFC-0903", **replied}, {"number": "cfc 902", "state": "company_text", "held": True, "source": "the form itself"})
    brief = _brief()
    assert (before["queries"]["late"]["count"], before["queries"]["waiting"]["count"]) == (2, 1)  # without the file nothing is known
    cfc = _kinds(brief)["CFC"]
    assert cfc["stages"] == {"app": 0, "engineer": 0, "send": 1, "record": 1, "done": 1}
    assert (cfc["late"], cfc["late_with_text"], cfc["record_not_held"]) == (1, 1, 1)
    q = brief["queries"]
    assert (q["open"], q["late"]["count"], q["waiting"]["count"], q["recorded"]) == (1, 1, 0, {"count": 1, "not_held": 1})
    lines = {r["id"]: r["inbox"] for r in TestClient(app).get("/api/technical-queries").json()["items"]}
    assert lines[answered]["status"] == "Reply on record" and lines[answered]["days_left"] is None and lines[answered]["next_action"].endswith("mark it as answered")
    assert lines[unsigned]["status"] == "Approved" and lines[unsigned]["next_action"] == "Compare it with COMPANY's text in the form"
    assert [lines[i]["compare_first"] for i in (answered, unsigned, closed)] == [False, True, False]  # approved, yet not ready to send
    with db.connect() as conn:  # a person looked at COMPANY's text beside this reply: the comparison is done
        row = {"id": unsigned, "ref_type": "CFC", "ref_number": "902", "drafts": [{}]}
        conn.execute("INSERT INTO query_events(query_id,event,detail,created_at) VALUES (?,?,?,'2026-03-05T07:00:00Z')", (unsigned, technical_query_records.LOOKED_EVENT, technical_query_records.mark(technical_query_records.for_email(row), row)))
    looked = next(r["inbox"] for r in TestClient(app).get("/api/technical-queries").json()["items"] if r["id"] == unsigned)
    assert not looked["compare_first"] and not looked["on_hold"] and looked["next_action"] == "Say whether the reply in the form went out"
    with db.connect() as conn:  # a person held its e-mail for an open point, or the list of replies on record is damaged: not ready to send either
        conn.execute("INSERT INTO query_events(query_id,event,detail,created_at) VALUES (?,?,'draft=None; an invented point','2026-03-05T08:00:00Z')", (unsigned, technical_query_hold.HELD_EVENT))
    waits = next(r["inbox"] for r in TestClient(app).get("/api/technical-queries").json()["items"] if r["id"] == unsigned)
    assert waits["on_hold"] and waits["next_action"] == "Open it and see why its e-mail waits"
    with db.connect() as conn:
        conn.execute("INSERT INTO query_events(query_id,event,detail,created_at) VALUES (?,?,'draft=None; ','2026-03-05T09:00:00Z')", (unsigned, technical_query_hold.SETTLED_EVENT))
    record_file({"number": "CFC-902", "state": "no such state"})
    damaged = next(r["inbox"] for r in TestClient(app).get("/api/technical-queries").json()["items"] if r["id"] == unsigned)
    assert damaged["on_hold"] and not damaged["compare_first"]
    record_file({"number": "CFC-901", **replied}, {"number": "CFC-0903", **replied}, {"number": "cfc 902", "state": "company_text", "held": True, "source": "the form itself"})
    assert lines[closed]["status"] == "Closed" and lines[closed]["on_record"] is None
    # a reply written again after its form was filled in: it is read first, whatever the form holds (live list, 25 Dec 2026)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status = 'awaiting_review' WHERE id = ?", (unsigned,))
    _draft(unsigned, "2026-03-05T08:00:00Z")
    again = next(r["inbox"] for r in TestClient(app).get("/api/technical-queries").json()["items"] if r["id"] == unsigned)
    assert again["status"] == "Awaiting approval" and again["next_action"] == "Read the reply and check it" and again["on_record"]["state"] == "company_text"


def test_a_person_marks_a_question_with_a_reply_on_record_as_answered_without_approving_another_reply(record_file):
    waits, plain = _query(1, None, "awaiting_review"), _query(2, None, "awaiting_review")
    _draft(waits, "2026-03-02T08:00:00Z")
    record_file({"number": "CFC-901", "state": "replied", "replied_on": "2026-03-04", "held": True, "source": "invented log"})

    def close(query_id: str, reviewer: bool = True) -> dict:
        return technical_queries.decide(query_id, "close", None, "note", None, None, True, True, reviewer=reviewer)

    with pytest.raises(ValueError, match="not allowed"):
        close(plain)  # nothing is known of this one: the usual way stays
    assert close(waits)["status"] == "resolved"
    with db.connect() as c:
        decision, comment = c.execute("SELECT decision, comment FROM query_decisions WHERE query_id = ?", (waits,)).fetchone()
        assert (decision, comment) == ("close", "a reply is on record: invented log, 2026-03-04")
        assert c.execute("SELECT COUNT(*) FROM query_decisions WHERE decision = 'approve'").fetchone()[0] == 0
    assert _kinds()["CFC"]["stages"] == {"app": 0, "engineer": 0, "send": 0, "record": 0, "done": 1} | {"app": 1}


def test_the_contractors_only_mail_came_after_the_reply_on_record_so_the_question_is_open(record_file):
    _query(1, "05 Mar 2026")  # its mail came on 1 March
    record_file({"number": "CFC-901", "state": "replied", "replied_on": "2026-02-10", "held": True, "source": "invented log"})
    assert (_kinds()["CFC"]["late"], _kinds()["CFC"]["stages"]["record"]) == (1, 0)


def test_only_a_subject_that_says_nothing_but_test_is_a_test():
    said = {s: technical_query_records.is_test({"subject": s}) for s in ("Test", "FW: test e-mail 2", "TEST record - please ignore", "[Test] Hydro pressure", "Testing", "Test pressure of spool", "[Test]", "Test query 3")}
    assert [s for s, v in said.items() if v] == ["Test", "FW: test e-mail 2", "TEST record - please ignore", "[Test]", "Test query 3"]


def test_an_outside_reply_older_than_the_contractors_next_mail_or_not_readable_is_not_said(record_file):
    row = {"ref_type": "TQ", "ref_number": "00012"}
    record_file({"number": "TQ-12", "state": "replied", "replied_on": "2026-03-04", "held": True, "source": "log"})
    assert technical_query_records.of(row, date(2026, 3, 4))["replied_on"] == "2026-03-04"
    assert technical_query_records.of(row, date(2026, 3, 5)) is None
    record_file({"number": "TQ-12", "state": "replied", "replied_on": "soon", "source": "log"}, {"number": "TQ-12", "state": "replied", "source": "log"}, "x", {"state": "replied"})
    assert technical_query_records.of(row, None) is None
    (settings.data_dir / technical_query_records.FILE_NAME).write_text("{")
    assert technical_query_records.of(row, None) is None


def test_a_record_made_to_try_the_app_is_in_no_figure():
    _query(1, None)
    test = _query(2, None, "awaiting_review")
    with db.connect() as c:
        c.execute("UPDATE technical_queries SET discipline_code = 'TEST' WHERE id = ?", (test,))
    brief = _brief()
    assert (brief["queries"]["open"], brief["queries"]["tests"], _kinds(brief)["CFC"]["total"]) == (1, 1, 1)


def test_a_letter_with_no_recorded_type_is_other_mail_and_not_in_the_list_of_letters(monkeypatch):
    for doc in ("one", "untyped"):
        _paper(doc)
        _type(doc, "letter")
    real = L.all_rows
    # known as a letter by its number or its mail, with no type on record: it shows the words of its button
    monkeypatch.setattr(L, "all_rows", lambda *a, **k: [{**r, "type": None, "type_words": "Letters and messages"} if r["document_id"] == "untyped" else r for r in real(*a, **k)])
    client = TestClient(app)
    kinds = _kinds()
    assert (kinds["letter"]["total"], kinds["mail"]["total"]) == (1, 1)
    for kid, doc in (("letter", "one"), ("mail", "untyped")):
        asked = dict(p.split("=") for p in unquote(kinds[kid]["search"][1:]).split("&"))
        rows = client.get("/api/register", params={"button": asked["kind"], "type": asked["type"]}).json()["rows"]
        assert [r["document_id"] for r in rows] == [doc]
    # an address kept from before still opens the letters, and the old word still finds them
    assert client.get("/api/register", params={"type": "Correspondence: letter"}).json()["total"] == 1
    assert client.get("/api/register", params={"type": "Correspondence"}).json()["total"] == 1
    assert client.get("/api/register", params={"q": "correspondence"}).json()["total"] == 2


def test_the_press_of_a_letter_opens_exactly_the_letters():
    for doc, kind in (("one", "letter"), ("two", "transmittal"), ("three", "cfc")):
        _paper(doc)
        _type(doc, kind)
    client = TestClient(app)
    kinds = _kinds()
    for kid in ("letter", "transmittal"):
        asked = dict(p.split("=") for p in kinds[kid]["search"][1:].split("&"))
        assert client.get("/api/register", params={"button": asked["kind"], "type": asked["type"]}).json()["total"] == kinds[kid]["total"] == 1


def test_a_question_opened_from_a_loaded_paper_has_no_day_and_stands_after_the_timed_ones():
    row = {"ref_type": "TQ", "subject": "Invented", "ref_display": None}
    line = {"status": "Awaiting approval", "days_left": None, "deadline": None, "next_action": ""}
    pairs = [({**row, "id": "loaded"}, {**line, "received_at": "2026-01-01T08:00:00Z"}), ({**row, "id": "mail"}, {**line, "received_at": "2026-03-01T08:00:00Z"})]
    [tq] = dashboard_work._questions(pairs, {}, {"loaded"}, TODAY)
    assert [(i["id"], i["came"]) for i in tq["items"]] == [("mail", "2026-03-01"), ("loaded", None)]
    assert (tq["since"], tq["not_timed"]) == ("2026-03-01", 1)


def test_a_kind_nobody_knew_yet_has_its_own_line():
    row = {"id": "x", "ref_type": "RFI", "subject": "Invented", "ref_display": None}
    line = {"status": "In progress", "days_left": None, "deadline": None, "next_action": "", "received_at": "2026-03-01T08:00:00Z"}
    [kind] = dashboard_work._questions([(row, line)], {}, set(), TODAY)
    assert (kind["id"], kind["label"], kind["total"], kind["search"]) == ("RFI", "RFI", 1, "?kind=RFI")


def test_a_submittal_without_a_review_is_in_work_and_letters_have_no_steps():
    _paper("sub", role="CONTRACTOR_SUBMITTAL", at="2026-03-08T09:00:00Z")
    _paper("let")
    _type("let", "letter")
    brief = _brief()
    kinds = _kinds(brief)
    assert kinds["submittal"]["stages"] == {"app": 1, "engineer": 0, "send": 0, "record": 0, "done": 0}
    assert kinds["submittal"]["items"][0]["document_id"] == "sub" and not kinds["submittal"]["items"][0]["reviewed_run"]
    assert kinds["letter"]["total"] == 1 and kinds["letter"]["stages"] is None
    assert brief["work"]["weeks"][-1] == {"from": "2026-03-08", "counts": {"submittal": 1}}


def test_a_deliverable_marked_submitted_with_no_paper_behind_it_waits_for_nobody():
    _paper("plan")
    for title, paper in (("Invented plan", "plan"), ("Invented line", None)):
        made = deliverables.create({"wbs_code": "INV-1", "title": title, "deliverable_type": "plan", "revision": title, "document_id": paper, "status": "submitted"}, created_by=None)
        assert made["status"] == "submitted"
    assert _kinds()["deliverable"]["stages"] == {"app": 1, "engineer": 1, "send": 0, "record": 0, "done": 0}


def test_only_what_the_caller_may_open_is_on_the_board():
    _paper("mine", role="CONTRACTOR_SUBMITTAL")
    _paper("theirs", role="CONTRACTOR_SUBMITTAL")
    scope = access.AccessScope(user_id="u", allowed_document_ids=frozenset({"mine"}), capabilities=frozenset())
    kinds = {k["id"]: k for k in dashboard_brief.brief(scope)["work"]["kinds"]}
    assert kinds["submittal"]["total"] == 1 and [i["document_id"] for i in kinds["submittal"]["items"]] == ["mine"]


def test_a_library_paper_marked_issued_for_review_is_a_list_of_its_own_and_never_waits():
    _paper("ifr")
    _paper("sent", role="CONTRACTOR_SUBMITTAL")
    for doc in ("ifr", "sent"):
        _type(doc, "datasheet", "IFR")
    brief = _brief()
    marked = next(x for x in brief["documents"]["needs"] if x["id"] == "for_review")
    rows = [r["document_id"] for r in L.all_rows(access.unrestricted_scope()) if L.in_need(r, "for_review")]
    assert marked["count"] == 1 and rows == ["ifr"]
    assert _kinds(brief)["submittal"]["total"] == 1


def test_the_standards_library_says_what_each_of_its_papers_is():
    """980 papers in the library, 897 under "Standard" on the Documents page (walk of 24 Dec 2026): the library's own list says why."""
    for doc in ("SAES-X-900 Invented", "Invented Company Procedure"):
        _paper(doc, role="COMPANY_STANDARD")
        _type(doc, "standard")
    submittal_review.ensure_schema()
    client = TestClient(app)
    said = {r["id"]: r["kind"] for r in client.get("/api/standards").json()}
    page = client.get("/api/register", params={"limit": 200}).json()
    words = {b["id"]: b["label"] for b in page["buttons"]}
    assert said["SAES-X-900 Invented"] == "Standard"
    assert said == {r["document_id"]: words[r["button"]] for r in page["rows"]}


def test_two_submittals_of_one_title_say_what_tells_them_apart():
    for doc, number, revision in (("a1", None, "0"), ("a2", None, "1"), ("b1", None, None), ("b2", None, None), ("c", None, None)):
        _paper(doc, role="CONTRACTOR_SUBMITTAL", number=number, revision=revision, at="2026-03-08T09:00:00Z")
    with db.connect() as c:
        c.execute("UPDATE document_classification SET title = 'Study procedure' WHERE document_id IN ('a1', 'a2')")
        c.execute("UPDATE document_classification SET title = 'Pump sheet' WHERE document_id IN ('b1', 'b2')")
        c.execute("UPDATE documents SET filename = 'pump.pdf' WHERE id IN ('b1', 'b2')")
    apart = {i["document_id"]: i["apart"] for i in _kinds()["submittal"]["items"]}
    assert (apart["a1"], apart["a2"]) == ("Revision 0", "Revision 1")
    same = {apart[d] for d in ("b1", "b2") if d in apart}  # the board names the first few only
    assert same <= {"The app holds 2 files of this name"} and same
    assert apart.get("c") is None

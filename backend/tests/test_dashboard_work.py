"""Every kind of contractor work on one board (owner, 24 Dec 2026): the kinds come from the data, each count is the number of rows its own
page lists, a kind nobody has sent yet is said to be empty, and only what the caller may open is counted. Invented values only."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import access, dashboard_brief, dashboard_work, db, deliverables, submittal_review
from app import document_register_list as L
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
    assert cfc["stages"] == {"app": 1, "engineer": 1, "send": 1, "done": 1} and cfc["total"] == 4
    assert (cfc["late"], cfc["late_to_send"], cfc["dated"]) == (1, 1, 2)
    assert cfc["soon"] == {"app": 0, "engineer": 1, "send": 0, "first": "2026-03-12"}
    assert [i["id"] for i in cfc["items"]][:2] == [late, waits]
    assert cfc["items"][0]["came"] == cfc["since"] == "2026-03-01"
    assert cfc["late"] == brief["queries"]["late"]["count"] and cfc["stages"]["engineer"] == brief["queries"]["waiting"]["count"]
    assert cfc["search"] == "?kind=CFC"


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
    assert (kind["id"], kind["label"], kind["total"], kind["search"]) == ("RFI", "RFI", 1, "?kind=other")


def test_a_submittal_without_a_review_is_in_work_and_letters_have_no_steps():
    _paper("sub", role="CONTRACTOR_SUBMITTAL", at="2026-03-08T09:00:00Z")
    _paper("let")
    _type("let", "letter")
    brief = _brief()
    kinds = _kinds(brief)
    assert kinds["submittal"]["stages"] == {"app": 1, "engineer": 0, "send": 0, "done": 0}
    assert kinds["submittal"]["items"][0]["document_id"] == "sub" and not kinds["submittal"]["items"][0]["reviewed_run"]
    assert kinds["letter"]["total"] == 1 and kinds["letter"]["stages"] is None
    assert brief["work"]["weeks"][-1] == {"from": "2026-03-08", "counts": {"submittal": 1}}


def test_a_deliverable_marked_submitted_with_no_paper_behind_it_waits_for_nobody():
    _paper("plan")
    for title, paper in (("Invented plan", "plan"), ("Invented line", None)):
        made = deliverables.create({"wbs_code": "INV-1", "title": title, "deliverable_type": "plan", "revision": title, "document_id": paper, "status": "submitted"}, created_by=None)
        assert made["status"] == "submitted"
    assert _kinds()["deliverable"]["stages"] == {"app": 1, "engineer": 1, "send": 0, "done": 0}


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

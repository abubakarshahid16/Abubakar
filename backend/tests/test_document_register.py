"""The document register (owner, 2 Dec 2026 20:15 PKT): read from the file name and first page, never invented; types from the local
groups file with Unknown allowed; revisions linked; an engineer's correction kept with who, when and the old value and never
overwritten; every type button's count equals the list it opens, under a team filter too; the dry run writes nothing; no document
content changes. INVENTED data only: invented groups g01..g05 and invented numbers of the client's shapes."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import access, aim_round2, db, document_groups
from app import document_register as R
from app import document_register_list as L
from app import document_register_store as S
from app.config import settings
from app.db import connect
from app.main import app

NOW = "2026-12-02T00:00:00Z"
EPC = "999999X-1234-DW-0001-0001-001"
EPC2 = "999998Y-1234-PR-0002-0003-004"
SUB = "CONTRACTOR_SUBMITTAL"
CFC = "10000-ABCDE-XYZ-CFC-00001"
TQ = "10000-ABCDE-XYZ-TQ-00002"
GROUPS = {
    "_about": "invented groups for tests",
    "groups": {
        "g01": {"label": "Alpha layout set", "family": "drawing_diagram", "kind": "drawing", "words": ["alpha layout"]},
        "g02": {"label": "Beta pump sheet", "family": "datasheet", "kind": "datasheet", "words": ["beta pump sheet"]},
        "g03": {"label": "Gamma study pack", "family": "study_calculation", "kind": None, "words": ["gamma study"]},
        "g04": {"label": "Delta method note", "family": "written_document", "kind": "procedure", "words": ["delta method"]},
        "g05": {"label": "Epsilon list", "family": "list_register", "kind": None, "words": ["epsilon list"]},
    },
}


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "document_register_enabled", True)
    (tmp_path / document_groups.LOCAL_NAME).write_text(json.dumps(GROUPS), encoding="utf-8")
    monkeypatch.setattr(document_groups, "LOCAL_OVERRIDE", None)
    db.reset_connection()
    db.init_db()
    yield
    access.set_user_resolver(None)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()


def _doc(doc_id: str, filename: str, first_page: str = "", *, role: str | None = None, grants=()) -> None:
    with connect() as c:
        c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,?,?,'ready',?)",
                  (doc_id, filename, f"sha-{doc_id}", 1, f"/x/{doc_id}", NOW))
        c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, ?, 0)",
                  (doc_id, first_page, len(first_page)))
        if role:
            c.execute("INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?,?,'none')",
                      (doc_id, role))
        for g in grants:
            c.execute("INSERT OR IGNORE INTO document_role_access (document_id,role_id,permission,granted_at,granted_by)"
                      " VALUES (?,?,'read',?,NULL)", (doc_id, g, NOW))


def _user(uid: str, role: str, kind: str) -> str:
    rid = f"role_{role}"
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                  (uid, f"{uid}@example.test", uid, "h", NOW))
        c.execute("INSERT OR IGNORE INTO roles (id,name,description,kind,created_at) VALUES (?,?,?,?,?)", (rid, role, role, kind, NOW))
        c.execute("INSERT OR IGNORE INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)", (uid, rid, NOW))
    return rid


def _cls(doc_id: str) -> dict:
    row = connect().execute("SELECT * FROM document_classification WHERE document_id = ?", (doc_id,)).fetchone()
    return dict(row) if row else {}


# ------------------------------------------------------------------ reading: each shape and its revision


def test_the_epc_number_and_its_revision_are_read_from_the_file_name():
    got = R.read(f"{EPC} Rev 04 Alpha layout.pdf", "")
    assert got.value("number") == EPC and got.fields["number"].where == "file name"
    assert got.value("revision") == "04" and got.fields["revision"].where == "file name"
    assert got.value("title") == "Alpha layout"
    assert got.value("type") == "g01"  # the local groups file's words, in the file name


@pytest.mark.parametrize("name, kind", [(f"{CFC}.pdf", "cfc"), (f"{TQ} reply.pdf", "tq"), ("10000-ABCDE-XYZ-IQ-00003.docx", "iq")])
def test_the_correspondence_number_shape_is_read_with_its_kind(name, kind):
    got = R.read(name, "")
    assert got.value("number") == name.split(" ")[0].rsplit(".", 1)[0]
    assert got.value("type") == kind
    assert R.button_of(kind, None) == "correspondence"


def test_numbers_and_revisions_on_the_first_page_are_read_and_say_so():
    page = f"COMPANY\nDocument title: Delta method note for flushing\nDoc No: {EPC2}\nRev. B\nDate: 2025-04-03\nStatus: IFA\n"
    got = R.read("scan0001.pdf", page)
    assert got.value("number") == EPC2 and got.fields["number"].where == R.WHERE_NUMBER_LINE
    assert got.value("revision") == "B" and got.fields["revision"].where == "first page, the Revision line"
    assert got.value("title") == "Delta method note for flushing"
    assert got.value("date") == "2025-04-03"
    assert got.value("status") == "IFA"
    assert got.value("type") == "g04"


@pytest.mark.parametrize("text", ["Rev 04", "REV: 04", "Revision 04", "rev.04", "Rev No. 04", "_Rev04_"])
def test_revision_spellings(text):
    assert R.read(f"{EPC}{text if text.startswith('_') else ' ' + text}.pdf", "").value("revision") == "04"


@pytest.mark.parametrize("word", ["Review", "Revised", "Revision History", "Rev No", "Reverse"])
def test_words_that_start_like_rev_are_no_revision(word):
    assert R.read(f"Pump {word}.pdf", "").value("revision") is None


def test_a_value_that_cannot_be_read_stays_blank_and_is_flagged_with_why():
    got = R.read("scan0001.pdf", "")
    for name in ("number", "revision", "type", "discipline", "originator", "status", "date"):
        assert got.value(name) is None, name
        assert got.fields[name].why, name
    assert got.fields["number"].as_evidence() == {"read": False, "why": got.fields["number"].why, "reader": R.READER_VERSION}


def test_two_different_values_on_the_first_page_are_never_chosen_between():
    page = "Rev 0\nRev 1\nRev 2\nDate: 2025-01-02\nDate: 2025-03-04\nIFR IFA IFC\n"
    got = R.read("plain.pdf", page)
    assert got.value("revision") is None and "more than one" in got.fields["revision"].why
    assert got.value("date") is None and "more than one" in got.fields["date"].why
    assert got.value("status") is None and "more than one" in got.fields["status"].why


def test_the_revision_line_wins_over_a_revision_cited_inside_a_sentence():
    page = "Revision: C\nPlease confirm the size shown on drawing 999-AB-0001 Rev. 2 and Rev 3 of the list.\n"
    got = R.read("query.pdf", page)
    assert got.value("revision") == "C" and got.fields["revision"].where == "first page, the Revision line"
    assert R.read("q.pdf", "Revision: A\nRevision: B\n").value("revision") is None


def test_a_date_whose_day_and_month_could_swap_is_not_read():
    assert R.parse_date("03/04/2025") is None
    assert R.parse_date("13/04/2025") == "2025-04-13"
    assert R.parse_date("3-Apr-2025") == "2025-04-03"
    assert R.parse_date("2025-02-30") is None
    assert R.read("x.pdf", "Date: 03/04/2025").value("date") is None


# ------------------------------------------------------------------ types


def test_types_come_from_the_local_groups_file_plus_the_fixed_ones_and_unknown_is_allowed():
    ids = {t["id"] for t in R.types()}
    assert {"g01", "g02", "g03", "g04", "g05"} <= ids
    assert {"contract", "standard", "tq", "cfc", "iq", "letter", "pid", "unknown"} <= ids
    assert R.label_of("g03") == "Gamma study pack"
    # a group with no kind is placed by its family; a list group with no kind is Other
    assert R.button_of("g03", None) == "study" and R.button_of("g05", None) == "other"
    assert R.button_of("g01", None) == "drawing" and R.button_of("g02", None) == "datasheet"
    assert R.button_of(None, "CONTRACTOR_SUBMITTAL") == "submittal" and R.button_of(None, None) == "other"
    # the role an administrator set decides Standard, and Contract unless the type says drawing, P&ID or letter (owner C.10 / C.6,
    # 6 Dec 2026: a drawing in a contract package is still a drawing; one answer for every count by kind)
    assert R.button_of("g02", "CONTRACT_DOCUMENT") == "contract" and R.button_of(None, "COMPANY_STANDARD") == "standard"
    assert R.button_of(None, "CONTRACT_DOCUMENT") == "contract" and R.button_of("g01", "COMPANY_STANDARD") == "standard"
    assert R.button_of("g01", "CONTRACT_DOCUMENT") == "drawing" and R.button_of("pid", "CONTRACT_DOCUMENT") == "pid"
    assert R.button_of("letter", "CONTRACT_DOCUMENT") == "correspondence"
    assert R.read("x.pdf", "", "COMPANY_STANDARD").value("type") == "standard"


def test_no_group_name_is_written_in_code():
    source = (Path(R.__file__)).read_text(encoding="utf-8") + Path(S.__file__).read_text(encoding="utf-8")
    for row in GROUPS["groups"].values():
        assert row["label"] not in source


def test_pid_and_the_number_type_code_name_a_type_and_unknown_is_not_refused():
    assert R.read("Unit 10 P&ID sheet 2.pdf", "").value("type") == "pid"
    assert R.button_of("pid", None) == "pid"
    assert R.read("x.pdf", "DOCUMENT NO: 999-AB-SP-0001\nSome paper").value("type") in ("specification",)
    assert R.read("x.pdf", "nothing here").value("type") is None


# ------------------------------------------------------------------ store, links


def test_fill_writes_empty_fields_with_history_by_the_reader():
    _doc("d1", f"{EPC} Rev 04 Alpha layout.pdf", "Discipline: Piping\nOriginator: Invented Works Ltd\n")
    f = S.fill(connect(), "d1")
    assert set(f.written) >= {"number", "revision", "type", "title", "discipline", "originator"}
    c = _cls("d1")
    assert (c["document_number"], c["revision"], c["register_kind"], c["discipline"]) == (EPC, "04", "g01", "Piping")
    assert c["originator"] == "Invented Works Ltd"
    ev = json.loads(c["register_evidence"])
    assert ev["document_number"]["where"] == "file name" and ev["issue_status"]["read"] is False
    hist = S.history("d1")
    assert {h["field"] for h in hist} >= {"number", "revision", "type"}
    assert all(h["by"] == R.BY_READER and h["old_value"] is None for h in hist)


def test_the_reader_never_overwrites_a_value_held_or_set_by_a_person():
    _doc("d1", f"{EPC} Rev 04 Alpha layout.pdf", role="CONTRACTOR_SUBMITTAL")
    with connect() as c:
        c.execute("UPDATE document_classification SET revision = '03' WHERE document_id = 'd1'")  # someone else's value
    S.fill(connect(), "d1")
    assert _cls("d1")["title"] == "Alpha layout"
    S.set_field("d1", "title", "", None)  # a person cleared the title: a choice too
    S.fill(connect(), "d1")
    c = _cls("d1")
    assert c["revision"] == "03" and c["title"] is None and c["document_number"] == EPC


def test_revisions_are_linked_latest_current_and_an_unorderable_code_never_linked():
    for i, rev in (("a", "02"), ("b", "03"), ("c", "04")):
        _doc(i, f"{EPC} Rev {rev}.pdf", role=SUB)
    _doc("x", f"{EPC}.pdf", role=SUB)
    with connect() as c:
        c.execute("UPDATE document_classification SET document_number = ?, revision = 'IFR' WHERE document_id = 'x'", (EPC,))
    for i in ("a", "b", "c", "x"):
        S.fill(connect(), i)
    assert (_cls("a")["superseded_by"], _cls("b")["superseded_by"], _cls("c")["superseded_by"]) == ("b", "c", None)
    assert _cls("x")["superseded_by"] is None
    # CRS Round 2 reads these links
    link = aim_round2.find_earlier(connect(), "c", frozenset({"a", "b", "c", "x"}))
    assert link.earlier_id == "b"
    rows = {r["document_id"]: r for r in L.all_rows(access.AccessScope(user_id=None, allowed_document_ids=frozenset("abcx")))}
    assert rows["c"]["state"] == "current" and rows["a"]["state"] == "superseded" and rows["x"]["state"] is None
    assert rows["b"]["state_words"] == "Superseded by Rev 04"


def test_a_company_standards_own_fields_are_left_to_the_standards_library():
    _doc("s1", f"{EPC2} Rev 1 Gamma study.pdf", "Discipline: Piping\n", role="COMPANY_STANDARD")
    f = S.fill(connect(), "s1")
    c = _cls("s1")
    assert (c["document_number"], c["revision"], c["title"], c["discipline"]) == (None, None, None, None)
    assert c["register_kind"] == "standard" and f.read["number"][0] == EPC2 and "number" in f.kept


def test_a_link_set_by_a_person_or_a_standard_is_never_changed():
    _doc("s1", f"{EPC2} Rev 1.pdf", role="COMPANY_STANDARD")
    _doc("s2", f"{EPC2} Rev 2.pdf", role="COMPANY_STANDARD")
    _doc("p1", f"{EPC} Rev 1.pdf", role=SUB)
    _doc("p2", f"{EPC} Rev 2.pdf", role=SUB)
    _doc("p3", "other.pdf")
    with connect() as c:
        c.execute("UPDATE document_classification SET superseded_by = 'p3' WHERE document_id = 'p1'")
    for i in ("s1", "s2", "p1", "p2"):
        S.fill(connect(), i)
    assert _cls("s1")["superseded_by"] is None  # a standard's editions are the standards screen's
    assert _cls("p1")["superseded_by"] == "p3"  # set elsewhere: kept


def test_an_engineer_correction_keeps_who_when_and_the_old_value_and_relinks():
    _user("ed", "admin", "capability")
    _doc("a", f"{EPC} Rev 02.pdf", role=SUB)
    _doc("b", f"{EPC} Rev 03.pdf", role=SUB)
    S.fill(connect(), "a")
    S.fill(connect(), "b")
    assert _cls("a")["superseded_by"] == "b"
    out = S.set_field("b", "revision", "01", "ed")
    assert out["changed"] is True
    last = [h for h in S.history("b") if h["field"] == "revision"][-1]
    assert (last["field"], last["old_value"], last["new_value"], last["changed_by"], last["by_person"]) == ("revision", "03", "01", "ed", True)
    assert last["changed_at"]
    assert _cls("b")["superseded_by"] == "a" and _cls("a")["superseded_by"] is None  # relinked by the new order
    S.fill(connect(), "b")
    assert _cls("b")["revision"] == "01"  # the reader never writes it again
    with pytest.raises(Exception):
        connect().execute("UPDATE document_field_history SET new_value = 'x'")
    with pytest.raises(Exception):
        connect().execute("DELETE FROM document_field_history")
    with pytest.raises(S.InvalidValue):
        S.set_field("b", "type", "no-such-type", "ed")
    with pytest.raises(S.InvalidValue):
        S.set_field("b", "date", "03/04/2025", "ed")
    assert S.set_field("b", "type", "unknown", "ed")["changed"] is True  # Unknown is allowed


# ------------------------------------------------------------------ the API: buttons = lists, team filter, access


@pytest.fixture
def world(monkeypatch):
    admin = _user("ed", "admin", "capability")
    civil = _user("reader", "Civil", "discipline")
    piping = _user("piper", "Piping", "discipline")
    _doc("c1", "Contract part one.pdf", role="CONTRACT_DOCUMENT", grants=(admin, civil))
    _doc("s1", "Company standard.pdf", role="COMPANY_STANDARD", grants=(admin, civil, piping))
    _doc("d1", f"{EPC} Rev 01 Alpha layout.pdf", grants=(admin, civil))
    _doc("d2", f"{EPC} Rev 02 Alpha layout.pdf", grants=(admin, piping))
    _doc("d3", "Unit 10 P&ID.pdf", grants=(admin, piping))
    _doc("q1", f"{CFC}.pdf", grants=(admin, civil))
    _doc("u1", "scan0001.pdf", role="CONTRACTOR_SUBMITTAL", grants=(admin, piping))
    _doc("u2", "scan0002.pdf", grants=(admin,))
    for i in ("c1", "s1", "d1", "d2", "d3", "q1", "u1", "u2"):
        S.fill(connect(), i)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda r: r.headers.get("x-test-user") or None)
    return TestClient(app)


def H(u):
    return {"x-test-user": u}


def _get(client, user, **params):
    r = client.get("/api/register", params=params, headers=H(user))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("user, teams", [("ed", None), ("ed", ["Civil"]), ("ed", ["Piping", "Civil"]), ("reader", None),
                                         ("reader", ["Civil"])])
def test_every_button_count_equals_the_list_it_opens(world, user, teams):
    base = {"team": teams} if teams else {}
    page = _get(world, user, **base)
    for b in page["buttons"]:
        listed = _get(world, user, button=b["id"], limit=200, **base)
        assert listed["total"] == b["count"] == len(listed["rows"]), b
        assert all(b["id"] == "all" or r["button"] == b["id"] for r in listed["rows"])


def test_a_team_filter_says_how_many_it_hides(world):
    page = _get(world, "ed", team=["Civil"])
    by = {b["id"]: b for b in page["buttons"]}
    assert (by["drawing"]["count"], by["drawing"]["hidden_by_team"]) == (1, 1)
    assert (by["pid"]["count"], by["pid"]["hidden_by_team"]) == (0, 1)
    assert by["all"]["count"] + by["all"]["hidden_by_team"] == 8
    assert _get(world, "ed")["buttons"][0]["hidden_by_team"] == 0


def test_buttons_are_the_plain_words_and_the_counts_are_over_what_the_person_may_open(world):
    page = _get(world, "reader")
    assert [b["label"] for b in page["buttons"]] == ["All", "Contract", "Standard", "Company procedures and regulations",
                                                    "Datasheet", "Procedure", "Drawing", "P&ID",
                                                    "Calculation", "Specification", "Studies and reports",
                                                    "Lists and registers", "Requisition", "Letters and messages", "Submittal",
                                                    "Type unclear"]
    by = {b["id"]: b["count"] for b in page["buttons"]}
    assert by["all"] == 4 and by["contract"] == 1 and by["standard"] == 1 and by["drawing"] == 1 and by["correspondence"] == 1
    assert "LicensorFinalBEP" not in json.dumps(page)
    assert {r["document_id"] for r in page["rows"]} == {"c1", "s1", "d1", "q1"}
    assert page["boundary"] == "Counts cover the library documents you can open."


def test_sort_filter_and_page_happen_on_the_server(world):
    rows = _get(world, "ed", sort="number", direction="asc")["rows"]
    numbered = [r["number"] for r in rows if r["number"]]
    assert numbered == sorted(numbered) and rows[-1]["number"] is None  # blanks last
    assert [r["document_id"] for r in _get(world, "ed", sort="revision", direction="desc", number=EPC)["rows"]] == ["d2", "d1"]
    assert {r["document_id"] for r in _get(world, "ed", type="alpha")["rows"]} == {"d1", "d2"}
    assert _get(world, "ed", limit=3, offset=0)["total"] == 8 and len(_get(world, "ed", limit=3, offset=6)["rows"]) == 2
    row = next(r for r in _get(world, "ed")["rows"] if r["document_id"] == "u2")
    assert row["flags"]["number"]["words"] == R.NOT_READ and row["type_words"] == "Unknown"
    assert world.get("/api/register?sort=bogus", headers=H("ed")).status_code == 422
    assert world.get("/api/register?button=bogus", headers=H("ed")).status_code == 422


def test_correction_route_needs_the_editor_permission_and_hides_unreadable_documents(world):
    assert world.patch("/api/register/d1", json={"field": "title", "value": "X"}, headers=H("reader")).status_code == 403
    assert world.patch("/api/register/d2", json={"field": "title", "value": "X"}, headers=H("reader")).status_code == 404
    assert world.get("/api/register/d2", headers=H("reader")).status_code == 404
    r = world.patch("/api/register/d1", json={"field": "title", "value": "Better title"}, headers=H("ed"))
    assert r.status_code == 200 and r.json()["changed"] is True
    rec = world.get("/api/register/d1", headers=H("reader")).json()
    assert rec["row"]["title"] == "Better title" and rec["row"]["where"]["title"] == "set by hand"
    last = rec["history"][-1]
    assert (last["field"], last["old_value"], last["new_value"], last["by"]) == ("title", "Alpha layout", "Better title", "ed")
    assert world.patch("/api/register/d1", json={"field": "nope", "value": "X"}, headers=H("ed")).status_code == 422
    audit = connect().execute("SELECT detail FROM audit_events WHERE action = 'register.correct'").fetchall()
    assert [a[0] for a in audit] == ["field=title"]  # the field's name only, never the value


def test_switch_off_answers_404_and_reads_nothing_at_ingestion(world, monkeypatch):
    monkeypatch.setattr(settings, "document_register_enabled", False)
    assert world.get("/api/register", headers=H("ed")).status_code == 404
    _doc("n1", f"{EPC2} Rev 05.pdf")
    S.on_indexed("n1")
    assert _cls("n1") == {}


# ------------------------------------------------------------------ the dry run, and no document content changed


def _script():
    path = Path(__file__).resolve().parents[2] / "scripts" / "register_fill.py"
    spec = importlib.util.spec_from_file_location("register_fill", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _content(path: Path) -> dict:
    import sqlite3

    c = sqlite3.connect(path)
    out = {t: sorted(repr(tuple(r)) for r in c.execute(f"SELECT * FROM {t}")) for t in ("documents", "pages", "chunks")}
    c.close()
    return out


def test_the_dry_run_writes_nothing_and_reports_the_awaiting_papers(tmp_path, capsys):
    _doc("a", f"{EPC} Rev 02 Alpha layout.pdf")
    _doc("b", f"{EPC} Rev 03.pdf")
    _doc("z", "scan0001.pdf")
    _doc("k", f"{EPC2} Rev 01 Alpha layout.pdf", role="CONTRACT_DOCUMENT")
    db.reset_connection()
    path = Path(settings.db_path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    mod = _script()
    out = mod.run(path, apply=False, ids=None, out=lambda *_: None)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert (out["awaiting"], out["awaiting_got"], out["awaiting_missed"]) == (3, 1, ["b", "z"])
    assert out["links"] == 0  # a and b are not of one type (b has none): never linked
    assert (out["protected"], out["protected_given"]) == (1, 0)  # the contract gets no number, revision, title or discipline
    assert out["written"]["number"] == 2
    assert mod.main(["--db", str(path), "--dry-run", "--groups", str(Path(settings.data_dir) / document_groups.LOCAL_NAME)]) == 0
    printed = capsys.readouterr().out
    assert "DRY RUN" in printed and "Alpha" not in printed and "scan0001" not in printed  # ids and counts only
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_apply_goes_through_the_app_and_changes_no_document_content(tmp_path):
    _doc("a", f"{EPC} Rev 02 Alpha layout.pdf", "Title: Alpha layout plan\n")
    _doc("b", f"{EPC} Rev 03 Alpha layout.pdf")
    S.set_field("b", "number", f"{EPC}", None)  # a person's value
    db.reset_connection()
    path = Path(settings.db_path)
    before = _content(path)
    out = _script().run(path, apply=True, ids=None, out=lambda *_: None)
    assert out["links"] == 1
    assert _content(path) == before
    db.reset_connection()
    assert _cls("a")["superseded_by"] == "b"
    hist = S.history("a")
    assert hist and all(h["by"] == R.BY_READER for h in hist)
    assert any(h["field"] == "number" and h["by_person"] for h in S.history("b"))


# ------------------------------------------------------------------ contractor submittals: type faults of the dry run (6 Dec)


def test_a_das_coded_datasheet_with_a_discipline_letter_and_a_pid_reference_line_is_a_datasheet_not_a_pid():
    page = "Page 1 of 5\nINVENTED OIL CO\nDATA SHEET FOR RELIEF VALVES\nDOCUMENT NO. DS-0000-DAS-E-01\nSheet 1 of 6\nP&ID Reference\nZ-1\n"
    got = R.read("DS-0000-DAS-E-01.pdf", page)
    assert got.value("type") == "datasheet"
    assert R.read("DS-0000-DAS-E-01.pdf", "").value("type") == "datasheet"  # the file name's own code
    assert R.read("DS-0000-DAS-M-02.pdf", "").value("type") == "datasheet"


def test_pid_still_wins_when_it_is_the_type_or_the_title():
    assert R.read("ZZ0000-PID-E-01.pdf", "").value("type") == "pid"
    assert R.read("scan.pdf", "INVENTED OIL CO\nPIPING AND INSTRUMENT DIAGRAM\nUnit 10\n").value("type") == "pid"
    assert R.read("scan.pdf", "Notes\nP&ID Reference: Z-1\nsome paper\n").value("type") is None


def test_an_unknown_group_id_is_unknown_and_a_known_group_shows_its_label():
    assert R._group_type("g04") == "g04" and R._group_type("g03") == "g03"
    assert R._group_type("g99") is None and R._group_type(None) is None
    assert R.label_of("g04") == "Delta method note" and R.label_of("g04") != "g04"
    assert R.read("Delta method note 1.pdf", "").value("type") == "g04"


def test_a_datasheet_heading_decides_when_the_number_code_says_specification():
    page = "INVENTED OIL CO\nCONTRACT NO: ZZ000\nMECHANICAL DATASHEET\nINVENTED FACILITY\nTEST DRUMS\nCONTRACTOR DOC NO: ZZ0-SP-0001\n"
    assert R.read("ZZ0-SP-0001_00.pdf", page).value("type") == "datasheet"
    # a specification that merely mentions data sheets in a sentence stays what its number says
    spec = "INVENTED OIL CO\nSPECIFICATION FOR PUMPS\nDOC NO: ZZ0-SP-0002\nSee the data sheet for details\n"
    assert R.read("ZZ0-SP-0002_00.pdf", spec).value("type") == "specification"


def test_the_register_page_shows_a_placed_documents_group_label_never_its_raw_id(world):
    rows = _get(world, "ed", type="alpha")["rows"]
    assert rows and all(r["type"] == "g01" and r["type_words"] == "Alpha layout set" for r in rows)


@pytest.mark.parametrize("line", [
    "P&ID DRAWING",
    "P&ID Drawing - Unit 12 Compressor",
    "P&ID: Unit 12 Compressor",
    "Piping and Instrumentation Diagram (P&ID) for Unit 12 Compressor Train A and B Sheet 1",
])
def test_real_pid_title_lines_stay_pid(line):
    assert R.read("scan.pdf", f"INVENTED OIL CO\n{line}\nSheet 1\n").value("type") == "pid"


@pytest.mark.parametrize("line", ["P&ID Reference : 12", "P&ID Number: 1234"])
def test_a_pid_reference_line_does_not_make_a_pid(line):
    assert R.read("scan.pdf", f"INVENTED OIL CO\nSome paper\n{line}\n").value("type") is None


def test_a_pid_title_beats_a_datasheet_code_found_only_in_the_body_but_a_file_name_code_wins():
    page = "INVENTED OIL CO\nP&ID DRAWING\nUnit 12\nDOCUMENT NO. DS-0000-DAS-E-01\n"
    assert R.read("scan.pdf", page).value("type") == "pid"
    assert R.read("DS-0000-DAS-E-01.pdf", page).value("type") == "datasheet"


def test_a_file_that_came_with_a_query_is_no_older_revision_of_the_query():
    number = "10850-ABC-XYZ-CFC-00099"
    for name, attached in (
        (f"{number}-ATTACHMENT_1.pdf", True),
        (f"{number} Annex A.pdf", True),
        (f"{number}_Encl 2.pdf", True),
        (f"{number}.pdf", False),
        (f"{number} Rev 01.pdf", False),
        (f"{number} Attachments register of the site.pdf", True),
        (f"{number} Attachmentless.pdf", False),
        ("Attachment 1.pdf", False),
    ):
        assert R.is_attached_file(name) is attached, name
    for doc, name, rev in (("old", f"{number} Rev 00.pdf", "00"), ("att", f"{number}-ATTACHMENT_1.pdf", "00"), ("new", f"{number} Rev 01.pdf", "01")):
        _doc(doc, name)
        with connect() as c:
            c.execute(
                "INSERT INTO document_classification (document_id, document_number, revision, register_kind, suggested_by) VALUES (?,?,?,'cfc','pattern')",
                (doc, number, rev),
            )
    S.relink(connect(), number)
    assert (_cls("old")["superseded_by"], _cls("att")["superseded_by"], _cls("new")["superseded_by"]) == ("new", None, None)


def test_an_attachment_a_reviewer_filed_as_a_contract_paper_may_be_a_source():
    from app import technical_queries as tq

    roles = {
        "contract": ("CONTRACT_DOCUMENT", NOW),
        "standard": ("COMPANY_STANDARD", NOW),
        "waiting": ("CONTRACT_DOCUMENT", None),  # a role, but nobody filed it: still only the query's own attachment
        "sent": (SUB, NOW),
        "bare": (None, NOW),
    }
    with connect() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS query_attachments (id TEXT PRIMARY KEY, message_id TEXT, filename TEXT, media_type TEXT,"
            " size_bytes INTEGER, document_id TEXT, created_at TEXT, filed_at TEXT, filed_by TEXT)"
        )
        c.execute("PRAGMA foreign_keys=OFF")
    for doc, (role, filed) in roles.items():
        _doc(doc, f"{doc}.pdf", role=role)
        with connect() as c:
            c.execute(
                "INSERT INTO query_attachments (id, message_id, filename, media_type, size_bytes, document_id, created_at, filed_at)"
                " VALUES (?, 'm', 'x.pdf', 'application/pdf', 1, ?, ?, ?)",
                (doc, doc, NOW, filed),
            )
    assert tq.query_attachment_document_ids(connect()) == {"waiting", "sent", "bare"}

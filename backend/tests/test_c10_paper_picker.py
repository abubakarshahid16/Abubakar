"""C.10 (owner, 6 Dec 2026): the review page's paper picker lists every paper the caller may read, in five groups, with no cap."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import access, db, paper_picker
from app.config import settings
from app.db import connect
from app.main import app

NOW = "2026-09-05T00:00:00Z"


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "c10.sqlite")
    db.reset_connection(); db.init_db()
    yield
    access.set_user_resolver(None)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()


def _doc(doc_id, *, role=None, kind=None, doc_type=None, number=None, at=NOW, register_kind=None):
    conn = connect()
    with conn:
        conn.execute("""INSERT INTO documents
            (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)
            VALUES (?,?,?,1,?,'ready',1,?)""", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", f"{doc_id}.pdf", at))
        if role or doc_type or number or register_kind:
            conn.execute("""INSERT INTO document_classification
                (document_id,suggested_by,doc_type,document_role,document_number,register_kind) VALUES (?,?,?,?,?,?)""",
                (doc_id, "pattern", doc_type, role, number, register_kind))
        if kind:
            conn.execute("INSERT INTO document_kinds (document_id,kind,state,routed_at) VALUES (?,?,?,?)",
                         (doc_id, kind, "suggested", NOW))


def _grant(user_id, document_ids):
    conn = connect()
    with conn:
        conn.execute("INSERT OR IGNORE INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                     (user_id, f"{user_id}@x", user_id, "h", NOW))
        rid = f"role_{user_id}"
        conn.execute("INSERT OR IGNORE INTO roles (id,name,description,created_at) VALUES (?,?,?,?)", (rid, rid, rid, NOW))
        conn.execute("INSERT OR IGNORE INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)", (user_id, rid, NOW))
        for d in document_ids:
            conn.execute("INSERT OR IGNORE INTO document_role_access (document_id,role_id,permission,granted_at)"
                         " VALUES (?,?,'read',?)", (d, rid, NOW))


def _names(body):
    return {g["name"]: [i["id"] for i in g["items"]] for g in body["groups"]}


def test_every_paper_is_in_exactly_one_of_the_five_groups():
    _doc("s", role="CONTRACTOR_SUBMITTAL")
    _doc("c", role="CONTRACT_DOCUMENT")
    _doc("sp", kind="specification")
    _doc("dw", kind="drawing")
    _doc("dt", register_kind="drawing")
    _doc("lt", kind="letter")
    _doc("tm", register_kind="tq")
    _doc("ot", kind="datasheet")
    _doc("none")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    assert [g["name"] for g in body["groups"]] == list(paper_picker.GROUPS)
    assert len(paper_picker.GROUPS) == 6
    got = _names(body)
    assert got["Submittals"] == ["s"]
    assert sorted(got["Contracts and Specifications"]) == ["c", "sp"]
    assert sorted(got["Drawings"]) == ["dt", "dw"]
    assert sorted(got["Letters and messages"]) == ["lt", "tm"]
    assert sorted(got["Other"]) == ["none", "ot"]
    # every count equals its list, and the total equals every paper held
    assert all(g["count"] == len(g["items"]) for g in body["groups"])
    assert body["total"] == 9 == sum(g["count"] for g in body["groups"])
    assert "9 documents you may open" in body["boundary"]


def test_a_drawing_or_a_letter_inside_a_contract_package_is_still_a_drawing_or_a_letter():
    _doc("cd", role="CONTRACT_DOCUMENT", kind="drawing")
    _doc("cl", role="CONTRACT_DOCUMENT", kind="letter")
    _doc("sd", role="CONTRACTOR_SUBMITTAL", kind="drawing")  # a contractor submittal stays a Submittal
    got = _names(TestClient(app).get("/api/reviews/paper-picker").json())
    assert got["Drawings"] == ["cd"] and got["Letters and messages"] == ["cl"] and got["Submittals"] == ["sd"]


def test_there_is_no_cap():
    for i in range(1200):
        _doc(f"d{i:04d}", role="CONTRACTOR_SUBMITTAL")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    assert body["total"] == 1200
    assert body["groups"][0]["count"] == len(body["groups"][0]["items"]) == 1200


def test_rule_books_are_the_sixth_and_last_group_and_the_template_is_left_out():
    _doc("book", role="COMPANY_STANDARD")
    _doc("book2", kind="standard", role="COMPANY_STANDARD")
    _doc("tpl", role="CRS_TEMPLATE")
    _doc("paper", role="CONTRACTOR_SUBMITTAL")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    assert [g["name"] for g in body["groups"]][-1] == "Standards"
    got = _names(body)
    assert sorted(got["Standards"]) == ["book", "book2"] and got["Submittals"] == ["paper"]
    assert [g["count"] for g in body["groups"]][-1] == 2
    assert body["total"] == 3 and all(g["count"] == len(g["items"]) for g in body["groups"])
    assert "not counting the CRS template" in body["boundary"]


def test_a_caller_sees_only_the_papers_they_may_read(monkeypatch):
    _doc("mine", role="CONTRACTOR_SUBMITTAL", number="XX-100")
    _doc("hidden", role="CONTRACTOR_SUBMITTAL", number="SECRET-9")
    _grant("u1", ["mine"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u1")
    response = TestClient(app).get("/api/reviews/paper-picker")
    body = response.json()
    assert _names(body)["Submittals"] == ["mine"]  # positive first
    assert body["total"] == 1
    assert "hidden" not in response.text and "SECRET-9" not in response.text


def test_newest_first_inside_a_group_and_the_number_travels():
    _doc("old", role="CONTRACTOR_SUBMITTAL", at="2026-01-01T00:00:00Z")
    _doc("new", role="CONTRACTOR_SUBMITTAL", number="PO-7", at="2026-06-01T00:00:00Z")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    items = body["groups"][0]["items"]
    assert [i["id"] for i in items] == ["new", "old"]
    assert items[0]["number"] == "PO-7" and items[1]["number"] is None


def test_an_unknown_parameter_is_refused():
    assert TestClient(app).get("/api/reviews/paper-picker?limit=5").status_code == 422


def test_a_technical_query_paper_is_correspondence_and_a_register_typed_contract_is_a_contract():
    """The picker reads the one kind home (`document_register_list.kinds`), so a paper the register typed as a technical query, CFC or IQ
    is in Letters and messages, and one typed as a contract is in Contracts, whatever the sorter's own kind says (or says nothing)."""
    _doc("q1", register_kind="tq")
    _doc("q2", register_kind="cfc")
    _doc("q3", register_kind="iq")
    _doc("k1", register_kind="contract")
    _doc("x1")
    got = _names(TestClient(app).get("/api/reviews/paper-picker").json())
    assert sorted(got["Letters and messages"]) == ["q1", "q2", "q3"]
    assert got["Contracts and Specifications"] == ["k1"]
    assert got["Other"] == ["x1"]


def test_the_kind_groups_never_show_a_paper_the_caller_may_not_open(monkeypatch):
    _doc("mine", register_kind="tq")
    _doc("theirs", register_kind="tq")
    _grant("u1", ["mine"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u1")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    got = _names(body)
    assert got["Letters and messages"] == ["mine"]  # positive first
    assert "theirs" not in [i for ids in got.values() for i in ids]
    assert body["total"] == 1


def test_the_find_box_finds_what_the_documents_page_finds_and_only_what_the_caller_may_read(monkeypatch):
    """Walk of 24 Dec 2026: "fire water pump" found six papers on the Documents page and none in the review page's box."""
    for d in ("a", "b", "hidden"):
        _doc(d, role="CONTRACTOR_SUBMITTAL")
    with connect() as conn:
        conn.execute("UPDATE document_classification SET title = 'Datasheet for firewater pumps' WHERE document_id IN ('a', 'hidden')")
    _grant("u", ["a", "b"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u")
    got = TestClient(app).get("/api/reviews/paper-picker/find", params={"q": "fire water pump"})
    assert got.status_code == 200 and got.json() == {"ids": ["a"], "partial": False}

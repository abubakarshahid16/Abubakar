"""C.10 and C.11 follow-up (reviewers' should-fixes): the picker carries the file name, the runs list can be searched, one shown name
everywhere, and a technical-query attachment nobody filed is never in the picker. Invented values only."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import access, aim_review_store, db, paper_picker
from app.config import settings
from app.db import connect
from app.main import app

NOW = "2026-09-05T00:00:00Z"


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "c1011f.sqlite")
    db.reset_connection(); db.init_db()
    yield
    access.set_user_resolver(None)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()


def _doc(doc_id, *, filename=None, display=None, role="CONTRACTOR_SUBMITTAL", number=None, title=None):
    conn = connect()
    with conn:
        conn.execute("""INSERT INTO documents
            (id,filename,display_name,sha256,size_bytes,stored_path,status,page_count,uploaded_at)
            VALUES (?,?,?,?,1,?,'ready',1,?)""",
                     (doc_id, filename or f"{doc_id}.pdf", display, f"sha-{doc_id}", f"{doc_id}.pdf", NOW))
        conn.execute("INSERT INTO document_classification (document_id,suggested_by,document_role,document_number,title)"
                     " VALUES (?,?,?,?,?)", (doc_id, "pattern", role, number, title))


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


def _general_run(run_id, paper_id):
    conn = connect()
    with conn:
        aim_review_store.start_run(conn, run_id, paper_id, NOW)


def _items(body):
    return [i for g in body["groups"] for i in g["items"]]


def test_a_renamed_document_carries_both_its_shown_name_and_its_file_name():
    _doc("a", filename="scan-0042.pdf", display="Cooling pump datasheet")
    [item] = _items(TestClient(app).get("/api/reviews/paper-picker").json())
    assert item["name"] == "Cooling pump datasheet" and item["file_name"] == "scan-0042.pdf"


def test_matching_ids_finds_by_shown_name_file_name_number_or_title_and_only_inside_the_allowed_set():
    _doc("a", filename="scan-0042.pdf", display="Cooling pump datasheet", number="XX-77", title="Impeller data")
    _doc("b", filename="other.pdf")
    everything = frozenset({"a", "b"})
    for words in ("cooling", "SCAN-0042", "xx-77", "impeller", "pump xx-77"):
        assert paper_picker.matching_ids(words, everything) == {"a"}, words
    assert paper_picker.matching_ids("pump", frozenset({"b"})) == frozenset()  # never beyond the caller's access
    assert paper_picker.matching_ids("nothing like it", everything) == frozenset()


def test_the_runs_list_can_be_searched_and_names_the_document_as_the_picker_does(monkeypatch):
    _doc("a", filename="scan-0042.pdf", display="Cooling pump datasheet", number="XX-77")
    _doc("b", filename="other.pdf")
    _general_run("ra", "a")
    _general_run("rb", "b")
    client = TestClient(app)
    everything = client.get("/api/reviews/runs").json()
    assert everything["total"] == 2
    by_id = {r["review_run_id"]: r for r in everything["runs"]}
    assert by_id["ra"]["submittal_filename"] == "Cooling pump datasheet"  # the one shown name, as in the picker
    for words in ("cooling", "scan-0042", "xx-77"):
        found = client.get("/api/reviews/runs", params={"q": words}).json()
        assert [r["review_run_id"] for r in found["runs"]] == ["ra"] and found["total"] == 1, words
    assert client.get("/api/reviews/runs", params={"q": "zzz"}).json() == {"runs": [], "total": 0, "limit": 100, "offset": 0}


def test_a_search_never_reaches_a_run_the_caller_may_not_read(monkeypatch):
    _doc("mine", display="Shared pump sheet")
    _doc("hidden", display="Shared pump sheet")
    _general_run("rm", "mine")
    _general_run("rh", "hidden")
    _grant("u1", ["mine"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u1")
    found = TestClient(app).get("/api/reviews/runs", params={"q": "shared"}).json()
    assert [r["review_run_id"] for r in found["runs"]] == ["rm"]  # positive first
    assert found["total"] == 1


def _unfiled_attachment(doc_id, monkeypatch):
    from app import technical_queries

    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    technical_queries.ensure_schema()
    conn = connect()
    with conn:
        conn.execute("INSERT OR IGNORE INTO technical_queries (id, owner_user_id, subject, status, received_at, created_at, updated_at, ref_type) "
                     "VALUES ('q1',NULL,'invented subject','received',?,?,?,'TQ')", (NOW, NOW, NOW))  # fmt: skip
        conn.execute("INSERT OR IGNORE INTO query_messages (id, query_id, provider, provider_message_id, from_address, to_addresses, "
                     "cc_addresses, subject, body, received_at, created_at) "
                     "VALUES ('m1','q1','gmail','pm1','someone@invented.test','[]','[]','s','b',?,?)", (NOW, NOW))  # fmt: skip
        conn.execute("INSERT INTO query_attachments (id, message_id, filename, media_type, size_bytes, document_id, created_at) "
                     "VALUES (?,'m1','att.pdf','application/pdf',1,?,?)", (f"a-{doc_id}", doc_id, NOW))  # fmt: skip


def test_an_unfiled_query_attachment_is_absent_for_an_unrestricted_caller(monkeypatch):
    _doc("lib", role="CONTRACTOR_SUBMITTAL")
    _doc("att", role=None)
    _unfiled_attachment("att", monkeypatch)
    assert access.unrestricted_scope().query_attachment_ids == frozenset({"att"})  # the fixture really made one
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    assert [i["id"] for i in _items(body)] == ["lib"] and body["total"] == 1  # positive first, then the attachment's absence


def test_an_unfiled_query_attachment_is_absent_for_a_restricted_caller_even_when_a_grant_names_it(monkeypatch):
    _doc("lib", role="CONTRACTOR_SUBMITTAL")
    _doc("att", role=None)
    _unfiled_attachment("att", monkeypatch)
    _grant("u1", ["lib", "att"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u1")
    body = TestClient(app).get("/api/reviews/paper-picker").json()
    assert [i["id"] for i in _items(body)] == ["lib"] and body["total"] == 1


def test_a_review_started_from_a_document_the_reader_may_not_open_gets_no_plan(monkeypatch):
    """W18: the Review button on the Documents page leads to the plan step. A document outside the caller's access answers 404
    there, and never appears in the picker, so the button cannot be used to reach it."""
    _doc("mine", display="Pump sheet")
    _doc("hidden", display="Secret sheet")
    _grant("u1", ["mine"])
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda req: "u1")
    client = TestClient(app)
    assert client.get("/api/reviews/plan", params={"submittal_document_id": "mine"}).status_code == 200  # positive first
    assert client.get("/api/reviews/plan", params={"submittal_document_id": "hidden"}).status_code == 404
    assert [i["id"] for i in _items(client.get("/api/reviews/paper-picker").json())] == ["mine"]

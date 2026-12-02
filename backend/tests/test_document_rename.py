"""WP011: a document's SHOWN name can be corrected; nothing else about it changes. Invented values only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import access, db, document_names, search
from app.config import settings
from app.db import connect
from app.main import app

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda r: r.headers.get("x-test-user") or None)
    yield
    access.set_user_resolver(None)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()


def _user(uid: str, role: str, kind: str) -> str:
    rid = f"role_{role}"
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                  (uid, f"{uid}@example.test", uid, "h", NOW))
        c.execute("INSERT OR IGNORE INTO roles (id,name,description,kind,created_at) VALUES (?,?,?,?,?)",
                  (rid, role, role, kind, NOW))
        c.execute("INSERT OR IGNORE INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)", (uid, rid, NOW))
    return rid


def _doc(doc_id: str, name: str, *roles: str) -> None:
    with connect() as c:
        c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at)"
                  " VALUES (?,?,?,?,?,'ready',?)", (doc_id, name, f"sha-{doc_id}", 1, f"/x/{doc_id}", NOW))
        c.execute("INSERT INTO chunks (id,document_id,filename,ordinal,page_start,page_end,text,token_count,content_hash)"
                  " VALUES (?,?,?,?,?,?,?,?,?)", (f"ch-{doc_id}", doc_id, name, 0, 1, 1, "pump text", 2, "h"))
        for r in roles:
            c.execute("INSERT OR IGNORE INTO document_role_access (document_id,role_id,permission,granted_at,granted_by)"
                      " VALUES (?,?,'read',?,NULL)", (doc_id, r, NOW))


@pytest.fixture
def world():
    admin = _user("ed", "admin", "capability")
    civil = _user("reader", "Civil", "discipline")
    other = _user("outsider", "Marine", "discipline")
    _doc("d1", "auto-made-name.pdf", admin, civil)
    _doc("d2", "hidden.pdf", admin, other)
    return TestClient(app)


def H(u):
    return {"x-test-user": u}


def _snapshot(doc_id: str) -> dict:
    c = connect()
    doc = dict(c.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
    doc.pop("display_name")
    doc.pop("filename")
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
              if r[0] not in ("documents", "chunks", "document_name_history", "audit_events")]
    others = {}
    for t in tables:
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        if "document_id" in cols:
            others[t] = sorted(repr(tuple(r)) for r in c.execute(f"SELECT * FROM {t} WHERE document_id=?", (doc_id,)).fetchall())
    others["fts"] = sorted(repr(tuple(r)) for r in c.execute("SELECT * FROM chunks_fts").fetchall()) if "chunks_fts" in tables else None
    return {
        "doc": doc,
        "tables": others,
        "chunks": [tuple(r) for r in c.execute("SELECT * FROM chunks WHERE document_id=? ORDER BY id", (doc_id,))],
        "grants": [tuple(r) for r in c.execute("SELECT * FROM document_role_access WHERE document_id=? ORDER BY role_id", (doc_id,))],
        "filename": c.execute("SELECT filename FROM documents WHERE id=?", (doc_id,)).fetchone()[0],
    }


def test_editor_renames_and_history_is_kept_in_order(world):
    r = world.patch("/api/documents/d1/name", json={"name": "Hot oil pump datasheet"}, headers=H("ed"))
    assert r.status_code == 200 and r.json()["changed"] is True
    world.patch("/api/documents/d1/name", json={"name": "Hot oil pump datasheet rev B"}, headers=H("ed"))
    h = world.get("/api/documents/d1/name-history", headers=H("reader")).json()
    assert h["shown_name"] == "Hot oil pump datasheet rev B"
    assert [(x["old_name"], x["new_name"]) for x in h["history"]] == [
        ("auto-made-name.pdf", "Hot oil pump datasheet"),
        ("Hot oil pump datasheet", "Hot oil pump datasheet rev B")]
    assert all(x["renamed_by"] == "ed" and x["renamed_at"] for x in h["history"])
    # same name again: no new history row
    assert world.patch("/api/documents/d1/name", json={"name": "Hot oil pump datasheet rev B"},
                       headers=H("ed")).json()["changed"] is False
    assert len(world.get("/api/documents/d1/name-history", headers=H("ed")).json()["history"]) == 2


def test_undo_is_another_rename_and_history_is_append_only(world):
    world.patch("/api/documents/d1/name", json={"name": "Better name"}, headers=H("ed"))
    world.patch("/api/documents/d1/name", json={"name": "auto-made-name.pdf"}, headers=H("ed"))
    assert world.get("/api/documents/d1", headers=H("ed")).json()["filename"] == "auto-made-name.pdf"
    with pytest.raises(Exception):
        connect().execute("UPDATE document_name_history SET new_name='x'")
    with pytest.raises(Exception):
        connect().execute("DELETE FROM document_name_history")


def test_reader_without_edit_capability_is_refused_403_and_outsider_404(world):
    assert world.patch("/api/documents/d1/name", json={"name": "X"}, headers=H("reader")).status_code == 403
    assert world.patch("/api/documents/d2/name", json={"name": "X"}, headers=H("reader")).status_code == 404
    assert world.get("/api/documents/d2/name-history", headers=H("reader")).status_code == 404
    assert "hidden" not in world.patch("/api/documents/d2/name", json={"name": "X"}, headers=H("reader")).text
    assert world.patch("/api/documents/nope/name", json={"name": "X"}, headers=H("ed")).status_code == 404
    assert connect().execute("SELECT COUNT(*) FROM document_name_history").fetchone()[0] == 0


@pytest.mark.parametrize("bad", ["", "   ", "a" * 151, "bad\x07name", "semi;colon", "slash/name", 5])
def test_bad_names_are_refused(world, bad):
    assert world.patch("/api/documents/d1/name", json={"name": bad}, headers=H("ed")).status_code == 422


def test_identity_index_grants_and_files_are_unchanged(world):
    before = _snapshot("d1")
    world.patch("/api/documents/d1/name", json={"name": "New shown name"}, headers=H("ed"))
    after = _snapshot("d1")
    assert {t: v for t, v in after["tables"].items() if v != before["tables"][t]} == {}
    assert after == before


def test_the_resolver_is_used_by_listing_detail_and_search_label(world):
    world.patch("/api/documents/d1/name", json={"name": "Shown name"}, headers=H("ed"))
    listed = {d["id"]: d for d in world.get("/api/documents", headers=H("ed")).json()}
    assert listed["d1"]["filename"] == "Shown name"
    assert listed["d1"]["automatic_name"] == "auto-made-name.pdf" and listed["d1"]["display_name"] == "Shown name"
    assert listed["d2"]["filename"] == "hidden.pdf" and listed["d2"]["display_name"] is None
    assert world.get("/api/documents/d1", headers=H("ed")).json()["filename"] == "Shown name"
    assert [d["id"] for d in world.get("/api/documents?q=shown", headers=H("ed")).json()] == ["d1"]
    assert search._hydrate(["ch-d1"])["ch-d1"]["filename"] == "Shown name"
    assert connect().execute("SELECT filename FROM chunks WHERE id='ch-d1'").fetchone()[0] == "auto-made-name.pdf"
    assert document_names.shown_by_ids(["d1", "d2"]) == {"d1": "Shown name", "d2": "hidden.pdf"}


def test_chat_and_standard_labels_use_the_shown_name(world):
    from app import chat_tools, standard_labels
    world.patch("/api/documents/d1/name", json={"name": "Shown name"}, headers=H("ed"))
    assert chat_tools._filename("d1") == "Shown name"
    assert standard_labels.filenames(["d1"]) == {"d1": "Shown name"}


def test_the_shown_name_is_stripped_from_outbound_phrases_and_named_questions(world):
    from app import analysis, chat_web, market_phrase
    world.patch("/api/documents/d1/name", json={"name": "Quenchwater Pump Datasheet"}, headers=H("ed"))
    names = chat_web.filenames(frozenset({"d1"}))
    assert "Quenchwater Pump Datasheet" in names and "auto-made-name.pdf" in names
    phrase = chat_web.sendable_phrase("what is the flow in Quenchwater Pump Datasheet", allowed_document_ids=frozenset({"d1"}))
    assert phrase is None or "quenchwater" not in phrase.lower()
    scope = access.unrestricted_scope()
    both = analysis._corpus_filenames(scope)
    assert "Quenchwater Pump Datasheet" in both and "auto-made-name.pdf" in both
    assert "quenchwater" not in (market_phrase.market_phrase("rated flow of Quenchwater Pump Datasheet pumps", both) or "").lower()
    named = analysis.named_documents("summarise Quenchwater Pump Datasheet please", both)
    assert analysis._as_shown(scope, named) == ["Quenchwater Pump Datasheet"]
    assert analysis.named_document_ids(scope, ["Quenchwater Pump Datasheet"]) == frozenset({"d1"})
    assert analysis.named_document_ids(scope, ["auto-made-name.pdf"]) == frozenset({"d1"})


def test_undo_clears_the_choice_chain_is_consistent_and_no_email_shown(world):
    world.patch("/api/documents/d1/name", json={"name": "First"}, headers=H("ed"))
    world.patch("/api/documents/d1/name", json={"name": "Second"}, headers=H("ed"))
    world.patch("/api/documents/d1/name", json={"name": "auto-made-name.pdf"}, headers=H("ed"))
    assert connect().execute("SELECT display_name FROM documents WHERE id='d1'").fetchone()[0] is None
    h = world.get("/api/documents/d1/name-history", headers=H("reader")).json()["history"]
    assert [(x["old_name"], x["new_name"]) for x in h] == [
        ("auto-made-name.pdf", "First"), ("First", "Second"), ("Second", "auto-made-name.pdf")]
    assert all(x["old_name"] == p["new_name"] for p, x in zip(h, h[1:]))
    assert "example.test" not in str(h) and all(x["renamed_by_name"] for x in h)


def test_the_refusal_names_the_allowed_characters(world):
    r = world.patch("/api/documents/d1/name", json={"name": "bad;name"}, headers=H("ed"))
    assert "letters" in str(r.json()) and "digits" in str(r.json())


def test_the_listing_search_finds_by_either_name_across_the_whole_scope_and_never_outside_it(world):
    world.patch("/api/documents/d1/name", json={"name": "Valve datasheet"}, headers=H("ed"))
    ids = lambda q, u: [d["id"] for d in world.get(f"/api/documents?q={q}&limit=1", headers=H(u)).json()]  # noqa: E731
    assert ids("valve", "reader") == ["d1"] and ids("auto-made", "reader") == ["d1"]
    assert ids("hidden", "reader") == []  # d2 is outside the reader's access
    assert ids("hidden", "ed") == ["d2"]

"""The offers for papers with no role (invented ids): a split file's parts together, loose papers apart; read only, scoped,
one administrator click through the existing bulk role write. A suggestion is never a role."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app import db
from app.main import app
from tests.test_upload import temp_storage  # noqa: F401 - autouse fixture


def _doc(doc_id, kind=None, state="suggested", role=None, guess=False, parent=None, part=0):
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (doc_id, f"{doc_id}.pdf", f"{doc_id}-sha", 1, "x", "ready", "2026-11-01"),
        )
        if role:
            conn.execute(
                "INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?,?,?)",
                (doc_id, "t", role),
            )
        if kind:
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                " VALUES (?,?,?,?,?,?)",
                (doc_id, kind, state, json.dumps({"guess": guess}), "1", "2026-11-01"),
            )
        if parent:
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (parent, part, 1, 1, "t", "part", "written", doc_id),
            )


def _get():
    return TestClient(app).get("/api/document-kinds/role-suggestions/pending").json()


def test_the_parts_of_one_split_file_are_one_offer_and_loose_papers_another():
    _doc("parent1")
    for n in range(3):
        _doc(f"c{n}", kind="contract", parent="parent1", part=n + 1, guess=(n == 0))
    _doc("loose1", kind="contract")
    _doc("loose2", kind="standard")
    out = _get()
    assert out["total"] == 5
    pkg = [g for g in out["groups"] if g["scope"] == "package"]
    assert len(pkg) == 1
    assert (pkg[0]["role"], pkg[0]["kind"], pkg[0]["count"], pkg[0]["guesses"]) == ("CONTRACT_DOCUMENT", "contract", 3, 1)
    assert pkg[0]["parent_id"] == "parent1"
    loose = {(g["role"], g["count"]) for g in out["groups"] if g["scope"] == "loose"}
    assert loose == {("CONTRACT_DOCUMENT", 1), ("COMPANY_STANDARD", 1)}


def test_a_paper_with_a_role_or_with_no_decided_kind_is_not_offered():
    _doc("has_role", kind="contract", role="SUPPORTING_DOCUMENT")
    _doc("needs_person", kind="contract", state="needs_engineer")
    _doc("unknown_kind", kind="unknown")
    _doc("no_kind_row")
    assert _get() == {"can_confirm": True, "total": 0, "groups": []}


def test_the_offer_writes_nothing_and_one_click_sets_the_role_on_the_whole_group():
    _doc("parent1")
    for n in range(3):
        _doc(f"c{n}", kind="contract", parent="parent1", part=n + 1)
    _get()
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM document_classification WHERE document_role IS NOT NULL").fetchone()[0] == 0
    group = _get()["groups"][0]
    r = TestClient(app).post(
        "/api/documents/bulk/role", json={"document_ids": group["document_ids"], "document_role": group["role"]}
    )
    assert r.status_code == 200
    assert _get()["total"] == 0


def test_a_paper_the_caller_may_not_read_is_neither_counted_nor_named():
    from app import access
    from app.api import upload_role_suggestion as mod

    _doc("a1", kind="contract")
    _doc("a2", kind="contract")
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"a1"}))
    groups = mod.pending_groups(db.connect(), scope)
    assert [(g["count"], g["document_ids"]) for g in groups] == [(1, ["a1"])]
    assert scope.is_admin is False


def test_an_unrestricted_scope_still_leaves_out_what_it_may_not_read_and_the_parent_is_not_named():
    from app import access
    from app.api import upload_role_suggestion as mod

    _doc("parent1")
    _doc("c1", kind="contract", parent="parent1", part=1)
    _doc("held_out", kind="contract")
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset({"c1"}), unrestricted=True)
    groups = mod.pending_groups(db.connect(), scope)
    assert [(g["scope"], g["document_ids"], g["parent_id"]) for g in groups] == [("loose", ["c1"], None)]


def test_a_group_past_the_cap_says_how_many_ids_it_returns(monkeypatch):
    from app import access
    from app.api import upload_role_suggestion as mod

    monkeypatch.setattr(mod, "MAX_IDS", 2)
    for n in range(3):
        _doc(f"x{n}", kind="contract")
    scope = access.AccessScope(user_id="u", allowed_document_ids=frozenset({"x0", "x1", "x2"}))
    (g,) = mod.pending_groups(db.connect(), scope)
    assert (g["count"], g["sent"], len(g["document_ids"])) == (3, 2, 2)

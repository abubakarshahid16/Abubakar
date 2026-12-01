"""WP008, review B of #2051 at 9b34b6ba: a merged file a person chose to split, between the click and the end.

It was read in whole first, so its own pages and passages stay (nothing is deleted). From the click on it is kept
apart from every count, like a finished split: its parts carry its content. It still ANSWERS searches until its
split ends, so search never has a gap. Invented PDFs only.
"""

from __future__ import annotations

import secrets
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from app import access, analysis, corpus, db, merged_split, metrics, states
from app.config import settings
from app.ingest import IngestionWorker
from tests.test_wp008_merged_split import _doc, _numbered, _parts, _pdf, _upload


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    access.set_user_resolver(None)
    db.reset_connection()


def _offered(name: str = "bundle.pdf") -> str:
    """Five documents with their own "Page N of M": read in whole, and offered (five parts: a button is shown)."""
    pages = [
        *_numbered("one", 2),
        *_numbered("two", 2),
        *_numbered("three", 2),
        *_numbered("four", 2),
        *_numbered("five", 2),
    ]
    parent = _upload(_pdf(pages), name)
    IngestionWorker().process(parent)
    assert (
        _doc(parent)["status"] in states.ANSWERABLE_STATES
        and _doc(parent)["pages_done"] == 10
    )
    return parent


def test_the_dashboard_never_counts_a_file_being_split_or_its_rows_twice(home):
    parent = _offered()
    before = metrics.corpus(None)
    assert (
        before["documents"] == 1
        and before["pages_extracted"] == 10
        and before["chunks_total"] > 0
    )
    merged_split.accept_offer(parent)
    during = metrics.corpus(None)
    assert during["documents"] == 0 and during["merged_files_kept"] == 1
    assert during["pages_declared"] == during["pages_extracted"] == 0
    assert (
        during["chunks_total"]
        == during["chunks_retrievable"]
        == during["chunks_embedded"]
        == 0
    )
    IngestionWorker().process(parent)
    for part in _parts(parent):
        IngestionWorker().process(part["child_id"])
    after = metrics.corpus(None)
    # the parts' pages once, never the merged file's own rows again (they are kept, not deleted)
    assert after["documents"] == 5
    assert after["pages_declared"] == after["pages_extracted"] == 10
    kept_rows = (
        db.connect()
        .execute("SELECT COUNT(*) FROM pages WHERE document_id = ?", (parent,))
        .fetchone()[0]
    )
    assert kept_rows == 10


def test_chat_and_a_summary_treat_a_file_being_split_as_split(home):
    parent = _offered()
    assert corpus.counts(allowed_document_ids=frozenset({parent})) != {}
    merged_split.accept_offer(parent)
    assert corpus.counts(allowed_document_ids=frozenset({parent})) == {}
    got = analysis.collection_summary(
        "Summarise this document",
        frozenset({parent}),
        allowed_document_ids=frozenset({parent}),
    )
    assert (
        got["reason"]
        == "This file is being split into separate documents: pick those once they are ready."
    )
    # it still answers searches until its split ends: search never has a gap
    assert parent in states.searchable_scope(frozenset({parent}))


def _user(conn, user_id: str, role_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO users (id, email, display_name, password_hash, created_at) VALUES (?, ?, ?, 'x', 'x')",
        (user_id, f"{user_id}@example.test", user_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO roles (id, name, description, kind, created_at) VALUES (?, ?, '', 'discipline', 'x')",
        (role_id, role_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO user_roles (user_id, role_id, granted_at) VALUES (?, ?, 'x')",
        (user_id, role_id),
    )


def test_a_reader_who_did_not_upload_it_is_refused_in_plain_words(home, monkeypatch):
    from app.main import app

    parent = _offered()
    with db.connect() as conn:
        _user(conn, "u1", "role-shared")
        _user(conn, "u9", "role-shared")  # the same discipline: u9 CAN read the file
    access.grant_uploaded_document_to_disciplines(parent, ["role-shared"], "u1")
    # generated per run, never stored
    monkeypatch.setattr(settings, "auth_secret", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    who = {"id": "u9"}
    with nullcontext(TestClient(app)) as client:  # no start-up: no second worker
        access.set_user_resolver(lambda request: who["id"])  # the signed-in person
        assert client.get(f"/api/documents/{parent}").status_code == 200  # may read it
        refused = client.post(f"/api/documents/{parent}/split")
        assert refused.status_code == 403
        assert (
            refused.json()["detail"]["message"]
            == "only an administrator or the person who uploaded it may split this file"
        )
        assert not merged_split.unfinished(parent)
        who["id"] = "u1"  # the uploader
        assert client.post(f"/api/documents/{parent}/split").status_code == 200
    assert merged_split.unfinished(parent)
    spec = app.openapi()["paths"]["/api/documents/{document_id}/split"]["post"][
        "responses"
    ]
    assert "403" in spec

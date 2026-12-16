""" "Open" beside a saved report's Download (owner, 17 Dec 2026). Invented data only.

The view is the HTML the PDF is drawn from (`reports.to_html` of the saved snapshot), behind the download's own access check: a report
the caller may not see is 404 on both, never 403.
"""

from __future__ import annotations

import unicodedata

import pymupdf
from fastapi.testclient import TestClient

from app import access, db, reports, stored_paths
from app.config import settings
from app.main import app
from tests.test_reports import (  # noqa: F401 - temp_storage is an autouse fixture
    _own_conversations,
    _user,
    answered_message,
    ingest,
    temp_storage,
)


def _detail(response) -> dict:
    """The error detail without its time stamp ("at"): two calls may straddle a second."""
    return {k: v for k, v in response.json()["detail"].items() if k != "at"}


def _words(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def test_the_view_is_the_html_the_pdf_is_drawn_from():
    ingest()
    rec = reports.generate(answered_message()["id"], access.unrestricted_scope())
    client = TestClient(app)
    r = client.get(f"/api/reports/{rec['id']}/view")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["recreated"] is False and body["css"] == reports.CSS
    assert r.headers["cache-control"] == "private, no-store"
    row = db.connect().execute("SELECT snapshot_json FROM reports").fetchone()
    import json

    assert body["html"] == reports.to_html(json.loads(row["snapshot_json"]))
    # the same words as the PDF the download gives
    pdf = pymupdf.open(
        stream=client.get(f"/api/reports/{rec['id']}/download").content, filetype="pdf"
    )
    text = _words(" ".join(p.get_text() for p in pdf))
    for words in (
        "Evidence report",
        "1. Question",
        "2. Answer",
        "3. Evidence",
        "4. Documents",
    ):
        assert words in body["html"] and words in text


def test_a_report_whose_file_is_gone_is_shown_as_the_recreated_copy():
    ingest()
    rec = reports.generate(answered_message()["id"], access.unrestricted_scope())
    row = db.connect().execute("SELECT stored_path FROM reports").fetchone()
    reports.Path(stored_paths.local(row["stored_path"])).unlink()
    body = TestClient(app).get(f"/api/reports/{rec['id']}/view").json()
    assert (
        body["recreated"] is True
        and "RECREATED COPY FROM SAVED EVIDENCE" in body["html"]
    )


def test_a_changed_snapshot_is_not_shown():
    ingest()
    rec = reports.generate(answered_message()["id"], access.unrestricted_scope())
    with db.connect() as conn:
        conn.execute("UPDATE reports SET snapshot_json = snapshot_json || ' '")
    r = TestClient(app).get(f"/api/reports/{rec['id']}/view")
    assert r.status_code == 409 and "cannot be shown" in r.json()["detail"]["message"]


def test_the_view_refuses_exactly_where_the_download_refuses(monkeypatch):
    doc_id = ingest()
    m = answered_message()
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    owner = _user("a@x.test", "role_a", [doc_id])
    other = _user("b@x.test", "role_b", [doc_id])
    _own_conversations(owner)
    rec = reports.generate(m["id"], access.scope_for_user(owner))
    client = TestClient(app)
    paths = (f"/api/reports/{rec['id']}/download", f"/api/reports/{rec['id']}/view")

    monkeypatch.setattr(access, "_resolve_user_id", lambda request: owner)
    assert [client.get(p).status_code for p in paths] == [200, 200]

    monkeypatch.setattr(
        access, "_resolve_user_id", lambda request: other
    )  # another person's report
    got = [client.get(p) for p in paths]
    assert [g.status_code for g in got] == [404, 404] and _detail(got[0]) == _detail(
        got[1]
    )

    monkeypatch.setattr(access, "_resolve_user_id", lambda request: owner)
    with db.connect() as conn:  # the grant of the cited document is revoked
        conn.execute(
            "DELETE FROM document_role_access WHERE document_id = ?", (doc_id,)
        )
    got = [client.get(p) for p in paths]
    assert [g.status_code for g in got] == [404, 404] and _detail(got[0]) == _detail(
        got[1]
    )
    assert client.get("/api/reports/rep_unknown/view").status_code == 404

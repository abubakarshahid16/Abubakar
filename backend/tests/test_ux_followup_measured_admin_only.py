"""Quality scores in a general review's page are sent to administrators only (owner, 7 Dec 2026), decided at the API, not on the screen."""
from fastapi.testclient import TestClient

from app import access, aim_review_view
from app.main import app


def _get(monkeypatch, scope):
    monkeypatch.setattr(aim_review_view, "require_document", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(aim_review_view, "served", lambda conn, doc, scope, run_id=None: {
        "paper_document_id": doc, "run_id": "r1", "method": "m", "mark": "x", "status": "done", "comments": [], "points": [],
        "measured": {"sentence": "found 8 of 10", "kind_label": "Invented kind"}})
    from app.api import aim_review as route
    monkeypatch.setattr(route, "require_document", lambda *a, **k: None)
    app.dependency_overrides[access.current_scope] = lambda: scope
    try:
        return TestClient(app).get("/api/reviews/papers/d1/general").json()
    finally:
        app.dependency_overrides.pop(access.current_scope, None)


def test_non_admin_gets_no_measured(monkeypatch):
    got = _get(monkeypatch, access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"d1"})))
    assert got["measured"] is None


def test_admin_still_gets_measured(monkeypatch):
    got = _get(monkeypatch, access.AccessScope(user_id="u2", allowed_document_ids=frozenset({"d1"}), capabilities=frozenset({"admin"})))
    assert got["measured"]["sentence"] == "found 8 of 10"

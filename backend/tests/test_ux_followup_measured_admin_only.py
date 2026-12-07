"""Quality scores in a general review's page are sent to administrators only (owner, 7 Dec 2026), decided at the API, not on the screen."""
from app import access, aim_review_completeness, aim_review_view


def _served(monkeypatch, scope):
    monkeypatch.setattr(aim_review_view, "resolve", lambda conn, p, r=None: {"run_id": "r1"})
    monkeypatch.setattr(aim_review_view, "build", lambda conn, run, scope=None: {"measured": {"sentence": "found 8 of 10", "kind_label": "Invented kind"}})
    monkeypatch.setattr(aim_review_view, "is_latest", lambda conn, p, run: True)
    monkeypatch.setattr(aim_review_completeness, "report_for", lambda conn, run, view: {})
    return aim_review_view.served(None, "d1", scope)


def test_non_admin_gets_no_measured(monkeypatch):
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"d1"}))
    assert _served(monkeypatch, scope)["measured"] is None


def test_admin_still_gets_measured(monkeypatch):
    scope = access.AccessScope(user_id="u2", allowed_document_ids=frozenset({"d1"}), capabilities=frozenset({"admin"}))
    assert _served(monkeypatch, scope)["measured"]["sentence"] == "found 8 of 10"

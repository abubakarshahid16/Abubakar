"""Accept / Reject on a deliverable (owner, 7 Dec 2026): sets the status, records who and when (and why for a rejection), never deletes."""
import pytest

from app import db, deliverables
from app.config import settings


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _item(title="Invented submittal"):
    return deliverables.create({"wbs_code": "1.1", "title": title, "deliverable_type": "report"}, created_by="u1")


def test_accept_sets_approved_and_records_who_and_when():
    item = _item()
    with db.connect() as conn:
        conn.execute("INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES ('u1','a@example.test','Invented Engineer','x','2026-01-01')")
    got = deliverables.decide(item["id"], "accepted", None, actor_user_id="u1")
    assert got["status"] == "approved" and got["approved_at"]
    assert got["decision"] == "accepted" and got["decided_by_name"] == "Invented Engineer" and got["decided_at"]
    assert [e["event_type"] for e in deliverables.history(item["id"])] == ["created", "accepted"]


def test_reject_needs_a_reason_and_keeps_the_item():
    item = _item()
    with pytest.raises(ValueError):
        deliverables.decide(item["id"], "rejected", "  ", actor_user_id="u1")
    got = deliverables.decide(item["id"], "rejected", "Wrong revision attached", actor_user_id="u1")
    assert got["status"] == "rejected" and got["decision"] == "rejected" and got["decision_reason"] == "Wrong revision attached"
    assert any(i["id"] == item["id"] for i in deliverables.list_items())  # never a delete
    assert deliverables.history(item["id"])[-1]["changes"]["reason"] == "Wrong revision attached"


def test_a_later_status_change_drops_the_old_decision_from_the_row_but_not_the_history():
    item = _item()
    deliverables.decide(item["id"], "rejected", "Missing pages", actor_user_id="u1")
    deliverables.update(item["id"], {"status": "submitted"}, actor_user_id="u1")
    row = next(i for i in deliverables.list_items() if i["id"] == item["id"])
    assert row["status"] == "submitted" and "decision" not in row
    assert [e["event_type"] for e in deliverables.history(item["id"])] == ["created", "rejected", "updated"]


def test_unknown_item_and_unknown_decision():
    assert deliverables.decide("nope", "accepted", None, actor_user_id="u1") is None
    with pytest.raises(ValueError):
        deliverables.decide(_item()["id"], "deleted", None, actor_user_id="u1")


# ---- the route: a named person, a document the caller may read, a reason for a rejection ----
from tests.r2_security_support import h, temp_storage as _ts, world  # noqa: E402,F401


def _make(doc, title="Pack"):
    return deliverables.create({"wbs_code": "1.1", "title": title, "deliverable_type": "datasheet", "document_id": doc}, created_by="u_admin")


def test_route_accepts_for_a_named_person_and_lists_the_decision(world):
    item = _make(None)
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "approved" and body["decision"] == "accepted" and body["decided_at"]
    listed = world.get("/api/deliverables", headers=h("u_admin")).json()["deliverables"]
    assert next(d for d in listed if d["id"] == item["id"])["decision"] == "accepted"


def test_route_rejection_without_a_reason_is_refused_and_changes_nothing(world):
    item = _make(None)
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "rejected"}, headers=h("u_admin"))
    assert r.status_code == 422
    assert deliverables.get(item["id"])["status"] == "planned"


def test_route_refuses_a_deliverable_the_caller_may_not_see(world):
    item = _make("doc_std")
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_sub"))
    assert r.status_code == 404
    assert deliverables.get(item["id"])["status"] == "planned"


def test_route_refuses_an_unsigned_caller(world):
    item = _make(None)
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"})
    assert r.status_code in (401, 403)
    assert deliverables.get(item["id"])["status"] == "planned"


# ---- the state guard and the engineer-only rule (follow-up) ----
def _make_reviewer(uid="u_full"):
    from app.db import connect
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO roles (id, name, description, kind, created_at) VALUES ('r_rev','technical_query_reviewer','','capability','2026-01-01')")
        conn.execute("INSERT INTO user_roles (user_id, role_id, granted_at) VALUES (?, 'r_rev', '2026-01-01')", (uid,))


def test_route_second_identical_decision_is_409_and_writes_nothing(world):
    item = _make(None)
    assert world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_admin")).status_code == 200
    events = len(deliverables.history(item["id"]))
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_admin"))
    assert r.status_code == 409 and "already accepted" in r.text
    assert len(deliverables.history(item["id"])) == events
    item2 = _make(None, "Other")
    world.post(f"/api/deliverables/{item2['id']}/decision", json={"decision": "rejected", "reason": "Wrong file"}, headers=h("u_admin"))
    r = world.post(f"/api/deliverables/{item2['id']}/decision", json={"decision": "rejected", "reason": "Wrong file"}, headers=h("u_admin"))
    assert r.status_code == 409


def test_route_decision_on_a_replaced_item_is_409_and_writes_nothing(world):
    item = _make(None)
    deliverables.update(item["id"], {"status": "superseded"}, actor_user_id="u_admin")
    events = len(deliverables.history(item["id"]))
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_admin"))
    assert r.status_code == 409 and "replaced" in r.text
    assert deliverables.get(item["id"])["status"] == "superseded" and len(deliverables.history(item["id"])) == events


def test_route_plain_user_is_refused_and_a_reviewer_may_decide(world):
    item = _make("doc_sub")
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_full"))
    assert r.status_code == 403 and "engineer" in r.text
    assert deliverables.get(item["id"])["status"] == "planned"
    _make_reviewer("u_full")
    r = world.post(f"/api/deliverables/{item['id']}/decision", json={"decision": "accepted"}, headers=h("u_full"))
    assert r.status_code == 200, r.text


# ---- PATCH may not decide (follow-up review) ----
def test_patch_to_approved_or_rejected_is_refused_for_everyone_and_writes_nothing(world):
    item = _make("doc_sub")
    r = world.patch(f"/api/deliverables/{item['id']}", json={"status": "approved"}, headers=h("u_full"))
    assert r.status_code == 409 and "Accept or Reject" in r.text
    _make_reviewer("u_full")
    for status in ("approved", "rejected"):
        r = world.patch(f"/api/deliverables/{item['id']}", json={"status": status}, headers=h("u_full"))
        assert r.status_code == 409 and "Accept or Reject" in r.text
    r = world.patch(f"/api/deliverables/{item['id']}", json={"status": "approved"}, headers=h("u_admin"))
    assert r.status_code == 409
    assert deliverables.get(item["id"])["status"] == "planned"


def test_patch_to_replaced_needs_an_engineer_and_other_fields_still_edit(world):
    item = _make("doc_sub")
    r = world.patch(f"/api/deliverables/{item['id']}", json={"status": "superseded"}, headers=h("u_full"))
    assert r.status_code == 403 and deliverables.get(item["id"])["status"] == "planned"
    r = world.patch(f"/api/deliverables/{item['id']}", json={"title": "Renamed", "status": "in_progress"}, headers=h("u_full"))
    assert r.status_code == 200 and r.json()["title"] == "Renamed" and r.json()["status"] == "in_progress"
    _make_reviewer("u_full")
    r = world.patch(f"/api/deliverables/{item['id']}", json={"status": "superseded"}, headers=h("u_full"))
    assert r.status_code == 200 and r.json()["status"] == "superseded"

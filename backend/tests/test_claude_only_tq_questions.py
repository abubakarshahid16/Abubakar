"""CLAUDE-ONLY REASONING (owner, 16 Dec 2026): a technical query's questions are proposed from its own attachment pages by the
connected Claude app, through the REAL send gate (no stub): the attachment is recorded in the query's consent record first and
declared as the query's own attachment; a blocked attachment is never handed over. Invented values only; no network, no model."""

from __future__ import annotations

import threading
import time

from app import claude_only, db
from app import technical_query_claude as C
from app import technical_query_questions as Q
from app.aim_review import host_queue
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_wp007_tq_material import (  # noqa: F401 - app_lane: the fixture
    PAGE,
    REGISTER_NAME,
    _attach,
    _mark,
    app_lane,
)

ANSWER = 'Here are the questions on this page.\n```json\n{"questions": ["the pump seal flush plan is shown on sheet 9"]}\n```\nThat is all.'


def _app(lane, seen):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(lane)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(lane, req["id"], ANSWER, "invented-host-model")

    threading.Thread(target=loop, daemon=True).start()
    return stop


def _claude_only(monkeypatch):
    monkeypatch.setattr(settings, "local_reasoning_enabled", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)


def test_the_app_proposes_the_questions_through_the_real_gate_after_the_consent_record(
    app_lane,  # noqa: F811
    monkeypatch,
):
    _claude_only(monkeypatch)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    context = [
        {
            "filename": "invented-attachment.pdf",
            "page": 1,
            "text": PAGE,
            "document_id": "att1",
        }
    ]
    Q.record_consent(item["id"], context, "u1")
    seen: list[dict] = []
    stop = _app(app_lane, seen)
    try:
        proposals, note = Q.from_pages(context)
    finally:
        stop.set()
    assert note != Q.MODEL_UNAVAILABLE, note
    assert [r["step"] for r in seen] == [Q.STEP]
    assert (
        proposals
        and proposals[0]["question"] == "the pump seal flush plan is shown on sheet 9"
    )
    with db.connect() as conn:
        assert [e["document_ids"] for e in C.entries(conn, item["id"])] == [["att1"]]


def test_a_blocked_attachment_is_never_handed_to_the_app(app_lane, monkeypatch):  # noqa: F811
    _claude_only(monkeypatch)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att2", filename=REGISTER_NAME, sha="cd" * 32)
    _mark(REGISTER_NAME.lower())
    context = [
        {"filename": REGISTER_NAME, "page": 1, "text": PAGE, "document_id": "att2"}
    ]
    Q.record_consent(item["id"], context, "u1")
    seen: list[dict] = []
    stop = _app(app_lane, seen)
    try:
        proposals, note = Q.from_pages(context)
    finally:
        stop.set()
    assert (proposals, note) == ([], Q.MODEL_UNAVAILABLE)
    assert seen == [] and not list((app_lane / "requests").glob("*.json"))
    with db.connect() as conn:
        assert (
            C.entries(conn, item["id"]) == []
        )  # a blocked attachment is not recorded either


def test_the_gate_is_asked_with_the_page_s_own_attachment_declared(
    app_lane,  # noqa: F811
    monkeypatch,
):
    """The real gate decides on what a request declares: the page's attachment is declared (carried, and the query's own), so the
    block list, access and Local only are checked for it (the blocked case above is refused that way)."""
    from app import claude_app_lane, claude_approved, claude_spend

    _claude_only(monkeypatch)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att3")
    asked = []
    real = claude_spend._refuse_unapproved

    def spy(*a, **k):
        asked.append((claude_approved.carried(), claude_app_lane._ATTACHMENTS.get()))
        return real(*a, **k)

    monkeypatch.setattr(claude_spend, "_refuse_unapproved", spy)
    seen: list[dict] = []
    stop = _app(app_lane, seen)
    try:
        Q.from_pages(
            [{"filename": "f.pdf", "page": 1, "text": PAGE, "document_id": "att3"}]
        )
    finally:
        stop.set()
    assert asked and all(
        c == frozenset({"att3"}) and frozenset(o or ()) == frozenset({"att3"})
        for c, o in asked
    )

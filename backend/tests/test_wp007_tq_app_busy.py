"""A technical-query draft through the connected Claude app (package 007): when a review step is waiting for the app the draft is
refused at once (never minutes behind it), and when the app does not answer the page says so (never "the evidence was
insufficient"). Chat's fallback names the app too. Invented documents; no model, no network."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import chat_model, claude_host
from app.access import AccessScope
from app.aim_review import host_queue
from app.api import technical_queries as api
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    REVIEWER,
    draft_ready,
    storage,
)


@pytest.fixture
def app_lane(monkeypatch, tmp_path):
    lane = tmp_path / "mcp_host"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    host_queue.touch_alive(lane)
    return lane


def _ready(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    return item, AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER)


def test_a_claude_draft_is_refused_at_once_while_a_review_step_waits_for_the_app(
    app_lane, monkeypatch
):
    item, scope = _ready(monkeypatch)
    host_queue._write_atomic(
        app_lane / "requests" / "0001-review.json",
        {"id": "0001-review", "run_id": "run-x"},
    )
    asked = []
    monkeypatch.setattr("app.answer.answer", lambda q, **k: asked.append(q))
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
        )
    assert refused.value.status_code == 409 and "answering a review step now" in str(
        refused.value.detail
    )
    assert asked == []  # nothing was asked of any model


def test_a_waiting_task_of_another_feature_does_not_count_as_busy(app_lane):
    host_queue._write_atomic(
        app_lane / "requests" / "0002-task.json",
        {"id": "0002-task", "lane": host_queue.TASK_LANE},
    )
    assert not claude_host.busy_with_review()
    host_queue._write_atomic(
        app_lane / "requests" / "0003-review.json",
        {"id": "0003-review", "run_id": "run-y"},
    )
    assert claude_host.busy_with_review()


def test_when_the_app_does_not_answer_the_page_says_so_and_never_blames_the_evidence(
    app_lane, monkeypatch
):
    item, scope = _ready(monkeypatch)
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {"answer_type": "model_unavailable", "answer": None,
                                                           "reason": "the answer model would not answer"})  # fmt: skip
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
        )
    detail = str(refused.value.detail)
    assert (
        refused.value.status_code == 503
        and "did not answer" in detail
        and "nothing was spent" in detail
    )
    assert "insufficient" not in detail


def test_chat_names_the_app_when_it_fell_back_to_the_local_model():
    words = chat_model.fallback_words(
        claude_host.HostRefused(
            "claude_mcp: the connected Claude app did not answer in time"
        )
    )
    assert (
        "connected to this computer did not answer" in words
        and "answered locally" in words
    )
    assert chat_model.fallback_words(RuntimeError("x")) == "the Claude call failed"

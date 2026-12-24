"""The written answers of the Analysis Hub come from the connected Claude app (25 Dec 2026).

The page said "Claude writes an answer" while the route asked the local model, which Claude-only reasoning refuses: in the live app every
written answer ended in "Something went wrong". Here the real routes and the real send gate run; only the app is played by a thread."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import analysis, claude_approved, claude_host, claude_only, db, fts_index, model_transport
from app.aim_review import host_queue
from app.config import settings
from app.main import app
from tests.test_analysis_routes import ingest_for_generation

QUESTION = {"question": "what is the dry film thickness"}
ANSWER = "The dry film thickness of coating system no. 1 shall be 280 um [S1]. No reading may fall below 280 um [S2]."


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    ingest_for_generation(QUESTION["question"])
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked")

    monkeypatch.setattr(model_transport, "post_json", no_local)
    yield
    db.reset_connection()


@pytest.fixture
def asked():
    """The connected app: writes `ANSWER` to every request. Returns the requests it was given."""
    root, stop, seen = claude_host.queue_dir(), threading.Event(), []

    def loop():
        while not stop.is_set():
            host_queue.touch_alive(root)
            request = host_queue.next_request(root)
            if request is None:
                time.sleep(0.02)
                continue
            seen.append(json.dumps(request, default=str))
            host_queue.submit_answer(root, request["id"], {"text": ANSWER}, "invented-host-model")

    host_queue.touch_alive(root)
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    yield seen
    stop.set()
    thread.join(5)


def _post(route: str, limit: int = 8):
    return TestClient(app, raise_server_exceptions=False).post(f"/api/analysis/{route}", json={**QUESTION, "limit": limit})


@pytest.mark.parametrize("limit", [8, 24])
def test_claude_writes_the_short_and_the_wide_answer_in_one_request(asked, limit):
    answer = _post("summary", limit)
    assert answer.status_code == 200, answer.text
    got = answer.json()
    assert got["summary"], got
    assert "280 um" in got["summary"] and len(got["summary_cited_evidence_ids"]) == 2
    assert got["papers_not_given"] == [] and len(asked) == 1


def test_claude_writes_the_advice(asked):
    answer = _post("recommendations")
    assert answer.status_code == 200, answer.text
    assert len(asked) == 2


def test_a_blocked_paper_is_left_out_by_name_and_the_rest_is_answered(asked, monkeypatch):
    with db.connect() as conn:
        blocked = conn.execute("SELECT id FROM documents WHERE filename = 'inspection.pdf'").fetchone()[0]
    real = claude_approved._block_stop
    monkeypatch.setattr(claude_approved, "_block_stop", lambda ids: ("blocked", "blocked") if blocked in ids else real(ids))
    # one passage of the coating paper alone is no answer to write: a second one is there too
    monkeypatch.setattr(analysis.synthesis, "MIN_BATCH", 1)
    answer = _post("summary")
    assert answer.status_code == 200, answer.text
    assert answer.json()["papers_not_given"] == ["inspection.pdf"]
    assert asked and not any("calibrated gauge" in request for request in asked)


@pytest.mark.parametrize("route", ["summary", "recommendations"])
def test_without_the_app_the_page_says_so_in_plain_words(monkeypatch, route):
    monkeypatch.setattr(claude_host, "INTERACTIVE_WAIT_SECONDS", 0.2)
    answer = _post(route)
    assert answer.status_code == 503, answer.text
    detail = answer.json()["detail"]
    assert detail["code"] == "model_unavailable" and detail["message"] == analysis.CLAUDE_DID_NOT_WRITE


def test_an_app_that_does_not_answer_is_said_as_such(monkeypatch):
    def slow(*_a, **_k):
        raise claude_host.HostTimeout("no answer")

    monkeypatch.setattr(claude_host.HostProvider, "reason", slow)
    answer = _post("summary")
    assert answer.status_code == 503 and answer.json()["detail"]["message"] == analysis.CLAUDE_TOOK_TOO_LONG

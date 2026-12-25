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


def _block(*names: str) -> None:
    """The owner's own block file, as in the live app."""
    path = claude_approved.block_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with db.connect() as conn:
        rows = conn.execute("SELECT filename, sha256 FROM documents").fetchall()
    path.write_text(json.dumps({"blocked_sha256": [h for n, h in rows if n in names]}))


@pytest.mark.parametrize("route", ["summary", "recommendations"])
def test_a_blocked_paper_is_left_out_by_name_and_the_rest_is_answered(asked, monkeypatch, route):
    _block("inspection.pdf")
    monkeypatch.setattr(analysis.synthesis, "MIN_BATCH", 1)  # one passage of the other paper is left: enough to write from here
    answer = _post(route)
    assert answer.status_code == 200, answer.text
    assert answer.json()["papers_not_given"] == ["inspection.pdf"]
    assert asked and not any("calibrated gauge" in request for request in asked)


def test_when_no_paper_may_go_nothing_is_asked_and_the_page_says_why(asked):
    _block("inspection.pdf", "spec.pdf")
    got = _post("summary").json()
    assert got["summary"] is None and got["refusal"] == analysis.NONE_MAY_GO and not asked


@pytest.mark.parametrize("route", ["summary", "recommendations"])
def test_without_the_app_the_page_says_so_at_once(route):
    started = time.monotonic()
    answer = _post(route)
    assert time.monotonic() - started < 20  # it waited 30 minutes for the app before
    assert answer.status_code == 503, answer.text
    detail = answer.json()["detail"]
    assert detail["code"] == "model_unavailable" and detail["message"] == analysis.CLAUDE_AWAY


@pytest.mark.parametrize(
    "state, words", [("ready", analysis.CLAUDE_TOOK_TOO_LONG), ("busy", analysis.CLAUDE_BUSY), ("switched_off", analysis.CLAUDE_OFF)]
)
def test_no_answer_in_time_is_said_with_its_reason(monkeypatch, state, words):
    def slow(*_a, **_k):
        raise claude_host.HostTimeout("no answer")

    monkeypatch.setattr(claude_host.HostProvider, "reason", slow)
    monkeypatch.setattr(claude_host, "state", lambda *_a: state)
    answer = _post("summary")
    assert answer.status_code == 503 and answer.json()["detail"]["message"] == words


@pytest.mark.parametrize(
    "written, read",
    [
        ("It is 280 um [S1, S2].", "It is 280 um [S1][S2]."),
        ("It is 280 um. [S1] Spray is used. [S2]", "It is 280 um [S1]. Spray is used [S2]."),
        ("It is 280 um [S1]. [S2] Requires a gauge.", "It is 280 um [S1]. [S2] Requires a gauge."),
        ("It is 280 um. [S4] mandates a gauge.", "It is 280 um. [S4] mandates a gauge."),
        ("It is 0.5 mm [S1] on 3.2 Limits.", "It is 0.5 mm [S1] on 3.2 Limits."),
    ],
)
def test_the_markers_stand_where_the_checks_read_them(written, read):
    assert analysis.markers_in_place(written) == read


def test_a_wide_answer_may_be_longer_and_a_short_one_stays_short():
    rules = analysis.synthesis.SUMMARY_SYSTEM_PROMPT
    assert "2 to 4 sentences" in analysis._claude_rules(rules, wide=False)
    wide = analysis._claude_rules(rules, wide=True)
    assert "2 to 4 sentences" not in wide and "6 to 12 sentences" in wide

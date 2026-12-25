"""Is Claude connected to this computer, and Connect / Disconnect (CLAUDE THROUGH MCP, owner, 30 Nov 2026).

Files only: the routes read the supervisor's status file and the queue's alive file, and write or remove two files. No document,
no socket, no database row. Invented values only."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app import access, claude_connection, db
from app.aim_review import host_queue
from app.config import settings
from app.main import app

URL = "/api/reviews/claude-connection"


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "u")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    db.reset_connection()
    db.init_db()
    yield tmp_path / "data"
    db.reset_connection()


def _state(folder, state):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "host_status.json").write_text(json.dumps({"state": state, "since": "2026-12-01T08:00:00+00:00",
                                                         "detail": "x", "restarts": 0, "pid": None}), encoding="utf-8")  # fmt: skip


def _files(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.mark.parametrize(("state", "words"), [
    ("disconnected", "Claude is disconnected. Press Connect Claude."),
    ("sign_in_needed", "Claude's sign-in has expired. Open Terminal, run claude, and sign in; then press Connect Claude."),
    ("limit_reached", "Claude's usage limit is reached. It will work again when the limit resets."),
    ("stopped_after_failures", "Claude stopped several times. Press Connect Claude to try again."),
    ("claude_not_found", "Claude is not set up on this computer yet."),
])  # fmt: skip
def test_each_state_not_connected_says_its_one_sentence(data, state, words):
    _state(data / "mcp_host", state)
    body = TestClient(app).get(URL).json()
    assert body == {"enabled": True, "connected": False, "state": state, "words": words,
                    "since": "2026-12-01T08:00:00+00:00",
                    # Claude-only reasoning (16 Dec 2026): the answer also says how many AI steps wait for the app (none here)
                    "waiting": 0, "waiting_words": None, "place_words": None, "manages": True, "may_connect": True}  # fmt: skip


def test_no_status_file_is_not_installed(data):
    body = TestClient(app).get(URL).json()
    assert (
        body["state"] == "not_installed"
        and body["words"] == "Claude is not set up on this computer yet."
    )
    assert (
        body["since"] is None and not (data / "mcp_host").exists()
    )  # a read writes nothing


def test_a_fresh_ask_for_work_is_connected(data):
    _state(data / "mcp_host", "running")
    host_queue.touch_alive(data / "mcp_host")
    body = TestClient(app).get(URL).json()
    assert body["connected"] is True and body["words"] == "Claude is connected."


def test_an_old_ask_for_work_is_not_connected(data):
    _state(data / "mcp_host", "running")
    (data / "mcp_host" / "alive").write_text(
        str(time.time() - host_queue.ALIVE_SECONDS - 5), encoding="utf-8"
    )
    body = TestClient(app).get(URL).json()
    assert body["connected"] is False and body["words"].startswith("Claude is starting")


def test_the_switch_off_says_so(data, monkeypatch):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    host_queue.touch_alive(data / "mcp_host")
    body = TestClient(app).get(URL).json()
    assert (
        body["enabled"] is False
        and body["words"] == "Claude through this computer is switched off."
    )


def test_connect_removes_disconnect_and_writes_the_request_only(data):
    folder = data / "mcp_host"
    folder.mkdir()
    (folder / "disconnect").write_text("x", encoding="utf-8")
    (folder / "alive").write_text(str(time.time()), encoding="utf-8")
    before = {
        p.name: p.read_text(encoding="utf-8")
        for p in folder.iterdir()
        if p.name != "disconnect"
    }
    r = TestClient(app).post(f"{URL}/connect")
    assert r.status_code == 200 and r.json()["connected"] is True
    assert _files(folder) == ["alive", "connect_requested"]
    assert {
        k: (folder / k).read_text(encoding="utf-8") for k in before
    } == before  # nothing else touched


def test_disconnect_writes_the_file_only_and_is_not_connected_at_once(data):
    folder = data / "mcp_host"
    _state(folder, "running")
    host_queue.touch_alive(folder)
    (folder / "connect_requested").write_text("x", encoding="utf-8")
    r = TestClient(app).post(f"{URL}/disconnect")
    assert r.status_code == 200
    assert (
        r.json()["connected"] is False
    )  # the last ask stays fresh a while; Disconnect is not shown as connected
    assert _files(folder) == ["alive", "disconnect", "host_status.json"]


def test_the_module_touches_only_its_two_files():
    import inspect

    src = inspect.getsource(claude_connection)
    writes = [
        line.strip()
        for line in src.splitlines()
        if ".write_text(" in line or ".unlink(" in line
    ]
    # 5: chat's reconnection takes its request back when a Disconnect was pressed meanwhile (15 Dec 2026); still only the two files
    assert len(writes) == 5 and all(
        '"disconnect"' in w or '"connect_requested"' in w for w in writes
    ), writes
    for banned in ("import socket", "httpx", "sqlite", "connect()", "document_id"):
        assert banned not in src.split('"""', 2)[2], banned


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", URL), ("post", f"{URL}/connect"), ("post", f"{URL}/disconnect")],
)
def test_a_caller_who_is_not_signed_in_is_refused_and_nothing_is_written(
    data, monkeypatch, method, path
):
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda _req: None)
    try:
        r = getattr(TestClient(app), method)(path)
    finally:
        access.set_user_resolver(None)
    assert r.status_code == 401
    assert not (data / "mcp_host").exists()


def test_a_signed_in_user_may_connect(data, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda _req: "invented-user")
    try:
        r = TestClient(app).post(
            f"{URL}/connect", headers={"X-Requested-With": "rag-ui"}
        )
    finally:
        access.set_user_resolver(None)
    assert r.status_code == 200 and (data / "mcp_host" / "connect_requested").exists()


def test_a_runs_place_is_given_only_to_a_caller_who_may_open_that_run(
    data, monkeypatch
):
    """Review A of #2298: `?run_id=` answers 404 unless the caller may open that run (the run page's own check, by the caller's
    readable documents); a narrow user learns nothing, not even that the run exists."""
    from app import submittal_review

    asked = []

    def run_for(run_id, *, allowed_document_ids):
        asked.append(allowed_document_ids)
        return {"id": run_id} if "doc-invented-1" in allowed_document_ids else None

    monkeypatch.setattr(submittal_review, "get_review_run", run_for)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(
        lambda _req: "narrow-user"
    )  # signed in, granted no document
    try:
        narrow = TestClient(app).get(f"{URL}?run_id=run-invented-1")
        monkeypatch.setattr(
            submittal_review,
            "get_review_run",
            lambda run_id, *, allowed_document_ids: {"id": run_id},
        )
        wide = TestClient(app).get(
            f"{URL}?run_id=run-invented-1"
        )  # the same caller once the run is one they may open
    finally:
        access.set_user_resolver(None)
    assert narrow.status_code == 404 and "place_words" not in narrow.text
    assert asked and "doc-invented-1" not in asked[-1]
    assert (
        wide.status_code == 200 and wide.json()["place_words"] is None
    )  # nothing of that run waits


def test_an_unknown_parameter_is_refused(data):
    assert TestClient(app).get(f"{URL}?bogus=1").status_code == 422


def test_a_status_left_by_a_supervisor_that_is_gone_never_says_starting_or_running(
    tmp_path, monkeypatch
):
    import json
    import subprocess
    import sys

    from app import claude_connection as C

    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    folder = tmp_path / "mcp_host"
    folder.mkdir()
    (folder / "host_status.json").write_text(
        json.dumps(
            {
                "state": "running",
                "since": "2026-01-01T00:00:00+00:00",
                "supervisor_pid": gone.pid,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(C.aim_review_gate, "mcp_host_on", lambda: True)
    out = C.state_of(tmp_path)
    assert out["state"] == "stopped" and out["connected"] is False
    assert out["words"] == C.WORDS["stopped"]


def test_disconnect_closes_the_queue_itself_whatever_still_asks_for_work(tmp_path):
    import time

    from app.aim_review import host_queue as Q

    root = tmp_path / "mcp_host"
    root.mkdir()
    (root / "alive").write_text(str(time.time()), encoding="utf-8")
    assert Q.host_alive(root)
    (root / "disconnect").write_text("disconnect", encoding="utf-8")
    assert not Q.host_alive(root)


def test_the_alive_mark_is_never_read_half_written(tmp_path):
    """A reader caught the file empty between the truncate and the write, and a running review stopped as "not connected"."""
    import threading

    from app.aim_review import host_queue as Q

    root, stop, misses = tmp_path / "mcp_host", threading.Event(), []
    Q.touch_alive(root)

    def write():
        while not stop.is_set():
            Q.touch_alive(root)

    t = threading.Thread(target=write, daemon=True)
    t.start()
    try:
        for _ in range(20000):
            if not Q.host_alive(root):
                misses.append(1)
    finally:
        stop.set()
        t.join(timeout=5)
    assert not misses
    assert not list(root.glob(".alive.*"))


def test_a_signed_in_user_who_is_not_an_administrator_may_not_disconnect(
    data, monkeypatch
):
    """15 Dec 2026 (review A of #2259): chat shows the status to everyone; one person must not stop the Claude app for all."""
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda _req: "invented-user")
    try:
        r = TestClient(app).post(
            f"{URL}/disconnect", headers={"X-Requested-With": "rag-ui"}
        )
    finally:
        access.set_user_resolver(None)
    assert r.status_code == 403
    assert not (data / "mcp_host" / "disconnect").exists()

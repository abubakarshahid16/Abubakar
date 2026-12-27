"""The time and number of every request (`app.request_times`): what is written, what never is, and the p95."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app import errors, live_guard, request_times
from app.config import settings


@pytest.fixture
def asked(tmp_path, monkeypatch):
    """A small app behind the real middleware, as the server writes it; `asked()` reads the lines back."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(live_guard, "is_server_process", lambda: True)
    app = FastAPI()

    @app.get("/papers/{name}")
    def paper(name: str):
        return {"seen": request_times.current.get()}

    @app.get("/breaks")
    def breaks():
        raise RuntimeError("no")

    @app.get("/told")
    def told():
        try:
            raise ValueError("no")
        except ValueError as exc:
            return errors.record_failure(exc)

    @app.get("/slowly")
    def slowly():
        import time

        def parts():
            yield b"a"
            time.sleep(0.15)
            yield b"b"

        return StreamingResponse(parts())

    app.add_middleware(request_times.RequestTimes)
    client = TestClient(app, raise_server_exceptions=False)
    file = tmp_path / "logs" / "requests.jsonl"
    yield (
        client,
        lambda: (
            [json.loads(x) for x in file.read_text().splitlines()]
            if file.exists()
            else []
        ),
    )
    request_times.book.close()


def test_a_line_holds_the_pattern_never_the_address(asked):
    client, written = asked
    client.get("/papers/secret-name?q=secret-words")
    client.get("/secret-nowhere")
    first, second = written()
    assert (first["method"], first["route"], first["status"]) == (
        "GET",
        "/papers/{name}",
        200,
    )
    assert (second["route"], second["status"]) == (request_times.NO_ROUTE, 404)
    assert "secret" not in json.dumps([first, second])


def test_the_number_is_in_the_header_the_route_and_the_line_and_is_our_own(asked):
    client, written = asked
    r = client.get("/papers/x", headers={"X-Request-ID": "sent-by-the-browser"})
    number = r.headers["x-request-id"]
    assert r.json()["seen"] == number == written()[0]["id"]
    assert number != "sent-by-the-browser"
    assert request_times.current.get() is None


def test_a_failure_in_the_app_log_carries_the_number(asked, tmp_path):
    client, _written = asked
    number = client.get("/told").headers["x-request-id"]
    log = (tmp_path / "logs" / "rag-intelligence.log").read_text()
    assert f"request={number}" in log


def test_a_crash_is_written_and_still_a_crash(asked):
    client, written = asked
    assert client.get("/breaks").status_code == 500
    line = written()[0]
    assert line["route"] == "/breaks" and line["status"] is None


def test_an_answer_that_is_written_while_one_reads_is_long_not_slow(asked):
    client, written = asked
    assert client.get("/slowly").content == b"ab"
    line = written()[0]
    assert line["ms"] >= 150 > line["first_ms"]


@pytest.mark.parametrize("why", ["switch", "script"])
def test_nothing_is_written_when_off_or_not_the_server(asked, monkeypatch, why):
    client, written = asked
    if why == "switch":
        monkeypatch.setattr(settings, "request_times_enabled", False)
    else:
        monkeypatch.setattr(live_guard, "is_server_process", lambda: False)
    assert "x-request-id" not in client.get("/papers/x").headers
    assert written() == []


def test_a_log_that_cannot_be_written_does_not_disturb_the_answer(asked, tmp_path):
    client, _written = asked
    (tmp_path / "logs").write_text("a file where the folder should be")
    assert client.get("/papers/x").status_code == 200


def test_the_real_app_names_its_routes(tmp_path, monkeypatch):
    """Through every check of `main.py`, for a route in a router of its own and one in `main.py` itself."""
    from app.main import app

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(live_guard, "is_server_process", lambda: True)
    client = TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    client.get("/api/health")
    client.get("/api/admin/audit-log")
    request_times.book.close()
    file = tmp_path / "logs" / "requests.jsonl"
    routes = [json.loads(x)["route"] for x in file.read_text().splitlines()]
    assert routes == ["/api/health", "/api/admin/audit-log"]


def test_p95_and_order():
    lines = [
        {"method": "GET", "route": "/a", "status": 200, "first_ms": n}
        for n in range(1, 21)
    ]
    lines += [{"method": "GET", "route": "/b", "status": 500, "first_ms": 900}]
    slow, fast = request_times.by_route(lines)
    assert (slow["route"], slow["failed"]) == ("GET /b", 1)
    assert (fast["count"], fast["p50_ms"], fast["p95_ms"], fast["worst_ms"]) == (
        20,
        10,
        19,
        20,
    )


def test_reading_leaves_out_old_and_broken_lines(tmp_path):
    now = datetime.now(UTC)
    line = {"method": "GET", "route": "/a", "status": 200, "first_ms": 5}
    old, new = ({**line, "at": t.isoformat()} for t in (now - timedelta(days=3), now))
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "requests.jsonl").write_text(
        f'{json.dumps(old)}\n{json.dumps(new)}\n{{"at": "20'
    )
    assert request_times.summary(24, logs)[0]["count"] == 1

    script = Path(__file__).resolve().parents[2] / "scripts" / "request_times.py"
    said = subprocess.run(
        [sys.executable, str(script), "--data-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "GET /a" in said and "p95" in said

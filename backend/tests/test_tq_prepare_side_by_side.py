"""Several queries are prepared side by side (23 Dec 2026: twenty e-mails at once, and the last one waited 13 minutes for its turn). Invented; no
model, no network."""

from __future__ import annotations

import threading
import time

import pytest

from app import technical_query_jobs as J
from app import technical_queries as tq
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture


@pytest.fixture
def three(monkeypatch):
    ids = []
    for n in range(4):
        item, _ = tq.import_message(
            {"provider": "synthetic", "mailbox_id": "box", "provider_message_id": f"g{n}", "from_address": "sender@vendor.example",
             "subject": f"{PRE}CFC-0091{n} Pipe", "body": "Which pipe?"}, "u1", False, True)  # fmt: skip
        ids.append(J.enqueue(item["id"], set(), "u1", True, True, start_thread=False))
    for name in ("technical_query_zip.open_stored", "technical_query_files.split_stored", "technical_query_bundle.split_stored", "technical_query_files.check_stored"):
        monkeypatch.setattr(f"app.{name}", lambda *_a: 0)
    J._stop.clear()
    yield ids
    J._stop.clear()  # the other tests run a job by hand


def _run(monkeypatch, width: int, ids: list[str], fails: str | None = None):
    done, now, most, gate = [], [0], [0], threading.Lock()

    def job(job_id):
        with gate:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.15)
        with gate:
            now[0] -= 1
            done.append(job_id)
        if job_id == fails:
            raise RuntimeError("invented")
        J._set(job_id, state="done")

    monkeypatch.setattr(J, "_width", lambda: width)
    monkeypatch.setattr(J, "run_job", job)
    line = threading.Thread(target=J._loop, daemon=True)
    line.start()
    until = time.monotonic() + 20
    while len(done) < len(ids) and time.monotonic() < until:
        time.sleep(0.02)
    time.sleep(0.2)
    J._stop.set()
    J._wake.set()
    line.join(5)
    assert not line.is_alive()
    assert sorted(done) == sorted(ids)  # each once
    return most[0]


@pytest.mark.parametrize("width", [1, 3])
def test_no_more_than_the_width_run_together_and_each_runs_once(monkeypatch, three, width):
    assert _run(monkeypatch, width, three) == width


def test_one_that_breaks_says_so_and_the_line_goes_on(monkeypatch, three):
    from app.db import connect

    _run(monkeypatch, 3, three, fails=three[0])
    with connect() as conn:
        states = dict(conn.execute(f"SELECT id, state FROM {J.TABLE}").fetchall())
    assert states[three[0]] == "failed" and {states[i] for i in three[1:]} == {"done"}


def test_a_query_of_today_goes_before_an_older_one_and_the_ai_on_this_computer_works_alone(monkeypatch, three):
    from app import claude_only, technical_query_app_draft
    from app.db import connect

    with connect() as conn:
        conn.execute("UPDATE technical_queries SET received_at='2026-01-02T03:04:05+00:00' WHERE id IN (SELECT query_id FROM "
                     f"{J.TABLE} WHERE id IN (?,?))", three[:2])  # fmt: skip
        order: list[str] = []
        while (nxt := J.next_ready(conn, order)) is not None:
            order.append(nxt)
    assert order == [*three[2:], *three[:2]]
    monkeypatch.setattr(technical_query_app_draft, "claude_only", lambda: False)
    assert J._width() == 1
    monkeypatch.setattr(technical_query_app_draft, "claude_only", lambda: True)
    monkeypatch.setattr(claude_only, "on", lambda: False)
    assert J._width() == 1
    monkeypatch.setattr(claude_only, "on", lambda: True)
    assert J._width() == J.AT_ONCE

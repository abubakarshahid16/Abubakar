"""A stopped job is seen, said and started again (`app.background_watch`). Invented threads; no mailbox, no model."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace

import pytest

from app import background_watch as watch
from app.config import settings


def _dead() -> threading.Thread:
    thread = threading.Thread(target=lambda: None)
    thread.start()
    thread.join()
    return thread


@pytest.fixture
def job(monkeypatch):
    """One line whose module is invented: `started` counts its starts, `_thread` is what it holds."""
    module = SimpleNamespace(_thread=None, _stop=threading.Event(), started=0)

    def start():
        module.started += 1

    module.start = start
    monkeypatch.setattr(watch, "import_module", lambda _name: module)
    line = watch.Line("invented", "The invented job")
    monkeypatch.setattr(watch, "LINES", (line,))
    return module


@pytest.fixture
def others_well(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    for part in ("_papers", "_mail"):
        monkeypatch.setattr(watch, part, lambda _now: [])
    return tmp_path


def test_every_line_names_a_module_that_can_be_watched():
    for line in watch.LINES:
        module = import_module(f"app.{line.module}")
        assert hasattr(module, "_thread"), line.module
        assert isinstance(module._stop, threading.Event), line.module
        assert callable(getattr(module, line.start)), line.module


def test_a_job_that_ended_by_itself_is_started_again_and_told(job, others_well):
    job._thread = _dead()
    assert watch.state()["problems"] == [
        "The invented job: stopped. It is started again within a minute."
    ]
    watch.look()
    assert job.started == 1
    assert watch.state()["started_again"][0]["times"] == 1


@pytest.mark.parametrize("why", ["never started", "asked to stop", "at work"])
def test_no_alarm(job, others_well, why):
    go_on = threading.Event()
    if why == "asked to stop":
        job._thread = _dead()
        job._stop.set()
    if why == "at work":
        job._thread = threading.Thread(target=go_on.wait, daemon=True)
        job._thread.start()
    watch.look()
    assert job.started == 0
    assert watch.state()["problems"] == []
    go_on.set()


def test_a_job_that_keeps_stopping_is_left_and_said(job, others_well):
    job._thread = _dead()
    for _ in range(watch.MOST_AGAIN + 3):
        watch.look()
    assert job.started == watch.MOST_AGAIN
    assert "stops again" in watch.state()["problems"][0]


def test_a_start_that_fails_does_not_end_the_watch(job):
    job._thread = _dead()

    def broken():
        raise RuntimeError("no")

    job.start = broken
    watch.look()  # does not raise


def test_a_part_that_cannot_be_read_is_a_problem_not_silence(
    job, others_well, monkeypatch
):
    def broken(_now):
        raise RuntimeError("no")

    monkeypatch.setattr(watch, "_mail", broken)
    assert watch.state()["problems"] == ["The mailbox: could not be looked at."]


def test_a_mailbox_nobody_reads(monkeypatch):
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)
    from app import gmail_sync

    monkeypatch.setattr(gmail_sync, "enabled", lambda: True)

    def held(minutes):
        at = (now - timedelta(minutes=minutes)).isoformat()
        rows = [{"last_checked_at": at}, {"last_checked_at": None}]
        answer = SimpleNamespace(fetchall=lambda: rows)
        monkeypatch.setattr(
            watch, "connect", lambda: SimpleNamespace(execute=lambda *_: answer)
        )

    held(20)
    assert watch._mail(now) == []
    held(45)
    assert watch._mail(now) == ["The mailbox was last read 45 minutes ago."]


def test_what_the_keeper_wrote(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)
    assert watch._keeper(now) == []  # not used on this computer
    assert "not switched on" in watch._backup()
    kept = tmp_path / "server_keeper"
    kept.mkdir()

    def wrote(name, minutes, **more):
        at = (now - timedelta(minutes=minutes)).isoformat()
        (kept / name).write_text(json.dumps({"at": at, **more}))

    wrote(
        "watch.json",
        1,
        problems=["the pages: not running", "backup: the newest is 40 hours old"],
    )
    assert watch._keeper(now) == ["Backup: the newest is 40 hours old."]
    wrote("watch.json", 180, problems=[])
    assert "3 hours" in watch._keeper(now)[0]
    wrote("backup.json", 60, failed="second copy: OSError")
    assert watch._backup() == "The last backup did not finish."
    wrote("backup.json", 60, failed=None)
    assert watch._backup() == "The last backup was made and checked."

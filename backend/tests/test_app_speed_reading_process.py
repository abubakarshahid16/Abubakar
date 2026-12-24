"""Papers are read in a process of their own, so the pages stay quick meanwhile (owner, 24 Dec 2026)."""

from __future__ import annotations

import os
import threading
import time

import pytest

from app import helper_process, live_guard
from tests import helper_process_work as work


@pytest.fixture
def helper(monkeypatch):
    monkeypatch.setenv(
        live_guard.SERVER_ENV, live_guard.SERVER_VALUE
    )  # only the server gives work away
    made = helper_process.HelperProcess("test", idle_seconds=30)
    yield made
    made.stop()


def test_work_runs_in_another_process_of_lower_priority_with_the_servers_settings(
    helper, monkeypatch, tmp_path
):
    from app.config import settings

    monkeypatch.setattr(settings, "db_path", tmp_path / "other.sqlite")
    first = helper.run(work.where, word="one")
    assert first["pid"] != os.getpid() and first["word"] == "one"
    assert first["db"] == str(tmp_path / "other.sqlite")
    assert first["nice"] > os.nice(0)
    assert helper.run(work.where)["pid"] == first["pid"], (
        "one long-lived process, not one per paper"
    )


def test_a_refusal_keeps_its_type_and_the_process_goes_on(helper):
    pid = helper.run(work.where)["pid"]
    with pytest.raises(ValueError, match="a plain refusal"):
        helper.run(work.refuse)
    with pytest.raises(RuntimeError, match="Odd: an odd refusal"):
        helper.run(work.refuse_oddly)
    assert helper.run(work.where)["pid"] == pid


def test_a_process_that_dies_is_the_callers_failure_and_the_next_call_works(helper):
    with pytest.raises(helper_process.HelperStopped):
        helper.run(work.die)
    assert helper.run(work.where)["pid"] != os.getpid()


def test_a_process_that_ended_while_idle_is_started_again(helper):
    helper.idle_seconds = 0.2
    first = helper.run(work.where)["pid"]
    time.sleep(1.0)
    assert helper.run(work.where)["pid"] != first


def test_a_process_that_cannot_start_loses_no_work(helper, monkeypatch):
    monkeypatch.setattr(
        helper_process, "_serve", work.die
    )  # ends at once, before it takes anything
    assert helper.run(work.where)["pid"] == os.getpid()


def test_the_caller_says_it_is_alive_while_it_waits(helper, monkeypatch):
    monkeypatch.setattr(helper_process, "BEAT_SECONDS", 0.05)
    beats = []
    helper.run(work.slow, 0.5, beat=lambda: beats.append(1))
    assert len(beats) >= 3


@pytest.mark.parametrize("case", ["switch off", "not the server", "inside a helper"])
def test_otherwise_the_work_runs_here_as_before(helper, monkeypatch, case):
    from app.config import settings

    if case == "switch off":
        monkeypatch.setattr(settings, "reading_process_enabled", False)
    elif case == "not the server":
        monkeypatch.delenv(live_guard.SERVER_ENV)
    else:
        monkeypatch.setattr(helper_process, "_in_helper", True)
    assert helper.run(work.where)["pid"] == os.getpid()


def test_the_server_keeps_its_turn_while_the_helper_works(helper):
    """The point of it all: a thread of this process that needs many short turns is not held up by the work."""
    helper.run(work.where)

    def turns() -> int:
        done, end = 0, time.monotonic() + 0.6
        while time.monotonic() < end:
            time.sleep(
                0
            )  # gives its turn away, as every row read from the database does
            done += 1
        return done

    def beside(job) -> int:
        thread = threading.Thread(target=job)
        thread.start()
        time.sleep(0.1)
        count = turns()
        thread.join()
        return count

    here = beside(lambda: work.busy(1.0))
    apart = beside(lambda: helper.run(work.busy, 1.0))
    assert apart > 10 * here, (apart, here)


def test_every_heavy_step_of_a_paper_is_given_to_the_reading_process(monkeypatch):
    """A step that goes back onto the server's own thread makes every page wait again."""
    from app import ingest, standards

    given = []

    class Reading:
        def run(self, fn, *args, beat=None, **kwargs):
            given.append(fn.__name__)
            return {"requirements": 1, "values": 1}

    monkeypatch.setattr(helper_process, "READING", Reading())
    worker = ingest.IngestionWorker()
    for fn in (
        ingest.chunk_document,
        ingest.fts_index.index_document,
        ingest.table_parts.read_document,
    ):
        worker._apart("d", fn, "d")
    assert given == ["chunk_document", "index_document", "read_document"]
    import inspect

    process = inspect.getsource(ingest.IngestionWorker.process)
    for step in (
        "table_parts.read_document",
        "chunk_document",
        "fts_index.index_document",
    ):
        assert process.count(f"{step}(") == 0 and step in process, step
    job = inspect.getsource(standards.run_extraction_job)
    assert "extract_requirements(" not in job and "extract_table_values(" not in job

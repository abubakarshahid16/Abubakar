"""Papers are read in a process of their own, so the pages stay quick meanwhile (owner, 24 Dec 2026)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import helper_process, ingest, live_guard, standards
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
    ):
        worker._apart("d", fn, "d")
    worker._read_tables("d")
    assert given == ["chunk_document", "index_document", "read_document"]
    import inspect

    process = inspect.getsource(ingest.IngestionWorker.process)
    for step in (
        "self._read_tables",
        "chunk_document",
        "fts_index.index_document",
    ):
        assert step in process, step
        assert step.startswith("self.") or f"{step}(" not in process, step
    job = inspect.getsource(standards.run_extraction_job)
    assert "extract_requirements(" not in job and "extract_table_values(" not in job


@pytest.mark.skipif(os.name == "nt", reason="signals")
@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGKILL])
def test_a_killed_server_takes_its_reading_process_with_it(tmp_path, how):
    """Otherwise it would go on writing the database beside a backup or the next server."""
    target = tmp_path / "late.txt"
    server = subprocess.Popen(
        [sys.executable, "-m", "tests.helper_process_work", str(target)],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).parents[1],
    )
    assert server.stdout.readline().strip() == "ready"
    time.sleep(0.5)
    server.send_signal(how)
    server.wait(10)
    time.sleep(4)
    assert not target.exists()


@pytest.fixture
def closing(helper, monkeypatch):
    """The server's shutdown, 0.3 s after it is asked for."""
    monkeypatch.setattr(helper_process, "READING", helper)
    yield lambda: threading.Timer(0.3, helper_process.close_all).start()
    helper_process.open_all()


def test_a_stop_ends_the_work_at_once_and_is_nobodys_failure(helper, closing):
    helper.run(work.where)
    closing()
    began = time.monotonic()
    with pytest.raises(helper_process.ServerStopping):
        helper.run(work.slow, 20)
    assert time.monotonic() - began < 8
    with pytest.raises(helper_process.ServerStopping):
        helper.run(work.where)
    helper_process.open_all()
    assert helper.run(work.where)["pid"] != os.getpid()


def test_a_caller_that_gives_up_leaves_no_answer_for_the_next_one(helper, monkeypatch):
    monkeypatch.setattr(helper_process, "BEAT_SECONDS", 0.05)

    def fails():
        raise MemoryError

    with pytest.raises(MemoryError):
        helper.run(work.slow, 0.5, beat=fails)
    assert helper.run(work.where, word="mine")["word"] == "mine"


def _raises(kind):
    class Reading:
        def run(self, fn, *args, beat=None, **kwargs):
            raise kind("ended")

    return Reading()


@pytest.fixture
def paper(tmp_path, monkeypatch):
    from app import db
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES ('p', 'P.pdf', 'sha', 1, '/x/P.pdf', 'chunking', '2026-01-01')"
        )
        for job, stage, state in (
            ("j", "extract", "running"),
            ("r", standards.EXTRACTION_STAGE, "queued"),
        ):
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at)"
                " VALUES (?, 'p', ?, ?, '2026-01-01', '2026-01-01')",
                (job, stage, state),
            )
    yield conn
    db.reset_connection()


def test_a_stop_while_a_paper_is_read_leaves_it_as_it_was(paper, monkeypatch):
    monkeypatch.setattr(
        helper_process, "READING", _raises(helper_process.ServerStopping)
    )
    result = ingest.IngestionWorker().process("p")
    assert result["stages"][-1] == "server_stopping"
    row = paper.execute("SELECT status, error_code FROM documents").fetchone()
    assert tuple(row) == ("chunking", None)
    job = paper.execute("SELECT state, retries FROM jobs WHERE id = 'j'").fetchone()
    assert tuple(job) == ("running", 0)
    assert standards.run_extraction_job("p")["state"] == "queued"
    job = paper.execute(
        "SELECT state, retries, claimed_by FROM jobs WHERE id = 'r'"
    ).fetchone()
    assert tuple(job) == ("queued", 0, None)


def test_tables_that_end_the_reading_process_do_not_stop_the_paper(monkeypatch):
    monkeypatch.setattr(
        helper_process, "READING", _raises(helper_process.HelperStopped)
    )
    ingest.IngestionWorker()._read_tables("p")
    monkeypatch.setattr(
        helper_process, "READING", _raises(helper_process.ServerStopping)
    )
    with pytest.raises(helper_process.ServerStopping):
        ingest.IngestionWorker()._read_tables("p")


def test_a_file_that_ends_the_reading_process_does_not_block_the_table_backfill(
    paper, monkeypatch
):
    from app import document_parts, table_parts

    with paper:
        paper.execute("UPDATE documents SET status = 'ready'")
    monkeypatch.setattr(
        helper_process, "READING", _raises(helper_process.ServerStopping)
    )
    assert table_parts.backfill_one() is False
    assert document_parts.of(paper, "p") == []
    monkeypatch.setattr(
        helper_process, "READING", _raises(helper_process.HelperStopped)
    )
    assert table_parts.backfill_one() is True
    assert [p["state"] for p in document_parts.of(paper, "p")] == [
        document_parts.FAILED
    ]
    assert table_parts.backfill_one() is False, "set aside for a while"


@pytest.mark.parametrize("failures", [1, 5])
def test_a_start_that_fails_does_not_break_the_next_one(helper, monkeypatch, failures):
    """The machine is out of processes for a moment: tried again once, then done here; the next paper gets its process."""
    from multiprocessing import context

    real, tried = context.SpawnProcess.start, []

    def start(self):
        tried.append(1)
        if len(tried) <= failures:
            raise OSError(35, "try again")
        return real(self)

    monkeypatch.setattr(context.SpawnProcess, "start", start)
    here = helper.run(work.where)["pid"] == os.getpid()
    assert here is (failures > 1)
    monkeypatch.setattr(context.SpawnProcess, "start", real)
    assert helper.run(work.where)["pid"] != os.getpid()


@pytest.mark.parametrize("after", [0.0, 0.005, 0.03, 0.1])
def test_a_stop_while_the_process_starts_begins_no_work(
    helper, closing, tmp_path, after
):
    target = tmp_path / "late.txt"
    threading.Timer(after, helper_process.close_all).start()
    with pytest.raises(helper_process.ServerStopping):
        helper.run(work.write_later, str(target), 1.5)
    time.sleep(1.7)
    assert not target.exists()

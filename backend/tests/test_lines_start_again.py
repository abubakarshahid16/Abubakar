"""A background line that ended by itself starts again without doing a job twice or leaving one "running" (found by the review of 27 Dec 2026)."""

from __future__ import annotations

import threading

import pytest

from app import chat_contract_jobs, gmail_import_jobs, technical_query_jobs


@pytest.mark.parametrize("jobs", [gmail_import_jobs, chat_contract_jobs])
@pytest.mark.parametrize("before, puts_back", [("dead", 1), (None, 0), ("fails", 1)])
def test_a_line_that_ended_by_itself_puts_its_job_back(monkeypatch, jobs, before, puts_back):
    calls = []

    def back():
        calls.append(1)
        if before == "fails":
            raise RuntimeError("locked")
        return 1

    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    monkeypatch.setattr(jobs, "_thread", dead if before else None)
    monkeypatch.setattr(jobs, "recover_interrupted", back)
    monkeypatch.setattr(jobs, "_run" if jobs is gmail_import_jobs else "_loop", lambda: None)
    if jobs is gmail_import_jobs:
        monkeypatch.setattr(jobs.technical_queries, "enabled", lambda: True)
    jobs.start()
    jobs._thread.join(5)
    assert len(calls) == puts_back


def test_a_new_tq_line_knows_what_the_old_one_has_in_hand(monkeypatch):
    seen = []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def ready(_conn, busy=()):
        seen.append(set(busy))
        technical_query_jobs._stop.set()

    from app import technical_query_bundle, technical_query_files, technical_query_zip

    for module, name in ((technical_query_zip, "open_stored"), (technical_query_files, "split_stored"), (technical_query_bundle, "split_stored"), (technical_query_files, "check_stored")):
        monkeypatch.setattr(module, name, lambda stop: None)
    monkeypatch.setattr(technical_query_jobs, "connect", Conn)
    monkeypatch.setattr(technical_query_jobs, "next_ready", ready)
    monkeypatch.setattr(technical_query_jobs, "_width", lambda: 5)
    monkeypatch.setattr(technical_query_jobs, "_stop", threading.Event())
    technical_query_jobs._wake.set()
    monkeypatch.setattr(technical_query_jobs, "_taken", {"job-1"})
    technical_query_jobs._loop()
    assert seen == [{"job-1"}]

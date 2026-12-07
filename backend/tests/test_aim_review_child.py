"""A HARD TIME LIMIT PER STEP (owner, 7 Dec 2026): a general review runs in its own process (`app.aim_review_child`).

Invented papers only (the dry run's world, `test_aim_dry_run`). The method's model is the fake one, made in the child by a
module-level factory (`tests.aim_child_fakes`). Proven here: a step that never ends (in C code holding the interpreter's lock) is
stopped at its limit and the run says so as a failed step; the server answers its health check in well under a second meanwhile;
Cancel of a RUNNING review stops it within seconds; a normal review stores the same lines in both modes; switched off, the review
runs on the worker's thread exactly as before.
"""

from __future__ import annotations

import json
import multiprocessing
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import aim_review_child, aim_review_jobs, aim_review_store, db, job_queue
from app.config import settings
from app.main import app
from tests import aim_child_fakes
from tests.test_aim_dry_run import PAPERS, dry  # noqa: F401 - fixture
from tests.test_p3_review_jobs import temp_storage  # noqa: F401 - fixture

PAPER = PAPERS["datasheet"][0]
#: A child process starts in a few seconds (it imports the app); generous so a slow machine does not fail the test.
START_SECONDS = 60


def _start(w) -> tuple[str, str]:
    """The user's own path: the plan, then the start with the list shown; the worker's claim. (run id, job id)."""
    client = TestClient(app)
    plan = client.get(
        "/api/reviews/plan",
        params={"submittal_document_id": PAPER, "engine": "automatic"},
        headers=w["headers"],
    )
    assert plan.status_code == 200, plan.text
    shown = [d["id"] for d in plan.json()["documents"]["leaving"]]
    started = client.post(
        "/api/reviews/start",
        json={
            "submittal_document_id": PAPER,
            "engine": "automatic",
            "shown_document_ids": shown,
        },
        headers=w["headers"],
    )
    assert started.status_code == 200, started.text
    job_id = aim_review_jobs.claim_next(job_queue.worker_id())
    assert job_id is not None
    return started.json()["review_run_id"], job_id


def _in_thread(job_id: str, factory) -> tuple[threading.Thread, dict]:
    out: dict = {}
    worker = (
        job_queue.worker_id()
    )  # claimed on the test's thread: the worker runs as that same claimant

    def go() -> None:
        out["state"] = aim_review_child.run_guarded(
            job_id, worker, model_factory=factory
        )
        out["at"] = time.monotonic()

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread, out


def _wait_label(job_id: str, label: str) -> None:
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        row = (
            db.connect()
            .execute("SELECT progress_label FROM jobs WHERE id = ?", (job_id,))
            .fetchone()
        )
        if row and row["progress_label"] == label:
            return
        time.sleep(0.2)
    raise AssertionError(f"the child never reached '{label}'")


def _ends(run_id: str, job_id: str) -> dict:
    conn = db.connect()
    job = conn.execute(
        "SELECT state, error_code, error_message FROM jobs WHERE id = ?", (job_id,)
    ).fetchone()
    run = conn.execute(
        "SELECT status, outcome_json FROM review_runs WHERE id = ?", (run_id,)
    ).fetchone()
    aim = conn.execute(
        f"SELECT status, stop_reason, calls_json FROM {aim_review_store.RUNS} WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    lines = conn.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    return {"job": dict(job), "run": dict(run), "aim": dict(aim), "lines": lines}


def _lines(run_id: str) -> list[tuple]:
    cols = [c for c in aim_review_store.LINE_COLUMNS if c != "run_id"]
    rows = (
        db.connect()
        .execute(
            f"SELECT {', '.join(cols)} FROM {aim_review_store.LINES} WHERE run_id = ? ORDER BY line_no",
            (run_id,),
        )
        .fetchall()
    )
    return [tuple(r) for r in rows]


@pytest.fixture
def child(dry, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "aim_review_child_process_enabled", True)
    return dry


def test_a_step_that_never_ends_is_stopped_at_its_limit_as_a_failed_step(
    child, monkeypatch
):
    monkeypatch.setattr(settings, "aim_step_minutes_name", 0.1)  # 6 seconds
    run_id, job_id = _start(child)
    began = time.monotonic()
    thread, out = _in_thread(job_id, aim_child_fakes.stuck)
    _wait_label(job_id, "name the paper")
    named = time.monotonic()
    thread.join(START_SECONDS)
    assert not thread.is_alive(), "the stuck review was never stopped"
    assert not multiprocessing.active_children(), (
        "the review's process was left running"
    )
    assert out["state"] == job_queue.POISONED
    assert out["at"] - named < 6 + 10  # the limit, plus the ticks and the kill
    words = "Step 'name the paper' took longer than 0.1 minutes and was stopped; nothing was sent. Start the review again."
    end = _ends(run_id, job_id)
    assert end["job"] == {
        "state": job_queue.POISONED,
        "error_code": aim_review_child.TIMEOUT_CODE,
        "error_message": words,
    }
    assert (
        end["run"]["status"] == "failed"
        and json.loads(end["run"]["outcome_json"])["error"] == words
    )
    assert end["aim"]["status"] == "failed" and end["aim"]["stop_reason"] == words
    calls = json.loads(end["aim"]["calls_json"])
    assert [c["code"] for c in calls] == [
        f"aim_time_limit not applied: {words}"
    ] and calls[0]["ok"] is False
    assert end["lines"] == 0  # nothing half done is shown as a result
    from app.aim_review_view import steps_not_applied

    assert steps_not_applied(calls)[0]["sentence"].startswith(
        f"The review was stopped before it finished ({words})"
    )
    assert time.monotonic() - began < START_SECONDS * 2


def test_health_answers_fast_and_cancel_stops_a_running_review_within_seconds(
    child, monkeypatch
):
    monkeypatch.setattr(settings, "aim_step_minutes_name", 30)
    run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.stuck)
    _wait_label(job_id, "name the paper")
    time.sleep(
        1.0
    )  # the child is inside the loop that holds its own interpreter's lock
    client = TestClient(app)
    for _ in range(5):
        answered: list = []
        asking = threading.Thread(
            target=lambda: answered.append(client.get("/api/health").status_code),
            daemon=True,
        )
        asking.start()
        asking.join(
            1.0
        )  # bounded: a server that waits behind the review fails here, it never hangs the suite
        assert answered == [200], "the server's health check waited behind the review"
    t0 = time.monotonic()
    r = client.post(f"/api/jobs/{job_id}/cancel", headers=child["headers"])
    assert r.status_code == 200, (
        r.text
    )  # never "this job can no longer be cancelled; it is running"
    assert time.monotonic() - t0 < 1.0
    assert r.json()["state"] == "running" and r.json()["cancel_requested"]
    thread.join(15)
    assert not thread.is_alive(), "cancel did not stop the running review"
    assert not multiprocessing.active_children(), (
        "the review's process was left running"
    )
    assert out["at"] - t0 < 10
    assert out["state"] == job_queue.CANCELLED
    end = _ends(run_id, job_id)
    assert end["job"]["state"] == job_queue.CANCELLED
    assert end["run"]["status"] == "cancelled"
    assert (
        end["aim"]["status"] == "cancelled"
        and end["aim"]["stop_reason"] == aim_review_jobs.CANCELLED_WORDS
    )
    assert end["lines"] == 0


def test_a_normal_review_stores_the_same_lines_in_both_modes(child, monkeypatch):
    results = {}
    for mode in (False, True):
        monkeypatch.setattr(settings, "aim_review_child_process_enabled", mode)
        run_id, job_id = _start(child)
        thread, out = _in_thread(job_id, aim_child_fakes.normal)
        thread.join(START_SECONDS * 2)
        assert out.get("state") == job_queue.DONE, (mode, out, _ends(run_id, job_id))
        end = _ends(run_id, job_id)
        assert end["run"]["status"] == "completed" and end["aim"]["status"] == "done"
        assert end["lines"] > 0
        results[mode] = _lines(run_id)
        page = TestClient(app).get(
            f"/api/reviews/papers/{PAPER}/general", headers=child["headers"]
        )
        assert page.status_code == 200, page.text
        sheet = TestClient(app).get(
            f"/api/reviews/papers/{PAPER}/general/sheet", headers=child["headers"]
        )
        assert sheet.status_code == 200, (
            sheet.text
        )  # the completeness check (page = database = rows) passed
    assert results[True] == results[False]


def test_switched_off_the_review_runs_on_the_worker_thread_as_before(dry, monkeypatch):  # noqa: F811
    assert (
        settings.aim_review_child_process_enabled is False
    )  # the suite's pin; on in the app
    seen = []
    monkeypatch.setattr(
        aim_review_jobs,
        "run",
        lambda job_id, worker_id, heartbeat=None, *, model=None: (
            seen.append((job_id, model)) or "done"
        ),
    )
    monkeypatch.setattr(
        aim_review_child,
        "supervise",
        lambda *a, **k: pytest.fail("no process when switched off"),
    )
    assert (
        aim_review_child.run_guarded(
            "job-x", "w-x", model_factory=aim_child_fakes.normal
        )
        == "done"
    )
    assert seen[0][0] == "job-x" and seen[0][1] is not None


def test_the_production_default_is_the_child_process():
    from app.config import Settings

    assert Settings.model_fields["aim_review_child_process_enabled"].default is True
    assert {
        f: Settings.model_fields[f].default
        for f in aim_review_child.LIMIT_FIELDS.values()
    } == {
        "aim_step_minutes_read": 15,
        "aim_step_minutes_name": 20,
        "aim_step_minutes_checklist": 45,
        "aim_step_minutes_judge": 180,
        "aim_step_minutes_counts": 30,
    }


def test_the_clock_does_not_count_a_wait_for_the_claude_app(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(aim_review_child.time, "monotonic", lambda: now[0])
    clock = aim_review_child._Clock("judge")
    now[0] = 110.0
    clock.app_wait(+1)
    clock.app_wait(+1)  # two requests side by side
    now[0] = 400.0
    clock.app_wait(-1)
    assert clock.counted() == pytest.approx(10.0)  # still one waiting
    now[0] = 500.0
    clock.app_wait(-1)
    now[0] = 505.0
    assert clock.counted() == pytest.approx(15.0)
    clock.move_to("judge")  # the same step again: the clock goes on
    assert clock.counted() == pytest.approx(15.0)
    clock.move_to("counts")
    assert clock.counted() == pytest.approx(0.0)


def test_the_cancel_of_a_queued_general_review_ends_its_general_run_too(dry):  # noqa: F811
    client = TestClient(app)
    plan = client.get(
        "/api/reviews/plan",
        params={"submittal_document_id": PAPER, "engine": "automatic"},
        headers=dry["headers"],
    )
    shown = [d["id"] for d in plan.json()["documents"]["leaving"]]
    started = client.post(
        "/api/reviews/start",
        json={
            "submittal_document_id": PAPER,
            "engine": "automatic",
            "shown_document_ids": shown,
        },
        headers=dry["headers"],
    ).json()
    job_id = (
        db.connect()
        .execute(
            "SELECT id FROM jobs WHERE review_run_id = ?", (started["review_run_id"],)
        )
        .fetchone()[0]
    )
    r = client.post(f"/api/jobs/{job_id}/cancel", headers=dry["headers"])
    assert r.status_code == 200 and r.json()["state"] == job_queue.CANCELLED
    end = _ends(started["review_run_id"], job_id)
    assert end["run"]["status"] == "cancelled" and end["aim"]["status"] == "cancelled"

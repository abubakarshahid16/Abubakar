"""A HARD TIME LIMIT PER STEP (owner, 7 Dec 2026): a general review runs in its own process (`app.aim_review_child`).

Invented papers only (the dry run's world, `test_aim_dry_run`). The method's model is the fake one, made in the child by a
module-level factory (`tests.aim_child_fakes`). Proven here: a step that never ends (in C code holding the interpreter's lock) is
stopped at its limit and the run says so as a failed step; the server answers its health check in well under a second meanwhile;
Cancel of a RUNNING review stops it within seconds; a normal review stores the same lines in both modes; switched off, the review
runs on the worker's thread exactly as before.
"""

from __future__ import annotations

import functools
import io
import json
import multiprocessing
import os
import pickle
import re
import signal
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import (
    aim_review_child,
    aim_review_jobs,
    aim_review_store,
    claude_approved,
    db,
    job_queue,
    local_model_gate,
)
from app.aim_review import host_model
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


#: Processes another test left behind (a picture or OCR pool still ending): they are not this review's.
_OTHERS: list = []


def _own_children() -> list:
    return [p for p in multiprocessing.active_children() if p not in _OTHERS]


@pytest.fixture
def child(dry, monkeypatch):  # noqa: F811
    _OTHERS[:] = multiprocessing.active_children()
    monkeypatch.setattr(settings, "aim_review_child_process_enabled", True)
    yield dry
    # a test that failed midway leaves its never-ending review: it would take a core from the tests after it and hold up the run's end
    left = _own_children()
    for proc in left:
        proc.kill()
        proc.join(5)
    assert not left, "the review's process was left running"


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
    assert not _own_children(), (
        "the review's process was left running"
    )
    assert out["state"] == job_queue.POISONED
    assert out["at"] - named < 6 + 10  # the limit, plus the ticks and the kill
    words = "Naming the paper took longer than 0.1 minutes and was stopped; nothing was sent. Start the review again."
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
    # The first call also builds the app's request stack, slow on a busy test machine; a health check behind the review
    # waits for as long as the review is stuck, so the longer first limit still finds it.
    for limit in (10.0, 1.0, 1.0, 1.0, 1.0):
        answered: list = []
        asking = threading.Thread(
            target=lambda: answered.append(client.get("/api/health").status_code),
            daemon=True,
        )
        asking.start()
        asking.join(
            limit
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
    assert not _own_children(), (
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


_VOLATILE = {"seconds", "at", "sha256", "checklist_sha256", "made_at", "made_by_run", "created_at", "finished_at", "started_at", "updated_at", "completed_at", "claimed_at", "run_id",
             "review_run_id", "job_id", "wall_time_s", "generated_at", "checked_at"}  # fmt: skip
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?Z?(\+00:00)?")


def _same(value, run_id: str):
    """A stored value with its clocks and the run's own id taken out, so two runs of one paper compare."""
    if isinstance(value, dict):
        return {k: _same(v, run_id) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, list):
        return [_same(v, run_id) for v in value]
    if isinstance(value, str):
        text = value.replace(run_id, "RUN").replace(run_id[:8], "RUN")
        try:
            parsed = json.loads(text) if text[:1] in "[{" else None
        except ValueError:
            parsed = None
        return _same(parsed, run_id) if parsed is not None else _TIME.sub("TIME", text)
    return value


def _everything(run_id: str, job_id: str, headers: dict) -> dict:
    conn = db.connect()
    aim = dict(
        conn.execute(
            f"SELECT * FROM {aim_review_store.RUNS} WHERE run_id = ?", (run_id,)
        ).fetchone()
    )
    run = dict(
        conn.execute("SELECT * FROM review_runs WHERE id = ?", (run_id,)).fetchone()
    )
    job = dict(conn.execute(
        "SELECT state, retries, error_code, error_message, progress_done, progress_total, progress_label, cancel_requested"
        " FROM jobs WHERE id = ?", (job_id,)).fetchone())  # fmt: skip
    client = TestClient(app)
    page = client.get(f"/api/reviews/papers/{PAPER}/general", headers=headers)
    sheet = client.get(f"/api/reviews/papers/{PAPER}/general/sheet", headers=headers)
    assert page.status_code == 200, page.text
    assert sheet.status_code == 200, (
        sheet.text
    )  # the completeness check (page = database = rows) passed
    book = load_workbook(io.BytesIO(sheet.content), read_only=True)
    cells = {
        ws.title: [
            list(r) for r in ws.iter_rows(values_only=True) if r[:1] != ("Seconds",)
        ]  # a clock
        for ws in book.worksheets
    }
    assert aim["completeness_json"] and "editor_json" in aim
    checklist = conn.execute(
        f"SELECT key, kind, equipment_type, subject_key, built_from, body_json, books_json, items, usd FROM"
        f" {aim_review_store.CHECKLISTS} WHERE sha256 = ?", (aim.pop("checklist_sha256"),)).fetchone()  # fmt: skip
    aim["checklist"] = dict(
        checklist
    )  # its fingerprint covers the run that made it; its content must be the same
    return _same(
        {
            "aim": aim,
            "run": run,
            "job": job,
            "lines": _lines(run_id),
            "page": page.json(),
            "sheet": cells,
        },
        run_id,
    )


def _kept_for_the_other_mode(name: str) -> Path:
    """Where one mode's result waits for the other: the two cases may run on two parallel workers, in either order (each in its own fresh database)."""
    of_this_run = os.environ.get("PYTEST_XDIST_TESTRUNUID") or f"pid{os.getpid()}"
    return Path(tempfile.gettempdir()) / f"aim-child-{of_this_run}-{name}"


@pytest.mark.parametrize("mode", [False, True], ids=["in_server", "own_process"])
def test_a_normal_review_stores_the_same_result_in_both_modes(child, monkeypatch, mode):
    """Whichever mode ends last compares: its own result is written first, so at least one of the two sees both."""
    monkeypatch.setattr(settings, "aim_review_child_process_enabled", mode)
    with db.connect() as conn:
        aim_review_store.ensure_schema(conn)
        assert (
            conn.execute(
                f"SELECT COUNT(*) FROM {aim_review_store.CHECKLISTS}"
            ).fetchone()[0]
            == 0
        )
    run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.normal)
    thread.join(START_SECONDS * 2)
    assert out.get("state") == job_queue.DONE, (mode, out, _ends(run_id, job_id))
    end = _ends(run_id, job_id)
    assert end["run"]["status"] == "completed" and end["aim"]["status"] == "done"
    assert end["lines"] > 0
    got = _everything(run_id, job_id, child["headers"])
    mine, other = _kept_for_the_other_mode(str(mode)), _kept_for_the_other_mode(str(not mode))
    part_file = mine.with_suffix(".part")
    part_file.write_bytes(pickle.dumps(got))
    part_file.replace(mine)
    if not other.exists():
        return
    try:
        first = pickle.loads(other.read_bytes())  # noqa: S301 - written by this same test run
    except FileNotFoundError:  # the other case ended at the same moment and compared
        return
    finally:
        mine.unlink(missing_ok=True)
        other.unlink(missing_ok=True)
    assert first
    for part in first:
        assert got[part] == first[part], part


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
        "aim_step_minutes_questions": 60,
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


# ------------------------------------------------------------------ fix round 1 (#2201 reviewers A and B)


def _app_files() -> list[str]:
    root = host_model.queue_dir()
    return sorted(
        str(p.relative_to(root))
        for sub in ("requests", "answers", "images")
        if (root / sub).is_dir()
        for p in (root / sub).iterdir()
    )


def _wait_for(check, what: str, seconds: float = START_SECONDS) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError(what)


def test_the_child_takes_the_servers_one_local_model_gate(child):
    """M1: while the child is inside a local model call, the SERVER's gate is held by the review lane; after it, free."""
    _run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.gated)
    _wait_label(job_id, "name the paper")
    seen = set()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and "state" not in out:
        seen.add((local_model_gate._GATE.holder, local_model_gate._GATE.in_flight))
        time.sleep(0.02)
    thread.join(START_SECONDS)
    assert ("review", 1) in seen, seen
    assert (
        local_model_gate._GATE.holder is None and local_model_gate._GATE.in_flight == 0
    )
    assert out["state"] == job_queue.DONE


def test_a_child_stopped_while_it_holds_the_gate_gives_it_back(child, monkeypatch):
    """M1: stopped at its limit inside a local model call: the server's gate is free again (nothing holds the model for ever)."""
    monkeypatch.setenv("GATE_HOLD_SECONDS", "600")
    monkeypatch.setattr(settings, "aim_step_minutes_name", 0.1)
    _run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.gated)
    _wait_for(
        lambda: local_model_gate._GATE.holder == "review",
        "the child never took the gate",
    )
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.POISONED
    assert (
        local_model_gate._GATE.holder is None and local_model_gate._GATE.in_flight == 0
    )


def test_the_child_waits_at_the_servers_gate_and_that_wait_is_not_counted(
    child, monkeypatch
):
    """M1 + S7: with the upload lane holding the model, the child's call WAITS at the server's gate (it cannot go round it), and
    that wait, longer than the step's limit, does not stop the review."""
    monkeypatch.setenv("GATE_HOLD_SECONDS", "0.5")
    monkeypatch.setattr(
        settings, "aim_step_minutes_name", 0.1
    )  # 6 seconds; the upload lane holds the model for 10
    run_id, job_id = _start(child)
    local_model_gate._GATE.enter(local_model_gate.UPLOAD, 5)
    try:
        thread, out = _in_thread(job_id, aim_child_fakes.gated)
        _wait_for(
            lambda: local_model_gate._GATE.waiting.get("review"),
            "the child did not wait at the server's gate",
        )
        time.sleep(10)
        assert "state" not in out  # still waiting, not stopped
    finally:
        local_model_gate._GATE.leave()
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.DONE, _ends(run_id, job_id)


def test_a_review_stopped_while_it_waits_for_the_claude_app_leaves_no_step_behind(
    child, monkeypatch
):
    """M2: Cancel while a step waits for the connected Claude app: its request, answer and picture files are all removed."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    host_model.touch_alive(host_model.queue_dir())
    run_id, job_id = _start(child)
    thread, out = _in_thread(
        job_id, functools.partial(aim_child_fakes.app_lane, run_id, "wait")
    )
    _wait_for(
        lambda: any(f.startswith("requests/") for f in _app_files()),
        "no request was written",
    )
    assert any(f.startswith("images/") for f in _app_files())
    r = TestClient(app).post(f"/api/jobs/{job_id}/cancel", headers=child["headers"])
    assert r.status_code == 200, r.text
    thread.join(20)
    assert out["state"] == job_queue.CANCELLED
    assert _app_files() == []


def test_a_review_stopped_after_the_claude_app_answered_says_material_had_gone(
    child, monkeypatch
):
    """M2: a step that asked the Claude app, then stuck: the sentence never says "nothing was sent"."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "aim_step_minutes_name", 0.1)
    root = host_model.queue_dir()
    host_model.touch_alive(root)
    run_id, job_id = _start(child)
    thread, out = _in_thread(
        job_id,
        functools.partial(aim_child_fakes.app_lane, run_id, "answered_then_stuck"),
    )

    def answer() -> bool:
        req = host_model.next_request(root)
        return bool(req) and host_model.submit_answer(
            root, req["id"], "an invented answer", "invented-app"
        )

    _wait_for(answer, "the app was never asked")
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.POISONED
    words = _ends(run_id, job_id)["aim"]["stop_reason"]
    assert words.startswith(
        "Naming the paper took longer than 0.1 minutes and was stopped; "
    )
    assert "had already gone to Claude" in words and "nothing was sent" not in words
    assert _app_files() == []


def test_a_request_found_waiting_after_the_child_died_counts_as_sent(
    child, monkeypatch
):
    """M2 (b): a request the worker was never told of (written in the child's last moment) is removed AND counted as sent."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    host_model.touch_alive(host_model.queue_dir())
    run_id, job_id = _start(child)
    thread, out = _in_thread(
        job_id, functools.partial(aim_child_fakes.app_lane, run_id, "silent_then_dies")
    )
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.POISONED
    words = _ends(run_id, job_id)["aim"]["stop_reason"]
    assert (
        words.startswith("The review's own process ended unexpectedly")
        and "had already gone to Claude" in words
    )
    assert _app_files() == []


def test_a_blocked_paper_is_still_refused_inside_the_child(child, monkeypatch):
    """S4: the send gate runs in the child: a paper blocked after the start is refused there, nothing is sent."""
    run_id, job_id = _start(child)
    sha = (
        db.connect()
        .execute("SELECT sha256 FROM documents WHERE id = ?", (PAPER,))
        .fetchone()[0]
    )
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [sha]}), encoding="utf-8"
    )
    thread, _out = _in_thread(job_id, aim_child_fakes.normal)
    thread.join(START_SECONDS)
    end = _ends(run_id, job_id)
    assert end["aim"]["status"] == "stopped", end
    assert (
        "stop not_approved" in end["aim"]["stop_reason"].lower()
        or "not_approved" in end["aim"]["stop_reason"]
    ), end
    assert end["lines"] == 0


def test_a_fault_in_the_child_is_said_by_its_class_not_as_a_vanished_process(child):
    """S3: a fault outside the run's own handling ends the run with its class name, recorded, never "ended unexpectedly"."""
    run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.broken)
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.POISONED
    words = _ends(run_id, job_id)["aim"]["stop_reason"]
    assert words.startswith(
        "The review stopped on an unexpected fault in its own process (RuntimeError)"
    ), words
    assert "invented fault" not in words  # the fault's own words are never shown


def test_the_child_ends_itself_when_the_servers_pipe_closes():
    """S5: the worker gone (its pipe closed), the child exits instead of going on writing on its own."""
    ctx = multiprocessing.get_context("spawn")
    up_r, up_w = ctx.Pipe(duplex=False)
    down_r, down_w = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=aim_review_child._child_main,
        args=(up_w, down_r, {}, "job-none", "w-none", aim_child_fakes.sleeper),
    )
    proc.start()
    up_w.close()
    down_r.close()
    time.sleep(3)
    assert proc.is_alive()
    down_w.close()
    proc.join(15)
    up_r.close()
    if proc.is_alive():
        proc.kill()
        pytest.fail("the child went on after the server's pipe closed")
    assert proc.exitcode == 3


def test_a_stop_reaches_a_helper_process_the_child_started(child):
    """S2: the child is a process group: a stop ends any reading pool it started, not only the child."""
    _run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.with_pool)
    pid_file = settings.data_dir / "helper.pid"
    _wait_for(pid_file.exists, "the helper was not started")
    time.sleep(0.5)
    helper = int(pid_file.read_text(encoding="utf-8"))
    r = TestClient(app).post(f"/api/jobs/{job_id}/cancel", headers=child["headers"])
    assert r.status_code == 200
    thread.join(20)
    assert out["state"] == job_queue.CANCELLED
    time.sleep(0.5)
    try:
        os.kill(helper, 0)
    except ProcessLookupError:
        return
    os.kill(helper, signal.SIGKILL)
    pytest.fail("the helper process outlived the stopped review")


def test_a_cancel_in_the_counts_step_keeps_the_stored_points(child):
    """S8: once the counts step has stored the points, a Cancel does not throw them away; the run says so."""
    run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.cancelled_while_counting)
    thread.join(START_SECONDS)
    end = _ends(run_id, job_id)
    assert out["state"] == job_queue.DONE, end
    assert end["lines"] > 0 and end["run"]["status"] == "completed"
    assert (
        json.loads(end["run"]["outcome_json"])["cancel_note"]
        == aim_review_child.CANCEL_AFTER_POINTS
    )


def test_a_database_fault_while_watching_still_ends_the_run(child, monkeypatch):
    """S1: the worker's own database faults while watching: the child is stopped and the run ends failed, never left running."""
    monkeypatch.setattr(aim_review_child, "DB_FAULTS_IN_A_ROW", 3)
    run_id, job_id = _start(child)
    calls = {"n": 0}
    real = aim_review_child._job_row

    def flaky(conn, job_id_):
        calls["n"] += 1
        if 3 <= calls["n"] <= 5:
            raise aim_review_child.sqlite3.OperationalError(
                "invented: database is locked"
            )
        return real(conn, job_id_)

    monkeypatch.setattr(aim_review_child, "_job_row", flaky)
    thread, out = _in_thread(job_id, aim_child_fakes.stuck)
    thread.join(START_SECONDS)
    assert out["state"] == job_queue.POISONED
    end = _ends(run_id, job_id)
    assert (
        end["job"]["state"] == job_queue.POISONED and end["run"]["status"] == "failed"
    )
    assert end["aim"]["stop_reason"].startswith(
        "The review was stopped because the server could not keep watching it"
    )
    assert not _own_children()


def test_one_busy_tick_of_the_database_does_not_stop_a_review(child, monkeypatch):
    """S1: a single database fault while watching is looked at again on the next tick; the review finishes."""
    run_id, job_id = _start(child)
    calls = {"n": 0}
    real = aim_review_child._job_row

    def once(conn, job_id_):
        calls["n"] += 1
        if calls["n"] == 2:
            raise aim_review_child.sqlite3.OperationalError(
                "invented: database is locked"
            )
        return real(conn, job_id_)

    monkeypatch.setattr(aim_review_child, "_job_row", once)
    monkeypatch.setenv("GATE_HOLD_SECONDS", "1")
    thread, out = _in_thread(
        job_id, aim_child_fakes.gated
    )  # a second of work, so the watch ticks a few times
    thread.join(START_SECONDS)
    assert calls["n"] > 2
    assert out["state"] == job_queue.DONE, _ends(run_id, job_id)


def test_the_question_step_is_timed_on_its_own_limit_and_its_time_marks_only_its_rows(
    child, monkeypatch
):
    """The job row shows "answer the questions" (at the judging's place on the bar); the child times it on its own limit, not on
    what is left of the judging's; its own deadline (half its limit) marks only its rows, and the run keeps every other line."""
    from app.aim_review import question_set

    monkeypatch.setattr(settings, "aim_question_set_answers_enabled", True)
    monkeypatch.setattr(settings, "aim_review_child_process_enabled", False)
    run0, job0 = _start(
        child
    )  # the same paper reviewed as an ordinary paper: the other lines to keep
    thread, out = _in_thread(job0, aim_child_fakes.normal)
    thread.join(START_SECONDS * 2)
    assert out.get("state") == job_queue.DONE, _ends(run0, job0)
    base = sorted(r[1:] for r in _lines(run0))
    monkeypatch.setattr(settings, "aim_review_child_process_enabled", True)
    monkeypatch.setattr(
        settings, "aim_step_minutes_judge", 0.15
    )  # 9 s: what is left of it would stop the run
    monkeypatch.setattr(
        settings, "aim_step_minutes_questions", 0.4
    )  # 24 s; the step stops itself at 12 s
    monkeypatch.setenv("QUESTION_LIST_SECONDS", "14")
    run_id, job_id = _start(child)
    thread, out = _in_thread(job_id, aim_child_fakes.slow_questions)
    _wait_label(job_id, question_set.LABEL_STEP)
    row = (
        db.connect()
        .execute(
            "SELECT progress_done, progress_total FROM jobs WHERE id = ?", (job_id,)
        )
        .fetchone()
    )
    assert (row["progress_done"], row["progress_total"]) == (
        aim_review_jobs.STEPS.index("judge"),
        len(aim_review_jobs.STEPS),
    )
    thread.join(START_SECONDS * 2)
    end = _ends(run_id, job_id)
    assert out.get("state") == job_queue.DONE, end
    assert end["run"]["status"] == "completed" and end["aim"]["status"] == "done"
    rows = _lines(run_id)
    cols = [c for c in aim_review_store.LINE_COLUMNS if c != "run_id"]
    comment = cols.index("comment")
    asked = [r for r in rows if question_set.NOTE in " ".join(str(x) for x in r)]
    assert (
        len(asked) == 1
        and question_set.TIME_LIMIT.format(minutes=12 / 60) in asked[0][comment]
    )
    assert sorted(r[1:] for r in rows if r not in asked) == base

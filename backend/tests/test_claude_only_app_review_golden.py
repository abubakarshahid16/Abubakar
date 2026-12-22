"""CLAUDE REVIEWS UNCHANGED (review B of #2298): a whole general review through the connected Claude app (the MCP lane), for two
invented papers, with the SAME recorded app-style answers (a sentence, the fenced JSON answer, a closing line), gives the same points
and the same CRS rows as before Claude-only reasoning.

The golden file was written by this test at origin/main (`RECORD_APP_REVIEW_GOLDEN=1`, the test copied into an export of main) and
is compared here at the branch head with Claude-only reasoning ON (the production default). Run ids, document ids, times and the
host model's name are replaced by fixed marks before the comparison; nothing else is. Invented values only."""

from __future__ import annotations

import io
import json
import os
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import aim_review_jobs, job_queue
from app.aim_review import engine as method_engine
from app.aim_review import host_model
from app.config import settings
from app.main import app
from tests.test_aim_dry_run import PAPERS, _library
from tests.test_p3_review_jobs import _user, temp_storage  # noqa: F401 - fixture

GOLDEN = Path(__file__).parent / "fixtures" / "claude_only_app_review_golden.json"
KINDS = ("datasheet", "procedure")
_VOLATILE = re.compile(
    r"\b(?:run_[0-9a-f]+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{24,}"
    r"|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)\b"
)
_DROP_KEYS = {"id", "run_id", "review_run_id", "created_at", "updated_at", "at", "seconds", "since", "model", "host_model",
              "started_at", "finished_at", "point_id", "comment_id", "job_id"}  # fmt: skip


def _scrub(value):
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in sorted(value.items()) if k not in _DROP_KEYS}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        return _VOLATILE.sub("<x>", value)
    if isinstance(value, float):
        return round(value, 6)
    return value


def _sheet_rows(blob: bytes) -> dict[str, list[list]]:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    out = {}
    for sheet in book.worksheets:
        rows = [
            [_scrub(str(c)) if c is not None else None for c in row]
            for row in sheet.iter_rows(values_only=True)
        ]
        out[sheet.title] = rows
    return out


def _mask_seconds(rows: list[list]) -> list[list]:
    """The "How it was reviewed" sheet's wall-clock seconds, marked by PLACE (never compared): the cell beside the run's "Seconds"
    label and the step table's "Seconds" column. A run of a whole number of seconds is written as "4", not "4.0", so a mask by
    number shape missed it whenever the run took a round time (the reviewer's 3/3 failures). Every other cell is compared."""
    col = None
    out = []
    for row in rows:
        row = list(row)
        if row and row[0] == "Seconds" and len(row) > 1 and row[1] is not None:
            row[1] = "<s>"
        elif row and row[0] == "Step" and "Seconds" in row:
            col = row.index("Seconds")
        elif col is not None and not (row and row[0]):
            col = None  # the step table ends at its first empty row
        elif (
            col is not None
            and len(row) > col
            and row[col] is not None
            and row[1] != "code"
        ):
            row[col] = (
                "<s>"  # a step the app answered: its time (a code step's 0 stays compared)
            )
        out.append(row)
    return out


@pytest.fixture
def world(temp_storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_timeout_seconds", 20)
    # Claude-only reasoning ON (the production default) where the setting exists; origin/main has no such setting
    from app import claude_only

    if hasattr(claude_only, "_LOCAL_FOR_TESTS"):  # the test seam (the switch itself is retired)
        monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    elif "local_reasoning_enabled" in type(settings).model_fields:
        monkeypatch.setattr(settings, "local_reasoning_enabled", False)
    ids = _library()
    return {"headers": _user("adm", ids, admin=True)}


def _review(world, kind: str) -> dict:
    paper, _ = PAPERS[kind]
    client = TestClient(app)
    plan = client.get("/api/reviews/plan", params={"submittal_document_id": paper, "engine": "claude"},
                      headers=world["headers"]).json()  # fmt: skip
    shown = [d["id"] for d in plan["documents"]["leaving"]]
    started = client.post("/api/reviews/start", headers=world["headers"],
                          json={"submittal_document_id": paper, "engine": "claude", "shown_document_ids": shown})  # fmt: skip
    assert started.status_code == 200, started.text
    fake = method_engine.FakeModel(kind=kind, subject_key=f"golden_{kind}")
    root, stop = host_model.queue_dir(), threading.Event()

    def loop():  # the connected app: every answer written the way the app writes, words around the JSON
        while not stop.is_set():
            req = host_model.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            body = json.dumps(
                fake.fake_answer(req["step"], req["material"], req["question"])
            )
            text = (
                f"Here is my answer for this step.\n```json\n{body}\n```\nThat is all."
            )
            host_model.submit_answer(root, req["id"], text, "invented-host-model")

    threading.Thread(target=loop, daemon=True).start()
    time.sleep(0.1)
    worker = job_queue.worker_id()
    job_id = aim_review_jobs.claim_next(worker)
    try:
        assert aim_review_jobs.run(job_id, worker) == job_queue.DONE
    finally:
        stop.set()
    page = client.get(
        f"/api/reviews/papers/{paper}/general", headers=world["headers"]
    ).json()
    sheet = client.get(
        f"/api/reviews/papers/{paper}/general/sheet", headers=world["headers"]
    )
    assert sheet.status_code == 200, sheet.text
    return {"status": page.get("status"), "counts": _scrub(page.get("counts")), "points": _scrub(page.get("points")),
            "sheet": _sheet_rows(sheet.content)}  # fmt: skip


@pytest.mark.parametrize("kind", KINDS)
def test_a_review_through_the_app_is_unchanged_with_the_same_recorded_answers(
    world, kind
):
    got = _review(world, kind)
    assert got["status"] != "stopped" and got["points"], got["status"]
    if os.environ.get("RECORD_APP_REVIEW_GOLDEN") == "1":
        # the wall-clock seconds are stored masked: a re-record never changes the pin by timing alone
        got["sheet"]["How it was reviewed"] = _mask_seconds(
            got["sheet"]["How it was reviewed"]
        )
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        stored = (
            json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        )
        stored[kind] = got
        GOLDEN.write_text(
            json.dumps(stored, indent=1, sort_keys=True), encoding="utf-8"
        )
        return
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))[kind]
    assert got["counts"] == want["counts"]
    assert got["points"] == want["points"]
    for sheets in (got["sheet"], want["sheet"]):
        sheets["How it was reviewed"] = _mask_seconds(sheets["How it was reviewed"])
    assert got["sheet"] == want["sheet"]

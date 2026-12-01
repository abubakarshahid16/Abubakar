"""A technical query's attachment pictures, read once by the connected Claude app in the query's background preparation (owner, 1
Dec 2026, package 007, purpose 2): only this query's own attachments, never a blocked one, recorded in the consent record before
anything goes, through the app only (never the API), skipped while a review waits, stopped work says it will be read later.
Invented values; a thread plays the app; no network."""

from __future__ import annotations

import io
import json
import threading
import time

import pytest

from app import claude_app_lane, claude_host, db, technical_query_pictures
from app import document_parts as DP
from app import technical_query_claude as C
from app.aim_review import host_queue, parts
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_wp007_tq_material import REGISTER_NAME, _attach, app_lane  # noqa: F401 - app_lane: the fixture

ALLOWED = frozenset({"d1"})


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (120, 80), "white").save(out, format="PNG")
    return out.getvalue()


def _app(lane, seen, answer):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(lane)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append({**req, "_images": host_queue.images_of(lane, req)})
            host_queue.submit_answer(
                lane, req["id"], json.dumps(answer), "invented-model"
            )

    threading.Thread(target=loop, daemon=True).start()
    return stop


def _fake_parts_read(conn, doc, paper, model, cancelled=None):
    """The review's reader, reduced to what this module relies on: one picture asked through `model.ask`, its answer stored."""
    if cancelled is not None and cancelled():
        with conn:
            DP.put(
                conn,
                doc,
                "picture",
                1,
                method=DP.CLAUDE_MCP,
                state=DP.REFUSED,
                reason="not read: the review was stopped",
                file_sha256=DP.file_sha(conn, doc),
            )
        return paper
    answer = model.ask(step="aim_part_reading", model="", system="Read it.", cached=None, prompt="This is picture 1.",
                       carries={doc}, max_tokens=500, images=(_png(),))  # fmt: skip
    with conn:
        DP.put(
            conn,
            doc,
            "picture",
            1,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            text=answer["reading"],
            model="m",
            file_sha256=DP.file_sha(conn, doc),
        )
    return paper


def test_the_app_reads_this_querys_own_attachment_picture_after_the_consent_record(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(parts, "read", _fake_parts_read)
    seen = []
    stop = _app(
        app_lane,
        seen,
        {
            "kind": "drawing",
            "reading": "Invented title block: sheet 9.",
            "not_understood": "",
        },
    )
    try:
        counts = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    finally:
        stop.set()
    assert counts == {"picture read": 1}
    assert (
        len(seen) == 1
        and len(seen[0]["_images"]) == 1
        and seen[0]["lane"] == host_queue.TASK_LANE
    )
    with db.connect() as conn:
        assert [e["document_ids"] for e in C.entries(conn, item["id"])] == [["att1"]]
        assert DP.of(conn, "att1")[0]["text"] == "Invented title block: sheet 9."


def test_a_blocked_attachment_is_never_read_and_nothing_is_asked_without_the_app(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-reg", filename=REGISTER_NAME, sha="99" * 32)
    asked = []
    monkeypatch.setattr(parts, "read", lambda *a, **k: asked.append(a))
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1") == {
        "skipped": "no attachment to read"
    }
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
    assert (
        "skipped" in technical_query_pictures.read(item["id"], ALLOWED, "u1")
        and asked == []
    )


def test_nothing_is_asked_while_a_review_step_waits_and_stopped_work_says_it_will_be_read_later(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(parts, "read", _fake_parts_read)
    host_queue._write_atomic(
        app_lane / "requests" / "0001-review.json",
        {"id": "0001-review", "run_id": "run-x"},
    )
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1") == {
        "skipped": "a review step is waiting for the Claude app"
    }
    (app_lane / "requests" / "0001-review.json").unlink()
    technical_query_pictures.read(
        item["id"], ALLOWED, "u1", stop=lambda: True
    )  # Stop before the first picture
    with db.connect() as conn:
        row = DP.of(conn, "att1")[0]
    assert (
        row["state"] == DP.REFUSED
        and row["reason"] == technical_query_pictures.WHY_LATER
    )


def test_the_picture_request_never_passes_the_gate_outside_the_app(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    from app import claude_approved

    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    with (
        claude_approved.carrying(["att1"]),
        claude_approved.technical_query_lane({"att1"}, own_attachments={"att1"}),
    ):
        assert (
            claude_approved.refusal() is not None
        )  # an unfiled attachment outside an app request: held
        with claude_app_lane.app_request():
            assert claude_approved.refusal() is None


def test_the_background_preparation_reads_the_pictures_after_the_local_draft(
    monkeypatch,
):
    from app import technical_query_auto, technical_query_jobs, technical_queries

    order = []
    monkeypatch.setattr(
        technical_queries, "prepare_evidence", lambda *a, **k: order.append("evidence")
    )
    monkeypatch.setattr(
        technical_query_auto, "write_draft", lambda *a, **k: order.append("draft")
    )
    monkeypatch.setattr(
        technical_query_pictures, "read", lambda *a, **k: order.append("pictures") or {}
    )
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    job = technical_query_jobs.enqueue(
        item["id"], frozenset({"d1"}), "u1", False, False, start_thread=False
    )
    technical_query_jobs.run_job(job, wait_for_review=False)
    assert order == ["evidence", "draft", "pictures"]


def test_a_real_word_attachments_picture_goes_through_the_reviews_own_reader_to_the_app(
    app_lane, monkeypatch, tmp_path
):
    """No stand-in for the reader: `aim_review.parts.read` on a Word file holding one picture, answered by the app thread."""
    from app.aim_review import unread
    from tests import docx_builder as B
    from tests.test_wp005_unread_parts import FIRST, IMAGE
    from tests.test_wp006_part_reading import _file

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1", filename="invented-attachment.docx")
    path = _file(tmp_path, B.para(FIRST, raw=IMAGE))
    monkeypatch.setattr(
        unread, "_ref", lambda conn, pid: {"word": True, "path": path, "pages": 1}
    )
    seen = []
    stop = _app(
        app_lane,
        seen,
        {
            "kind": "table",
            "reading": "Level | Meaning\n1 | invented low",
            "not_understood": "",
        },
    )
    try:
        counts = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    finally:
        stop.set()
    assert (
        counts.get("picture read") == 1
        and len(seen) == 1
        and seen[0]["_images"][0][:4] == b"\x89PNG"
    )
    with db.connect() as conn:
        row = next(r for r in DP.of(conn, "att1") if r["kind"] == "picture")
        from app import technical_query_material

        text, ids = technical_query_material.material(conn, item["id"], ALLOWED)
    assert row["method"] == DP.CLAUDE_MCP and "invented low" in row["text"]
    assert (
        ids == frozenset({"att1"})
        and "read from its picture by Claude (through MCP)" in text
        and "invented low" in text
    )

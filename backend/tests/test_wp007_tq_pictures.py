"""A technical query's attachment pictures, read once by the connected Claude app in the query's background preparation (owner, 1
Dec 2026, package 007, purpose 2): only this query's own attachments, never a blocked one, recorded in the consent record before
anything goes, through the app only (never the API), skipped while a review waits, stopped work says it will be read later.
Invented values; a thread plays the app; no network."""

from __future__ import annotations

import io
import json
import threading
import time

from app import claude_app_lane, db, technical_query_pictures
from app import document_parts as DP
from app import technical_query_claude as C
from app.aim_review import host_queue, parts
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_wp007_tq_material import (  # noqa: F401 - app_lane: the fixture
    REGISTER_NAME,
    _attach,
    app_lane,
)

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


def _fake_parts_read(conn, doc, paper, model, cancelled=None, skip=()):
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
    from tests.test_wp007_tq_material import _mark

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-marked", filename="invented-marked.pdf", sha="99" * 32)
    _mark(
        "invented-marked"
    )  # a file the owner marks (the register's own block is lifted for the app, #1584 1 Dec 2026)
    asked = []
    monkeypatch.setattr(parts, "read", lambda *a, **k: asked.append(a))
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1") == {
        "blocked attachments": 1,
        "skipped": "no attachment to read",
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
        "skipped": "a review is using the Claude app"
    }
    (app_lane / "requests" / "0001-review.json").unlink()
    calls = iter([False, True])  # Stop pressed once the pass has begun
    technical_query_pictures.read(
        item["id"], ALLOWED, "u1", stop=lambda: next(calls, True)
    )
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
    from app import technical_queries, technical_query_auto, technical_query_jobs

    order = []
    monkeypatch.setattr(
        technical_queries, "prepare_evidence", lambda *a, **k: order.append("evidence")
    )
    monkeypatch.setattr(
        technical_query_auto, "write_draft", lambda *a, **k: order.append("draft")
    )
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    job = technical_query_jobs.enqueue(
        item["id"], frozenset({"d1"}), "u1", False, False, start_thread=False
    )

    def queued(
        *a, **k
    ):  # the job is already done when the pictures are queued: the query is ready meanwhile
        with db.connect() as conn:
            order.append(
                (
                    "pictures queued",
                    technical_query_jobs.latest(conn, item["id"])["state"],
                )
            )
        return True

    monkeypatch.setattr(technical_query_pictures, "enqueue", queued)
    technical_query_jobs.run_job(job, wait_for_review=False)
    assert order == ["evidence", "draft", ("pictures queued", "done")]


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


def _unanswered_host(lane):
    """An app that is connected but never answers: every request waits for its (short) timeout."""
    host_queue.touch_alive(lane)


def test_the_first_unanswered_request_ends_the_pass_pauses_reading_and_is_tried_later(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1", filename="invented-a.docx")
    _attach(item["id"], "att2", filename="invented-b.docx", sha="cd" * 32)
    monkeypatch.setattr(settings, "claude_host_task_timeout_seconds", 1)
    monkeypatch.setattr(technical_query_pictures, "_paused_until", 0.0)
    asked = []

    def reader(conn, doc, paper, model, cancelled=None, skip=()):
        asked.append(doc)
        try:
            model.ask(
                step="s",
                model="",
                system="Read it.",
                cached=None,
                prompt="p",
                carries={doc},
                max_tokens=50,
                images=(_png(),),
            )
        except Exception as exc:  # the review's reader stores the stop the same way
            with conn:
                DP.put(
                    conn,
                    doc,
                    "picture",
                    1,
                    method=DP.CLAUDE_MCP,
                    state=DP.REFUSED,
                    file_sha256=DP.file_sha(conn, doc),
                    reason=f"not read: the picture reader stopped ({type(exc).__name__})",
                )
        return paper

    monkeypatch.setattr(parts, "read", reader)
    counts = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    assert (
        asked == ["att1"] and counts["paused"] == "the Claude app did not answer"
    )  # the second attachment never waited
    with db.connect() as conn:
        assert DP.of(conn, "att1")[0]["reason"] == technical_query_pictures.WHY_LATER
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1")[
        "skipped"
    ].startswith("paused")


def test_an_answer_that_is_not_a_reading_is_never_stored_as_nothing_to_read(
    app_lane, monkeypatch, tmp_path
):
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
    stop = _app(app_lane, seen, ["not", "a", "reading"])
    try:
        technical_query_pictures.read(item["id"], ALLOWED, "u1")
    finally:
        stop.set()
    with db.connect() as conn:
        row = next(r for r in DP.of(conn, "att1") if r["kind"] == "picture")
    assert (
        row["state"] == DP.REFUSED
        and row["reason"] == technical_query_pictures.WHY_LATER
    )  # tried again later


def test_the_way_back_switch_and_the_background_line(app_lane, monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    monkeypatch.setattr(settings, "technical_query_pictures_enabled", False)
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1") == {
        "skipped": "reading a query's attachment pictures is switched off"
    }
    assert technical_query_pictures.enqueue(item["id"], ALLOWED, "u1") is False
    monkeypatch.setattr(settings, "technical_query_pictures_enabled", True)
    done = threading.Event()
    calls = []

    def fake_read(query_id, allowed, user_id, stop=None):
        calls.append(query_id)
        if len(calls) == 1:
            raise RuntimeError("a break on the first pass")
        done.set()
        return {}

    monkeypatch.setattr(technical_query_pictures, "read", fake_read)
    assert technical_query_pictures.enqueue("q-one", ALLOWED, "u1") is True
    time.sleep(0.2)
    technical_query_pictures.enqueue("q-two", ALLOWED, "u1")
    assert done.wait(5) and calls == ["q-one", "q-two"]  # the line survived the break


def test_a_review_between_its_steps_also_keeps_the_app_for_itself(
    app_lane, monkeypatch
):
    from app import technical_query_jobs

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(technical_query_jobs, "_review_running", lambda: True)
    asked = []
    monkeypatch.setattr(parts, "read", lambda *a, **k: asked.append(a))
    assert technical_query_pictures.read(item["id"], ALLOWED, "u1") == {
        "skipped": "a review is using the Claude app"
    }
    assert asked == []

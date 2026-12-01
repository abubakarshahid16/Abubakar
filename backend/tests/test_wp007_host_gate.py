"""The REAL send gate in front of the connected Claude app (package 007): no stub of `claude_spend._refuse_unapproved` here. The
register (by name), a Local only run, a caller that declared nothing and an unfiled technical-query attachment are each refused
before any request file is written; an allowed request records the ids and file hashes it carries, before it is handed over.
Invented documents; a thread plays the app; no network."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from app import (
    claude_approved,
    claude_host,
    claude_spend,
    db,
    review_engine,
    submittal_review,
)
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.config import settings

NOW = "2026-12-01T00:00:00Z"
#: the blocked register's file NAME only (built from parts, as test_1584 does); no test reads that file
REGISTER_NAME = "Engineering_Deliverable" + "s.pdf"


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "gate.sqlite")
    monkeypatch.setattr(settings, "claude_spend_log", tmp_path / "spend.jsonl")
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    with db.connect() as conn:
        for doc, sha, name in (("doc_a", "aa" * 32, "invented-a.pdf"), ("doc_reg", "cc" * 32, REGISTER_NAME),
                               ("doc_att", "dd" * 32, "invented-attachment.docx")):  # fmt: skip
            conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) "
                         "VALUES (?,?,?,1,?,'ready',1,?)", (doc, name, sha, name, NOW))  # fmt: skip
        conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) "
                     "VALUES ('doc_marked','invented-marked.pdf',?,1,'x','ready',1,?)", ("ee" * 32, NOW))  # fmt: skip
        conn.execute("CREATE TABLE IF NOT EXISTS query_attachments (document_id TEXT)")
        conn.execute("INSERT INTO query_attachments (document_id) VALUES ('doc_att')")
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": ["invented-marked"], "blocked_sha256": []})
    )
    host_queue.touch_alive(tmp_path / "mcp_host")
    yield tmp_path / "mcp_host"
    db.reset_connection()


def _packet():
    return rp.Packet(
        prompt="Invented passage [S1].",
        system="Answer.",
        num_ctx=4096,
        num_predict=200,
        step="chat",
    )


def _nothing_written(lane: Path) -> bool:
    return (
        not list((lane / "requests").glob("*"))
        if (lane / "requests").exists()
        else True
    )


def _usage(tmp: Path) -> list[dict]:
    path = tmp / "logs" / "mcp-usage.jsonl"
    return (
        [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    )


@pytest.mark.parametrize(
    "declare",
    [
        lambda: claude_approved.per_request_consent(
            ["doc_marked"]
        ),  # a file the owner marked in the block file, even when the reader chose it
        lambda: claude_approved.per_request_consent(
            ["doc_att"]
        ),  # an attachment nobody filed into the library
        lambda: claude_approved.carrying(["doc_a", "doc_marked"]),
    ],
    ids=["owner-marked", "unfiled-attachment", "owner-marked-among-others"],
)
def test_a_blocked_or_unfiled_document_is_refused_before_anything_is_written(
    world, declare
):
    with declare(), pytest.raises(claude_spend.DocumentNotApproved):
        claude_host.HostProvider(claude_host.CHAT, root=world, timeout=2).reason(
            _packet()
        )
    assert _nothing_written(world) and not [
        u for u in _usage(world.parent) if u.get("code") == "sent"
    ]


def test_a_caller_that_declared_nothing_is_refused(world):
    with pytest.raises(claude_spend.DocumentNotApproved) as caught:
        claude_host.HostProvider(claude_host.CHAT, root=world, timeout=2).reason(
            _packet()
        )
    assert caught.value.code == claude_approved.UNDECLARED and _nothing_written(world)


def test_a_local_only_run_sends_nothing_even_with_consent(world):
    with (
        review_engine.barring(),
        claude_approved.per_request_consent(["doc_a"]),
        pytest.raises(claude_spend.DocumentNotApproved),
    ):
        claude_host.HostProvider(claude_host.CHAT, root=world, timeout=2).reason(
            _packet()
        )
    assert _nothing_written(world)


def test_an_allowed_request_records_the_ids_and_hashes_it_carries_before_it_is_handed_over(
    world,
):
    stop = threading.Event()

    def app():
        while not stop.is_set():
            req = host_queue.next_request(world)
            if req is None:
                time.sleep(0.02)
                continue
            assert [u["code"] for u in _usage(world.parent)] == [
                "sent"
            ]  # the record exists before the app reads the material
            host_queue.submit_answer(
                world,
                req["id"],
                json.dumps({"text": "Invented answer [S1]."}),
                "invented-model",
            )

    threading.Thread(target=app, daemon=True).start()
    try:
        with claude_approved.per_request_consent(["doc_a"]):
            out = claude_host.HostProvider(
                claude_host.CHAT, root=world, timeout=5
            ).reason(_packet())
    finally:
        stop.set()
    assert out.text == "Invented answer [S1]." and out.cost_usd == 0.0
    rows = _usage(world.parent)
    assert [r["code"] for r in rows[:1]] == ["sent"] and all(
        r["documents"] == {"doc_a": "aa" * 32} for r in rows
    )
    assert (
        "invented-a.pdf" not in (world.parent / "logs" / "mcp-usage.jsonl").read_text()
    )  # ids, never a file name


def test_the_register_goes_to_the_connected_app_but_never_to_the_claude_api(world):
    """Owner, #1584, 1 Dec 2026 21:45 PKT: the register block is lifted for Claude through MCP; the Claude API keeps it."""
    from app import claude_app_lane

    with claude_approved.per_request_consent(["doc_reg"]):
        assert (
            claude_approved.refusal() is not None
        )  # the API lane (no app request): blocked
        with claude_app_lane.app_request():
            assert claude_approved.refusal() is None
    from app.config import settings as s

    s_old = s.claude_app_register_allowed
    try:
        s.claude_app_register_allowed = False  # the way back
        with (
            claude_approved.per_request_consent(["doc_reg"]),
            claude_app_lane.app_request(),
        ):
            assert claude_approved.refusal() is not None
    finally:
        s.claude_app_register_allowed = s_old


def test_an_automatic_register_row_on_the_approved_list_is_lifted_for_the_app_but_an_owner_written_hash_is_not(
    world,
):
    """Reviewer on 1a2221fc: on live data the upload step wrote a 'blocked' row for the register (claude_auto_approve); the lift must
    cover that automatic row, and never a hash the owner wrote in the block file."""
    from app import claude_app_lane
    from app.claude_auto_approve import AUTO_BY

    claude_approved.list_path().write_text(json.dumps({"documents": [
        {"sha256": "cc" * 32, "status": "blocked", "blocked_by": f"{AUTO_BY}: file name on the block list", "label": "invented"}]}))  # fmt: skip
    with claude_approved.per_request_consent(["doc_reg"]):
        assert claude_approved.refusal() is not None  # the API lane: blocked
        with claude_app_lane.app_request():
            assert (
                claude_approved.refusal() is None
            )  # the app: the automatic row is lifted
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": [], "blocked_sha256": ["cc" * 32]})
    )
    with (
        claude_approved.per_request_consent(["doc_reg"]),
        claude_app_lane.app_request(),
    ):
        assert (
            claude_approved.refusal() is not None
        )  # the owner wrote its hash: blocked everywhere

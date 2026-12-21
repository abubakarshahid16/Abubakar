"""CLAUDE-ONLY REASONING: the steps moved to the connected Claude app in this change, run through the REAL send gate
(`claude_spend._refuse_unapproved` -> `claude_approved.refusal`, the owner's approved list enforced, the block file read), not a stub.
`test_claude_only_every_step.py` stubs the gate on purpose (it proves step names and readers); this file proves the gate: a
declared, approved rule book or paper goes to the app; a blocked one, an unapproved one or an undeclared request is refused before
the app is handed anything, and the step ends honestly (a rule clause stays unknown, it never raises).
Invented documents and values only; no network, no model."""

from __future__ import annotations

import json
import threading
import time
import types

import pytest

from app import (
    ai_engineering_check,
    claude_approved,
    claude_only,
    claude_spend,
    db,
    rule_equipment_scope,
    submittal_review,
    vision_reader,
)
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.aim_review import pictures as aim_pictures
from app.config import settings

NOW = "2026-12-16T00:00:00Z"
BOOK, BLOCKED, UNLISTED = "inv_book", "inv_blocked", "inv_unlisted"
SHA = {BOOK: "a1" * 32, BLOCKED: "b2" * 32, UNLISTED: "c3" * 32}
VOCAB = types.SimpleNamespace(kind={"invented pump": "equipment"})
CLAUSE = "The invented pump shall run at 9.9 bar."


def _answer(req: dict) -> str:
    if req.get("step") == rule_equipment_scope.APP_STEP:
        body = json.dumps(
            {"types": ["invented pump"], "quote": "invented pump shall run"}
        )
    else:
        body = json.dumps({"kind": "other", "fields": []})
    return f"Here is my reading.\n```json\n{body}\n```\nThat is all."


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "gate.sqlite")
    monkeypatch.setattr(settings, "claude_spend_log", tmp_path / "spend.jsonl")
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked to reason")

    monkeypatch.setattr(rp.OllamaProvider, "reason", no_local)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    with db.connect() as conn:
        for doc, sha in SHA.items():
            conn.execute(
                "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
                " VALUES (?,?,?,1,?,'ready',1,?)",
                (doc, f"{doc}.pdf", sha, f"{doc}.pdf", NOW),
            )
    claude_approved.list_path().write_text(
        json.dumps({"documents": [
            {"sha256": SHA[d], "status": "approved", "label": "invented", "approved_by": "owner", "approved_on": "2026-12-16"}
            for d in (BOOK, BLOCKED)
        ]}),
        encoding="utf-8",
    )  # fmt: skip
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [SHA[BLOCKED]]}), encoding="utf-8"
    )
    root = tmp_path / "mcp_host"
    seen: list[dict] = []
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(
                root, req["id"], _answer(req), "invented-host-model"
            )

    host_queue.touch_alive(root)
    threading.Thread(target=loop, daemon=True).start()
    yield seen
    stop.set()
    db.reset_connection()


def _scope(book: str | None):
    req = {"requirement_text": CLAUSE}
    if book:
        req["standard_document_id"] = book
    return rule_equipment_scope.ask_local_model(req, vocab=VOCAB)


def test_a_rule_clause_of_an_approved_rule_book_goes_to_the_app_and_is_read(world):
    scope = _scope(BOOK)
    assert scope is not None and scope["types"] == ["invented pump"]
    assert [r["step"] for r in world] == [rule_equipment_scope.APP_STEP]


@pytest.mark.parametrize(
    "book", [BLOCKED, UNLISTED, None], ids=["blocked", "not approved", "undeclared"]
)
def test_a_rule_clause_the_gate_refuses_stays_unknown_and_never_reaches_the_app(
    world, book
):
    assert (
        _scope(book) is None
    )  # never raises: the re-extract script goes on with the clause unknown
    assert world == []
    refused = [e for e in claude_spend.entries() if e.get("refused")]
    if book is None:  # no book id: not asked at all, so the gate has nothing to refuse
        assert refused == []
    else:  # the gate refused it, in the ledger at USD 0, under the step's own name
        assert refused and refused[-1]["step"] == rule_equipment_scope.APP_STEP


def test_with_the_list_not_enforced_a_blocked_book_is_still_refused(world, monkeypatch):
    # the reviewer's second case: the list off must not mean "carried=None, no block-list check"
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    assert _scope(BLOCKED) is None
    assert _scope(None) is None
    assert world == []


def test_the_reextract_script_path_does_not_crash_on_a_refused_book(world):
    # the script calls ask_local_model per clause; a refusal is an unknown clause, the next clause still runs
    assert _scope(UNLISTED) is None
    assert _scope(BOOK)["types"] == ["invented pump"]


def _vision_packet():
    image = rp.PageImage(
        media_type="image/png", data="aW52ZW50ZWQ=", width=10, height=10
    )
    return vision_reader.packet_for(image, 1)


def _providers():
    return {
        "page picture reader": vision_reader.provider()[0],
        "review page pictures": aim_pictures._provider()[0],
        "datasheet opinion": claude_only.app_provider(ai_engineering_check.STEP),
    }


@pytest.mark.parametrize(
    "which", ["page picture reader", "review page pictures", "datasheet opinion"]
)
def test_every_other_moved_step_passes_the_real_gate_only_for_a_declared_approved_paper(
    world, which
):
    provider = _providers()[which]
    assert provider is not None
    packet = _vision_packet()
    if which == "datasheet opinion":
        packet = rp.Packet(
            prompt="Invented datasheet.",
            num_ctx=1,
            num_predict=10,
            step=ai_engineering_check.STEP,
        )
    for refused in ([BLOCKED], [UNLISTED], None):
        if refused is None:
            with pytest.raises(claude_spend.DocumentNotApproved):
                provider.reason(packet)
        else:
            with (
                claude_approved.carrying(refused),
                pytest.raises(claude_spend.DocumentNotApproved),
            ):
                provider.reason(packet)
    assert world == []
    with claude_approved.carrying([BOOK]):
        assert provider.reason(packet).text
    assert len(world) == 1

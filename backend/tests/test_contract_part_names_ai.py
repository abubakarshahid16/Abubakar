"""The connected Claude app proposes a title for a part no code source could name (corrective action 4). Invented text only; a fake
app stands in for the connected one. No Claude API, no local model."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import claude_app_lane, claude_approved, claude_host, claude_spend, db
from app import contract_part_names as N
from app import contract_part_names_ai as AI
from app.config import settings
from app.db import connect

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield connect()
    db.reset_connection()


def _doc(c, doc, filename, text):
    with c:
        c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at)"
                  " VALUES (?,?,?,?,?,'ready',?)", (doc, filename, f"sha-{doc}", 1, f"/x/{doc}", NOW))
        c.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                  (doc, 1, text, len(text)))


class FakeApp:
    """Plays the connected app: records what the gate would see (the declared documents) and answers a title."""

    def __init__(self, title="Pressure Test Procedure"):
        self.title = title
        self.calls = []

    def reason(self, packet, cancel=None):
        self.calls.append({"carried": set(claude_approved.carried() or ()), "names": set(claude_app_lane._NAMES.get()), "chat": set(claude_app_lane._CHAT.get()),
                           "step": packet.step, "prompt": packet.prompt})
        return SimpleNamespace(text=json.dumps({"title": self.title}), finish_reason="stop")


def test_the_app_is_asked_with_the_parts_id_declared_to_the_gate(lib):
    _doc(lib, "n1", "Part 3 - merged pages 9-12.pdf", "some invented body text with no heading at all")
    app = FakeApp()
    got = AI.ask(lib, "n1", provider=app)
    assert got == {"title": "Pressure Test Procedure", "label": AI.LABEL, "pages": 1}
    assert app.calls[0]["carried"] == {"n1"} and app.calls[0]["names"] == {"n1"} and app.calls[0]["chat"] == set() and app.calls[0]["step"] == AI.STEP
    assert "page 1" in app.calls[0]["prompt"]


def test_the_real_gate_is_asked_for_the_part_before_anything_is_sent(lib, monkeypatch):
    _doc(lib, "n2", "Part 4 - merged pages 13-14.pdf", "invented text")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "contract_part_names_ai_enabled", True)
    seen = []

    def gate(steps, *, model, prompt_sha256, batch):
        seen.append((tuple(steps), claude_approved.carried(), claude_app_lane.in_app_request(), claude_app_lane.names_consented(),
                     claude_app_lane.chat_consented()))
        raise claude_spend.DocumentNotApproved("blocked", "the gate said no")

    monkeypatch.setattr(claude_spend, "_refuse_unapproved", gate)
    assert AI.on()
    assert AI.ask(lib, "n2") is None  # refused: no proposal, nothing sent
    # the consent is its own record ("document names, owner order"), not chat's
    assert seen == [((AI.STEP,), frozenset({"n2"}), True, frozenset({"n2"}), frozenset())]
    assert claude_app_lane.NAMES_CONSENT == "document names, owner order"


def test_switched_off_nothing_is_asked(lib):
    _doc(lib, "n3", "Part 5 - merged pages 15-16.pdf", "invented text")
    assert not AI.on()
    assert AI.ask(lib, "n3") is None
    assert N.ai_asker() is None


def test_a_bad_answer_gives_no_proposal(lib):
    _doc(lib, "n4", "Part 6 - merged pages 17-18.pdf", "invented text")
    for title in ("", "Option Description", "x " * 30, 7):
        assert AI.ask(lib, "n4", provider=FakeApp(title)) is None


def test_only_parts_no_code_source_named_are_asked_and_the_answer_is_never_auto_applied(lib):
    _doc(lib, "a1", "Part 1 - merged pages 1-3.pdf", "SCHEDULE B - SITE RULES\nbody")  # a code source names it
    _doc(lib, "a2", "Part 2 - merged pages 4-6.pdf", "invented text with no heading at all, only prose")
    _doc(lib, "a3", "Schedule D - Quality Plan Rev 2.pdf", "invented prose again")  # not weak: never asked
    asked = []

    def asker(conn, doc_id):
        asked.append(doc_id)
        return AI.ask(conn, doc_id, provider=FakeApp("Welding Procedure Summary"))

    rows = {r["id"]: r for r in N.propose(lib, ["a1", "a2", "a3"], ai=asker)}
    assert asked == ["a2"]
    assert rows["a1"]["status"] == N.WILL and not rows["a1"].get("ai")
    r = rows["a2"]
    assert r["status"] == N.FOR_REVIEW and r["ai"] is True and r["proposed"] == "Welding Procedure Summary"
    assert r["source"] == AI.LABEL
    assert rows["a3"]["proposed"] is None
    # a normal apply never names it; only an approved id does
    out = {r["id"]: r for r in N.apply(lib, ["a2"], ai=asker)}
    assert out["a2"]["status"] == N.FOR_REVIEW
    assert lib.execute("SELECT display_name FROM documents WHERE id='a2'").fetchone()[0] is None
    out = {r["id"]: r for r in N.apply(lib, ["a2"], approve_review=["a2"], ai=asker)}
    assert out["a2"]["status"] == "renamed"
    assert lib.execute("SELECT display_name FROM documents WHERE id='a2'").fetchone()[0] == "Welding Procedure Summary"


def test_a_host_that_is_not_connected_gives_no_proposal(lib, monkeypatch, tmp_path):
    _doc(lib, "n5", "Part 7 - merged pages 19-20.pdf", "invented text")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "contract_part_names_ai_enabled", True)
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: None)
    lines = []
    monkeypatch.setattr(claude_host, "_usage", lambda row: lines.append(row))
    assert AI.ask(lib, "n5", root=tmp_path / "no_app_here") is None
    # the audit line says what the request rests on: its own consent, never a chat request
    assert lines and lines[-1]["feature"] == "document_names" and lines[-1]["consent"] == "document names, owner order"

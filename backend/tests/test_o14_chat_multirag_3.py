"""Multi-RAG acceptance of release ce58353c, the three fixes (order 14, chat-multirag-3). Invented documents and values only.

Acceptance points, written before the code:
  M1 every answer the connected Claude app wrote names the model it reported: the provider keeps the name of its last named
     answer (the investigation stores `provider.model_tag`, which the provider never had: 17 of 20 answers said "model not
     recorded"); the MCP server records the name the app gave earlier in the session when one answer omits it, and asks for it;
  M2 an answer with no model recorded is worded by the lane that REALLY answered: the app's when it was the app, the API's only
     when the record says the API ran, and no lane at all when the record does not say (never the paid API by default);
  S1 a summary of twelve picked documents, one of which the app's notes never fit, is read document by document: eleven are
     summarised and shown, the twelfth is named as not processed with why, progress is said per document (MR23: 0 of 12);
  S2 a document longer than its share of the work is read in evenly spread parts (first and last kept), its unread pages listed;
  S3 a stop of the AI lane mid-way keeps what was read (the per-document notes, each checked against its page), never nothing;
  C1 a comparison of picked papers on Claude with the app connected goes to the investigation (the quick route is not asked),
     and the answer says which pages of each document were read; a picked paper with no page read is counted, never named.
"""

from __future__ import annotations

import importlib.util
import json
import re
import threading
import time
from pathlib import Path

import pytest

from app import (
    analysis,
    chat,
    chat_agentic,
    chat_model,
    chat_presentation,
    chat_stream,
    claude_host,
    claude_spend,
    db,
    synthesis,
)
from app import chat_documents_compare as cdc
from app.aim_review import host_queue
from app.config import settings

REPO = Path(__file__).resolve().parents[2]


def _server():
    spec = importlib.util.spec_from_file_location("mcp_review_server_mr3", REPO / "scripts" / "mcp_review_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "multirag.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def put_document(doc_id: str, text: list[str]) -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total)
               VALUES (?, ?, ?, 1, ?, '2026-12-16T00:00:00Z', 'ready', ?)""",
            (doc_id, f"{doc_id}.pdf", doc_id, f"{doc_id}.pdf", len(text)),
        )
        for i, passage in enumerate(text):
            conn.execute(
                """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 10, ?)""",
                (f"{doc_id}-{i}", doc_id, f"{doc_id}.pdf", i, i + 1, i + 1, passage, f"hash-{doc_id}-{i}"),
            )


def cite_all(prompt: str) -> str:
    return "Inspection is scheduled " + " ".join(re.findall(r"(\[S\d+\]) \(", prompt)) + "."


@pytest.fixture
def app_lane(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: None)
    root = tmp_path / "mcp_host"
    host_queue.touch_alive(root)
    return root


def fake_app(root, answer, stop, models=("invented-model-7",)):
    """A thread playing the connected Claude app: it answers every request with app-style text (a JSON object with "text")."""
    seen = []

    def loop():
        n = 0
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.01)
                continue
            seen.append(req)
            host_queue.submit_answer(root, req["id"], json.dumps({"text": answer(req)}), models[min(n, len(models) - 1)])
            n += 1

    threading.Thread(target=loop, daemon=True).start()
    return seen


# ------------------------------------------------------------------ M1, M2


def test_m1_the_provider_keeps_the_model_its_answers_named(app_lane):
    from app import reasoning_provider as rp

    stop = threading.Event()
    fake_app(app_lane, lambda req: "Invented reply.", stop, models=("invented-model-7", ""))
    provider = claude_host.HostProvider(claude_host.CHAT, root=app_lane, timeout=5)
    packet = rp.Packet(prompt="Invented question.", system="Answer.", num_ctx=4096, num_predict=100, step=chat_model.CHAT_STEP)
    try:
        assert provider.model_tag is None
        provider.reason(packet)
        assert provider.model_tag == f"{claude_host.MODEL_PREFIX} invented-model-7"
        provider.reason(packet)  # an answer that names no model never erases the name an earlier one gave
        assert provider.model_tag == f"{claude_host.MODEL_PREFIX} invented-model-7"
    finally:
        stop.set()
    shown = chat_presentation.engine({"provider": "claude", "model": provider.model_tag})
    assert shown["kind"] == chat_presentation.ENGINE_CLAUDE_APP
    assert shown["words"] == "Claude (invented-model-7) through the Claude app"


def test_m1_the_investigation_stores_the_providers_model():
    text = Path(chat_agentic.__file__).read_text(encoding="utf-8")
    assert 'getattr(provider, "model_tag", None)' in text  # read from the provider, which now carries it (M1 above)
    assert "model_tag: str | None = None" in Path(claude_host.__file__).read_text(encoding="utf-8")


def test_m1_the_server_records_the_session_model_when_an_answer_omits_it(tmp_path):
    import sqlite3

    conn = sqlite3.connect(tmp_path / "rag_intelligence.sqlite")
    conn.execute("CREATE TABLE jobs (review_run_id TEXT, document_id TEXT, stage TEXT, state TEXT)")
    conn.commit()
    conn.close()
    root = tmp_path / "mcp_host"
    mod = _server()
    for rid in ("0001", "0002", "0003"):
        host_queue._write_atomic(root / "requests" / f"{rid}.json", {"id": rid, "run_id": "", "lane": "task", "deadline": time.time() + 60,
                                 "step": "chat", "instructions": "i", "material": "", "question": "q", "answer_keys": ["text"]})  # fmt: skip
    server = mod.Server(tmp_path)
    server.review_submit_answer("0001", {"text": "invented"})  # nothing named yet: nothing invented
    assert json.loads((root / "answers" / "0001.json").read_text())["host_model"] == ""
    server.review_submit_answer("0002", {"text": "invented"}, "invented-model-7")
    server.review_submit_answer("0003", {"text": "invented"})
    assert json.loads((root / "answers" / "0003.json").read_text())["host_model"] == "invented-model-7"
    schema = {name: s for name, _d, s in mod.TOOLS}["review_submit_answer"]
    assert "model" in schema["required"]


def test_m2_no_model_recorded_is_worded_by_the_lane_that_ran():
    app = chat_presentation.engine({"provider": "claude", "lane": "claude_app", "answer_type": "insufficient_evidence"})
    assert app["kind"] == chat_presentation.ENGINE_CLAUDE_APP and "through the Claude app" in app["words"]
    api = chat_presentation.engine({"provider": "claude", "lane": "claude_api"})
    assert api["kind"] == chat_presentation.ENGINE_CLAUDE_API and "Claude API" in api["words"]
    unknown = chat_presentation.engine({"provider": "claude"})
    assert unknown["kind"] == chat_presentation.ENGINE_CLAUDE and "API" not in unknown["words"] and "app" not in unknown["words"]


# ------------------------------------------------------------------ S1 to S3


class FakeTurn:
    def __init__(self):
        self.cancel = threading.Event()
        self.events = []

    def emit(self, event, data):
        self.events.append((event, data))


def test_s1_twelve_picked_documents_on_the_app_are_read_one_by_one_and_a_failed_one_is_named(app_lane, monkeypatch):
    ids = frozenset(f"inv{n:02d}" for n in range(12))
    for doc in sorted(ids):
        word = "Zqbad" if doc == "inv07" else "Inspection"
        put_document(doc, [f"{word} is scheduled.", f"{word} is scheduled for the next visit."])
    stop = threading.Event()

    def answer(req):
        material = str(req.get("material") or "")
        if "Zqbad" in material:  # the app's notes on this paper never hold a source mark: nothing of it can be shown
            return "This paper covers several matters."
        return cite_all(material)

    seen = fake_app(app_lane, answer, stop)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: claude_host.HostProvider(claude_host.CHAT, root=app_lane,
                                                                                              timeout=5))  # fmt: skip
    turn = FakeTurn()
    monkeypatch.setattr(chat_stream, "current", lambda: turn)
    monkeypatch.setattr(chat_stream, "cancelled", lambda: False)
    try:
        result = analysis.collection_summary("Summarize these twelve documents in one page", ids, allowed_document_ids=ids,
                                             model="claude", explicit_document_selection=True)  # fmt: skip
    finally:
        stop.set()
    assert result["answer_type"] == "generated", result["reason"]
    coverage = result["summary_coverage"]
    assert coverage["requested"] == 12 and coverage["processed"] == 11 and coverage["complete"] is False
    states = {d["document_id"]: d["summary_state"] for d in coverage["documents"]}
    assert states["inv07"] == synthesis.NOT_PROCESSED and sum(s == synthesis.SUMMARISED for s in states.values()) == 11
    notice = " ".join(result["notices"])
    assert "Not processed: inv07.pdf (no note the AI wrote on it was supported by its pages)" in notice
    assert "11 of 12" in notice
    labels = [d["label"] for e, d in turn.events if e == "step"]
    assert "Summarizing document 1 of 12" in labels and "Summarizing document 12 of 12" in labels
    assert labels[-1] == "Writing the one-page overview"
    assert result["lane"] == "claude_app" and result["model"] == f"{claude_host.MODEL_PREFIX} invented-model-7"
    assert chat_presentation.engine(result)["words"] == "Claude (invented-model-7) through the Claude app"
    assert all(r["step"] == chat_model.CHAT_STEP for r in seen)  # its own step name on every request


def test_s2_a_long_document_is_read_in_spread_parts_and_its_unread_pages_are_listed(monkeypatch):
    put_document("long", [f"Inspection is scheduled for item {n}." for n in range(40)])
    put_document("short", ["Inspection is scheduled.", "Inspection is scheduled for the next visit."])
    monkeypatch.setattr(synthesis, "COLLECTION_MAX_CALLS", 12)
    ids = frozenset({"long", "short"})

    def reader(system, prompt):
        return synthesis.Generation(cite_all(prompt), truncated=False)

    result = analysis.collection_summary("Summarize these two documents", ids, allowed_document_ids=ids, generate=reader)
    assert result["answer_type"] == "generated", result["reason"]
    docs = {d["document_id"]: d for d in result["summary_coverage"]["documents"]}
    assert docs["long"]["summary_state"] == synthesis.PARTLY and docs["short"]["summary_state"] == synthesis.SUMMARISED
    unread = docs["long"]["pages_not_summarised"]
    assert unread and 1 not in unread and 40 not in unread  # read from its first to its last part
    assert "Read in part" in " ".join(result["notices"]) and "long.pdf: pages" in " ".join(result["notices"])
    assert result["summary_coverage"]["processed"] == 2


def test_s3_the_ai_lane_stopping_midway_keeps_what_was_read(monkeypatch):
    from app import reasoning_provider as rp

    for doc in ("ra", "rb", "rc"):
        put_document(doc, ["Inspection is scheduled.", "Inspection is scheduled for the next visit."])
    ids = frozenset({"ra", "rb", "rc"})
    calls = []

    def reader(system, prompt):
        calls.append(system)
        if len(calls) >= 3:
            raise rp.ProviderRefused("invented: not answered in time")
        return synthesis.Generation(cite_all(prompt), truncated=False)

    result = analysis.collection_summary("Summarize these three documents", ids, allowed_document_ids=ids, generate=reader)
    assert result["answer_type"] == "generated" and result["answer"]
    assert result["summary_coverage"]["processed"] == 2 and result["summary_coverage"]["complete"] is False
    notice = " ".join(result["notices"])
    assert "the one-page overview was not written" in notice and "Not processed: rc.pdf (the AI did not answer" in notice
    assert "invented: not answered" not in notice  # the lane's own error text is never shown


# ------------------------------------------------------------------ C1


def test_c1_a_comparison_of_picked_papers_on_claude_goes_to_the_investigation_and_says_the_pages_read(monkeypatch):
    for doc in ("pa", "pb", "pc"):
        put_document(doc, ["Rated power: 75 kW", "The motor shall be totally enclosed.", "Design pressure: 10 barg"])
    ids = frozenset({"pa", "pb", "pc"})
    asked = {}

    def for_turn(question, **kw):
        asked.update(kw)
        result = {**chat_agentic._REQUIRED, "answer_type": "generated", "answer": "Invented comparison [S1].", "reason": None,
                  "passages": [], "cited": [], "provider": "claude", "model": f"{claude_host.MODEL_PREFIX} invented-model-7",
                  "notices": [], "pages_read": {"pa": [1, 2, 3], "pb": [2]}}  # fmt: skip
        return chat_agentic.Turn(result=result)

    monkeypatch.setattr(chat_agentic, "enabled", lambda: True)
    monkeypatch.setattr(chat_agentic, "for_turn", for_turn)
    monkeypatch.setattr(cdc, "compare", lambda *a, **k: pytest.fail("the quick route is not asked when the investigation answers"))
    conversation = chat.create_conversation()
    result = chat.ask(conversation["id"], "compare these documents: is the design pressure compliant?", allowed_document_ids=ids,
                      document_ids=ids, model="claude")  # fmt: skip
    assert asked["selected"] == ids
    assert result["answer"].startswith("Invented comparison")
    notice = " ".join(result.get("notices") or [])
    assert "Pages read for this answer, per document: pa.pdf: pages 1-3; pb.pdf: pages 2; 1 other picked document(s): no page read" in notice
    assert "pc.pdf" not in notice  # a picked paper with no page read is counted, never named


def test_c1_on_the_local_model_the_quick_route_still_answers(monkeypatch):
    for doc in ("pa", "pb"):
        put_document(doc, ["Rated power: 75 kW"])
    ids = frozenset({"pa", "pb"})
    monkeypatch.setattr(chat_agentic, "for_turn", lambda *a, **k: pytest.fail("Local never asks the app"))
    called = []
    monkeypatch.setattr(cdc, "compare", lambda *a, **k: called.append(1) or {"comparison_why": "invented"})
    conversation = chat.create_conversation()
    chat.ask(conversation["id"], "compare these documents", allowed_document_ids=ids, document_ids=ids, model="local")
    assert called == [1]

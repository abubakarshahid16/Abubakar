"""W18 PR 3: a question over the WHOLE contract collection is investigated in batches, the coverage is counted by code. Invented documents
and values only; the connected Claude app is played by a scripted provider (no model, no network, no queue).

  S1 the register: 120 invented contract documents the person may read, of which 5 are still being read, 3 have no text, 1 is blocked;
     10 more are outside their grants and are never counted, searched, carried or named; the counts add up (`balanced`);
  S2 every investigable document is in exactly one batch, a batch carries only its own documents, and a document outside the grants is
     in no request at all;
  S3 every quote is checked against its page; source numbers are unique across batches and point at the right passage;
  S4 the coverage text and the grey line state N of M contract documents the person may read, never "your submittal";
  S5 Stop keeps the batches done, says the run stopped, and the counts still add up; a run that gives no answer falls back;
  S6 a pick narrows (the sweep is not used), the way-back switch restores the old path, only the connected app is used (USD 0);
  S7 a stored answer is withheld when a grant of any document it names is revoked.
"""

from __future__ import annotations

import json
import re
import threading

import pytest

from app import chat, chat_agentic, chat_contracts, chat_presentation, claude_app_lane, claude_approved, claude_host, db
from app.config import settings

N_OK, N_NOT_READY, N_NO_TEXT, N_BLOCKED, N_OUTSIDE = 111, 5, 3, 1, 10
IDS = [f"c{n:03d}" for n in range(N_OK + N_NOT_READY + N_NO_TEXT + N_BLOCKED)]
NOT_READY = IDS[111:116]
NO_TEXT = IDS[116:119]
BLOCKED = IDS[119]
OUTSIDE = [f"u{n:03d}" for n in range(N_OUTSIDE)]
ALLOWED = frozenset(IDS) | {"std"}  # the outside documents are not in the person's grants
QUESTION = "Investigate all the contract documents and list every obligation on delivery."


def quote(doc: str) -> str:
    return f"The contractor shall deliver item {doc} within 30 days."


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "sweep.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", True)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for doc in [*IDS, *OUTSIDE, "std"]:
            status = "processing" if doc in NOT_READY else "ready"
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,?,'2026-12-07T00:00:00Z',2)",
                         (doc, f"INV-CTR-{doc}.pdf", doc.encode().hex().ljust(64, "0")[:64], doc, status))  # fmt: skip
            text = "" if doc in NO_TEXT else quote(doc)
            for page in (1, 2):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                             (doc, page, text, len(text)))  # fmt: skip
            role = "COMPANY_STANDARD" if doc == "std" else "CONTRACT_DOCUMENT"
            conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,suggested_by) VALUES (?,?,?,'rules')",
                         (doc, role, f"INV-CTR-{doc}"))  # fmt: skip
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (BLOCKED,)).fetchone()[0]
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": [sha]}), encoding="utf-8")

    def search(query, *, limit=8, allowed_document_ids=frozenset(), document_ids=None, **_kw):
        hits = []
        with db.connect() as conn:
            for r in conn.execute("SELECT document_id, text FROM pages WHERE page_no = 1 AND char_count > 0 ORDER BY document_id"):
                if r["document_id"] in allowed_document_ids:
                    hits.append({"document_id": r["document_id"], "page_start": 1, "page_end": 1, "text": r["text"], "rerank_score": 1.0})
        return {"hits": hits[:limit]}

    monkeypatch.setattr("app.search.search", search)
    yield
    db.reset_connection()


class App:
    """The connected Claude app. For each batch: one search, then the answer (twice: the first finish is challenged). It cites the
    first document of the batch it was handed. Records every request's documents and the gate's answers."""

    def __init__(self, nothing_after=None, on_batch=None):
        self.seen, self.batches, self.nothing_after, self.on_batch = [], [], nothing_after, on_batch

    def reason(self, packet, cancel=None):
        with claude_app_lane.app_request():
            gate_app = claude_approved.refusal()
        dump = json.dumps(packet.messages)
        ids = sorted(set(re.findall(r"- document (\w+):", dump)))
        self.seen.append({"ids": ids, "dump": dump, "carried": claude_approved.carried(), "gate_app": gate_app,
                          "gate_api": claude_approved.refusal()})  # fmt: skip
        mine = [m for m in packet.messages if m.get("role") == "assistant"]
        if not mine:
            if ids not in self.batches:
                self.batches.append(ids)
                if self.on_batch:
                    self.on_batch(len(self.batches))
            call = ("search_library", {"query": "deliver", "document_ids": ids})
        else:
            first = next((d for d in ids if d not in NO_TEXT), ids[0])
            text = ("Nothing relevant in this batch." if self.nothing_after is not None and len(self.batches) > self.nothing_after
                    else f'Delivery is required [S1 "{quote(first)}"].')
            call = ("finish", {"answer": text, "points": [{"point": "delivery", "sources": [1], "answered": True}]})
        block = {"type": "tool_use", "id": f"c{len(self.seen)}", "name": call[0], "input": call[1]}
        return type("R", (), {"text": "", "content_blocks": (block,), "finish_reason": "tool_use"})()


def sweep(app, **kw):
    return chat_contracts.answer(QUESTION, allowed_document_ids=kw.pop("allowed", ALLOWED), provider=app, key="k", **kw)


# ------------------------------------------------------------------ S1


def test_s1_the_register_counts_what_the_person_may_read_and_adds_up():
    with db.connect() as conn:
        p = chat_contracts.plan(conn, ALLOWED)
    assert p["total"] == 120  # the 10 outside documents are not counted at all
    assert len(p["not_ready"]) == N_NOT_READY and len(p["no_text"]) == N_NO_TEXT and p["left_out"] == N_BLOCKED
    assert len(p["investigable"]) == N_OK
    assert all(p["investigable"].count(d) == 1 for d in p["investigable"])
    flat = [d for b in p["batches"] for d in b]
    assert flat == p["investigable"] and all(1 <= len(b) <= chat_contracts.BATCH_DOCS for b in p["batches"])
    assert len(p["batches"]) == 19
    assert not set(flat) & (set(OUTSIDE) | {BLOCKED, "std", *NOT_READY, *NO_TEXT})


def test_s1_the_question_shapes():
    assert chat_contracts.asks("Investigate all the contract documents and list every obligation on delivery.")
    assert chat_contracts.asks("What does the entire contract say about liquidated damages?")
    assert chat_contracts.asks("Give me a comprehensive review of the schedules")
    assert not chat_contracts.asks("What does the contract say about delivery?")  # no breadth: the ordinary investigation
    assert not chat_contracts.asks("How many contract documents are there?")
    assert not chat_contracts.asks("What is the mean of all the test pressures?")  # no contract word


# ------------------------------------------------------------------ S2 and S3


def test_s2_every_investigable_document_is_in_one_batch_and_an_outside_one_is_in_no_request():
    app = App()
    result = sweep(app)
    assert len(app.batches) == 19 and result["contract_coverage"]["batches_done"] == 19
    seen_ids = {d for s in app.seen for d in s["ids"]}
    assert seen_ids == {d for b in app.batches for d in b} and len(seen_ids) == N_OK
    everything = " ".join(s["dump"] for s in app.seen)
    excluded = [*OUTSIDE, BLOCKED, "std", *NOT_READY, *NO_TEXT]
    assert not any(f"INV-CTR-{d}" in everything or f"document {d}:" in everything for d in excluded)  # named in no request
    for s in app.seen:  # a request carries only its own batch (never another batch's document, never an outside one)
        assert set(s["carried"] or ()) <= set(s["ids"]) and not set(s["ids"]) & (set(OUTSIDE) | {BLOCKED, "std"})
    assert all(not any(o in s["dump"] for o in OUTSIDE) for s in app.seen)
    assert all(BLOCKED not in s["dump"] and not any(d in s["dump"] for d in NOT_READY) for s in app.seen)


def test_s3_quotes_are_checked_and_source_numbers_are_unique_across_batches():
    result = sweep(App())
    passages, claims = result["passages"], result["claims"]
    assert len(passages) >= 19 and len({c["n"] for c in claims}) == 19 == len(claims)  # one number per cited source, none repeated
    for c in claims:  # each cited number resolves to the passage that holds the quote
        assert c["quote"] in passages[c["n"] - 1]["text"]
    assert result["verification"]["verified"] == 19 == result["verification"]["total"] and result["claims_removed"] == 0
    assert result["cited"] == sorted(c["n"] for c in claims)
    assert {int(n) for n in re.findall(r"\[S(\d+)", result["answer"])} == {c["n"] for c in claims}  # the text and the claims agree


def test_s3_a_fabricated_quote_is_removed_and_counted():
    class Liar(App):
        def reason(self, packet, cancel=None):
            r = super().reason(packet, cancel)
            for b in r.content_blocks:
                if b["name"] == "finish":
                    b["input"]["answer"] = 'Delivery is required [S1 "The contractor shall deliver nothing at all."].'
            return r

    result = sweep(Liar())
    assert result["claims_removed"] >= 1 and not result["claims"] and result["removed_points"]
    assert "Nothing" not in result["answer"].split("\n\n", 1)[1] or "No contract document" in result["answer"]


# ------------------------------------------------------------------ S4


def test_s4_the_coverage_is_in_the_answer_and_the_grey_line_never_says_your_submittal():
    result = sweep(App())
    cov = result["contract_coverage"]
    assert (cov["total"], cov["investigated"], cov["not_ready"], cov["no_text"], cov["left_out"], cov["not_reached"]) == (120, 111, 5, 3, 1, 0)
    assert chat_contracts.balanced(cov) and cov["balanced"]
    head = result["answer"].split("\n\n", 1)[0]
    assert "of the 120 contract documents you may read" in head and "Investigated: 111 of 120, in 19 of 19 batches" in head
    assert "Not investigated, still being read or failed (5)" in head and "no readable text (3)" in head
    assert "1 contract document(s) were left out" in head and "not named" in head
    assert "INV-CTR-" + BLOCKED not in result["answer"]  # blocked: counted, never named
    assert not any(o in json.dumps(result) for o in OUTSIDE)
    line = chat_presentation.present({**result, "question": "q"})["used_line"]
    assert line.startswith("Investigated 111 of 120 contract documents you may read") and "submittal" not in line
    assert not any(k.endswith("_names") for k in cov)  # counts only are stored


def test_s4_nothing_picked_an_unpicked_investigation_never_says_your_submittal():
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET document_role = 'CONTRACTOR_SUBMITTAL' WHERE document_id = 'c000'")
    base = {"answer_type": "generated", "provider": "claude", "retrieval_mode": "agentic",
            "passages": [{"document_id": "c000", "filename": "x"}, {"document_id": "c001", "filename": "y"}]}  # fmt: skip
    assert "submittal" not in chat_presentation.used_line(base)
    assert chat_presentation.used_line(base).startswith("Checked 1 other document and 1 contract document") or "contract document" in chat_presentation.used_line(base)
    assert "your submittal" in chat_presentation.used_line({**base, "retrieval_mode": "hybrid"})  # the picked path keeps its wording


def test_s4_a_batch_that_finds_nothing_is_counted_not_written():
    result = sweep(App(nothing_after=2))
    cov = result["contract_coverage"]
    assert cov["batches_done"] == 19 and cov["investigated"] == 111 and cov["cited"] <= 12
    assert cov["nothing_found"] > 0 and "found nothing relevant to the question" in result["answer"].split("\n\n", 1)[0]


# ------------------------------------------------------------------ S5


def test_s5_stop_keeps_the_batches_done_and_the_counts_still_add_up():
    stop = threading.Event()
    app = App(on_batch=lambda n: stop.set() if n == 4 else None)
    result = sweep(app, cancel=stop)
    cov = result["contract_coverage"]
    assert cov["batches_done"] == 3 and 0 < cov["investigated"] < 111 and cov["not_reached"] == 111 - cov["investigated"]
    assert chat_contracts.balanced(cov)
    head = result["answer"].split("\n\n", 1)[0]
    assert "The run stopped early (you pressed Stop); this is NOT the whole collection." in head
    assert "the run stopped before them" in head
    assert any(n.startswith("This answer is partial") for n in result["notices"])
    assert "not the whole collection" in chat_presentation.present({**result, "question": "q"})["used_line"]


def test_s5_the_time_limit_stops_between_batches():
    ticks = iter(range(0, 10_000_000, 10))
    app = App()
    result = sweep(app, clock=lambda: next(ticks) * 60)  # every look at the clock is ten minutes later
    cov = result["contract_coverage"]
    assert 0 < cov["batches_done"] < 19 and "minute limit" in result["answer"] and chat_contracts.balanced(cov)


def test_s5_no_batch_answers_so_the_turn_falls_back_and_never_waits_on_the_app_again(monkeypatch):
    told = []
    monkeypatch.setattr(chat_contracts, "_batch", lambda *a, **k: {"status": "no_answer", "stopped": "the Claude app did not answer in time",
                                                                   "requests": 0, "pictures": 0})  # fmt: skip
    assert sweep(App(), on_fallback=lambda words, skip: told.append((words, skip))) is None
    assert told == [(chat_agentic.TIMED_OUT, True)]


def test_s5_no_contract_document_the_person_may_read_leaves_the_turn_to_the_ordinary_path():
    assert sweep(App(), allowed=frozenset({"std"})) is None


# ------------------------------------------------------------------ S6


def test_s6_only_the_connected_app_is_used_the_claude_api_is_refused_and_it_costs_nothing(monkeypatch):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    app = App()
    result = sweep(app)
    assert result["cost_usd"] == 0.0 and result["provider"] == "claude"
    carrying = [s for s in app.seen if s["carried"]]
    assert carrying and all(s["gate_app"] is None for s in carrying)  # the app's gate lets exactly the batch's documents through
    assert all(s["gate_api"] is not None for s in carrying)  # the same request on the Claude API is refused (not on the approved list)


@pytest.fixture
def chat_lane(monkeypatch):
    app = App()
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)
    monkeypatch.setattr(claude_host, "HostProvider", lambda *a, **k: app)
    return app


def test_s6_a_pick_narrows_so_the_sweep_is_not_used_and_the_switch_restores_the_old_path(chat_lane, monkeypatch):
    calls = []
    real = chat_contracts.answer
    monkeypatch.setattr(chat_contracts, "answer", lambda *a, **k: calls.append(1) or real(*a, **k))
    chat_agentic.for_turn(QUESTION, allowed_document_ids=ALLOWED, selected=frozenset({"c000", "c001"}), retrieval_allowed=ALLOWED,
                          history=lambda: "", key="k")  # fmt: skip
    assert not calls
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", False)
    chat_agentic.for_turn(QUESTION, allowed_document_ids=ALLOWED, selected=frozenset(), retrieval_allowed=ALLOWED, history=lambda: "", key="k")
    assert not calls
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", True)
    turn = chat_agentic.for_turn(QUESTION, allowed_document_ids=ALLOWED, selected=frozenset(), retrieval_allowed=ALLOWED, history=lambda: "",
                                 key="k")  # fmt: skip
    assert calls == [1] and turn.result["contract_coverage"]["investigated"] == 111


# ------------------------------------------------------------------ S7


def test_s7_a_stored_sweep_answer_is_withheld_when_a_grant_it_names_is_revoked(chat_lane):
    convo = chat.create_conversation()["id"]
    out = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude")
    assert out["contract_coverage"]["investigated"] == 111
    assert chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]["text"] == out["answer"]
    for revoked in ("c000", NOT_READY[0], NO_TEXT[0]):  # one it cites, one it lists as still being read, one it lists as having no text
        gone = chat.get_messages(convo, allowed_document_ids=ALLOWED - {revoked})[-1]
        assert gone["text"] == chat.WITHHELD_TEXT and "contract_coverage" not in gone

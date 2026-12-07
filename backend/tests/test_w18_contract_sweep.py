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
import types

import pytest

from app import (
    access,
    chat,
    chat_agentic,
    chat_contract_jobs,
    chat_contracts,
    chat_presentation,
    claude_app_lane,
    claude_approved,
    claude_host,
    db,
)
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
        return {"hits": hits[:limit], "seconds": 0.0}

    monkeypatch.setattr("app.search.search", search)
    yield
    db.reset_connection()


class App:
    """The connected Claude app. For each batch: one search, then the answer (twice: the first finish is challenged). It cites the
    first document of the batch it was handed. Records every request's documents and the gate's answers."""

    def __init__(self, nothing_after=None, on_batch=None, synthesis="ok"):
        self.seen, self.batches, self.nothing_after, self.on_batch = [], [], nothing_after, on_batch
        self.synthesis, self.synthesis_requests = synthesis, 0

    def reason(self, packet, cancel=None):
        with claude_app_lane.app_request():
            gate_app = claude_approved.refusal()
        dump = json.dumps(packet.messages)
        ids = sorted(set(re.findall(r"- document (\w+):", dump)))
        self.seen.append({"ids": ids, "dump": dump, "carried": claude_approved.carried(), "gate_app": gate_app,
                          "gate_api": claude_approved.refusal()})  # fmt: skip
        if "FINDINGS:" in dump:  # the consolidating request: no tool, the answer as text
            self.synthesis_requests += 1
            self.seen[-1]["synthesis"] = True
            words = {"ok": f'The contract is divided into 111 documents [S1 "{quote("c000")}"]. Delivery runs through them [S2 "{quote("c001")}"].',
                     "bad": 'The contract is divided into parts [S1 "The contractor shall deliver nothing at all."].',
                     "empty": ""}[self.synthesis]
            return type("R", (), {"text": words, "content_blocks": (), "finish_reason": "stop"})()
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
    assert not chat_contracts.asks("What does the entire contract say about liquidated damages?")  # one topic: the ordinary path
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
        if s.get("synthesis"):  # the consolidating request carries only documents that were investigated, never an excluded one
            assert set(s["carried"] or ()) <= seen_ids and app.synthesis_requests == 1
            continue
        assert set(s["carried"] or ()) <= set(s["ids"]) and not set(s["ids"]) & (set(OUTSIDE) | {BLOCKED, "std"})
    assert all(not any(o in s["dump"] for o in OUTSIDE) for s in app.seen)
    assert all(BLOCKED not in s["dump"] and not any(d in s["dump"] for d in NOT_READY) for s in app.seen)


def test_s3_quotes_are_checked_and_source_numbers_are_unique_across_batches():
    result = sweep(App())
    passages, claims = result["passages"], result["claims"]
    assert len(passages) >= 19 and len({c["n"] for c in claims}) == len(claims) >= 19  # one number per cited source, none repeated
    for c in claims:  # each cited number resolves to the passage that holds the quote
        assert c["quote"] in passages[c["n"] - 1]["text"]
    assert result["verification"]["verified"] == result["verification"]["total"] >= 19 and result["claims_removed"] == 0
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
    assert "of the 120 contract documents you may read" in head and "111 opened (some of their text was given to the app, in 19 of 19 batches" in head
    assert "Not opened, still being read or failed (5)" in head and "no readable text (3)" in head
    assert "1 contract document(s) were left out" in head and "not named" in head
    assert "INV-CTR-" + BLOCKED not in result["answer"]  # blocked: counted, never named
    assert not any(o in json.dumps(result) for o in OUTSIDE)
    line = chat_presentation.present({**result, "question": "q"})["used_line"]
    assert line.startswith("Opened 111 of 120 contract documents you may read · read through 0") and "submittal" not in line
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
    monkeypatch.setattr(chat_contract_jobs, "AUTO_START", False)  # a test runs the job by hand
    app.grants = set(ALLOWED)  # what the asker may read now, as the grant tables would say (`access.scope_for_user`)
    monkeypatch.setattr(access, "scope_for_user", lambda uid: types.SimpleNamespace(allowed_document_ids=frozenset(app.grants)))
    return app


def jobs_count():
    with db.connect() as conn:
        chat_contract_jobs.create_table(conn)
        return conn.execute("SELECT COUNT(*) FROM chat_contract_jobs").fetchone()[0]


def test_s6_a_pick_narrows_so_no_job_is_started_and_the_switch_restores_the_old_path(chat_lane, monkeypatch):
    from app import chat_claude_first

    plain = {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
             "answer": "An invented answer.", "reason": None, "passages": [], "provider": "claude"}  # fmt: skip
    monkeypatch.setattr(chat_claude_first, "answer", lambda *a, **k: dict(plain))  # the ordinary path, answered without a model
    monkeypatch.setattr(chat_agentic, "for_turn", lambda *a, **k: chat_agentic.Turn())
    monkeypatch.setattr(chat, "_document_answer", lambda cid, resolved, *a, **k: ({**plain, "answer_type": "generated"}, resolved))
    monkeypatch.setattr(chat.chat_answers, "general", lambda *a, **k: dict(plain))
    convo = chat.create_conversation()["id"]
    chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u1", document_ids=frozenset({"c000", "c001"}))
    assert jobs_count() == 0  # a pick narrows, it never widens
    chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="local")
    assert jobs_count() == 0  # Local never reaches the Claude app
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", False)
    chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u1")
    assert jobs_count() == 0
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", True)
    out = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u1")
    assert jobs_count() == 1 and out["contract_job"]["state"] == "running" and out["answer_type"] == "guidance"


# ------------------------------------------------------------------ S7 and S10: the background job


def started(convo, app, question=QUESTION, **kw):
    out = chat.ask(convo, question, allowed_document_ids=kw.pop("allowed", ALLOWED), model="claude", asker_user_id="u1")
    return out, out["contract_job"]["job_id"]


def test_s10_the_turn_returns_at_once_and_the_job_runs_apart_with_stored_progress(chat_lane):
    convo = chat.create_conversation()["id"]
    out, job = started(convo, chat_lane)
    assert chat_lane.seen == []  # the chat turn made no request to the app: it only queued the job
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "queued"
    stored = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]  # a refreshed page finds the job through the stored turn
    assert stored["contract_job"]["job_id"] == job and "background" in stored["text"]
    labels = []
    real = chat_contract_jobs._set

    def spy(job_id, **fields):
        if "label" in fields:
            labels.append((fields.get("batch_i"), fields.get("batch_n"), fields.get("docs_done"), fields.get("docs_total")))
        return real(job_id, **fields)

    chat_contract_jobs._set = spy
    try:
        chat_contract_jobs.run_job(job, provider=chat_lane)
    finally:
        chat_contract_jobs._set = real
    done = chat_contract_jobs.status(job, owner="u1")
    assert (done["state"], done["batches"], done["documents_investigated"], done["documents_total"]) == ("done", 19, 111, 120)
    assert (1, 19, 0, 120) in labels and (19, 19, 111, 120) in labels  # "batch i of n; documents investigated k of M", stored as it ran
    final = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]
    assert final["answer_type"] == "generated" and final["contract_coverage"]["investigated"] == 111
    assert final["text"].startswith("Coverage (counted by code")
    assert final["contract_job"] == {"job_id": job, "state": "done"} and final["used_line"].startswith("Opened 111 of 120")


def test_s10_one_sweep_at_a_time_per_person(chat_lane):
    convo = chat.create_conversation()["id"]
    first, job = started(convo, chat_lane)
    second = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u1")
    assert second["contract_job"] == {"job_id": job, "state": "already"} and jobs_count() == 1
    assert "already running" in second["answer"]


def test_s10_stop_before_any_batch_is_said_and_the_job_ends(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    assert chat_contract_jobs.cancel(job, owner="u1")
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "cancelled" and chat_lane.seen == []
    assert "You stopped the investigation before any batch finished." in chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]["text"]


def test_s10_stop_in_the_middle_keeps_what_was_done(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    chat_lane.on_batch = lambda n: chat_contract_jobs.cancel(job, owner="u1") if n == 3 else None
    chat_contract_jobs.run_job(job, provider=chat_lane)
    final = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "cancelled"
    assert 0 < final["contract_coverage"]["investigated"] < 111 and "this is NOT the whole collection" in final["text"]
    assert chat_lane.synthesis_requests == 0


def test_s10_another_persons_job_is_not_found_and_cannot_be_stopped(chat_lane):
    convo = chat.create_conversation(owner_user_id="u1")["id"]
    _out, job = started(convo, chat_lane)
    assert chat_contract_jobs.status(job, owner="u2") is None and not chat_contract_jobs.cancel(job, owner="u2")
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "queued"
    # one sweep per PERSON: u2 may start their own while u1's runs
    convo2 = chat.create_conversation(owner_user_id="u2")["id"]
    other = chat.ask(convo2, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u2")
    assert other["contract_job"]["state"] == "running" and other["contract_job"]["job_id"] != job


def test_s10_a_job_cut_off_by_a_restart_says_so_in_its_chat(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    with db.connect() as conn:
        conn.execute("UPDATE chat_contract_jobs SET state='running' WHERE id = ?", (job,))
    assert chat_contract_jobs.recover_interrupted() == 1
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "failed"
    assert chat_contract_jobs.INTERRUPTED_WORDS in chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]["text"]


def test_s10_the_app_not_answering_ends_the_job_with_the_reason_in_the_chat(chat_lane, monkeypatch):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    monkeypatch.setattr(chat_contracts, "_batch", lambda *a, **k: {"status": "no_answer", "stopped": "the Claude app did not answer in time",
                                                                   "requests": 0, "pictures": 0})  # fmt: skip
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert chat_contract_jobs.status(job, owner="u1")["state"] == "failed"
    assert chat_agentic.TIMED_OUT in chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]["text"]


def test_s7_a_stored_sweep_answer_is_withheld_when_a_grant_it_names_is_revoked(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    for revoked in ("c000", NOT_READY[0], NO_TEXT[0]):  # the placeholder names nothing; the finished answer is checked below
        assert chat.get_messages(convo, allowed_document_ids=ALLOWED - {revoked})[-1]["answer_type"] == "guidance"
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]["contract_coverage"]["investigated"] == 111
    for revoked in ("c000", NOT_READY[0], NO_TEXT[0]):  # one it cites, one it lists as still being read, one it lists as having no text
        gone = chat.get_messages(convo, allowed_document_ids=ALLOWED - {revoked})[-1]
        assert gone["text"] == chat.WITHHELD_TEXT and "contract_coverage" not in gone


# ------------------------------------------------------------------ S8: the consolidated answer


def test_s8_one_consolidated_answer_with_its_quotes_checked_and_the_coverage_on_top_never_written_by_the_model():
    app = App()
    result = sweep(app)
    head, rest = result["answer"].split("\n\n", 1)
    assert head.startswith("Coverage (counted by code")
    assert rest.startswith("The contract is divided into 111 documents") and "**Findings by batch" in rest  # one answer, then the batches
    assert app.synthesis_requests == 1 and sum(1 for s in app.seen if s.get("synthesis")) == 1
    assert any("consolidated answer was written by the Claude app" in n for n in result["notices"])
    consolidated = {c["n"] for c in result["claims"] if c["quote"] == quote("c001")}
    assert consolidated and all(quote("c001") in result["passages"][n - 1]["text"] for n in consolidated)  # checked against the same passages
    assert result["contract_coverage"]["cited"] >= 19


def test_s8_a_fabricated_quote_in_the_consolidation_is_removed_and_counted_and_the_batch_report_stands():
    result = sweep(App(synthesis="bad"))
    assert result["claims_removed"] >= 1 and result["removed_points"], result["notices"]
    assert "nothing at all" not in result["answer"]  # the fabricated quote never reaches the answer
    body = result["answer"].split("\n\n", 1)[1]
    assert body.startswith("**From ") and any("could not be used" in n for n in result["notices"])  # fell back, and said so


def test_s8_no_consolidated_answer_falls_back_to_the_batch_report_and_says_so():
    result = sweep(App(synthesis="empty"))
    assert result["answer"].split("\n\n", 1)[1].startswith("**From ")
    assert any("consolidated answer could not be used" in n and "gave no consolidated answer" in n for n in result["notices"])
    assert result["contract_coverage"]["investigated"] == 111  # the coverage is unchanged


def test_s8_a_stopped_run_does_not_ask_for_a_consolidation():
    stop = threading.Event()
    app = App(on_batch=lambda n: stop.set() if n == 4 else None)
    sweep(app, cancel=stop)
    assert app.synthesis_requests == 0


def test_s8_the_cap_is_stated_and_fake_batch_times_are_measured():
    ticks = iter(range(0, 10_000_000, 10))
    marks = []
    result = sweep(App(), clock=lambda: next(ticks) * 60, progress=lambda i, n, k, m, label: marks.append((i, n, k, m, label)))
    assert f"{chat_contracts.TOTAL_MINUTES}-minute limit" in result["answer"] and marks
    assert chat_contracts.TOTAL_MINUTES >= 120 and chat_contracts.BATCH_DOCS <= 6  # sized for 91 documents / ~5,000 pages, batches bounded
    assert marks[0][4].startswith("Contract documents: batch 1 of 19; documents opened 0 of 120")


# ------------------------------------------------------------------ S9: the trigger


@pytest.mark.parametrize("question", [
    "Identify every contract file in the project database, investigate the entire contract, explain how it is divided, summarize each "
    "schedule and attachment, and provide the major contractual obligations, milestones and interdependencies with detailed source references.",
    "read the entire contract", "all contractual obligations", "review every contract schedule", "compare all contract requirements",
    "summarise all contract documents", "Investigate all the contract documents and list every obligation on delivery.",
    "Give me a comprehensive review of the schedules",
])
def test_s9_the_owners_acceptance_question_and_its_paraphrases_take_the_sweep(question):
    assert chat_contracts.asks(question)


@pytest.mark.parametrize("question", [
    "What does the contract say about delivery?", "How many contract documents are there?", "What is the mean of all the test pressures?",
    "what does schedule C say about payment", "Is the contract signed?",
    "find all contract clauses on liquidated damages", "read the complete contract and tell me the termination rights",
    "What does the entire contract say about liquidated damages?", "go through every schedule", "Review every attachment",
])
def test_s9_a_narrow_question_keeps_the_ordinary_path(question):
    assert not chat_contracts.asks(question)


# ------------------------------------------------------------------ #2205 review fixes (access / consent)


class LazyApp(App):
    """A planted app that NEVER searches or reads: every batch it answers "nothing relevant" straight away."""

    def reason(self, packet, cancel=None):
        with claude_app_lane.app_request():
            claude_approved.refusal()
        dump = json.dumps(packet.messages)
        if "FINDINGS:" in dump:
            return type("R", (), {"text": "", "content_blocks": (), "finish_reason": "stop"})()
        block = {"type": "tool_use", "id": f"c{len(self.seen)}", "name": "finish",
                 "input": {"answer": chat_contracts.NOTHING, "points": []}}
        self.seen.append({"ids": [], "dump": dump, "carried": None, "gate_app": None, "gate_api": None})
        return type("R", (), {"text": "", "content_blocks": (block,), "finish_reason": "tool_use"})()


def test_r1_a_document_nobody_searched_or_read_is_never_counted_as_investigated(monkeypatch):
    monkeypatch.setattr(settings, "chat_contract_sweep_tidy_enabled", False)  # way back: no opening by code
    result = sweep(LazyApp())
    cov = result["contract_coverage"]
    assert cov["investigated"] == 0 and cov["not_opened"] == N_OK and cov["nothing_found"] == 0
    assert chat_contracts.balanced(cov)  # the buckets still add up: 0 + 111 + 5 + 1 + 3 = 120
    assert "Investigated 111 of 120" not in result["answer"] and "in a batch but not opened" in result["answer"]
    assert chat_contracts.used_line(cov).startswith("Investigated 0 of 120") and any("never opened" in n for n in result["notices"])


def test_r1_a_real_app_still_counts_what_it_opened():
    cov = sweep(App())["contract_coverage"]
    assert cov["investigated"] == N_OK and cov["not_opened"] == 0 and cov["batch_failed"] == 0 and chat_contracts.balanced(cov)


def test_r2_a_batch_that_failed_says_the_batch_failed_and_the_answer_is_partial(monkeypatch):
    real = chat_contracts._batch

    def flaky(index, ids, *a, **k):
        if index == 2:
            return {"status": "no_answer", "text": "", "claims": [], "passages": [], "removed": 0, "dropped": [], "verification": {},
                    "seen": set(), "cited": set(), "context": set(), "requests": 0, "pictures": 0, "stopped": ""}  # fmt: skip
        return real(index, ids, *a, **k)

    monkeypatch.setattr(chat_contracts, "_batch", flaky)
    result = sweep(App())
    cov = result["contract_coverage"]
    assert cov["batch_failed"] == chat_contracts.BATCH_DOCS and cov["not_reached"] == 0 and chat_contracts.balanced(cov)
    assert "the batch failed" in result["answer"] and "stopped before them" not in result["answer"]
    assert any("partial" in n and "failed" in n for n in result["notices"])


def test_r3_a_grant_withdrawn_before_a_batch_is_never_sent_counted_and_never_named():
    app = App()
    gone = set(IDS[:6])  # the whole first batch
    result = sweep(app, allowed_now=lambda: ALLOWED - gone)
    cov = result["contract_coverage"]
    assert cov["withdrawn"] == 6 and cov["investigated"] == N_OK - 6 and chat_contracts.balanced(cov)
    assert not any(d in s["dump"] for s in app.seen if not s.get("synthesis") for d in gone)  # (the fake's own answer text names c000)
    assert not any(INV in result["answer"] for INV in (f"INV-CTR-{d}" for d in gone)) and "no longer open to you" in result["answer"]


def test_r3_the_job_rechecks_the_askers_grants_at_start(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    chat_lane.grants -= set(IDS[:6])  # withdrawn between the question and the job's start (or a restart)
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert not any(d in s["dump"] for s in chat_lane.seen if not s.get("synthesis") for d in IDS[:6])
    final = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]
    assert final["contract_coverage"]["total"] == 120 - 6 and final["contract_coverage"]["investigated"] == N_OK - 6  # not counted at all: no longer readable


def test_r4_the_job_belongs_to_whoever_asked_never_to_nobody(chat_lane):
    assert chat_contract_jobs.begin("c", QUESTION, ALLOWED, None) is None and chat_contract_jobs.begin("c", QUESTION, ALLOWED, "") is None
    convo = chat.create_conversation(owner_user_id="owner")["id"]  # the conversation's owner is not the asker
    out = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="asker")
    job = out["contract_job"]["job_id"]
    assert chat_contract_jobs.status(job, owner="asker") is not None and chat_contract_jobs.status(job, owner="owner") is None


def test_r5_a_deleted_chat_stops_the_job_and_it_is_not_marked_done(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    with db.connect() as conn:
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (convo,))
        conn.execute("DELETE FROM conversations WHERE id = ?", (convo,))
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert chat_contract_jobs.status(job, owner="u1")["state"] != "done" and chat_lane.seen == []


def test_r6_a_grant_withdrawn_during_a_later_batch_never_reaches_the_consolidation_request():
    gone = set(IDS[:6])  # batch 1's documents, withdrawn while batch 2 runs
    taken: set[str] = set()
    app = App(on_batch=lambda n: taken.update(gone) if n == 2 else None)
    result = sweep(app, allowed_now=lambda: ALLOWED - taken)
    cov = result["contract_coverage"]
    assert cov["withdrawn"] == 6 and cov["investigated"] == N_OK - 6 and cov["batch_failed"] == 0 and chat_contracts.balanced(cov)
    first = next(s for s in app.seen if s.get("synthesis"))["dump"]  # the consolidation request as it was sent (before any correction)
    assert "FINDINGS:" in first and not any(f"item {d} " in first or f"document {d}:" in first for d in gone)
    assert not any(quote(d) in result["answer"] or f"INV-CTR-{d}" in result["answer"] for d in gone)
    assert not any(d in c.get("quote", "") for d in gone for c in result["claims"]) and "no longer open to you" in result["answer"]
    assert not set(gone) & set(result.get("context_document_ids") or [])  # nothing of them is kept as a source


def test_r7_the_development_owner_key_counts_only_while_sign_in_is_off(chat_lane, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    convo = chat.create_conversation()["id"]
    out = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_unrestricted=True)
    job = out["contract_job"]["job_id"]
    chat_contract_jobs.run_job(job, provider=chat_lane)
    assert chat_lane.seen == [] and chat_contract_jobs.status(job, owner="x", unrestricted=True)["state"] != "done"


# ------------------------------------------------------------------ #2205 reviewer B / A second round


def test_b2_pages_with_text_counts_only_the_documents_investigated():
    full = sweep(App())["contract_coverage"]["pages_with_text"]
    with db.connect() as conn:
        p = chat_contracts.plan(conn, ALLOWED)
    assert full == p["pages_with_text"] > 0
    app = App(on_batch=None)
    stop = threading.Event()
    app.on_batch = lambda n: stop.set() if n == 3 else None  # Stop pressed during batch 3
    part = sweep(app, cancel=stop)["contract_coverage"]
    assert part["investigated"] < N_OK and 0 < part["pages_with_text"] < full
    assert part["pages_with_text"] == sum(p["doc_text_pages"][d] for d in p["investigable"][: part["investigated"]])


def test_b2_a_withdrawn_grant_skips_the_correction_retry(monkeypatch):
    calls: list[int] = []
    real = chat_agentic.ChatInvestigation.correct
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "correct", lambda self, *a, **k: (calls.append(1), real(self, *a, **k))[1])

    def run(withdraw_at_correction: bool):
        calls.clear()
        state = {"n": 0, "after_batches": None, "taken": False}

        def allowed_now():
            state["n"] += 1
            if state["n"] == 20:  # 19 batches, then the late check; the next call is the one before the consolidation's correction
                state["after_batches"] = len(calls)
            if state["n"] >= 21 and withdraw_at_correction:
                return ALLOWED - {IDS[0]}
            return ALLOWED

        sweep(App(synthesis="bad"), allowed_now=allowed_now)
        return len(calls) - state["after_batches"]

    assert run(False) >= 1  # a bad consolidation is corrected once while every grant stands
    assert run(True) == 0  # a grant withdrawn meanwhile: no correction request is sent


def test_b2_every_message_holding_the_job_is_replaced(chat_lane):
    convo = chat.create_conversation()["id"]
    _out, job = started(convo, chat_lane)
    again = chat.ask(convo, QUESTION, allowed_document_ids=ALLOWED, model="claude", asker_user_id="u1")  # a mirroring placeholder
    assert again["contract_job"]["job_id"] == job
    chat_contract_jobs.run_job(job, provider=chat_lane)
    held = [m for m in chat.get_messages(convo, allowed_document_ids=ALLOWED) if m["role"] == "assistant"]
    assert len(held) == 2 and all(m["answer_type"] == "generated" and m["text"].startswith("Coverage") for m in held)


_SWEEP = [
    "Identify every contract file in the project database, investigate the entire contract, explain how it is divided, summarize each schedule "
    "and attachment, and provide the major contractual obligations, milestones and interdependencies with detailed source references.",
    "Investigate the whole contract and explain how it is structured, with its schedules and attachments.",
    "Read every contract document and give me an overview of the parts, milestones and interdependencies.",
    "Go through all the contract files and tell me how the contract is organized, summarizing each schedule.",
    "Analyze the complete contract, break it down by part, and list the contradictions between its attachments.",
    "List all contract documents in the library and summarize each one with its obligations and milestones.",
    "Review the full contract and describe its structure, appendices and interdependencies.",
    "Examine each contract schedule and attachment and give a comprehensive summary with source references.",
    "Study all of the contractual documents and explain how they are divided into parts and annexes.",
    "Give a comprehensive review of every contract file, including the major obligations and contradictions.",
]
_NO_SWEEP = [
    "Find all contract clauses on liquidated damages and summarize them",
    "Review every contract obligation regarding insurance",
    "read the entire contract and tell me about the payment schedule",
    "Summarize all contract provisions concerning warranty periods.",
    "Read the whole contract and tell me the termination rights.",
    "List every contract obligation relating to spare parts.",
    "What does the entire contract say about liquidated damages?",
    "How many contract documents are there?",
    "Summarize the paint requirements in the specification.",
    "Check each contract clause about force majeure and explain it.",
    "Find all contract terms on retention and summarize the milestones for it.",
]


@pytest.mark.parametrize("q", _SWEEP)
def test_s1_whole_collection_questions_sweep(q):
    assert chat_contracts.asks(q)


@pytest.mark.parametrize("q", _NO_SWEEP)
def test_s1_one_topic_questions_go_to_the_ordinary_path(q):
    assert not chat_contracts.asks(q)


@pytest.mark.parametrize("q", ["tell me about the whole contract", "Tell me about the entire contract.", "Can you tell me about the complete contract?",
                               "please tell me about the whole contract"])
def test_a_bare_whole_contract_request_starts_the_sweep(q):
    assert chat_contracts.asks(q)


@pytest.mark.parametrize("q", ["tell me about the entire contract regarding insurance", "tell me about the whole contract and the payment terms",
                               "tell me about the whole contract concerning spare parts", "tell me about the complete contract on ZQ-100 pumps"])
def test_a_whole_contract_request_with_a_topic_stays_on_the_ordinary_path(q):
    assert not chat_contracts.asks(q)


# ------------------------------------------------------------------ tidy: repeats once, every batch document opened, spread

def test_t1_a_repeated_quotation_is_shortened_but_its_source_stays():
    words = "ZQ schedule A governs the order of precedence."
    text = (f'Order: [S1 "{words}"] and again [S1 "{words.lower()}"] then [S2 "{words}"] [S1: "{words}"] '
            f'and shown \u201c{words}\u201d [S1] and a value \u201c15.5 barg\u201d [S1] \u201c15.5 barg\u201d [S1]')
    out, n = chat_contracts.dedupe_quotes(text)
    assert n == 3 and f'[S2 "{words}"]' in out and out.count(f'"{words}"') == 2 and "(quoted above) [S1]" in out
    assert out.count("[S1") == 6 and out.count("15.5 barg") == 2  # every reference stays; a short value is kept in its sentence


def test_t2_a_batch_document_with_text_is_always_opened_even_if_the_app_never_searches():
    result = sweep(LazyApp())
    cov = result["contract_coverage"]
    assert cov["investigated"] == N_OK and cov["not_opened"] == 0 and cov["no_text"] == N_NO_TEXT and chat_contracts.balanced(cov)
    assert cov["pages_read"] >= N_OK


def test_t3_a_document_with_no_text_is_disclosed_as_no_text_and_never_investigated():
    result = sweep(App())
    cov = result["contract_coverage"]
    assert cov["no_text"] == N_NO_TEXT and "no readable text" in result["answer"] and chat_contracts.balanced(cov)


def test_t4_the_final_answer_states_a_quotation_once_and_the_counts_stay_true():
    result = sweep(App())
    body = result["answer"]
    assert any("repeated quotation" in n for n in result["notices"])
    assert body.count(quote("c000")) == 1  # stated once, though both the consolidation and the batch report give it
    cov = result["contract_coverage"]
    assert cov["investigated"] == N_OK and cov["cited"] >= 1 and chat_contracts.balanced(cov)


def test_t5_a_very_large_document_is_seeded_across_its_page_range(monkeypatch):
    big = "XW-BIG"
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','2026-12-07T00:00:00Z',1200)", (big, "INV-XW.pdf", "b" * 64, big))
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES (?,?,'rules')", (big, "CONTRACT_DOCUMENT"))
        for pg in range(1, 1201, 100):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (big, pg, f"XW pump page {pg}", 20))

    def search(query, *, allowed_document_ids=frozenset(), **_kw):
        return {"hits": [{"document_id": big, "page_start": pg, "page_end": pg, "text": f"XW pump page {pg}"} for pg in range(1, 1201, 100)]}

    monkeypatch.setattr("app.search.search", search)
    run = chat_agentic.ChatInvestigation("seed", QUESTION, readable=frozenset({big}), selected=frozenset({big}), provider=None)
    chat_contracts._seed(run, [big], QUESTION)
    pages = sorted(s["page_start"] for s in run.sources)
    assert len(pages) == chat_contracts.SPREAD_BANDS and pages[0] <= 200 and pages[-1] > 1000


# ------------------------------------------------------------------ review round: honest counts, size, stop, switch off

def test_u1_a_lazy_app_opened_by_code_is_told_apart_from_searched_further():
    cov = sweep(LazyApp())["contract_coverage"]
    assert cov["investigated"] == N_OK and cov["searched_further"] == 0 and cov["not_opened"] == 0
    text = sweep(LazyApp())["answer"]
    assert "111 opened (some of their text was given to the app" in text and "0 of them searched or read further" in text
    assert "opening is not reading" in text and "0 read through" in text
    assert sweep(App())["contract_coverage"]["searched_further"] >= 0


def test_u2_pages_given_never_exceed_pages_with_text_and_the_partial_sentence_only_when_short():
    result = sweep(App())
    cov = result["contract_coverage"]
    assert 0 < cov["pages_read"] <= cov["pages_with_text"] and cov["pages_given"] == cov["pages_read"]
    assert cov["pages_available"] == cov["pages_with_text"] and cov["pages_read_through"] == 0  # nothing read through: reader off
    assert f"{cov['pages_available']} pages with text; text from {cov['pages_given']} of them was given to the app; 0 read through" in result["answer"]


def test_u3_the_consolidation_gets_every_cited_passage_and_discloses_what_it_left_out(monkeypatch):
    monkeypatch.setattr("app.agentic_rag.ROUND_CHARS", 3000)
    app = App()
    result = sweep(app)
    syn = next(s for s in app.seen if s.get("synthesis"))
    assert syn["dump"].count("contract document:") < N_OK * 2  # not every handed-over passage
    assert any("not cited by them were not sent" in n for n in result["notices"])
    assert result["contract_coverage"]["balanced"]


def test_u4_seeding_stops_on_stop_and_on_its_time_cap():
    run = chat_agentic.ChatInvestigation("seed2", QUESTION, readable=frozenset(IDS), selected=frozenset(IDS), provider=None)
    stop = threading.Event()
    stop.set()
    chat_contracts._seed(run, IDS[:6], QUESTION, stop)
    assert not run.sources
    chat_contracts._seed(run, IDS[:6], QUESTION, None, max_seconds=0)
    assert not run.sources
    chat_contracts._seed(run, IDS[:3], QUESTION, None)
    assert {s["document_id"] for s in run.sources} == set(IDS[:3])


def test_u5_with_the_switch_off_the_answer_is_the_old_one(monkeypatch):
    monkeypatch.setattr(settings, "chat_contract_sweep_tidy_enabled", False)
    app = App()
    result = sweep(app)
    text = result["answer"]
    assert "pages with text; the app was given" not in text and "documents opened:" not in text and "Pages:" not in text
    assert f"({result['contract_coverage']['pages_with_text']} pages with text)." in text
    syn = next(s for s in app.seen if s.get("synthesis"))
    assert "ONCE" not in syn["dump"] and "(quoted above)" not in text and not any("repeated quotation" in n or "not sent to the consolidating" in n for n in result["notices"])


def test_u6_a_repeat_differing_only_in_case_or_spacing_is_shortened():
    words = "ZQ Schedule B   lists the milestone dates."
    out, n = chat_contracts.dedupe_quotes(f'First “{words}” [S3] then “zq schedule b lists the  milestone dates.” [S3]')
    assert n == 1 and out.endswith("(quoted above) [S3]") and out.count("milestone") == 1

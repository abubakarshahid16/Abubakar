"""Agentic investigation of a technical query through the connected Claude app (owner's direction, 2 Dec 2026; `technical_query_agent`).
Invented documents and invented queries only; the app is played by a scripted provider (no model, no network, no file queue).

Acceptance points, written before the module:
  G1 the loop runs Claude's tool calls: a search (and a search again), a whole clause WITH its parent and neighbours, a document opened
     by the number a passage names, earlier approved COMPANY replies; every source handed over is first kept as a proposed source of
     the query (verbatim on its pages), so the reply may cite it;
  G2 the first `finish` is answered with a challenge; the second ends it; the points and the unanswered ones are kept;
  G3 only documents the person may read are ever searched, read, opened or handed over (an unreadable or held-out document, an
     attachment: never); nothing of them in any request;
  G4 every request declares exactly the documents its material carries, AFTER the query's consent record holds them; each counted;
  G5 limits adapt to the question (rounds grow with its points), time runs out, two empty rounds end it, the person can stop it, a
     refused request ends it with the reason; what was found stands;
  G6 the draft route: with nothing ticked on the app lane the investigation runs first, the reply is written from its sources first
     (none cut by the fixed passage count), and the marks say the requests used and the points left unanswered; with the way-back
     switch off it never runs.
"""

from __future__ import annotations

import json
import threading

import pytest

from app import claude_approved, db, technical_query_agent as TA, technical_query_auto
from app import technical_queries as tq
from app import technical_query_claude as C
from app.access import AccessScope
from app.api import technical_queries as api
from app.config import settings
from tests.test_technical_queries import hold_contract
from tests.test_tq_g_feature_off import REVIEWER, draft_ready, storage  # noqa: F401 - storage: the autouse database fixture

SPEC = (
    "7 Mechanical seals\n"
    "7.1 General\nSeals shall be of the cartridge type.\nEach seal shall be supplied with its own gland plate.\n"
    "7.2 Flush plan\nThe flush plan shall be Plan 53B for hazardous service.\nThe barrier fluid shall be as INV-STD-200 requires.\n"
    "7.3 Testing\nEvery seal shall be tested at the vendor works before shipment.\nThe test record shall be submitted."
)
STANDARD = "5 Barrier fluid\n5.1 Selection\nThe barrier fluid shall be a synthetic oil of grade 32.\nWater based fluids are not allowed."
REPLY = "Reply to the contractor\nPlan 53B is accepted with a synthetic oil barrier fluid as earlier approved."


def _doc(doc: str, filename: str, text: str, *, role: str | None = None, number: str | None = None) -> None:
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','x',1)", (doc, filename, doc.encode().hex().ljust(64, "0")[:64], filename))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)", (doc, text, len(text)))
        conn.execute("INSERT OR REPLACE INTO document_classification(document_id,document_role,document_number,suggested_by) "
                     "VALUES (?,?,?,'rules')", (doc, role, number))  # fmt: skip


@pytest.fixture
def library(monkeypatch):
    """A query and an invented library: a spec (contract), the standard it names, an earlier approved reply, a document the person
    may not read and one held out. The search is a plain word search over the pages (the real one needs the local models)."""
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _doc("spec", "INV-SPEC-100.pdf", SPEC, role="CONTRACT_DOCUMENT", number="INV-SPEC-100")
    _doc("std", "INV-STD-200.pdf", STANDARD, number="INV-STD-200")
    _doc("reply", "INV-TQ-0001-reply.pdf", REPLY)
    _doc("secret", "INV-STD-999.pdf", "Barrier fluid grade 46 is required.", number="INV-STD-999")
    _doc("held", "INV-STD-777.pdf", "Barrier fluid grade 68 is required.", number="INV-STD-777")
    with db.connect() as conn:
        from app import correspondence_store

        correspondence_store.ensure(conn)
        conn.execute("INSERT INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,recognised_at) "
                     "VALUES ('reply','TQ','INV-TQ-1','1','approved','pages','t','x')")  # fmt: skip
    monkeypatch.setattr(technical_query_auto, "_held_out", lambda: frozenset({"held"}))

    def search(query, *, limit=8, allowed_document_ids=frozenset(), **_kw):
        words = [w.lower() for w in query.split() if len(w) > 3]
        hits = []
        with db.connect() as conn:
            for r in conn.execute("SELECT document_id, text FROM pages"):
                if r["document_id"] not in allowed_document_ids:
                    continue
                for line in r["text"].splitlines():
                    if any(w in line.lower() for w in words):
                        hits.append({"document_id": r["document_id"], "page_start": 1, "page_end": 1, "text": line, "rerank_score": 1.0})
        return {"hits": hits[:limit]}

    monkeypatch.setattr("app.search.search", search)
    readable = frozenset({"d1", "spec", "std", "reply", "held"})  # "held" is in the scope list, but held out of every scope
    return tq.get(item["id"], "u1", False, True), readable  # with its confirmed wording


class App:
    """The connected Claude app, scripted: each round answers with the next list of tool calls; records what each request carried."""

    def __init__(self, rounds, on_round=None):
        self.rounds, self.seen, self.on_round = list(rounds), [], on_round

    def reason(self, packet, cancel=None):
        self.seen.append({"carried": claude_approved.carried(), "transcript": json.dumps(packet.messages), "step": packet.step})
        if self.on_round:
            self.on_round(len(self.seen))
        calls = self.rounds.pop(0) if self.rounds else []
        blocks = [{"type": "tool_use", "id": f"c{len(self.seen)}-{n}", "name": name, "input": inp} for n, (name, inp) in enumerate(calls)]
        return type("R", (), {"text": "", "content_blocks": tuple(blocks), "finish_reason": "tool_use" if blocks else "stop"})()


def _finish(points):
    return ("finish", {"points": points})


def _run(item, readable, app, **kw):
    question, _ = technical_query_auto.working(item)
    run = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=app, **kw)
    return run, run.run([])


# ------------------------------------------------------------------ G1, G2


def test_g1_g2_the_loop_searches_reads_whole_clauses_follows_a_number_looks_at_replies_and_is_challenged(library):
    item, readable = library
    app = App([
        [("search_library", {"query": "flush plan hazardous"})],
        [("search_library", {"query": "seal flush arrangement Plan"}), ("read_clause", {"document_id": "spec", "clause": "7.2"})],
        [("open_document", {"number": "INV-STD-200", "looking_for": "barrier fluid"})],
        [("earlier_replies", {"query": "Plan 53B barrier fluid"})],
        [_finish([{"point": "Which flush plan?", "sources": [1], "answered": True},
                  {"point": "Which barrier fluid?", "sources": [], "answered": False}])],
        [_finish([{"point": "Which flush plan?", "sources": [1], "answered": True},
                  {"point": "Which barrier fluid?", "sources": [5], "answered": True},
                  {"point": "Who witnesses the test?", "sources": [], "answered": False}])],
    ])  # fmt: skip
    run, result = _run(item, readable, app)
    assert result.stopped == "finished" and result.requests == 6 == result.rounds
    assert result.tools == {"search_library": 2, "read_clause": 1, "open_document": 1, "earlier_replies": 1}
    texts = [s["text"] for s in run.sources]
    assert any("Plan 53B" in t for t in texts)
    # the whole clause 7.2 and its neighbours: the parent 7, the clause before 7.1 and after 7.3
    assert any(t.startswith("7.2 Flush plan") for t in texts) and any(t.startswith("7.1 General") for t in texts)
    assert any(t.startswith("7.3 Testing") for t in texts)
    assert any("synthetic oil of grade 32" in t for t in texts)  # the standard the spec names, opened by its number
    assert any("as earlier approved" in t for t in texts)  # an earlier approved COMPANY reply
    assert "Before this ends, challenge your own conclusions" in app.seen[5]["transcript"]  # the first finish was challenged
    assert [p["answered"] for p in result.points] == [True, True, False]
    assert result.unanswered() == ["Who witnesses the test?"]
    marks = result.marks()
    assert marks[0].startswith("Investigated through the Claude app: 6 request(s) on the subscription (USD 0)")
    assert marks[1] == "Still unanswered after the investigation: Who witnesses the test?"
    with db.connect() as conn:  # every source is a proposed source of the query, found for the current wording
        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM query_evidence WHERE query_id=?", (item["id"],))}
    question, _ = technical_query_auto.working(item)
    assert all(rows[e]["evidence_state"] == "proposed" and rows[e]["found_for"] == technical_query_auto.key(question)
               for e in result.evidence_ids)  # fmt: skip
    assert all(app.seen[n]["step"] == TA.STEP for n in range(6))


# ------------------------------------------------------------------ G3, G4


def test_g3_g4_nothing_unreadable_ever_goes_and_every_request_is_declared_after_the_consent_record(library):
    item, readable = library
    app = App([
        [("read_clause", {"document_id": "secret", "clause": "1"}), ("open_document", {"number": "INV-STD-999"}),
         ("open_document", {"number": "INV-STD-777"}), ("search_library", {"query": "barrier fluid grade", "document_ids": ["secret", "held"]})],
        [("search_library", {"query": "barrier fluid grade"})],
        [_finish([])], [_finish([])],
    ])  # fmt: skip
    run, result = _run(item, readable, app)
    everything = " ".join(s["transcript"] for s in app.seen)
    assert "grade 46" not in everything and "grade 68" not in everything  # the unreadable and the held-out documents
    assert "no document you may read carries the number" in everything
    assert all(not (s["carried"] or frozenset()) & {"secret", "held"} for s in app.seen)
    # each request carried exactly the documents of the sources handed over before it
    assert app.seen[0]["carried"] == app.seen[1]["carried"] == frozenset()  # round 1 found nothing readable
    assert app.seen[2]["carried"] == app.seen[3]["carried"] == frozenset({"spec", "std", "reply"})
    with db.connect() as conn:
        recorded = [set(e["document_ids"]) for e in C.entries(conn, item["id"])]
    assert recorded == [{"spec", "std", "reply"}]  # recorded once, before the first request that carried them
    assert result.requests == 4


# ------------------------------------------------------------------ G5


def test_g5_rounds_grow_with_the_points_and_two_empty_rounds_end_it(library):
    assert TA.round_limit(1) == 9 and TA.round_limit(5) == 21 and TA.round_limit(40) == 24
    item, readable = library
    app = App([[("search_library", {"query": "nothing matches zzzz"})]] * 5)
    _run_, result = _run(item, readable, app)
    assert result.stopped == "two rounds brought nothing new" and result.requests == 2


def test_g5_time_runs_out_and_the_person_can_stop_it(library):
    item, readable = library
    now = [0.0]
    app = App([[("search_library", {"query": "flush plan"})]] * 9, on_round=lambda n: now.__setitem__(0, now[0] + 400))
    _r, timed = _run(item, readable, app, minutes=10, clock=lambda: now[0])
    assert timed.stopped == "its time ran out" and timed.requests == 2 and timed.evidence_ids
    question, _ = technical_query_auto.working(item)
    stopping = App([[("search_library", {"query": "flush plan"})]] * 9, on_round=lambda n: TA.stop(item["id"]) if n == 2 else None)
    run = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(), provider=stopping)
    assert run.run([]).stopped == "the person stopped it" and len(stopping.seen) == 2
    assert TA.stop(item["id"]) is False  # nothing running any more


def test_g5_a_refused_request_ends_it_with_the_reason_and_what_was_found_stands(library):
    item, readable = library
    from app import claude_spend

    class Refusing(App):
        def reason(self, packet, cancel=None):
            if len(self.seen) == 1:
                raise claude_spend.DocumentNotApproved("blocked", "a blocked document")
            return super().reason(packet, cancel)

    _r, result = _run(item, readable, Refusing([[("search_library", {"query": "flush plan"})]]))
    assert result.stopped == "a document may not be sent to the Claude app" and result.evidence_ids and result.requests == 2


# ------------------------------------------------------------------ G6


def _route(monkeypatch, item, readable, app, *, on=True):
    from app import claude_host, technical_query_pictures
    from app.aim_review import host_queue

    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(settings, "technical_query_agent_enabled", on)
    lane = settings.data_dir / "mcp_lane"
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    host_queue.touch_alive(lane)
    monkeypatch.setattr(claude_host, "HostProvider", lambda *a, **k: app)
    monkeypatch.setattr(technical_query_pictures, "enqueue", lambda *a, **k: False)
    sent = []

    def draft(question, **kw):
        from app import answer

        sent.append({"evidence": [e["id"] for e in kw["evidence"]], "at_least": answer._APP_PASSAGES.get()})
        first = kw["evidence"][0]
        return {"answer_type": "generated", "answer": "Plan 53B applies [S1].", "cited": [1], "model": "claude (through MCP) invented",
                "passages": [{"document_id": first["document_id"], "page_start": first["page_start"], "page_end": first["page_end"],
                              "text": first["exact_quote"]}]}  # fmt: skip

    monkeypatch.setattr(api.verified_passages, "answer", draft)
    question, _ = technical_query_auto.working(item)
    with db.connect() as conn:  # nothing kept by anyone: the automatic selection is one passage the search found for this wording
        conn.execute("UPDATE query_evidence SET evidence_state='proposed', supersession_state='unknown' WHERE query_id=?", (item["id"],))
        conn.execute("INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,"
                     "evidence_state,created_at,found_for,rank_score) VALUES ('found1',?,'spec',1,1,?,'hf','unknown','proposed','x',?,0.5)",
                     (item["id"], "The flush plan shall be Plan 53B for hazardous service.", technical_query_auto.key(question)))  # fmt: skip
    scope = AccessScope("u1", readable, capabilities=REVIEWER)
    return api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=[])), sent


def test_g6_the_draft_route_investigates_first_and_writes_from_its_sources(library, monkeypatch):
    item, readable = library
    app = App([[("read_clause", {"document_id": "spec", "clause": "7.2"})],
               [_finish([{"point": "Which flush plan?", "sources": [2], "answered": True}])],
               [_finish([{"point": "Which flush plan?", "sources": [2], "answered": True},
                         {"point": "Which grade?", "sources": [], "answered": False}])]])  # fmt: skip
    out, sent = _route(monkeypatch, item, readable, app)
    assert len(app.seen) == 3
    evidence = sent[0]["evidence"]
    with db.connect() as conn:
        first = conn.execute("SELECT exact_quote FROM query_evidence WHERE id=?", (evidence[0],)).fetchone()["exact_quote"]
    assert first.startswith("7.2 Flush plan")  # the source the final point names comes first
    assert sent[0]["at_least"] == len(evidence)  # no source the investigation read is cut by the fixed count
    with db.connect() as conn:
        unresolved = json.loads(conn.execute("SELECT unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC",
                                             (item["id"],)).fetchone()[0])  # fmt: skip
    assert any(u.startswith("Investigated through the Claude app: 3 request(s)") for u in unresolved)
    assert "Still unanswered after the investigation: Which grade?" in unresolved
    with db.connect() as conn:
        event = conn.execute("SELECT detail FROM query_events WHERE query_id=? AND event='investigated'", (item["id"],)).fetchone()
    assert json.loads(event["detail"])["requests"] == 3  # counts only in the history


def test_g6_with_the_way_back_switch_off_it_never_runs(library, monkeypatch):
    item, readable = library
    app = App([])
    _out, sent = _route(monkeypatch, item, readable, app, on=False)
    assert app.seen == [] and sent and sent[0]["at_least"] == 0
    assert threading.active_count() >= 1


# ------------------------------------------------------------------ through the real queue of the connected app


def test_the_rounds_travel_through_the_apps_task_queue_and_nothing_stays_on_disk(library, monkeypatch):
    """The same loop through `claude_host.HostProvider` and its file queue, a thread playing the app (as the MCP server hands it
    over): the tools are offered with their input shapes, the tool calls come back, the request files are removed after each round."""
    import time

    from app import claude_host
    from app.aim_review import host_queue

    item, readable = library
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    lane = settings.data_dir / "mcp_host"
    host_queue.touch_alive(lane)
    script = [
        {"text": "", "tool_calls": [{"name": "search_library", "input": {"query": "flush plan hazardous"}}]},
        {"text": "", "tool_calls": [{"name": "finish", "input": {"points": [{"point": "Plan?", "sources": [1], "answered": True}]}}]},
        {"text": "", "tool_calls": [{"name": "finish", "input": {"points": [{"point": "Plan?", "sources": [1], "answered": True}]}}]},
    ]  # fmt: skip
    seen, stop = [], threading.Event()

    def play():
        while not stop.is_set():
            req = host_queue.next_request(lane)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(lane, req["id"], json.dumps(script[min(len(seen), 3) - 1]), "invented-host-model")

    threading.Thread(target=play, daemon=True).start()
    try:
        question, _ = technical_query_auto.working(item)
        run = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(),
                               provider=claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=TA.STEP))  # fmt: skip
        result = run.run([])
    finally:
        stop.set()
    assert result.stopped == "finished" and result.requests == 3 and len(seen) == 3
    assert "read_clause" in seen[0]["instructions"] and "open_document" in seen[0]["instructions"]  # the tools are offered
    assert "Plan 53B" in seen[1]["material"]  # the search's result reached the next round
    assert not list((lane / "requests").glob("*.json")) and not list((lane / "answers").glob("*.json"))


def test_the_stop_route_needs_a_query_the_person_may_see_and_says_whether_one_was_running(library):
    from fastapi import HTTPException

    item, readable = library
    scope = AccessScope("u1", readable, capabilities=REVIEWER)
    assert api.stop_query_investigation(item["id"], scope) == {"stopped": False}
    with pytest.raises(HTTPException) as missing:
        api.stop_query_investigation("no-such-query", scope)
    assert missing.value.status_code == 404

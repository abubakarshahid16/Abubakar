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
    _doc("std", "INV-STD-200.pdf", STANDARD, role="COMPANY_STANDARD", number="INV-STD-200")
    _doc("note", "INV-NOTE-500.pdf", "Site note: barrier fluid drums are stored in shed 4.")  # a plain document: context only
    _doc("reply", "INV-TQ-0001-reply.pdf", REPLY)
    _doc("secret", "INV-STD-999.pdf", "Barrier fluid grade 46 is required.", number="INV-STD-999")
    _doc("held", "INV-STD-777.pdf", "Barrier fluid grade 68 is required.", number="INV-STD-777")
    with db.connect() as conn:
        from app import correspondence_store

        correspondence_store.ensure(conn)
        conn.execute("INSERT INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,recognised_at) "
                     "VALUES ('reply','TQ','INV-TQ-1','1','approved','pages','corr-5','x')")  # fmt: skip
    real_held = technical_query_auto._held_out
    monkeypatch.setattr(technical_query_auto, "_held_out", lambda item=None: frozenset({"held"}) | real_held(item))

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
    readable = frozenset({"d1", "spec", "std", "reply", "held", "note"})  # "held" is in the scope list, but held out of every scope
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
                  {"point": "Which barrier fluid?", "sources": [], "answered": False, "open_because": "paper_not_held"}])],
        [_finish([{"point": "Which flush plan?", "sources": [1], "answered": True},
                  {"point": "Which barrier fluid?", "sources": [5], "answered": True},
                  {"point": "Who witnesses the test?", "sources": [], "answered": False, "open_because": "paper_not_held"}])],
    ])  # fmt: skip
    run, result = _run(item, readable, app)
    assert result.stopped == "finished" and result.requests == 6 == result.rounds
    assert result.tools == {"search_library": 2, "read_clause": 1, "open_document": 1, "earlier_replies": 1}
    texts = [s["text"] for s in run.sources]  # the citable sources (contract, company standard, numbered reply)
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
    assert marks[0].startswith("Looked through the documents with the Claude app first: 6 question(s) to the Claude app, no cost;")
    assert marks[1] == "Still unanswered after the look-through: Who witnesses the test? (the paper that says it is not held)"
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
    # read as context too ("note", a plain document): declared and recorded like every document whose text goes
    assert app.seen[2]["carried"] == app.seen[3]["carried"] == frozenset({"spec", "std", "reply", "note"})
    with db.connect() as conn:
        recorded = [set(e["document_ids"]) for e in C.entries(conn, item["id"])]
    assert recorded == [{"spec", "std", "reply", "note"}]  # recorded once, before the first request that carried them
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
        conn.execute("INSERT OR IGNORE INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,"
                     "evidence_state,created_at,found_for,rank_score) VALUES ('found1',?,'spec',1,1,?,'hf','unknown','proposed','x',?,0.5)",
                     (item["id"], "The flush plan shall be Plan 53B for hazardous service.", technical_query_auto.key(question)))  # fmt: skip
    scope = AccessScope("u1", readable, capabilities=REVIEWER)
    return api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=[])), sent


def test_g6_the_draft_route_investigates_first_and_writes_from_its_sources(library, monkeypatch):
    item, readable = library
    app = App([[("read_clause", {"document_id": "spec", "clause": "7.2"})],
               [_finish([{"point": "Which flush plan?", "sources": [2], "answered": True}])],
               [_finish([{"point": "Which flush plan?", "sources": [2], "answered": True},
                         {"point": "Which grade?", "sources": [], "answered": False, "open_because": "paper_not_held"}])]])  # fmt: skip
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
    assert any(u.startswith("Looked through the documents with the Claude app first: 3 question(s)") for u in unresolved)
    assert "Still unanswered after the look-through: Which grade? (the paper that says it is not held)" in unresolved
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


# ------------------------------------------------------------------ reviews A and B of b6afb313, each fix tested first


def test_ra1_only_contracts_standards_and_numbered_replies_are_citable_the_rest_is_context(library):
    item, readable = library
    app = App([[("search_library", {"query": "barrier fluid drums shed"})], [_finish([])], [_finish([])]])
    run, result = _run(item, readable, app)
    assert any(c["document_id"] == "note" for c in run.context)  # read, as context
    assert all(s["document_id"] != "note" for s in run.sources)
    with db.connect() as conn:
        stored = {r[0] for r in conn.execute("SELECT document_id FROM query_evidence WHERE query_id=?", (item["id"],))}
    assert "note" not in stored  # never a proposed source, so never cited
    assert "context, not an authority" in app.seen[1]["transcript"]
    assert result.context_read >= 1 and "passage(s) read as context only" in result.marks()[0]


def test_ra1_under_a_benchmark_policy_only_authorities_are_searched_and_an_unnumbered_reply_is_out(library, monkeypatch):
    item, readable = library
    _doc("loose", "INV-loose-reply.pdf", "Barrier fluid grade 46 was approved in an earlier answer.", role="COMPANY_STANDARD")
    with db.connect() as conn:  # a recognised correspondence item with no number: could be the tested query's own answer
        conn.execute("INSERT INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,recognised_at) "
                     "VALUES ('loose','CFC',NULL,NULL,'approved','pages','corr-5','x')")  # fmt: skip
    monkeypatch.setattr(settings, "search_holdout_policy", "strict")
    app = App([[("search_library", {"query": "barrier fluid grade drums"})], [_finish([])], [_finish([])]])
    run, _result = _run(item, readable | {"loose"}, app)
    everything = " ".join(s["transcript"] for s in app.seen)
    assert "shed 4" not in everything and "grade 46" not in everything
    assert not run.context


def test_ra2_open_document_names_only_documents_it_declares_and_never_a_blocked_one(library, monkeypatch):
    item, readable = library
    from app import technical_query_material

    real = technical_query_material._blocked
    monkeypatch.setattr(technical_query_material, "_blocked", lambda conn, doc: doc == "std" or real(conn, doc))
    app = App([[("open_document", {"number": "INV-STD-200"}), ("open_document", {"number": "INV-NOTE-500"})], [_finish([])], [_finish([])]])
    run, _result = _run(item, readable, app)
    assert "document std" not in app.seen[1]["transcript"]  # the blocked one is never named
    assert "note" in app.seen[1]["carried"]  # the one named is declared with the request that names it
    with db.connect() as conn:
        assert "note" in set(C.entries(conn, item["id"])[-1]["document_ids"])


def test_ra4_a_blocked_document_is_never_stored_and_the_look_through_goes_on(library, monkeypatch):
    item, readable = library
    from app import technical_query_material

    monkeypatch.setattr(technical_query_material, "_blocked", lambda conn, doc: doc == "spec")
    app = App([[("search_library", {"query": "flush plan barrier fluid"})], [_finish([])], [_finish([])]])
    run, result = _run(item, readable, app)
    assert result.stopped == "finished" and all(s["document_id"] != "spec" for s in run.sources)
    with db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM query_evidence WHERE query_id=? AND document_id='spec'", (item["id"],)).fetchone()


def test_ra5_the_time_limit_is_checked_inside_a_round(library):
    item, readable = library
    now = [0.0]

    def slow_search(*a, **k):
        now[0] += 700
        return {"hits": []}

    import app.search

    app_ = App([[("search_library", {"query": "a"}), ("search_library", {"query": "b"})]])
    real = app.search.search
    app.search.search = slow_search
    try:
        _r, result = _run(item, readable, app_, minutes=10, clock=lambda: now[0])
    finally:
        app.search.search = real
    assert result.stopped == "its time ran out" and result.tools == {"search_library": 1}


def test_ra5_each_run_removes_only_its_own_stop_handle(library):
    item, readable = library
    question, _ = technical_query_auto.working(item)
    newer = threading.Event()

    def start_newer(n):
        if n == 1:  # a second run of the same query starts while this one runs
            with TA._STOPS_LOCK:
                TA._STOPS[item["id"]] = newer
    old = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(),
                           provider=App([[_finish([])], [_finish([])]], on_round=start_newer))  # fmt: skip
    old.run([])
    assert TA.stop(item["id"]) is True and newer.is_set()  # the newer run's handle survived the older run's end


def test_ra5_the_same_passage_is_stored_once(library):
    item, _readable = library
    passage = {"document_id": "spec", "page_start": 1, "page_end": 1, "text": "The flush plan shall be Plan 53B for hazardous service."}
    with db.connect() as conn:
        first = tq.store_found(conn, item["id"], passage, terms=[], found_for="k")
        second = tq.store_found(conn, item["id"], passage, terms=[], found_for="k", refresh=False)
        count = conn.execute("SELECT COUNT(*) FROM query_evidence WHERE query_id=? AND document_id='spec'", (item["id"],)).fetchone()[0]
    assert first["evidence_id"] == second["evidence_id"] and count == 1


def test_the_route_of_the_request_is_its_own_answer_and_is_asked_for_again_when_no_source_is_named(library):
    """Live score of 22 Dec 2026: the look-through searched the subject's words only and never found the plan the contract names for such a request."""
    route = {"request_kind": "asks for data another party holds", "handled_by": "the plan the contract names", "sources": [1]}
    app = App([[("search_library", {"query": "flush plan barrier fluid"})],
               [("finish", {"points": [], "route": route | {"sources": []}})], [("finish", {"points": [], "route": route})]])  # fmt: skip
    item, readable = library
    _r, result = _run(item, readable, app)
    assert "You named no source for the ROUTE" in app.seen[2]["transcript"]
    assert result.route == {"point": "asks for data another party holds: the plan the contract names", "sources": [1], "answered": False, "applies": []} and not result.points
    fresh = tq.get(item["id"], "u1", False, True)
    first = TA.draft_evidence(fresh, result, [])
    assert first[0]["id"] == result.evidence_ids[0] and "asks for data another party holds" in result.route_text(first)
    assert result.route_text([]) == ""  # its text is not among the reply's sources: nothing is told
    app = App([[("search_library", {"query": "flush plan barrier fluid"})], [("finish", {"points": [], "route": route})], [_finish([])]])
    _run(item, readable, app)
    assert "You named no source for the ROUTE" not in app.seen[2]["transcript"]
    for odd in ({"sources": 1}, {"sources": True}, {"sources": "1"}, {"sources": [99, True]}, "text", None, [1]):
        app = App([[("search_library", {"query": "flush plan barrier fluid"})], [("finish", {"points": 3, "route": odd})], [_finish([])]])
        _r, result = _run(item, readable, app)
        assert result.route is None and result.stopped == "finished"


def test_a_look_through_that_breaks_off_by_an_error_is_tried_once_more(library, monkeypatch):
    item, readable = library
    app = App([[("search_library", {"query": "flush plan barrier fluid"})], [_finish([{"point": "Plan?", "sources": [1], "answered": True}])], [_finish([])]])
    real, broken = app.reason, [1]

    def reason(packet, cancel=None):
        if broken and broken.pop():
            raise KeyError("x")
        return real(packet, cancel)

    app.reason = reason
    result = TA.investigate_for_draft(item["id"], item, "Which flush plan?", [], allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=app)
    assert result.stopped == "finished" and not broken


def test_ra6_two_finish_calls_in_one_round_still_get_the_challenge_and_an_early_stop_says_no_point_check(library):
    item, readable = library
    app = App([[_finish([{"point": "x" * 500, "sources": [], "answered": False, "open_because": "paper_not_held"}]), _finish([])], [_finish([])]])
    _r, result = _run(item, readable, app)
    assert len(app.seen) == 2 and "challenge your own conclusions" in app.seen[1]["transcript"]
    stopped_early = App([[("search_library", {"query": "zzzz nothing"})]] * 3)
    _r, early = _run(item, readable, stopped_early)
    assert "No point-by-point check was made" in " ".join(early.marks())
    assert TA._points({"points": [{"point": "y" * 500, "sources": [], "answered": False, "open_because": "paper_not_held"}]}, 0)[0]["point"].endswith(" [cut]")


def test_ra7_a_clause_number_is_short(library):
    item, readable = library
    run = TA.Investigation(item["id"], "q", allowed=readable, attachment_documents=frozenset(), provider=None)
    with db.connect() as conn:
        assert run.tool_clause(conn, {"document_id": "spec", "clause": "1." * 20 + "1"}).startswith("a clause is asked by its number")


def test_rb3_a_source_is_sent_once_per_request_and_results_name_it_by_number(library):
    item, readable = library
    app = App([[("search_library", {"query": "flush plan hazardous"})], [("search_library", {"query": "flush plan hazardous"})],
               [_finish([])], [_finish([])]])  # fmt: skip
    _run(item, readable, app)
    last = app.seen[2]["transcript"]
    assert last.count("for hazardous service") == 1  # once, in SOURCES; the two results name it by number
    assert "(in SOURCES)" in last and all(len(s["transcript"]) < TA.ROUND_CHARS * 2 for s in app.seen)


def test_rb2_rb4_rb5_through_the_route_drafting_status_first_failure_and_a_stop_mid_round(library, monkeypatch):
    from fastapi import HTTPException

    from app import claude_host, technical_query_jobs

    item, readable = library
    seen = {}

    def busy(n):
        seen.setdefault("drafting", item["id"] in technical_query_jobs._DRAFTING_NOW)
        seen.setdefault("progress", TA.progress(item["id"]))
        if n == 2:  # the person presses Stop while the second question waits
            seen["stop"] = api.stop_query_investigation(item["id"], AccessScope("u1", readable, capabilities=REVIEWER))

    app = App([[("search_library", {"query": "flush plan"})]] * 5, on_round=busy)
    _out, sent = _route(monkeypatch, item, readable, app)
    assert seen["drafting"] is True and seen["progress"]["running"] is True
    assert seen["stop"] == {"stopped": True} and len(app.seen) == 2 and sent  # stopped, then the reply was written
    assert TA.progress(item["id"])["running"] is False

    class Down(App):
        def reason(self, packet, cancel=None):
            raise claude_host.HostRefused("claude_mcp: the connected Claude app did not answer in time")

    drafts_before = len(tq.get(item["id"], "u1", False, True)["drafts"])
    with pytest.raises(HTTPException) as down:
        _route(monkeypatch, item, readable, Down([]))
    assert down.value.status_code == 503
    assert len(tq.get(item["id"], "u1", False, True)["drafts"]) == drafts_before  # nothing written


def test_rb1_under_operational_the_querys_own_answer_never_reaches_a_tool_result_or_the_sent_evidence(library, monkeypatch):
    """Review B of b6afb313, blocking: the tested query's OWN answer (every document of its number, any state) is out of every tool
    and of the evidence the reply is written from, as in the evidence job (`technical_query_auto._held_out(item)`)."""
    item, readable = library
    _doc("own", "INV-CFC-00042-reply.pdf", "Reply: the barrier fluid shall be synthetic oil grade 22 for this pump.",
         role="COMPANY_STANDARD", number="INV-CFC-00042")  # fmt: skip
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_key='INV-CFC-42', ref_type='CFC', ref_number='42' WHERE id=?", (item["id"],))
        conn.execute("INSERT INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,recognised_at,"
                     "numbers) VALUES ('own','CFC','INV-CFC-42','42','approved','pages','corr-5','x','INV-CFC-42')")  # fmt: skip
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    item = tq.get(item["id"], "u1", False, True)
    app = App([[("search_library", {"query": "barrier fluid synthetic oil grade"}), ("open_document", {"number": "INV-CFC-00042"}),
                ("read_clause", {"document_id": "own", "clause": "1"}), ("earlier_replies", {"query": "barrier fluid grade"})],
               [_finish([{"point": "Fluid?", "sources": [1], "answered": True}])],
               [_finish([{"point": "Fluid?", "sources": [1], "answered": True}])]])  # fmt: skip
    out, sent = _route(monkeypatch, item, readable | {"own"}, app)
    everything = " ".join(s["transcript"] for s in app.seen)
    assert "grade 22" not in everything and "INV-CFC-00042-reply" not in everything
    assert all("own" not in (s["carried"] or ()) for s in app.seen)
    with db.connect() as conn:
        sent_docs = {r[0] for r in conn.execute(f"SELECT document_id FROM query_evidence WHERE id IN ({','.join('?' * len(sent[0]['evidence']))})",
                                                sent[0]["evidence"])}  # fmt: skip
    assert "own" not in sent_docs


# ------------------------------------------------------------------ stored drawing tags in the look-through (next increment)


def _tag(doc: str, tag: str, kind: str = "equipment") -> None:
    from app import drawing_tags as D

    with db.connect() as conn:
        D.ensure(conn)
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        conn.execute("INSERT INTO drawing_tags(document_id,file_sha256,page_no,tag,norm,kind,x0,y0,x1,y1,how) VALUES (?,?,1,?,?,?,10,20,30,40,?)",
                     (doc, sha, tag, D.norm(tag), kind, D.FROM_TEXT))  # fmt: skip
        conn.execute("INSERT OR REPLACE INTO drawing_tag_reads(document_id,file_sha256,version,pages_read,pages_no_text,tags,state,read_at,"
                     "drawing) VALUES (?,?,?,1,0,1,'read','x',1)", (doc, sha, D.READ_VERSION))  # fmt: skip


def test_d1_a_tag_the_query_names_is_given_as_context_from_the_stored_drawing_tags_never_a_source(library):
    item, readable = library
    _doc("pid", "INV-PID-0100.pdf", "P&ID", role="CONTRACT_DOCUMENT", number="INV-PID-0100")  # a contract drawing: still context
    _tag("pid", "P-101A")
    _tag("secret", "P-101A")  # a drawing the person may not read: never shown
    app = App([[("open_document", {"number": "P-101A"}), ("search_library", {"query": "seal for P-101A"})], [_finish([])], [_finish([])]])
    question = "1. Which seal flush plan applies to pump P-101A?"
    run = TA.Investigation(item["id"], question, allowed=readable | {"pid"}, attachment_documents=frozenset(), provider=app)
    run.run([])
    first = app.seen[0]["transcript"]
    assert "P-101A (looks like an equipment tag) found on the drawing at x 10-30, y 20-40 of page 1" in first
    assert "a tag on a drawing, context, not an authority" in first and "document secret" not in first
    assert all(s["document_id"] != "pid" for s in run.sources)  # never an S source
    assert "pid" in app.seen[0]["carried"]  # declared like every document whose words go
    assert "No document carries the number 'P-101A'; it is a tag on these drawings" in app.seen[1]["transcript"]
    with db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM query_evidence WHERE query_id=? AND document_id='pid'", (item["id"],)).fetchone()



@pytest.mark.parametrize("policy", ["operational", "strict"])
def test_d2_under_a_benchmark_policy_a_tag_on_the_querys_own_answer_is_never_given(library, monkeypatch, policy):
    """Review of e7294840: the drawing that holds the tested query's own answer gives no tag place, under either policy."""
    item, readable = library
    _doc("own-dwg", "INV-CFC-00042-sketch.pdf", "P&ID", role="CONTRACT_DOCUMENT", number="INV-CFC-00042")
    _tag("own-dwg", "P-101A")
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_key='INV-CFC-42', ref_type='CFC', ref_number='42' WHERE id=?", (item["id"],))
        conn.execute("INSERT INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,recognised_at,"
                     "numbers) VALUES ('own-dwg','CFC','INV-CFC-42','42','approved','pages','corr-5','x','INV-CFC-42')")  # fmt: skip
    monkeypatch.setattr(settings, "search_holdout_policy", policy)
    item = tq.get(item["id"], "u1", False, True)
    run = TA.Investigation(item["id"], "Which seal for P-101A?", allowed=readable | {"own-dwg"}, attachment_documents=frozenset(),
                           provider=None, item=item)  # fmt: skip
    with db.connect() as conn:
        assert run.tag_places(conn, "Which seal for P-101A?") == []


def test_d3_a_tag_context_document_is_in_the_querys_consent_record(library):
    item, readable = library
    _doc("pid", "INV-PID-0100.pdf", "P&ID", number="INV-PID-0100")
    _tag("pid", "P-101A")
    app = App([[_finish([])], [_finish([])]])
    run = TA.Investigation(item["id"], "1. Which seal for pump P-101A?", allowed=readable | {"pid"}, attachment_documents=frozenset(),
                           provider=app, user_id="u1")  # fmt: skip
    run.run([])
    with db.connect() as conn:
        recorded = set().union(*(set(e["document_ids"]) for e in C.entries(conn, item["id"])))
    assert "pid" in recorded  # recorded before the first request that carried its tag place


def test_d4_a_tag_lookup_says_how_many_drawings_were_not_read_for_tags_yet(library):
    """Second review of #2057: the look-through never let a tag's absence pass silently while drawings were still unread (rule 4)."""
    item, readable = library
    _doc("pid", "INV-PID-0100.pdf", "P&ID", role="CONTRACT_DOCUMENT", number="INV-PID-0100")
    _tag("pid", "P-101A")
    _doc("pid-unread", "INV-PID-0200.pdf", "P&ID", role="CONTRACT_DOCUMENT", number="INV-PID-0200")  # a drawing not read yet
    app = App([[("open_document", {"number": "P-777Z"}), ("search_library", {"query": "seal for P-101A"}),
                ("open_document", {"number": "INV-PID-0100"})], [_finish([])], [_finish([])]])  # fmt: skip
    run = TA.Investigation(item["id"], "1. Which seal flush plan applies to pump P-101A?", allowed=readable | {"pid", "pid-unread"},
                           attachment_documents=frozenset(), provider=app)  # fmt: skip
    run.run([])
    said = "1 drawing(s) not read for tags yet: a tag not found here may still stand on them"
    assert f"TAGS ON DRAWINGS: {said}." in app.seen[0]["transcript"]  # the opening message, for the tag the query names
    later = app.seen[1]["transcript"].replace("\\n", "\n")  # the rounds travel JSON-encoded
    assert f"no document you may read carries the number 'P-777Z' (it may not be held here)\n({said})" in later
    assert later.count(f"({said})") == 2  # the tag search too; opening a document by its NUMBER names no tag: nothing said
    with db.connect() as conn:
        assert run.tag_places(conn, "the seal flush plan") == [] and run.tags_unread is None  # no tag named: nothing to say


def test_d5_with_every_drawing_read_nothing_is_said(library):
    item, readable = library
    _doc("pid", "INV-PID-0100.pdf", "P&ID", role="CONTRACT_DOCUMENT", number="INV-PID-0100")
    _tag("pid", "P-101A")
    run = TA.Investigation(item["id"], "Which seal for P-101A?", allowed=readable | {"pid"}, attachment_documents=frozenset(), provider=None)
    with db.connect() as conn:
        assert run.tag_places(conn, "Which seal for P-101A?") and run.tags_unread is None


def test_the_plans_the_contract_names_are_listed_and_a_route_that_names_none_is_asked_about_once(library, monkeypatch):
    """Scores of 22 Dec 2026: the app named a believable route it had words for, and never opened the plan the contract names."""
    from app import technical_query_routes as R

    item, readable = library
    entry = {"name": "Widget Handover Plan", "count": 2, "document_id": sorted(readable)[0], "document": "Invented Scope", "page": 9, "words": "shall use it"}
    monkeypatch.setattr(R, "named", lambda contracts: [entry])
    search = [("search_library", {"query": "flush plan barrier fluid"})]
    other = {"request_kind": "asks for data", "handled_by": "a check of the data", "sources": [1]}
    in_kind = other | {"request_kind": "a question on the Widget Handover Plan"}
    for route, asked in ((other, True), (in_kind, True), (other | {"handled_by": "the Widget  handover Plan"}, False)):
        app = App([search, [("finish", {"points": [], "route": route})], [_finish([])]])
        _r, result = _run(item, readable, app)
        assert "Widget Handover Plan (named 2 times; Invented Scope, page 9)" in app.seen[0]["transcript"]
        assert ("names none of the plans" in app.seen[2]["transcript"]) is asked and result.stopped == "finished"
        assert result.route_documents == (frozenset() if route is other else {entry["document_id"]})
    # a listed way the answer leaves out is named in the challenge; one it names is not asked about again
    monkeypatch.setattr(R, "named", lambda contracts: [entry, entry | {"name": "Gadget Release Procedure"}])
    for handled, asked in (("the Widget Handover Plan", "gadget release procedure"), ("the Widget Handover Plan and the Gadget Release Procedure", None)):
        app = App([search, [("finish", {"points": [], "route": other | {"handled_by": handled}})], [_finish([])]])
        _run(item, readable, app)
        assert (f"does not name these ways the contract lists: {asked}. Think" in app.seen[2]["transcript"]) if asked else ("does not name these ways" not in app.seen[2]["transcript"])
    monkeypatch.setattr(R, "named", lambda contracts: [entry])
    # each plan that applies is told to the writer on its own line; odd values are left out
    both = other | {"handled_by": "first way. " + "A long reason. " * 60 + "And the last way.", "applies": ["the Widget Handover Plan: ask through it", "", 3, "the Paint Procedure: submit a sample"]}
    app = App([search, [("finish", {"points": [], "route": both})], [_finish([])]])
    _r, result = _run(item, readable, app)
    told = result.route_text(TA.draft_evidence(tq.get(item["id"], "u1", False, True), result, []))
    assert "And the last way." in told
    assert "- the Widget Handover Plan: ask through it\n- the Paint Procedure: submit a sample" in told and "names every one of them" in told
    assert "names none of the plans" not in app.seen[2]["transcript"] and result.route_documents == {entry["document_id"]}
    # the last finish: the same route without its list keeps the list; an empty list, or another route, takes it away
    same = {k: v for k, v in both.items() if k != "applies"}
    for last, kept in ((same, 2), (both | {"applies": []}, 0), (same | {"handled_by": "Procedure C only"}, 0)):
        _r, result = _run(item, readable, App([search, [("finish", {"points": [], "route": both})], [("finish", {"points": [], "route": last})]]))
        assert len(result.route["applies"]) == kept
    monkeypatch.setattr(R, "named", lambda contracts: 1 / 0)  # a list that cannot be read never loses the look-through
    _r, result = _run(item, readable, App([search, [_finish([])], [_finish([])]]))
    assert result.stopped == "finished"


def test_two_queries_storing_sources_side_by_side_never_wait_for_each_other(library):
    """22 Dec 2026: one held the store lock and waited for the database, the other the reverse, until the database gave up after 30 s."""
    import threading
    import time

    item, _readable = library
    doc = "std"
    with db.connect() as conn:
        page = conn.execute("SELECT document_id,page_no,text FROM pages WHERE length(text) > 80 LIMIT 1").fetchone()
    doc, text = page["document_id"], page["text"]
    passage = {"document_id": doc, "page_start": page["page_no"], "page_end": page["page_no"]}
    holds, errors, began = threading.Event(), [], time.monotonic()

    def evidence_job():  # writes first, then stores
        try:
            with db.connect() as conn:
                conn.execute("UPDATE technical_queries SET updated_at=updated_at WHERE id=?", (item["id"],))
                holds.set()
                time.sleep(0.5)  # the other one is at its store now
                tq.store_found(conn, item["id"], passage | {"text": text}, terms=[], found_for="k")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def look_through():
        try:
            holds.wait(5)
            with db.connect() as conn:
                tq.store_found(conn, item["id"], passage | {"text": text[:70]}, terms=[], found_for="k", refresh=False)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    both = [threading.Thread(target=f) for f in (evidence_job, look_through)]
    [t.start() for t in both]
    [t.join(40) for t in both]
    assert not errors and time.monotonic() - began < 10


def test_a_conflict_is_said_only_with_both_requirements_and_what_is_still_asked_for_is_not_refused():
    from app import answer as A

    lead = " ".join(A._QUERY_REPLY_LEAD.split())
    assert 'Say "There is a conflict" ONLY when you cite BOTH requirements' in lead and "never proof that there is one" in lead
    assert "always when the information required asks for what the decision depends on" in lead


def test_the_look_through_gives_the_database_back_after_each_source(library):
    item, readable = library
    run = TA.Investigation(item["id"], "a question", allowed=readable, attachment_documents=frozenset(), provider=None)
    with db.connect() as conn:
        page = conn.execute("SELECT document_id,page_no,text FROM pages WHERE length(text) > 80 LIMIT 1").fetchone()
        stored = run.store(conn, {"document_id": page["document_id"], "page_start": page["page_no"], "page_end": page["page_no"], "text": page["text"]})
        assert stored["evidence_id"] and not conn.in_transaction


def test_a_query_with_many_points_gets_all_its_look_ups_in_one_round(library):
    """23 Dec 2026: at most six a round made the app ask for the rest again, one whole request later."""
    item, readable = library
    many = [("search_library", {"query": f"barrier fluid {n}"}) for n in range(12)]
    app = App([many, [_finish([])], [_finish([])]])
    _run_, result = _run(item, readable, app)
    assert result.tools == {"search_library": 12} and result.requests == 3
    assert "not run in this round" not in app.seen[1]["transcript"]
    app = App([many + many[:6], [_finish([])], [_finish([])]])
    _run_, result = _run(item, readable, app)
    assert result.tools == {"search_library": 16} and "not run in this round (at most 16 a round)" in app.seen[1]["transcript"]


def _settled(points, route=True):
    return ("finish", {"points": points, **({"route": {"request_kind": "a flush plan", "handled_by": "clause 7.2", "sources": [1]}} if route else {})})


def test_after_the_first_finish_a_settled_look_through_ends_with_its_last_look_ups(library):
    """45 % of the look-through came after the first finish, three requests each time (9 queries, 23 Dec 2026)."""
    item, readable = library
    done = [{"point": "Which flush plan?", "sources": [1], "answered": True}]
    ask, more = [("search_library", {"query": "flush plan hazardous"})], [("search_library", {"query": "synthetic grade"}), ("read_clause", {"document_id": "spec", "clause": "7.3"})]
    app = App([ask, [_settled(done)], more, [_finish([])]])
    run, result = _run(item, readable, app)
    assert result.requests == 3 and result.stopped == "finished" and [p["point"] for p in result.points] == ["Which flush plan?"]
    assert any("grade 32" in s["text"] for s in run.sources) and any("7.3 Testing" in s["text"] for s in run.sources)
    assert len(result.evidence_ids) == len(run.sources)  # the one who decides gets them all


def test_what_only_the_app_can_say_after_its_last_look_ups_is_asked_for(library):
    """Reviews of 23 Dec 2026: a way found only then, a point said to stand in a paper not held that was opened then, a look-up not made, were lost."""
    item, readable = library
    done = {"point": "Which flush plan?", "sources": [1], "answered": True}
    ask, more = [("search_library", {"query": "flush plan hazardous"})], [("search_library", {"query": "synthetic grade"})]
    app = App([ask, [_settled([done], route=False)], more, [_settled([done])]])  # the way is named only after the challenge
    _run_, result = _run(item, readable, app)
    assert result.requests == 4 and result.route["sources"] == [1]
    for why in ("paper_not_held", "contractor_must_give", "not_searched_yet"):
        still = {"point": "Which barrier fluid?", "sources": [], "answered": False, "open_because": why}
        answered = {"point": "Which barrier fluid?", "sources": [2], "answered": True}
        app = App([ask, [_settled([done, still])], more, [_settled([done, answered])], [_settled([done, answered])]])
        _run_, result = _run(item, readable, app)
        assert result.requests == 4 and [p["answered"] for p in result.points] == [True, True], why
    app = App([ask, [_settled([done])], [("search_library", {"query": f"barrier fluid {n}"}) for n in range(18)], [_settled([done])]])
    _run_, result = _run(item, readable, app)
    assert result.requests == 4 and "not run in this round" in app.seen[3]["transcript"]


def test_a_picture_asked_for_in_the_last_round_is_shown_before_the_run_ends(library, monkeypatch):
    item, readable = library

    def look(self, name, inp):
        if name == "look_at_page":
            self._round_pictures = 1
            return "Picture 1", [{"type": "image", "source": {}}]
        return "nothing"

    monkeypatch.setattr(TA.Investigation, "run_tool", look)
    app = App([[_finish([])], [("look_at_page", {"document_id": "spec", "page": 1})], [_finish([])]])
    _run_, result = _run(item, readable, app)
    assert result.requests == 3


def test_the_papers_the_query_names_are_opened_before_the_first_request_within_the_persons_access(library, monkeypatch):
    item, readable = library
    asked = []
    monkeypatch.setattr("app.technical_query_named.readable_named", lambda conn, item, allowed, attached, **_kw: asked.append(allowed) or {"std": "INV-STD-200"})
    app = App([[_finish([])], [_finish([])]])
    TA.Investigation(item["id"], "What applies?", allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=app,
                     item={**item, "title_short": "Barrier fluid"}).run([])  # fmt: skip
    first = app.seen[0]["transcript"]
    assert TA.LOOKED_FIRST in first and "Documents carrying INV-STD-200" in first and "as earlier approved" in first
    assert {"std", "reply"} <= app.seen[0]["carried"] and not {"held", "secret"} & asked[0]
    assert "grade 46" not in first and "grade 68" not in first

    def broken(*_a, **_kw):
        raise ValueError("no")

    monkeypatch.setattr("app.technical_query_named.readable_named", broken)
    app = App([[_finish([])], [_finish([])]])
    _run_, result = _run(item, readable, app)
    assert result.stopped == "finished" and TA.LOOKED_FIRST not in app.seen[0]["transcript"]  # a help, never a reason to lose the look-through

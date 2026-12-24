"""The shared agentic retrieval loop used by AI Chat (`agentic_rag`, `chat_agentic`; owner priorities 1 and 7, 2 Dec 2026). Invented
documents and invented questions only; the connected Claude app is played by a scripted provider (no model, no network, no queue).

Acceptance points, written before the module:
  C1 a chat question over two invented documents is investigated and answered citing BOTH, every quote verified by code on its source;
     each source names its document's shown name and page; nothing of a document's text is logged;
  C2 a document the person may not read is never searched, read, opened or carried; it is reported as a count, never named;
  C3 a fabricated quote is caught: its point is removed and counted, Claude is asked ONCE to correct, a corrected answer is checked
     again; when every point fails, nothing is shown and the turn goes back to the existing chat path;
  C4 picked documents: nothing outside the selection is ever searched, read, opened or carried;
  C5 the gates: a file the owner marked in the block file is left out; the consent of an agentic answer counts only for a request to
     the connected app, never on the Claude API; the TQ loop's numbers are unchanged (its own file, `test_wp009_tq_agent.py`);
  C6 the way-back switch: off, `chat.ask` never reaches the loop and chat is as before; on, a several-document question takes it.
"""

from __future__ import annotations

import json
import logging

import pytest

from app import (
    agentic_rag,
    chat,
    chat_agentic,
    claude_app_lane,
    claude_approved,
    claude_host,
    db,
)
from app.config import settings

SPEC = (
    "7 Mechanical seals\n"
    "7.1 General\nSeals shall be of the cartridge type.\n"
    "7.2 Flush plan\nThe flush plan shall be Plan 53B for hazardous service.\nThe barrier fluid shall be as INV-STD-200 requires.\n"
    "7.3 Testing\nEvery seal shall be tested at the vendor works before shipment."
)
STANDARD = "5 Barrier fluid\n5.1 Selection\nThe barrier fluid shall be a synthetic oil of grade 32.\nWater based fluids are not allowed."
SECRET = "Barrier fluid grade 46 is required for every pump."
BLOCKED = "Barrier fluid grade 68 is required for every pump."


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "agentic.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    db.reset_connection()
    db.init_db()
    for doc, name, text, role, number in (
        ("ctr", "INV-SPEC-100.pdf", SPEC, "CONTRACT_DOCUMENT", "INV-SPEC-100"),
        ("std", "INV-STD-200.pdf", STANDARD, "COMPANY_STANDARD", "INV-STD-200"),
        ("secret", "INV-STD-999.pdf", SECRET, "COMPANY_STANDARD", "INV-STD-999"),
        ("blk", "INV-BLOCKED-300.pdf", BLOCKED, "COMPANY_STANDARD", "INV-BLOCKED-300"),
    ):
        with db.connect() as conn:
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','2026-12-02T00:00:00Z',1)", (doc, name, doc.encode().hex().ljust(64, "0")[:64], name))  # fmt: skip
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
                (doc, text, len(text)),
            )
            conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,suggested_by) VALUES (?,?,?,'rules')",
                         (doc, role, number))  # fmt: skip

    def search(query, *, limit=8, allowed_document_ids=frozenset(), **_kw):
        words = [w.lower() for w in query.split() if len(w) > 3]
        hits = []
        with db.connect() as conn:
            for r in conn.execute(
                "SELECT document_id, text FROM pages ORDER BY document_id"
            ):
                if r["document_id"] not in allowed_document_ids:
                    continue
                for line in r["text"].splitlines():
                    if any(w in line.lower() for w in words):
                        hits.append(
                            {
                                "document_id": r["document_id"],
                                "page_start": 1,
                                "page_end": 1,
                                "text": line,
                                "rerank_score": 1.0,
                            }
                        )
        return {"hits": hits[:limit]}

    monkeypatch.setattr("app.search.search", search)
    yield
    db.reset_connection()


ALL = frozenset(
    {"ctr", "std", "blk"}
)  # what the person may read ("secret" is outside their grants)


class App:
    """The connected Claude app, scripted. Each round answers with the next list of tool calls; a request with no tool allowed (the
    correction) answers `corrected`. Records what each request carried and what the app's send gate said for it."""

    def __init__(self, rounds, corrected=""):
        self.rounds, self.corrected, self.seen = list(rounds), corrected, []

    def reason(self, packet, cancel=None):
        with (
            claude_app_lane.app_request()
        ):  # the gate as the connected app's request asks it
            gate_app = claude_approved.refusal()
        self.seen.append({"carried": claude_approved.carried(), "transcript": json.dumps(packet.messages), "gate_app": gate_app,
                          "gate_api": claude_approved.refusal(), "final": packet.tool_choice == {"type": "none"},
                          "step": packet.step})  # fmt: skip
        if gate_app is not None:
            # the real app lane refuses what its send gate refuses (review A of #2259): a fake that answered anyway let a test pass
            # while the real loop would stop
            raise claude_host.HostRefused(f"refused by the send gate: {gate_app[0]}")
        if packet.tool_choice == {"type": "none"}:
            return type(
                "R",
                (),
                {"text": self.corrected, "content_blocks": (), "finish_reason": "stop"},
            )()
        calls = self.rounds.pop(0) if self.rounds else []
        blocks = [
            {
                "type": "tool_use",
                "id": f"c{len(self.seen)}-{n}",
                "name": name,
                "input": inp,
            }
            for n, (name, inp) in enumerate(calls)
        ]
        return type(
            "R",
            (),
            {
                "text": "",
                "content_blocks": tuple(blocks),
                "finish_reason": "tool_use" if blocks else "stop",
            },
        )()


def finish(text, points=()):
    return ("finish", {"answer": text, "points": list(points)})


GOOD = ('The contract asks for flush Plan 53B [S1 "The flush plan shall be Plan 53B for hazardous service"]. '
        'The company standard sets the barrier fluid [S2 "The barrier fluid shall be a synthetic oil of grade 32"].')  # fmt: skip
INVENTED = 'The contract also asks for welded seals [S1 "the seals shall be welded to the casing"].'


def two_document_rounds(answer_text=GOOD):
    return [
        [("search_library", {"query": "hazardous service", "document_ids": ["ctr"]})],
        [("search_library", {"query": "synthetic", "document_ids": ["std"]})],
        [
            finish(
                answer_text, [{"point": "flush plan", "sources": [1], "answered": True}]
            )
        ],
        [
            finish(
                answer_text, [{"point": "flush plan", "sources": [1], "answered": True}]
            )
        ],
    ]


def ask(
    app,
    question="what do the contract and the standard say about the barrier fluid?",
    **kw,
):
    kw.setdefault("allowed_document_ids", ALL)
    return chat_agentic.answer(question, provider=app, **kw)


# ------------------------------------------------------------------ C1


def test_c1_two_documents_cited_with_verified_quotes_and_named_sources(caplog):
    caplog.set_level(logging.DEBUG)
    app = App(two_document_rounds())
    result = ask(app)
    assert (
        result["answer_type"] == "generated" and result["retrieval_mode"] == "agentic"
    )
    from app import chat_presentation
    from app.schemas import AnswerResult

    shown = {**result, **chat_presentation.present(result), "question": "q"}
    assert (
        AnswerResult(**shown).answer_type == "generated"
    )  # the chat screen's own shape takes it
    assert {result["passages"][n - 1]["document_id"] for n in result["cited"]} == {
        "ctr",
        "std",
    }  # both documents cited
    assert (
        result["verification"]["verified"] == 2 == len(result["claims"])
        and result["claims_removed"] == 0
    )
    assert [p["filename"] for p in result["passages"]] == [
        "INV-SPEC-100.pdf",
        "INV-STD-200.pdf",
    ]  # the shown name, with its page
    assert all(p["page_start"] == 1 for p in result["passages"])
    assert (
        result["provider"] == "claude"
        and result["cost_usd"] == 0.0
        and "confidence" not in result
    )
    assert result["notices"][0].startswith(
        "Investigated with the Claude app: 4 question(s) to the app, no cost; 2 source(s) from 2"
    )
    assert (
        "Before this ends, challenge your own answer" in app.seen[3]["transcript"]
    )  # the first finish was challenged
    # each source is named by its kind and shown name in the request, and its text is sent once
    assert (
        "contract document: INV-SPEC-100.pdf (document ctr, page 1)"
        in app.seen[2]["transcript"]
    )
    assert (
        app.seen[3]["transcript"].count("synthetic oil of grade 32") == 1 + 1
    )  # once in SOURCES, once in the answer it quotes
    assert all(s["step"] == chat_agentic.STEP for s in app.seen)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert (
        "Plan 53B" not in logged and "synthetic oil" not in logged
    )  # no document text in any log line


# ------------------------------------------------------------------ C2


def test_c2_a_document_the_person_may_not_read_is_never_opened_and_is_only_counted():
    app = App([
        [("read_clause", {"document_id": "secret", "clause": "1"}), ("read_page", {"document_id": "secret", "page": 1}),
         ("search_library", {"query": "barrier fluid grade", "document_ids": ["secret"]}), ("open_document", {"number": "INV-STD-999"})],
        *two_document_rounds(),
    ])  # fmt: skip
    result = ask(app, selected=frozenset({"ctr", "std", "secret"}))
    everything = " ".join(s["transcript"] for s in app.seen)
    assert "grade 46" not in everything and "INV-STD-999.pdf" not in everything
    assert "not found among the documents you may read" in everything
    assert all("secret" not in (s["carried"] or frozenset()) for s in app.seen)
    shown = json.dumps(result)
    assert "secret" not in shown and "INV-STD-999" not in shown  # counted, never named
    assert (
        "1 picked document(s) you may not read were left out (not named)."
        in result["notices"]
    )


# ------------------------------------------------------------------ C3


def test_c3_a_fabricated_quote_is_removed_one_correction_is_asked_and_checked_again():
    app = App(
        two_document_rounds(GOOD + " " + INVENTED), corrected=GOOD + " " + INVENTED
    )  # the correction repeats it
    result = ask(app)
    assert [s["final"] for s in app.seen].count(
        True
    ) == 1  # ONE correction request, no tool allowed in it
    assert (
        "the seals shall be welded to the casing" in app.seen[-1]["transcript"]
    )  # it was told which point was removed
    assert result["claims_removed"] == 1 and "welded" not in result["answer"]
    assert any("welded" in p["text"] for p in result["removed_points"])
    assert result["verification"]["verified"] == 2

    fixed = App(two_document_rounds(GOOD + " " + INVENTED), corrected=GOOD)
    corrected = ask(fixed)
    assert (
        corrected["claims_removed"] == 0
        and "one correction asked after the check" in corrected["notices"][0]
    )


def test_c3_when_every_point_fails_nothing_is_shown_and_the_turn_goes_back():
    told = []
    app = App(two_document_rounds(INVENTED), corrected=INVENTED)
    assert ask(app, on_unverified=told.append) is None
    assert told and "welded" in told[0][0]["text"]


# ------------------------------------------------------------------ C4


def test_c4_picked_documents_never_reach_outside_the_selection():
    app = App([
        [("search_library", {"query": "synthetic"}), ("open_document", {"number": "INV-STD-200"}),
         ("read_page", {"document_id": "std", "page": 1}), ("read_clause", {"document_id": "std", "clause": "5.1"})],
        [("search_library", {"query": "hazardous service"})],
        [finish(GOOD.split(" The company")[0])], [finish(GOOD.split(" The company")[0])],
    ])  # fmt: skip
    result = ask(app, selected=frozenset({"ctr"}))
    everything = " ".join(s["transcript"] for s in app.seen)
    assert (
        "synthetic oil" not in everything
    )  # the standard's text never went, though the person may read it
    assert all((s["carried"] or frozenset()) <= {"ctr"} for s in app.seen)
    assert {p["document_id"] for p in result["passages"]} == {"ctr"}


# ------------------------------------------------------------------ C5


def test_c5_a_marked_file_is_left_out_and_the_consent_counts_only_for_the_connected_app(
    monkeypatch,
):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": ["INV-BLOCKED-300"]}), encoding="utf-8"
    )
    app = App([[("search_library", {"query": "required pump"}), ("read_page", {"document_id": "blk", "page": 1})],
               *two_document_rounds()])  # fmt: skip
    result = ask(app)
    assert "grade 68" not in " ".join(s["transcript"] for s in app.seen)
    assert all("blk" not in (s["carried"] or frozenset()) for s in app.seen)
    assert any("document(s) were not read" in n for n in result["notices"])
    carrying = [s for s in app.seen if s["carried"]]
    assert carrying and all(
        s["gate_app"] is None for s in carrying
    )  # the connected app: consented for exactly these documents
    assert all(
        s["gate_api"] is not None for s in carrying
    )  # the Claude API: every older limit (not on the approved list)
    assert (
        claude_app_lane.chat_consented() == frozenset()
    )  # the consent ends with the request


def test_c5_the_loop_is_shared_with_the_technical_query():
    from app import technical_query_agent as TA

    assert issubclass(TA.Investigation, agentic_rag.Loop) and issubclass(
        chat_agentic.ChatInvestigation, agentic_rag.Loop
    )
    assert (
        TA.Investigation.STOPS is not chat_agentic.ChatInvestigation.STOPS
    )  # a chat Stop never stops a query
    assert agentic_rag.READ_PAGE not in {
        t["name"] for t in TA.TOOLS
    }  # the query's tools are unchanged


# ------------------------------------------------------------------ C6


@pytest.fixture
def lane(monkeypatch):
    """Chat's app lane on and the app connected; the Claude-first answer and the agentic loop stubbed (no model)."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    from app import chat_claude_first

    calls = {"agentic": 0, "first": 0}

    def first(question, **kw):
        calls["first"] += 1
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "an answer from the Claude-first path", "reason": None, "passages": [], "provider": "claude"}  # fmt: skip

    def agentic(question, **kw):
        calls["agentic"] += 1
        assert (
            kw["selected"] == frozenset({"ctr", "std"})
            and kw["allowed_document_ids"] == ALL
        )
        return {"retrieval_mode": "agentic", "reranked": False, "timings": {}, "answer_type": "generated",
                "answer": "an investigated answer", "reason": None, "passages": [], "provider": "claude", "notices": []}  # fmt: skip

    monkeypatch.setattr(chat_claude_first, "answer", first)
    monkeypatch.setattr(chat_agentic, "answer", agentic)
    return calls


def test_c6_switch_off_chat_never_reaches_the_loop_and_on_it_does(lane, monkeypatch):
    question = "what do they say about the barrier fluid?"
    monkeypatch.setattr(settings, "chat_agentic_enabled", False)
    off = chat.ask(chat.create_conversation()["id"], question, allowed_document_ids=ALL, document_ids=frozenset({"ctr", "std"}),
                   model="claude")  # fmt: skip
    assert (
        lane == {"agentic": 0, "first": 1}
        and off["answer"] == "an answer from the Claude-first path"
    )
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    on = chat.ask(chat.create_conversation()["id"], question, allowed_document_ids=ALL, document_ids=frozenset({"ctr", "std"}),
                  model="claude")  # fmt: skip
    assert (
        lane == {"agentic": 1, "first": 1} and on["answer"] == "an investigated answer"
    )


def test_c6_which_questions_need_several_documents():
    assert chat_agentic.wants("what does it say about seals?", 2)
    assert chat_agentic.wants("compare the seal requirements", 0)
    assert chat_agentic.wants(
        "what do the contract and the standard say about the barrier fluid?", 0
    )
    assert chat_agentic.wants("summarise these 12 documents", 0)
    assert not chat_agentic.wants("what is the differential pressure of the pump?", 0)
    assert not chat_agentic.wants("what does the datasheet say about the seal?", 1)


def test_c6_through_the_chat_turn_the_answer_is_stored_and_a_revoked_grant_withholds_it(
    monkeypatch,
):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    app = App(two_document_rounds())
    monkeypatch.setattr(claude_host, "HostProvider", lambda *a, **k: app)
    conversation = chat.create_conversation()["id"]
    picked = frozenset({"ctr", "std"})
    question = "what do the contract and the standard say about the barrier fluid?"
    result = chat.ask(
        conversation,
        question,
        allowed_document_ids=ALL,
        document_ids=picked,
        model="claude",
    )
    assert result["retrieval_mode"] == "agentic" and result["provider"] == "claude"
    # the per-request selection, never wider
    assert all((s["carried"] or frozenset()) <= picked for s in app.seen)
    stored = chat.get_messages(conversation, allowed_document_ids=ALL)[-1]
    assert stored["payload"]["claims"] and "Plan 53B" in stored["text"]
    withheld = chat.get_messages(conversation, allowed_document_ids=frozenset({"ctr"}))[
        -1
    ]
    assert "Plan 53B" not in (
        withheld.get("text") or ""
    )  # a revoked grant withholds it


# ------------------------------------------------------------------ review of 23873bb0 (A and B): each fix tested first

PICKED = frozenset({"ctr", "std"})
HONEST = "The documents read do not say which barrier fluid suits the seal flush."


class Down(App):
    """The app that never answers: a time-out, or not reachable."""

    def __init__(self, words):
        super().__init__([])
        self.words = words

    def reason(self, packet, cancel=None):
        self.seen.append({"step": packet.step})
        raise claude_host.HostRefused(self.words)


def fallbacks():
    told = []
    return told, lambda words, skip: told.append((words, skip))


@pytest.fixture
def app_lane(monkeypatch):
    """Chat's app lane on and the app connected; the normal search stubbed (no local model); what it was asked with recorded."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    asked = []

    def normal(conversation_id, resolved, understood, **kw):
        asked.append(kw["model"])
        return {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
                "answer": "an answer from the normal search", "reason": None, "passages": [], "provider": "ollama"}, resolved  # fmt: skip

    monkeypatch.setattr(chat, "_document_answer", normal)
    return asked


def test_b1_an_honest_answer_with_no_quote_is_shown_and_the_removed_notice_only_follows_removed_points(
    app_lane, monkeypatch
):
    told = []
    shown = ask(App(two_document_rounds(HONEST)), on_unverified=told.append)
    assert (
        shown["answer"] == HONEST
        and shown["claims"] == []
        and shown["claims_removed"] == 0
    )
    assert (
        chat_agentic.NO_QUOTE in shown["notices"] and told == []
    )  # nothing was removed, so nothing is said to be
    # an answer that is only an empty promise leaves nothing to show; still nothing was removed, so the notice is not said
    assert (
        ask(
            App(two_document_rounds("Let me check the pages.")),
            on_unverified=told.append,
        )
        is None
        and told == []
    )
    for text, expected in ((HONEST, []), (INVENTED, [chat_agentic.DROPPED_NOTICE])):
        app = App(two_document_rounds(text), corrected=text)
        monkeypatch.setattr(claude_host, "HostProvider", lambda *a, _app=app, **k: _app)
        turn = chat_agentic.for_turn("what do the contract and the standard say about the barrier fluid?", allowed_document_ids=ALL,
                                     selected=frozenset(), retrieval_allowed=ALL, history=lambda: "", key="k")  # fmt: skip
        assert turn.notices == expected and (turn.result is None) == bool(expected)
    assert (
        "code" not in chat_agentic.DROPPED_NOTICE
        and "normal search" in chat_agentic.DROPPED_NOTICE
    )


def test_a1_the_local_model_never_reaches_the_loop(lane, monkeypatch):
    monkeypatch.setattr(chat, "_document_answer", lambda cid, resolved, understood, **kw: ({
        "retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
        "answer": "a local answer", "reason": None, "passages": [], "provider": "ollama"}, resolved))  # fmt: skip
    chat.ask(chat.create_conversation()["id"], "what do they say about the barrier fluid?", allowed_document_ids=ALL,
             document_ids=frozenset({"ctr", "std"}), model="local")  # fmt: skip
    assert (
        lane["agentic"] == 0
    )  # the lane is on and the switch is on: Local still never reaches it


def test_a2_a_checksum_in_the_block_file_and_an_unfiled_query_attachment_are_left_out(
    monkeypatch,
):
    from app import technical_queries

    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = 'std'").fetchone()[
            0
        ]
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [sha]}), encoding="utf-8"
    )
    with db.connect() as conn:
        assert chat_agentic.scope(conn, ALL, frozenset({"ctr", "std"})) == (
            frozenset({"ctr"}),
            0,
            1,
        )
    claude_approved.block_file_path().write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setattr(
        technical_queries, "unfiled_attachment_ids", lambda conn: frozenset({"ctr"})
    )
    with db.connect() as conn:
        assert chat_agentic.scope(conn, ALL, frozenset({"ctr", "std"})) == (
            frozenset({"std"}),
            0,
            1,
        )


def test_a3_a_document_only_named_by_an_open_listing_is_kept_with_the_answer():
    first = GOOD.split(" The company")[0]
    app = App([
        [("search_library", {"query": "hazardous service", "document_ids": ["ctr"]})],
        [("open_document", {"number": "INV-STD-200", "looking_for": "zzzz"})],
        [finish(first)], [finish(first)],
    ])  # fmt: skip
    result = ask(app)
    assert {p["document_id"] for p in result["passages"]} == {"ctr"}
    assert (
        "std" in result["context_document_ids"]
    )  # its title went to the app: a revoked grant withholds the stored answer


def test_a4_the_not_read_line_only_when_picked_or_asked_for():
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": ["INV-BLOCKED-300"]}), encoding="utf-8"
    )
    whole = ask(App(two_document_rounds()))
    assert not any(
        "were not read" in n for n in whole["notices"]
    )  # the library's blocked files are not news on every turn
    picked = ask(App(two_document_rounds()), selected=frozenset({"ctr", "std", "blk"}))
    assert any(n.startswith("1 document(s) were not read") for n in picked["notices"])


@pytest.mark.parametrize("words,said", [
    ("claude_mcp: the connected Claude app did not answer in time", chat_agentic.TIMED_OUT),
    ("claude_mcp: the Claude app is not connected to this computer", chat_agentic.NOT_REACHED),
])  # fmt: skip
def test_b6_a_time_out_or_a_lost_app_falls_back_at_once_and_never_waits_again(
    words, said
):
    told, tell = fallbacks()
    app = Down(words)
    assert ask(app, on_fallback=tell) is None
    assert told == [(said, True)] and len(app.seen) == 1


def test_a5_through_the_chat_turn_the_app_is_not_asked_again_and_the_normal_search_answers(
    app_lane, monkeypatch
):
    app = Down("claude_mcp: the connected Claude app did not answer in time")
    monkeypatch.setattr(claude_host, "HostProvider", lambda *a, **k: app)
    result = chat.ask(chat.create_conversation()["id"], "what do they say about the barrier fluid?", allowed_document_ids=ALL,
                      document_ids=frozenset({"ctr", "std"}), model="claude")  # fmt: skip
    assert (
        len(app.seen) == 1
    )  # the Claude-first path did not wait on the app a second time
    assert (
        app_lane == ["local"] and result["answer"] == "an answer from the normal search"
    )
    assert chat_agentic.TIMED_OUT in result["notices"]


def test_b6_stop_ends_the_investigation_and_says_so():
    import threading

    stop = threading.Event()

    class Stopping(App):
        def reason(self, packet, cancel=None):
            response = super().reason(packet, cancel)
            stop.set()  # the person presses Stop while the first answer comes back
            return response

    app = Stopping(two_document_rounds())
    result = ask(app, cancel=stop)
    assert (
        result["answer_type"] == "cancelled"
        and result["answer"] is None
        and len(app.seen) == 1
    )


def test_b2_only_questions_about_several_documents_start_the_loop():
    for question in ("How do I compare two numbers in Excel?", "difference between a gate valve and a globe valve",
                     "list all documents about pumps"):  # fmt: skip
        assert not chat_agentic.wants(question, 0), question
    for question in ("Which standard applies to the pump and what does it require?", "What are the standards for piping and valves",
                     "compare the requirements of the contract and the standard"):  # fmt: skip
        assert chat_agentic.wants(question, 0), question


def test_b3_two_named_standards_keep_their_own_comparison(lane, monkeypatch):
    from app import chat_comparison

    monkeypatch.setattr(
        chat_comparison, "resolve_sides", lambda question, names: (["one", "two"], [])
    )
    turn = chat_agentic.for_turn("compare INV-STD-200 and INV-STD-300", allowed_document_ids=ALL, selected=PICKED,
                                 retrieval_allowed=ALL, history=lambda: "", key="k")  # fmt: skip
    assert turn.result is None and lane["agentic"] == 0
    monkeypatch.setattr(
        chat_comparison, "resolve_sides", lambda question, names: (["one"], [])
    )
    chat_agentic.for_turn("compare INV-STD-200 and the contract", allowed_document_ids=ALL, selected=PICKED,
                          retrieval_allowed=ALL, history=lambda: "", key="k")  # fmt: skip
    assert lane["agentic"] == 1


def test_b5_at_most_two_at_once_and_a_waiting_review_step_no_longer_sends_chat_to_the_normal_search(
    monkeypatch,
):
    monkeypatch.setattr(
        chat_agentic, "SLOT_WAIT_SECONDS", 0.05
    )  # the bounded wait for a slot, short in the test
    told, tell = fallbacks()
    taken = [
        chat_agentic.SLOTS.acquire(blocking=False)
        for _ in range(chat_agentic.CONCURRENT)
    ]
    try:
        app = App(two_document_rounds())
        assert all(taken) and ask(app, on_fallback=tell) is None and app.seen == []
    finally:
        for _ in taken:
            chat_agentic.SLOTS.release()
    assert told == [(chat_agentic.BUSY, True)]
    told.clear()
    app = App(two_document_rounds())
    app.root = "a queue"
    app.interactive = True  # a chat's own provider (`claude_host.HostProvider(CHAT)`): its rounds go ahead of a review step
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root: True)
    # a review step waits: the chat is asked of the app all the same (its requests go ahead of the review's), never refused
    assert (
        ask(app, on_fallback=tell)["answer_type"] == "generated"
        and app.seen
        and told == []
    )
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root: False)
    assert (
        ask(App(two_document_rounds()))["answer_type"] == "generated"
    )  # the slots are free again


def test_b7_a_fault_reading_the_library_falls_back_with_a_notice(monkeypatch):
    import sqlite3

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(chat_agentic, "scope", broken)
    told, tell = fallbacks()
    app = App(two_document_rounds())
    assert ask(app, on_fallback=tell) is None and app.seen == []
    assert told == [(chat_agentic.NOT_READ, False)]


# ------------------------------------------------- the answer is written once, then changed in place (live walk, 25 Dec 2026: 152 s)

BAD = 'The seals are tested [S1 "Every seal shall be tested at the vendor yard"].'


def _twice(second, first=GOOD):
    return [*two_document_rounds(first)[:3], [("finish", second)]]


def test_a_failed_quote_is_told_with_the_self_challenge_and_repaired_there_without_another_turn():
    fixed = 'The barrier fluid is a synthetic oil [S2 "a synthetic oil of grade 32"].'
    app = App(_twice({"points": [], "changes": [{"old": BAD, "new": fixed}]}, GOOD + " " + BAD))
    result = ask(app)
    told = app.seen[-1]["transcript"]
    assert "could not confirm 1 point(s)" in told and "Is there an exception, a later revision" in told
    assert len(app.seen) == 4 and not any(s["final"] for s in app.seen), "no correction turn was needed"
    assert "synthetic oil" in result["answer"] and "vendor yard" not in result["answer"]
    assert (result["claims_removed"], result["verification"]["verified"]) == (0, 3)
    assert result["timings"]["claude_ms"] >= 0 and result["timings"]["library_ms"] > 0


def test_an_answer_that_stands_is_kept_whole_with_its_points():
    app = App(_twice({"points": []}))
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr", "std"}), selected=None, provider=app)
    run.run([])
    assert run.answer_text == GOOD and run.result.points[0]["point"] == "flush plan"
    assert "could not confirm" not in app.seen[-1]["transcript"] and len(app.seen) == 4


@pytest.mark.parametrize("old", ["words that are not in the answer", "The", "", None])
def test_a_change_that_cannot_be_placed_changes_nothing_and_the_whole_answer_is_asked_for_once(old):
    wrong = {"points": [], "changes": [{"old": "The contract asks", "new": "The contract wants"}, {"old": old, "new": "x"}]}
    app = App([*_twice(wrong), [finish(GOOD.replace("asks for", "names"))]])
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr", "std"}), selected=None, provider=app)
    run.run([])
    assert "1 of your changes could not be made" in app.seen[-1]["transcript"]
    assert run.answer_text == GOOD.replace("asks for", "names") and len(app.seen) == 5
    silent = App([*_twice(wrong), []])  # nothing came back: the answer as it was
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr", "std"}), selected=None, provider=silent)
    run.run([])
    assert run.answer_text == GOOD


def test_a_whole_new_answer_still_replaces_the_first_and_changes_are_offered_only_after_one():
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr"}), selected=None, provider=App([]))

    def inputs():
        return next(t for t in run.offered_tools() if t["name"] == "finish")["input_schema"]

    assert "changes" not in inputs()["properties"] and "answer" in inputs()["required"]
    run.on_finish({"answer": "One. Two.", "points": []})
    assert "changes" in inputs()["properties"] and inputs()["required"] == ["points"]
    run.on_finish({"answer": "", "changes": [{"old": "Two.", "new": "Three."}], "points": []})
    assert run.answer_text == "One. Three."
    run.on_finish({"answer": "Four.", "changes": [{"old": "One.", "new": "x"}], "points": []})
    assert run.answer_text == "Four."


def test_a_visual_is_kept_when_only_words_change(monkeypatch):
    from app import chat_visual_blocks

    monkeypatch.setattr(chat_agentic, "_shape_on", lambda: True)
    monkeypatch.setattr(chat_visual_blocks, "place_visuals", lambda text, visuals: f"{text} {visuals}")
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr"}), selected=None, provider=App([]))
    run.on_finish({"answer": "One.", "visuals": [{"a": 1}], "points": []})
    run.on_finish({"changes": [{"old": "One.", "new": "Two."}], "points": []})
    assert run.answer_text == "Two. [{'a': 1}]"
    run.on_finish({"visuals": [{"a": 2}], "points": []})
    assert run.answer_text == "Two. [{'a': 2}]"


def _run(app=None):
    return chat_agentic.ChatInvestigation("k", "q", readable=frozenset({"ctr", "std"}), selected=None, provider=app or App([]))


def test_a_whole_new_answer_keeps_the_visuals_unless_it_brings_its_own(monkeypatch):
    from app import chat_visual_blocks

    monkeypatch.setattr(chat_agentic, "_shape_on", lambda: True)
    monkeypatch.setattr(chat_visual_blocks, "place_visuals", lambda text, visuals: f"{text} {visuals}")
    run = _run()
    run.on_finish({"answer": "One.", "visuals": [{"a": 1}], "points": []})
    run.on_finish({"changes": [{"old": "gone", "new": "x"}], "points": []})
    run.on_finish({"answer": "Two.", "points": []})
    assert run.answer_text == "Two. [{'a': 1}]"
    run.on_finish({"answer": "Three.", "visuals": [], "points": []})
    assert run.answer_text == "Three. []"


@pytest.mark.parametrize("changes", [{"old": "One.", "new": "Two."}, '[{"old": "One.", "new": "Two."}]', [{"old": "One.", "new": "Two."}]])
def test_a_change_in_another_shape_is_still_made(changes):
    assert chat_agentic.changed("One.", changes) == ("Two.", 0)


@pytest.mark.parametrize("changes", ["change One to Two", ["x"], [["One.", "Two."]], {"One.": "Two."}, 7, [{"old": "One.", "new": ""}]])
def test_a_change_that_cannot_be_read_is_never_taken_for_no_change(changes):
    assert chat_agentic.changed("One.", changes) == ("One.", 1)


@pytest.mark.parametrize("none", [None, [], "", {}])
def test_no_change_leaves_the_answer(none):
    assert chat_agentic.changed("One.", none) == ("One.", 0)


@pytest.mark.parametrize("held", [GOOD, "The documents do not say which plan applies."])
@pytest.mark.parametrize("remark", ["The answer stands as it is.", "My answer is correct as written.", "No changes.", "No further change is needed.", "The previous answer is unchanged."])
def test_the_words_that_the_answer_stands_never_replace_it(held, remark):
    run = _run()
    run.on_finish({"answer": held, "points": []})
    run.on_finish({"answer": remark, "points": []})
    assert run.answer_text == held


@pytest.mark.parametrize("new", ["The documents do not say whether the plan is unchanged in the later issue.", "No changes to the pump are described in the documents."])
def test_a_new_honest_answer_without_a_citation_does_replace_it(new):
    run = _run()
    run.on_finish({"answer": GOOD, "points": []})
    run.on_finish({"answer": new, "points": []})
    assert run.answer_text == new


def test_the_correction_shows_the_answer_with_its_changes():
    kept = GOOD + " " + INVENTED
    app = App(_twice({"points": [], "changes": [{"old": "The contract asks for", "new": "The contract names"}]}, kept), corrected=GOOD)
    ask(app)
    last = app.seen[-1]
    assert last["final"] and "YOUR ANSWER AS IT NOW STANDS" in last["transcript"]
    plain = App(two_document_rounds(kept), corrected=GOOD)
    ask(plain)
    assert "YOUR ANSWER AS IT NOW STANDS" not in plain.seen[-1]["transcript"]


@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        (GOOD.replace("asks for", "names"), "The contract names flush Plan 53B"),
        ("The answer stands as it is.", "The contract asks for flush Plan 53B"),
        ("I am sorry, I cannot place the change. My answer is correct.", "The contract asks for flush Plan 53B"),
        ('{"text": "", "tool_calls": [{"name": "finish", "input": {"answer": "The con', "The contract asks for flush Plan 53B"),
        ('{"tool_calls": [{"name": "finish", "input": {"answer": "Seals [S1 "x"]"}}]}', "The contract asks for flush Plan 53B"),
    ],
)
def test_after_a_misplaced_change_only_a_cited_answer_in_plain_text_replaces_the_held_one(reply, shown):
    class Text(App):
        def reason(self, packet, cancel=None):
            got = super().reason(packet, cancel)
            if len(self.seen) == 5:
                got.text, got.content_blocks = reply, ()
            return got

    app = Text([*_twice({"points": [], "changes": [{"old": "gone", "new": "x"}]}), []])
    answer = ask(app)["answer"]
    assert shown in answer and "tool_calls" not in answer and "sorry" not in answer

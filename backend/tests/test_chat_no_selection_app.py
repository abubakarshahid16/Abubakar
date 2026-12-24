"""Selection is never a prerequisite for the connected Claude app (owner decision of 15 Dec 2026, binding).

With nothing picked, Claude through the connected Claude app (MCP, the subscription, USD 0) itself discovers, reads and compares the
documents the person may open; a selection only narrows. The paid Claude API lane keeps its rule (nothing picked: no library content).
Access, the block file, consent and the money caps are unchanged.

Acceptance points, written before the change (invented documents and values only: ZQ, TQ-90012):
  N1 a whole-library summary with nothing picked on the app lane is investigated by the app over the readable library (never the
     20-document refusal, never "choose ... with @"); on the API lane it stays the local summary and sends nothing;
  N2 a general (EITHER/GENERAL) question with nothing picked on the app lane gives Claude-first the readable library (not as a
     selection), and the no-documents note never says "with @" there; the API lane still gets an empty scope;
  N3 on the app lane named standards, spec-shaped questions and document answers use the app (not the local model); the API lane
     keeps them local; the binding to the app does not depend on CHAT_CONTINUATION_ENABLED;
  N4 a "check against my documents" follow-up whose app search failed says so, never "no documents were chosen";
  N5 the register joins the readable set only inside an app request; an owner-marked checksum stays blocked;
  N6 (not in this PR) unfiled query attachments stay out on every lane until the send gate changes with them;
  N7 the app away: the notice says so and a reconnection is asked (a request file, nothing sent), at most once in a while; the
     person's own Disconnect is respected.
"""

from __future__ import annotations

import json

import pytest

from app import (
    analysis,
    chat,
    chat_agentic,
    chat_claude_first,
    chat_continuation,
    chat_model,
    chat_tools,
    claude_app_lane,
    claude_approved,
    claude_connection,
    claude_host,
    db,
    intent,
    technical_queries,
)
from app.config import settings
from tests.test_agentic_rag_chat import (  # noqa: F401 - autouse: an invented library
    ALL,
    library,
)

SUMMARY = "Summarise all the documents in the library in 300 words"
GENERAL = "what is a gate valve"


def _answer(words="an answer", **extra):
    return {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
            "answer": words, "reason": None, "passages": [], "provider": "ollama", **extra}  # fmt: skip


@pytest.fixture
def connected(monkeypatch):
    """Chat's app lane on and the Claude app connected."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))


@pytest.fixture
def api_lane(monkeypatch):
    """The app's lane switched off: Claude means the paid Claude API (its gate stubbed open; nothing is really sent)."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "switched_off"))


@pytest.fixture
def spies(monkeypatch):
    """Every way the turn can answer, recorded and stubbed (no model)."""
    seen: dict = {"agentic": [], "summary": [], "first": [], "document": []}

    def agentic(question, **kw):
        seen["agentic"].append(kw)
        return _answer("an investigated answer", retrieval_mode="agentic", provider="claude", notices=[])

    def summary(question, ids, **kw):
        seen["summary"].append({"ids": frozenset(ids), **kw})
        return _answer("a local summary")

    def first(question, **kw):
        seen["first"].append(kw)
        return None  # the pipeline below answers

    def document(conversation_id, resolved, understood, **kw):
        seen["document"].append(kw)
        return _answer("a document answer"), resolved

    monkeypatch.setattr(chat_agentic, "answer", agentic)
    monkeypatch.setattr(analysis, "collection_summary", summary)
    monkeypatch.setattr(chat_claude_first, "answer", first)
    monkeypatch.setattr(chat, "_document_answer", document)
    return seen


def _ask(question, **kw):
    kw.setdefault("allowed_document_ids", ALL)
    kw.setdefault("model", "claude")
    return chat.ask(chat.create_conversation()["id"], question, **kw)


# ------------------------------------------------------------------ N1 the whole-library summary


def test_n1_app_lane_nothing_picked_summary_is_investigated_over_the_readable_library(connected, spies):
    assert intent.is_collection_summary(SUMMARY)
    result = _ask(SUMMARY)
    assert result["answer"] == "an investigated answer" and not spies["summary"]
    (kw,) = spies["agentic"]
    assert kw["selected"] is None and kw["allowed_document_ids"] <= ALL and kw["allowed_document_ids"]
    assert "secret" not in kw["allowed_document_ids"]  # outside the grants: never in scope (and never named)


def test_n1_app_lane_summary_falls_back_locally_and_says_why_without_asking_for_a_pick(connected, spies, monkeypatch):
    monkeypatch.setattr(chat_agentic, "answer", lambda q, on_fallback=None, **kw: on_fallback(chat_agentic.TIMED_OUT, True))
    result = _ask(SUMMARY)
    assert result["answer"] == "a local summary"
    assert chat_agentic.TIMED_OUT in result["notices"]
    assert "@" not in analysis.APP_PICK_NOTE


def test_n1_api_lane_nothing_picked_summary_stays_local_and_never_investigates(api_lane, spies):
    result = _ask(SUMMARY)
    assert result["answer"] == "a local summary" and not spies["agentic"]
    assert spies["summary"][0]["explicit_document_selection"] is False


def test_n1_app_away_summary_says_so_asks_a_reconnection_and_never_asks_for_a_pick(spies, monkeypatch):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, claude_host.WHY["not_connected"]))
    monkeypatch.setattr(chat_agentic, "not_connected_words", lambda now=None: "AWAY-WORDS")
    result = _ask(SUMMARY)
    assert not spies["agentic"] and spies["summary"][0]["app_away"] is True
    assert "AWAY-WORDS" in result["notices"]
    for words in (analysis.APP_AWAY_NOTE, analysis.APP_AWAY_TOO_LARGE):
        assert "@" not in words and "picker" not in words and "Select" not in words


def test_n1_app_away_local_summary_wording_never_asks_for_a_pick():
    many = frozenset(f"zq-{n}" for n in range(analysis.COLLECTION_MAX_DOCUMENTS + 1))
    refused = analysis.collection_summary(SUMMARY, many, allowed_document_ids=many, model="claude", app_away=True)
    assert refused["reason"] == analysis.APP_AWAY_TOO_LARGE.format(most=analysis.COLLECTION_MAX_DOCUMENTS)


def test_n1_the_local_note_never_asks_for_a_pick_on_the_app_lane_or_with_the_app_away():
    assert analysis.claude_local_note(app_ready=True, app_away=False) == analysis.APP_PICK_NOTE
    assert analysis.claude_local_note(app_ready=False, app_away=True) == analysis.APP_AWAY_NOTE
    api = analysis.claude_local_note(app_ready=False, app_away=False)
    assert "picker" in api  # the paid API lane keeps its honest privacy wording


def test_n1_over_twenty_documents_on_the_app_lane_never_demands_a_selection(monkeypatch):
    many = frozenset(f"zq-{n}" for n in range(analysis.COLLECTION_MAX_DOCUMENTS + 1))
    with chat_continuation.app_turn(many, 0):
        refused = analysis.collection_summary(SUMMARY, many, allowed_document_ids=many, model="claude")
    assert refused["reason"].startswith("The Claude app on this computer could not summarise your library now")
    plain = analysis.collection_summary(SUMMARY, many, allowed_document_ids=many, model="claude")  # the API lane: as before
    assert plain["reason"].startswith("Select at most")


# ------------------------------------------------------------------ N2 general questions with no project cue


def test_n2_app_lane_general_question_gives_claude_first_the_readable_library(connected, spies):
    _ask(GENERAL)
    (kw,) = spies["first"]
    assert kw["allowed_document_ids"] == ALL and kw["library"] is True


def test_n2_api_lane_general_question_still_gets_no_library(api_lane, spies):
    _ask(GENERAL)
    (kw,) = spies["first"]
    assert kw["allowed_document_ids"] == frozenset() and kw["library"] is False


def test_n2_the_no_documents_words_on_the_app_lane_never_ask_for_a_pick():
    run, _ = chat_tools.dispatch("search_documents", {"query": "ZQ"}, allowed_document_ids=frozenset(), pages_used=[],
                                 parts_allowed=True)  # fmt: skip
    assert run.note == chat_tools.NO_DOCUMENTS_NOTE_APP and "@" not in run.note
    assert "@" not in chat.NO_DOCUMENTS_NOTICE_APP
    api, _ = chat_tools.dispatch("search_documents", {"query": "ZQ"}, allowed_document_ids=frozenset(), pages_used=[])
    assert api.note == chat_tools.NO_DOCUMENTS_NOTE  # the API lane keeps its honest privacy wording


def test_n2_library_scope_is_not_framed_as_a_selection(monkeypatch):
    from app import chat_coverage

    framed = []
    monkeypatch.setattr(chat_coverage, "selected_block", lambda ids: framed.append(frozenset(ids)) or "")
    monkeypatch.setattr(chat_claude_first, "wants_claude_first", lambda preference: True)
    import app.reasoning_provider as rp

    class Engine(rp.ClaudeProvider):
        def __init__(self):
            pass

        def stream(self, packet, on_text, cancel=None):
            raise rp.ProviderRefused("stop here")  # the first request: the turn falls back, nothing more is asked

    monkeypatch.setattr(chat_model, "provider", lambda preference=None: Engine())
    chat_claude_first.answer(GENERAL, history="", allowed_document_ids=ALL, web_enabled=False, preference="claude", library=True)
    chat_claude_first.answer(GENERAL, history="", allowed_document_ids=ALL, web_enabled=False, preference="claude")
    # the readable library is never told to the model as "THE READER SELECTED N PAPERS"; a real selection still is
    assert framed == [frozenset(), ALL]


# ------------------------------------------------------------------ N3 document answers use the app


@pytest.mark.parametrize("question", ["what is the hafnium concentration limit in our spec", "What does INV-STD-200 say about grade?"])
def test_n3_app_lane_document_answers_use_the_app(connected, spies, monkeypatch, question):
    monkeypatch.setattr(chat_agentic, "for_turn", lambda *a, **k: chat_agentic.Turn())
    _ask(question)
    assert spies["document"] and all(kw["model"] == chat_model.CLAUDE for kw in spies["document"])


def test_n3_on_the_app_lane_a_blocked_or_unreadable_document_is_never_retrieved_for_it(connected, spies, monkeypatch):
    monkeypatch.setattr(chat_agentic, "for_turn", lambda *a, **k: chat_agentic.Turn())
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = 'std'").fetchone()[0]
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": [sha]}), encoding="utf-8")
    _ask("what is the hafnium concentration limit in our spec")
    (kw,) = spies["document"]
    assert kw["model"] == chat_model.CLAUDE and kw["allowed_document_ids"] == ALL - {"std"}  # never "secret", never the blocked one


def test_n3_api_lane_document_answers_stay_local(api_lane, spies):
    _ask("what is the hafnium concentration limit in our spec")
    assert spies["document"] and all(kw["model"] == chat_model.LOCAL for kw in spies["document"])


def test_n3_the_app_binding_does_not_depend_on_the_continuation_switch(connected, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", False)
    assert chat_continuation.app_lane(chat_model.CLAUDE)
    assert not chat_continuation.app_lane(chat_model.LOCAL)


# ------------------------------------------------------------------ N4 what really happened


def test_n4_a_failed_app_search_never_says_no_documents_were_chosen(connected, spies, monkeypatch):
    monkeypatch.setattr(chat_agentic, "answer", lambda q, on_fallback=None, **kw: on_fallback(chat_agentic.NOT_REACHED, True))
    conversation = chat.create_conversation()["id"]
    chat.ask(conversation, "what is the ZQ barrier fluid grade?", allowed_document_ids=ALL, model="claude")
    body = chat.ask(conversation, "check that against my documents", allowed_document_ids=ALL, model="claude")
    assert chat.LOCAL_LIBRARY_NOTICE_APP in body["notices"] and chat.LOCAL_LIBRARY_NOTICE not in body["notices"]
    assert chat_agentic.NOT_REACHED in body["notices"]


# ------------------------------------------------------------------ N5 the register, inside app requests only

REGISTER_FILE = f"Copy of {claude_approved.REGISTER_NAME_KEY} (1).pdf"


def _add(doc, filename, sha):
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','2026-12-02T00:00:00Z',1)", (doc, filename, sha, filename))  # fmt: skip


def test_n5_the_register_joins_only_inside_an_app_request_and_an_owner_hash_stays_blocked(monkeypatch):
    _add("reg", REGISTER_FILE, "e" * 64)
    readable = ALL | {"reg"}
    with db.connect() as conn:
        assert "reg" not in chat_agentic.scope(conn, readable, None)[0]  # not the app: the name block holds
        assert "reg" in chat_agentic.scope(conn, readable, None, app=True)[0]
    assert not claude_app_lane.register_allowed()  # the app request ended with the filter
    assert "reg" in chat_continuation.app_readable(readable)
    monkeypatch.setattr(settings, "claude_app_register_allowed", False)  # its way back
    assert "reg" not in chat_continuation.app_readable(readable)
    monkeypatch.setattr(settings, "claude_app_register_allowed", True)
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": ["e" * 64]}), encoding="utf-8")
    assert "reg" not in chat_continuation.app_readable(readable)  # a checksum the owner wrote stays blocked


# ------------------------------------------------------------------ N6 unfiled query attachments: NOT in this PR (review A of #2259)


def test_n6_unfiled_attachments_stay_out_of_the_app_lane_until_the_gate_changes(monkeypatch):
    """The send gate refuses an unfiled attachment outside a query's own lane, so the investigation keeps leaving them out."""
    monkeypatch.setattr(technical_queries, "unfiled_attachment_ids", lambda conn: frozenset({"ctr"}))
    with db.connect() as conn:
        assert "ctr" not in chat_agentic.scope(conn, ALL, None, app=True)[0]
        assert "ctr" not in chat_agentic.scope(conn, ALL, None)[0]


# ------------------------------------------------------------------ N7 the app away: disclosed, reconnection asked


def _away(monkeypatch):
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, claude_host.WHY["not_connected"]))
    monkeypatch.setattr(claude_connection, "state_of", lambda data_dir=None, now=None: {"state": "stopped_after_failures",
                                                                                          "words": "x"})  # fmt: skip
    monkeypatch.setattr(chat_agentic, "_LAST_RECONNECT", [0.0])


def _turn():
    return chat_agentic.for_turn("What testing do the standards we hold require for relief valves?", allowed_document_ids=ALL,
                                 selected=frozenset(), retrieval_allowed=ALL, history=lambda: "", key="k", document_question=True)


def test_n7_the_app_away_is_said_and_a_reconnection_is_asked_once_in_a_while(monkeypatch):
    _away(monkeypatch)
    folder = claude_connection.root()
    turn = _turn()
    assert turn.notices == [f"{chat_agentic.NOT_CONNECTED} {chat_agentic.RECONNECT_ASKED}"]
    assert (folder / "connect_requested").exists()
    (folder / "connect_requested").unlink()
    _turn()  # at once again: not asked twice within RECONNECT_SECONDS
    assert not (folder / "connect_requested").exists()


def test_n7_a_disconnect_pressed_while_the_request_is_written_wins(monkeypatch):
    import pathlib

    folder = claude_connection.root()
    real = pathlib.Path.write_text

    def racing(self, data, *a, **k):
        out = real(self, data, *a, **k)
        if self.name == "connect_requested":  # the person presses Disconnect at this very moment
            real(self.parent / "disconnect", "disconnect", encoding="utf-8")
        return out

    monkeypatch.setattr(pathlib.Path, "write_text", racing)
    claude_connection.connect(keep_disconnect=True)
    assert (folder / "disconnect").exists() and not (folder / "connect_requested").exists()


def test_n7_a_disconnect_pressed_after_chat_looked_is_never_removed(monkeypatch):
    _away(monkeypatch)
    folder = claude_connection.root()
    folder.mkdir(parents=True, exist_ok=True)

    def pressed_now(data_dir=None, now=None):
        (folder / "disconnect").write_text("disconnect", encoding="utf-8")  # the person presses Disconnect between look and ask
        return {"state": "stopped_after_failures", "words": "x"}

    monkeypatch.setattr(claude_connection, "state_of", pressed_now)
    _turn()
    assert (folder / "disconnect").exists() and not (folder / "connect_requested").exists()


def test_n7_a_person_s_disconnect_is_respected(monkeypatch):
    _away(monkeypatch)
    folder = claude_connection.root()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "disconnect").write_text("disconnect", encoding="utf-8")
    turn = _turn()
    assert turn.notices == [f"{chat_agentic.NOT_CONNECTED} {chat_agentic.USER_DISCONNECTED}"]
    assert (folder / "disconnect").exists() and not (folder / "connect_requested").exists()


def test_n3_the_library_is_consented_for_the_app_only_and_never_beyond_the_readable_set():
    with chat_continuation.app_turn(frozenset({"ctr", "std"}), 0) as turn:
        assert claude_app_lane.chat_consented() == frozenset()  # nothing opened yet, and outside an app request
        turn.open_library({"ctr", "std", "secret"})
        assert claude_app_lane.chat_consented() == frozenset()  # never on the Claude API
        with claude_app_lane.app_request():
            assert claude_app_lane.chat_consented() == frozenset({"ctr", "std"})  # "secret" is not readable: never consented
        turn.declare({"ctr"})
        with claude_app_lane.app_request():
            assert claude_app_lane.chat_consented() == frozenset({"ctr", "std"})
    assert claude_app_lane._CHAT.get() == frozenset()


def test_with_nothing_picked_an_older_copy_is_not_searched_and_a_picked_one_is(connected, spies, monkeypatch):
    from app import technical_query_revisions

    old = sorted(ALL)[0]
    monkeypatch.setattr(technical_query_revisions, "older_copies", lambda conn, among, question=None, **_k: frozenset({old}))
    _ask("What does the invented contract say on the notice period?")
    _ask("What does the invented contract say on the notice period?", document_ids=[old, sorted(ALL)[1]])
    free, picked = spies["agentic"][0], spies["agentic"][-1]
    assert old not in free["allowed_document_ids"] and free["counts_scope"] == ALL
    assert old in picked["allowed_document_ids"] and old in picked["selected"]


@pytest.mark.parametrize("names", [{"document_id": True}, {"scope_ids": True}])
def test_an_older_copy_that_the_question_names_is_still_read(connected, spies, monkeypatch, names):
    from app import technical_query_revisions, understanding

    old = sorted(ALL)[0]
    monkeypatch.setattr(technical_query_revisions, "older_copies", lambda conn, among, question=None, **_k: frozenset({old}))
    told = {"document_id": old} if "document_id" in names else {"scope_ids": [old]}
    real = understanding.Understanding.to_dict
    monkeypatch.setattr(understanding.Understanding, "to_dict", lambda self: {**real(self), **told})
    _ask("What does the invented paper say on the notice period?")
    seen = spies["agentic"][0]["allowed_document_ids"] if spies["agentic"] else spies["document"][0]["allowed_document_ids"]
    assert old in seen

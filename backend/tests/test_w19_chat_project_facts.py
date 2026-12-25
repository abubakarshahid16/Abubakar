"""W19 F2: chat uses the person-confirmed project facts (`chat_project_facts`). Invented documents and values only (ZQ, 2031).

  1  a fact whose scope document is not in the turn is still used (the app lane and the local model);
  2  a caller who may not read a fact's scope gets nothing of it (counted, never named), also through the continuation path;
  3  a superseded fact is never used;
  4  "30 calendar days from the Work Commencement Date" with 2031-11-01 gives 2031-12-01, labelled, by code;
  5  working days without a weekend set are refused, with the reason said;
  6  a Gantt task built from a computed date is an owner assumption, never "found in the source";
  7  the Claude API lane (and Claude with a picked document) gets no fact, and the turn says so;
  8  no fact's value or note reaches a log;
  9  the intent step decides (a Gantt / timeline / its own about_dates), no word list; no step: the facts are given;
 10  the way back; the source guard.
"""

from __future__ import annotations

import inspect
import json
import logging
from datetime import date

import pytest

from app import (
    answer,
    chat,
    chat_continuation,
    chat_gantt,
    chat_project_facts,
    claude_app_lane,
    claude_approved,
    claude_host,
    db,
)
from app import project_facts as pf
from app import reasoning_provider as rp
from app.config import settings
from tests.test_chat import temp_storage  # noqa: F401 - the fixture
from tests.test_w19_conversation_continuation import (  # noqa: F401 - app_lane is a fixture (usefixtures)
    FakeEngine,
    _doc,
    app_lane,
)

pytestmark = pytest.mark.usefixtures("temp_storage")

READABLE = frozenset({"zq1", "zq2", "zqc"})
EVERY = READABLE | {"zqx"}
P1 = "Package ZQ-1 mechanical completion is due within 30 calendar days from the Work Commencement Date."
P2 = "Package ZQ-2 erection is due within 20 working days from the Work Commencement Date."
Q1 = "When are the ZQ packages due?"
A1 = 'ZQ-1 is due 30 calendar days after commencement [S1 "within 30 calendar days from the Work Commencement Date"].'
NOTE = "ZQ-NOTE-INVENTED-4471"
GANTT_ANSWER = ('ZQ-1 is due 30 calendar days after commencement [S1 "within 30 calendar days from the Work Commencement Date"].\n'
                '```gantt\n{"title": "ZQ packages", "tasks": [{"id": "t1", "label": "ZQ-1 completion", "start": "2031-12-01", '
                '"milestone": true, "date_basis": "stated", "sources": [1]}], "sources": [1]}\n```')


@pytest.fixture
def library():
    with db.connect() as conn:
        for d in sorted(EVERY):
            _doc(conn, d, f"INV-{d.upper()}-100.pdf")
    with db.connect() as conn:
        old = pf.add_fact(conn, scope_id="zqc", kind="work_commencement_date", value="2031-10-15", basis=pf.BASIS_PROVISIONAL,
                          entered_by="admin@invented.test")
        pf.add_fact(conn, scope_id="zqc", kind="work_commencement_date", value="2031-11-01", basis=pf.BASIS_PROVISIONAL,
                    entered_by="admin@invented.test", supersedes=old.id, note=NOTE)
        pf.add_fact(conn, scope_id="zqx", kind="effective_date", value="2031-07-07", basis=pf.BASIS_PROVISIONAL,
                    entered_by="admin@invented.test")
        pf.add_fact(conn, scope_id="zqc", kind="other", value="an invented note fact", basis=pf.BASIS_PROVISIONAL,
                    entered_by="admin@invented.test")


def _passage(doc, text):
    return {"chunk_id": f"{doc}-1", "document_id": doc, "filename": f"INV-{doc.upper()}-100.pdf", "page_start": 1, "page_end": 1,
            "section": None, "text": text, "score": 1.0}


def _document_turn(convo):
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text=Q1, resolved_question=Q1, carried_terms=[])
    payload = {"route": "document", "retrieval_mode": "agentic", "input_kind": "document",
               "passages": [_passage("zq1", P1), _passage("zq2", P2)], "cited": [1],
               "claims": [{"n": 1, "quote": "within 30 calendar days from the Work Commencement Date"}]}
    return chat._insert_message(conn, convo, role="assistant", text=A1, answer_type="generated", reason=None, explains_id=None,
                                payload=payload)


def _decision(fmt="gantt", uses=True, **extra):
    return json.dumps({"objective": "the package dates as a Gantt chart", "uses_previous_answer": uses, "needs_more_documents": False,
                       "format": fmt, "subject_scope": "", **extra})


@pytest.fixture
def seen(monkeypatch):
    got = {"generate": [], "claude_first": []}

    def call_model(prompt, timeout=180.0):
        got["generate"].append({"prompt": prompt, "carried": claude_approved.carried(), "app": claude_app_lane._CHAT.get()})
        return {"response": GANTT_ANSWER, "model": "invented", "provider": "claude"}

    def claude_first(question, **kw):
        if kw.get("preference") == "local":
            return None
        got["claude_first"].append({"history": kw.get("history") or "", "carried": claude_approved.carried()})
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "A general answer.", "reason": None, "passages": [], "provider": "claude", "steps": []}

    monkeypatch.setattr(answer, "_call_model", call_model)
    from app import chat_claude_first

    monkeypatch.setattr(chat_claude_first, "answer", claude_first)
    return got


def _app_gantt(monkeypatch, allowed=READABLE, decision=None):
    monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(decision or _decision()))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    return chat.ask(convo, "show me a Gantt chart", allowed_document_ids=allowed, model="claude")


# ------------------------------------------------------------------------------------------------------------ 1, 2, 3


@pytest.mark.usefixtures("app_lane")
def test_a_fact_whose_scope_is_not_in_the_turn_is_used_on_the_app_lane(library, seen, monkeypatch):
    out = _app_gantt(monkeypatch)
    sent = seen["generate"][0]
    assert "work commencement date: 2031-11-01 (owner-provided provisional, not from the contract)" in sent["prompt"]
    assert chat_project_facts.FACT_LABEL in sent["prompt"]  # the label the model is told to say
    assert "zqc" in sent["carried"] and "zqc" in sent["app"]  # its scope declared to the send gate and consented for the app
    assert "zqc" in out["context_document_ids"]  # a revoked grant withholds the turn
    assert out["project_facts"]["lane"] == "app" and len(out["project_facts"]["fact_ids"]) == 1
    # never merged into a passage: the passages are the previous answer's own
    assert all("2031-11-01" not in p["text"] for p in out["passages"])


@pytest.mark.usefixtures("app_lane")
def test_a_superseded_fact_and_a_note_fact_are_never_used(library, seen, monkeypatch):
    _app_gantt(monkeypatch)
    prompt = seen["generate"][0]["prompt"]
    assert "2031-10-15" not in prompt and "an invented note fact" not in prompt and NOTE not in prompt


@pytest.mark.usefixtures("app_lane")
def test_a_caller_who_may_not_read_the_scope_gets_nothing_not_even_a_count(library, seen, monkeypatch):
    out = _app_gantt(monkeypatch)  # the continuation path: the intent step read a Gantt follow-up
    sent = seen["generate"][0]
    assert "2031-07-07" not in sent["prompt"] and "effective date" not in sent["prompt"]
    assert "zqx" not in sent["carried"] and "zqx" not in sent["app"] and "zqx" not in out["context_document_ids"]
    told = " ".join(out["notices"])
    assert "not used" not in told and "may not open" not in told  # no hint that a fact exists elsewhere (review A of #2236)
    assert "2031-07-07" not in json.dumps(out) and "INV-ZQX" not in json.dumps(out) and "zqx" not in json.dumps(out["notices"])


@pytest.mark.usefixtures("app_lane")
def test_the_same_fact_is_used_by_a_caller_who_may_read_its_scope(library, seen, monkeypatch):
    # the control of the test above: the fact is held back by access, not by anything else
    _app_gantt(monkeypatch, allowed=EVERY)
    sent = seen["generate"][0]
    assert "effective date: 2031-07-07" in sent["prompt"] and "zqx" in sent["carried"]


@pytest.mark.usefixtures("app_lane")
def test_a_scope_blocked_for_the_app_gives_nothing_to_the_app(library, seen, monkeypatch):
    hashes = {r["id"]: r["sha256"] for r in db.connect().execute("SELECT id, sha256 FROM documents")}
    monkeypatch.setattr(claude_approved, "blocked_hashes", lambda: frozenset({hashes["zqc"]}))
    _app_gantt(monkeypatch)
    sent = seen["generate"][0]
    assert "2031-11-01" not in sent["prompt"] and "zqc" not in sent["carried"]


def test_the_local_model_uses_a_fact_whose_scope_is_not_in_the_turn(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)

    def refuse(*_a, **_k):
        raise AssertionError("nothing may go to Claude on Local")

    monkeypatch.setattr(claude_host.HostProvider, "reason", refuse)
    monkeypatch.setattr(rp.ClaudeProvider, "reason", refuse)
    monkeypatch.setattr(rp.OllamaProvider, "reason", lambda self, packet: FakeEngine(_decision()).reason(packet))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "show me a Gantt chart", allowed_document_ids=READABLE, model="local")
    sent = seen["generate"][0]
    assert "work commencement date: 2031-11-01" in sent["prompt"] and "2031-07-07" not in sent["prompt"]
    assert "zqc" in sent["carried"] and "zqx" not in sent["carried"]  # declared: a request reaching the Claude API is refused
    assert out["project_facts"]["lane"] == "local"


# ------------------------------------------------------------------------------------------------------------ 4, 5


def _facts():
    with db.connect() as conn:
        return pf.facts_for(conn, pf_scope(READABLE), "zqc")


def pf_scope(ids):
    from app import access

    return access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids))


def test_thirty_calendar_days_from_the_commencement_date_is_worked_out_by_code(library):
    computed, refused = chat_project_facts.calculate([_passage("zq1", P1)], _facts())
    assert refused == []
    assert [c["date"] for c in computed] == ["2031-12-01"]
    assert computed[0]["label"] == "calculated by code from the owner's provisional date"
    assert computed[0]["date"] == pf.add_days(date(2031, 11, 1), 30).value.isoformat()
    assert "30 days from the work commencement date 2031-11-01" in computed[0]["how"]


@pytest.mark.parametrize("text", ["thirty (30) calendar days from the Work Commencement Date",
                                  "30 days after the date of commencement of the Works",
                                  "30 calendar days following the work commencement date"])
def test_the_spellings_of_the_same_count(library, text):
    computed, _ = chat_project_facts.calculate([_passage("zq1", text)], _facts())
    assert [c["date"] for c in computed] == ["2031-12-01"]


def test_working_days_are_refused_without_a_weekend_set(library):
    computed, refused = chat_project_facts.calculate([_passage("zq2", P2)], _facts())
    assert computed == []
    assert len(refused) == 1 and "no weekend days are set" in refused[0]["reason"] and "20 working days" in refused[0]["reason"]
    # with the contract's weekend given, code counts them
    got, none = chat_project_facts.calculate([_passage("zq2", P2)], _facts(), weekend=pf.WEEKEND_SAT_SUN)
    assert none == [] and got[0]["date"] == pf.add_working_days(date(2031, 11, 1), 20, weekend=pf.WEEKEND_SAT_SUN).value.isoformat()


def test_a_passage_with_no_fact_of_its_kind_gives_nothing(library):
    computed, refused = chat_project_facts.calculate([_passage("zq1", "within 10 days from the Notice to Proceed")], _facts())
    assert computed == [] and refused == []


@pytest.mark.usefixtures("app_lane")
def test_the_turn_says_what_code_calculated_and_what_it_refused(library, seen, monkeypatch):
    out = _app_gantt(monkeypatch)
    prompt = seen["generate"][0]["prompt"]
    assert "2031-12-01: 30 days from the work commencement date 2031-11-01" in prompt  # the computed anchor, given to the model
    told = " ".join(out["notices"])
    assert ("This answer uses project facts entered by people, not the contract: work commencement date 2031-11-01 "
            "(owner-provided provisional, not from the contract).") in told
    assert "Dates calculated by code: 2031-12-01" in told and "calculated by code from the owner's provisional date" in told
    assert "Not calculated:" in told and "no weekend days are set" in told
    assert [c["date"] for c in out["project_facts"]["computed"]] == ["2031-12-01"]


# ------------------------------------------------------------------------------------------------------------ 6


@pytest.mark.usefixtures("app_lane")
def test_a_gantt_task_from_a_computed_date_is_an_owner_assumption(library, seen, monkeypatch):
    out = _app_gantt(monkeypatch)
    (record,) = [c for c in out["visual_checks"] if "schedule" in c]
    task = record["schedule"]["tasks"]["t1"]
    assert task["status"] == "owner_assumption" and task["found"] == []  # never "found in the source"
    assert "2031-12-01" in task["assumed"][0] and chat_gantt.OWNER_DATE_WORDS in task["assumed"][0]
    assert record["state"] != "found"


def test_the_gantt_check_by_itself():
    spec = {"title": "ZQ", "tasks": [{"id": "t1", "label": "ZQ-1", "start": "2031-12-01", "milestone": True, "date_basis": "stated",
                                      "sources": [1]}], "sources": [1], "anchors": [], "groups": [], "notes": []}
    passages = [{"text": P1}]
    plain = chat_gantt.check("gantt", spec, passages)["schedule"]["tasks"]["t1"]
    owned = chat_gantt.check("gantt", spec, passages, frozenset({"2031-12-01"}))["schedule"]["tasks"]["t1"]
    assert plain["status"] not in ("owner_assumption", "stated_found") and "assumed" not in plain
    assert owned["status"] == "owner_assumption"
    printed = chat_gantt.check("gantt", spec, [{"text": "Completion on 2031-12-01."}], frozenset({"2031-12-01"}))
    assert printed["schedule"]["tasks"]["t1"]["status"] == "stated_found"  # a date the source prints is found, fact or not


# ------------------------------------------------------------------------------------------------------------ 7


def test_the_claude_api_lane_gets_no_fact_and_says_so(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "not connected"))
    monkeypatch.setattr(chat_continuation, "decide", lambda *a, **k: None)
    convo = chat.create_conversation()["id"]
    out = chat.ask(convo, "when does the work start?", allowed_document_ids=READABLE, model="claude")
    call = seen["claude_first"][0]
    assert "2031-11-01" not in call["history"] and "zqc" not in (call["carried"] or frozenset())
    assert any("were not given to Claude" in n for n in out["notices"])
    assert out["project_facts"]["fact_ids"] == [] and out["project_facts"]["lane"] == "api"
    assert "2031-11-01" not in json.dumps(out["notices"])  # counted only


@pytest.mark.usefixtures("app_lane")
def test_claude_with_a_picked_document_gets_no_fact(library, seen, monkeypatch):
    convo = chat.create_conversation()["id"]
    chat.ask(convo, "when does the work start?", allowed_document_ids=READABLE, model="claude", document_ids=frozenset({"zq1"}))
    assert all("2031-11-01" not in c["history"] for c in seen["claude_first"])
    assert all("2031-11-01" not in g["prompt"] for g in seen["generate"])


def test_the_lane_rule():
    assert chat_project_facts.lane_for("claude", object()) == chat_project_facts.LANE_APP
    assert chat_project_facts.lane_for("local", None) == chat_project_facts.LANE_LOCAL
    assert chat_project_facts.lane_for("claude", None) == chat_project_facts.LANE_API
    turn = chat_project_facts.TurnFacts(lane=chat_project_facts.LANE_API, facts=["x"])
    assert not turn.given and turn.block() == ""


# ------------------------------------------------------------------------------------------------------------ 8


@pytest.mark.usefixtures("app_lane")
def test_no_fact_text_in_logs(library, seen, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    _app_gantt(monkeypatch)
    assert seen["generate"]  # the facts were really given
    assert "2031-11-01" not in caplog.text and NOTE not in caplog.text and "2031-07-07" not in caplog.text


# ------------------------------------------------------------------------------------------------------------ 9


@pytest.mark.usefixtures("app_lane")
def test_the_intent_step_decides_when_it_ran(library, seen, monkeypatch):
    out = _app_gantt(monkeypatch, decision=_decision(fmt="table", about_dates=False))
    assert all("2031-11-01" not in g["prompt"] for g in seen["generate"]) and "project_facts" not in out


@pytest.mark.usefixtures("app_lane")
def test_the_intent_step_may_say_a_text_answer_is_about_dates(library, seen, monkeypatch):
    _app_gantt(monkeypatch, decision=_decision(fmt="table", about_dates=True))
    assert "work commencement date: 2031-11-01" in seen["generate"][0]["prompt"]


def test_with_no_step_the_facts_are_given():
    assert chat_project_facts.wanted(None, step_ran=False)
    no = chat_continuation.Decision("x", True, False, "text", "", False)
    said_nothing = chat_continuation.Decision("x", True, False, "text", "")
    assert not chat_project_facts.wanted(no, step_ran=True)
    assert chat_project_facts.wanted(said_nothing, step_ran=True)
    assert chat_project_facts.wanted(chat_continuation.Decision("x", True, False, "timeline", "", False), step_ran=True)


def test_the_step_answer_with_about_dates_is_validated():
    got = chat_continuation.validate(_decision(about_dates=True))
    assert got is not None and got.about_dates is True
    assert chat_continuation.validate(_decision(about_dates="yes")) is None
    assert chat_continuation.validate(_decision(about_dates=None)) is None
    assert chat_continuation.validate(_decision()).about_dates is None


# ------------------------------------------------------------------------------------------------------------ 10


@pytest.mark.usefixtures("app_lane")
def test_the_way_back(library, seen, monkeypatch):
    monkeypatch.setattr(settings, "chat_project_facts_enabled", False)
    out = _app_gantt(monkeypatch)
    assert "2031-11-01" not in seen["generate"][0]["prompt"] and "project_facts" not in out
    assert "zqc" not in seen["generate"][0]["carried"]


def test_chat_reads_the_project_facts_through_the_one_module():
    chat_src = inspect.getsource(chat)
    assert "chat_project_facts.gather(" in chat_src and "chat_project_facts.calculate(" in chat_src
    assert "chat_project_facts.notices(" in chat_src and "owner_dates)" in chat_src
    mod = inspect.getsource(chat_project_facts)
    for used in ("project_facts.facts_for(", "project_facts.may_read_scope(", "project_facts.prompt_block(", "project_facts.add_days("):
        assert used in mod, used
    assert "log.info(" in mod and "f.value" not in "".join(line for line in mod.splitlines() if "log." in line)


# ------------------------------------------------------------------------------------------------------------ review round 1 (#2236)


@pytest.mark.parametrize("text", ["within 30 days after the Effective Date of Termination.",
                                  "within 30 days after the Effective Date of the Amendment.",
                                  "within 30 days from the Commencement Date of Phase 2.",
                                  "within 30 days from the Work Commencement Date of the Contract Amendment.",
                                  "within 30 days from the Work Commencement Date for Phase 2.",
                                  # review round 2: punctuation alone never ends the clause
                                  "within 30 days after the Effective Date) of Phase 2.",
                                  "within 30 days after the Effective Date, of Phase 2.",
                                  "within 30 days after the Effective Date, Phase 2.",
                                  "within 30 days after the Effective Date: Phase 2.",
                                  "within 30 days after the Effective Date; Phase 2.",
                                  "within 30 days after the Effective Date, being the date of termination.",
                                  "within 30 days after the Effective Date) 2 of Phase 2.",
                                  "within 30 days after the Effective Date, 2nd Amendment.",
                                  "within 30 days after the Effective Date, 2 Phase 2.",
                                  # LOWs of #2236: a joining word that only starts a further qualifier
                                  "within 30 days after the Effective Date is for Phase 9.",
                                  "within 30 days after the Effective Date are for Phase 9.",
                                  "within 30 days after the Effective Date is of the ZQ Annex.",
                                  # more than 200 commas then more words: the cut never reads as the end of the text
                                  "within 30 days after the Effective Date" + "," * 230 + " Phase 9."])
def test_a_date_of_something_else_is_refused(library, text):
    with db.connect() as conn:
        pf.add_fact(conn, scope_id="zqc", kind="effective_date", value="2031-09-01", basis=pf.BASIS_PROVISIONAL,
                    entered_by="admin@invented.test")
        facts = pf.facts_for(conn, pf_scope(READABLE), "zqc")
    computed, refused = chat_project_facts.calculate([_passage("zq1", text)], facts)
    assert computed == [] and len(refused) == 1 and chat_project_facts.OTHER_DATE_REFUSED in refused[0]["reason"]


@pytest.mark.parametrize("text", ["within 30 days from the Work Commencement Date of the Contract.",
                                  "within 30 days from the Work Commencement Date of the Works, and",
                                  "within 30 days from the Work Commencement Date of the Agreement",
                                  "within 30 days from the Work Commencement Date shall be",
                                  "within 30 days from the Work Commencement Date",
                                  "within 30 days from the Work Commencement Date. Phase 2 follows.",
                                  "within 30 days from the Work Commencement Date, and",
                                  "within 30 days from the Work Commencement Date of the Contract), or",
                                  "within 30 days from the Work Commencement Date until the ZQ-9 handover",
                                  "within 30 days from the Work Commencement Date, until 2031"])
def test_the_contract_s_own_date_is_computed(library, text):
    computed, refused = chat_project_facts.calculate([_passage("zq1", text)], _facts())
    assert refused == [] and [c["date"] for c in computed] == ["2031-12-01"]


@pytest.mark.parametrize("text", ["within 30-45 days from the Work Commencement Date.",
                                  "within 30 to 45 days from the Work Commencement Date.",
                                  "within 30 \u2013 45 calendar days from the Work Commencement Date.",
                                  "within 10 -- 30 days from the Work Commencement Date.",
                                  "within 10 --- 30 days from the Work Commencement Date.",
                                  "within 10 - - 30 days from the Work Commencement Date."])
def test_a_range_computes_nothing_and_says_so(library, text):
    computed, refused = chat_project_facts.calculate([_passage("zq1", text)], _facts())
    assert computed == [] and len(refused) == 1 and chat_project_facts.RANGE_REFUSED in refused[0]["reason"]


def test_two_facts_of_one_kind_with_different_dates_are_never_chosen_between(library):
    with db.connect() as conn:
        pf.add_fact(conn, scope_id="zq2", kind="work_commencement_date", value="2031-11-20", basis=pf.BASIS_PROVISIONAL,
                    entered_by="admin@invented.test")
        both = chat_project_facts.gather(conn, READABLE, lane=chat_project_facts.LANE_LOCAL).facts
    computed, refused = chat_project_facts.calculate([_passage("zq1", P1)], both)
    assert computed == [] and len(refused) == 1 and chat_project_facts.AMBIGUOUS_REFUSED in refused[0]["reason"]
    own, none = chat_project_facts.calculate([_passage("zq2", P1)], both)  # the passage's own collection decides
    assert none == [] and [c["date"] for c in own] == ["2031-12-20"]


def test_calendar_and_working_days_of_the_same_number_are_two_counts(library):
    text = "30 calendar days from the Work Commencement Date; 30 working days from the Work Commencement Date."
    computed, refused = chat_project_facts.calculate([_passage("zq1", text)], _facts())
    assert [c["date"] for c in computed] == ["2031-12-01"] and len(refused) == 1 and "30 working days" in refused[0]["reason"]


def test_given_to_the_ai_is_never_said_when_no_prompt_carried_the_facts(library):
    with db.connect() as conn:
        turn = chat_project_facts.gather(conn, READABLE, lane=chat_project_facts.LANE_APP)
    turn.computed, turn.refused = chat_project_facts.calculate([_passage("zq1", P1), _passage("zq2", P2)], turn.facts)
    assert turn.given and not turn.sent
    assert chat_project_facts.notices(turn, "2031-12-01") == []
    stored = chat_project_facts.record(turn)
    assert not chat_project_facts.holds_fact(stored) and "2031" not in json.dumps(stored)
    turn.sent = True
    told = " ".join(chat_project_facts.notices(turn, "no date here"))
    assert "this answer does not use them" in told and chat_project_facts.holds_fact(chat_project_facts.record(turn))


def _revoked(convo):
    return chat.get_messages(convo, allowed_document_ids=READABLE - {"zqc"})[-1]


def _local(monkeypatch, decision):
    monkeypatch.setattr(settings, "chat_continuation_enabled", True)
    monkeypatch.setattr(rp.OllamaProvider, "reason", lambda self, packet: FakeEngine(decision).reason(packet))


@pytest.mark.parametrize("lane", ["app", "local"])
def test_a_turn_carrying_a_fact_is_withheld_when_the_scope_is_revoked(library, seen, monkeypatch, request, lane):
    if lane == "app":
        request.getfixturevalue("app_lane")
        monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision()))
    else:
        _local(monkeypatch, _decision())
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "show me a Gantt chart", allowed_document_ids=READABLE, model="claude" if lane == "app" else "local")
    assert "zqc" in out["context_document_ids"] and out["project_facts"]["computed"]
    assert _revoked(convo)["text"] == chat.WITHHELD_TEXT


@pytest.mark.parametrize("lane", ["app", "local"])
def test_the_original_page_path_keeps_nothing_of_a_fact(library, seen, monkeypatch, request, lane):
    # review A of #2236: "show me the original page" never builds a prompt, so nothing calculated from a fact may be stored with it;
    # after the scope is revoked the turn shows nothing of the fact
    if lane == "app":
        request.getfixturevalue("app_lane")
        monkeypatch.setattr(chat_continuation, "_provider", lambda model: FakeEngine(_decision(fmt="drawing")))
    else:
        _local(monkeypatch, _decision(fmt="drawing"))
    convo = chat.create_conversation()["id"]
    _document_turn(convo)
    out = chat.ask(convo, "show me the original page", allowed_document_ids=READABLE, model="claude" if lane == "app" else "local")
    assert out["page_pictures"] and not seen["generate"]
    stored = out["project_facts"]
    assert stored["computed"] == [] and stored["fact_ids"] == [] and not chat_project_facts.holds_fact(stored)
    shown = _revoked(convo)
    assert "2031-11-01" not in json.dumps(shown) and "2031-12-01" not in json.dumps(shown)


def test_switched_off_the_intent_step_is_exactly_main_s(library, monkeypatch):
    import hashlib

    monkeypatch.setattr(settings, "chat_project_facts_enabled", False)
    engine = FakeEngine(_decision())
    chat_continuation.decide("show me a Gantt chart", "earlier", model="local", provider=engine)
    asked = engine.packets[0]
    # sha256 of main's SYSTEM text (chat-intent-v1), taken from origin/main before this PR
    assert hashlib.sha256(asked.system.encode()).hexdigest() == "312fd82c74d6f17a2727e903ebd6050a32dbbf624380a07768a6f035e70909b4"
    assert asked.prompt_version == "chat-intent-v1" and "about_dates" not in json.dumps(asked.json_schema)
    assert chat_continuation.validate(_decision(about_dates=True)) is None  # main's strict key set
    monkeypatch.setattr(settings, "chat_project_facts_enabled", True)
    assert chat_continuation.step_prompt()[2] == "chat-intent-v2" and "about_dates" in chat_continuation.step_prompt()[0]


def test_the_clause_end_rule_never_scans_long_runs_of_spaces():
    import time
    for tail in (" " * 50000 + "x", "\n" * 50000 + "x", ", " + " " * 50000 + "x"):
        started = time.perf_counter()
        assert chat_project_facts._ENDS.match(tail) is None
        assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize("text", ["1" + " " * 50000 + "x", "1 days" + " " * 50000 + "x", "1 days" + ",," * 25000 + "x",
                                  "1 " * 25000 + "x", "30 days from the Effective Date" + " " * 50000 + "x",
                                  "1" + " " * 50000 + "- 30 days from the Effective Date."])
def test_long_layout_gaps_never_stall_the_calculation(library, text):
    import time
    started = time.perf_counter()
    chat_project_facts.calculate([_passage("zq1", text)], _facts())
    assert time.perf_counter() - started < 0.5


def test_the_rest_after_a_match_is_a_capped_slice_not_a_copy_of_the_text():
    src = inspect.getsource(chat_project_facts.calculate)
    assert "text[m.end():]" not in src and "text[m.end():m.end() + _REST_LOOK]" in src


def test_new_patterns_are_fast_on_spaces_and_commas():
    import time
    for body in (" " * 50000 + "x", "," * 50000):
        for text in ("10 -- " + body, "30 days from the Effective Date is" + body, "30 days from the Effective Date" + body,
                     "30 days from the Effective Date until" + body):
            started = time.perf_counter()
            chat_project_facts.calculate([_passage("zq1", text)], _facts())
            assert time.perf_counter() - started < 0.1
        started = time.perf_counter()
        assert chat_project_facts._RANGE_BEFORE.search(("10 " + body)[:chat_project_facts._RANGE_LOOK]) is None
        chat_project_facts._ENDS.match(("is" + body)[:chat_project_facts._ENDS_LOOK])
        assert time.perf_counter() - started < 0.1

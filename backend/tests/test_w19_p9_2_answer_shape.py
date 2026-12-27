"""W19 P9-2: the shape of a chat answer is Claude's (CHAT_ANSWER_SHAPE_ENABLED, its way back). Invented documents and questions only;
the connected Claude app is played by the scripted provider of `test_agentic_rag_chat` (no model, no network, no queue).

Acceptance points, written before the code:
  P0 the switch off: every prompt, tool and history line is main's, byte for byte (sha256 pins of main at the merge of #2229);
  P1 the switch on: ONE visual instruction (`visual_spec.PROMPT`) on every chat route that writes an answer: Claude-first chat, the
     investigation (its system prompt, its correction), a rewrite, the contract synthesis, a comparison on Claude; told once each;
     the old per-route chart text is gone from them;
  P2 the investigation's `finish` carries visuals AS DATA; code writes them in as ```visual blocks before the checks, and the final
     step draws them with the server's record (hash, number check); a broken item is left out WITH its reason, never silently;
  P3 the self-challenge round only for a reason code finds; AI calls per turn counted on invented replays, before and after;
  P4 earlier answers keep their line breaks in the history (a table stays a table); a small local budget keeps its old turn size;
  P5 the whole-contract synthesis follows the question: no fixed sections;
  P6 the connected app's chat reply may carry visuals beside its text; every other lane (a technical query) is untouched.
"""

from __future__ import annotations

import hashlib
import json
import types

import pytest

from app import (
    answer_sections,
    chat_agentic,
    chat_answers,
    chat_claude_first,
    chat_contracts,
    chat_documents_compare as cdc,
    chat_model,
    chat_visual_blocks,
    claude_host,
    visual_spec,
)
from app.config import settings
from tests.test_agentic_rag_chat import ALL, GOOD, INVENTED, App, ask, finish, library, two_document_rounds  # noqa: F401 - autouse
from tests.test_wp009_chat_compare import put


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def shape(monkeypatch):
    def turn(on: bool) -> None:
        monkeypatch.setattr(settings, "chat_answer_shape_enabled", on)

    monkeypatch.setattr(settings, "chat_continuation_enabled", True)  # production's default: main's prompts carry the chart rules
    return turn


# ------------------------------------------------------------------------------------------------------------ P0 the switch off

#: sha256 of main's prompts (origin/main 5a9a6d2b + #2229 at d5554d11, production defaults): the switch off sends exactly these.
#: 16 Dec 2026 (goal 8): agentic re-pinned for its one library_counts line (the tool itself is offered only on the connected app).
MAIN = {
    #: 27 Dec 2026: re-pinned for one change: the assistant is called Sanad, and one paragraph says how it speaks of itself: plain words, no product or
    #: maker, never that text stays on this computer (live it said "built on the AI, a model made by The AI service").
    "claude_first": "f45263ad328a1ed540049094a518d2cc992b9ec588d4ad8f61410617f83a3fb1",
    #: 25 Dec 2026: re-pinned for two sentences: "The question needs more than one document" is gone (one can settle it now), and a limit or a
    #: requirement is never given from general knowledge.
    "agentic": "e943bf28bc4ce866bf12facfde4c1e2399c8c1167bb79008852e9d55d6e47b51",
    "agentic_tools": "17b509acb5698eb33922256e87eb4caad2ad7ef8006557a7689e8f848d6d8ea0",
    "correction": "dedce8bbdf3e96a609c5c8f1b545dd1f8e3717dfc115465a69edefe17ede48bf",
    "synthesis": "de23021cc4ffeead11594eb5f2af67854320a9c9d6454a8b6678f163cb348f81",
    "rewrite_rules": "f05463e0825eabf2b1da2bc59b4734946e3b08897d74be6c9c9d570baccc4224",
    # chat-documents-compare-v2 (15 Dec 2026): the comparison prompt now asks the AI to pair values of one quantity ("values")
    "compare": "8b2952882cb776e944fdd877c72638bb3e55d121f94fa75c85b02c90252513d0",
    "host_free": "16def58e3cbe1577edd06e3c365443d23a1ab5712e1a57fa3a6eb1c6fa054b11",
    "turn": "7012bec17cdb61a0eda9b035dd08dc74a9624288760676e442c946d9add1b775",
}
TURN = {"role": "assistant", "text": "Line one [S1]\n\n\n| a | b |\n|---|---|\n| 1 | 2 |"}


def _pinned(system: str) -> str:
    """The prompt without the rule of 25 Dec 2026 for how to search and to put the answer first (`answer_sections.writing`), which is sent in
    every state of the switches and stands in it exactly once: everything around it stays pinned."""
    rule = answer_sections.writing()
    assert system.count(rule) == 1
    return system.replace(rule, "")


def _system_of_claude_first(monkeypatch) -> str:  # noqa: ARG001
    """The system prompt `chat_claude_first.answer` sends (it calls `system_prompt()` once per turn)."""
    return chat_claude_first.system_prompt()


def test_p0_switch_off_every_prompt_is_main_s(shape, monkeypatch):
    shape(False)
    monkeypatch.setattr(settings, "chat_calc_check_enabled", False)  # goal 6's own way back: main's prompts had no calc block
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    assert sha(_pinned(run.system_prompt())) == MAIN["agentic"] and run.PROMPT_VERSION == "chat-investigation-v2"
    assert sha(json.dumps(run.offered_tools(), sort_keys=True)) == MAIN["agentic_tools"]
    assert sha(chat_contracts.synthesis_prompt("q", "f", chat_contracts.ONCE_TEXT)) == MAIN["synthesis"]
    assert sha(chat_visual_blocks.visual_instructions()) == MAIN["rewrite_rules"]
    assert sha(cdc.SYSTEM_PROMPT + json.dumps(cdc.SCHEMA, sort_keys=True)) == MAIN["compare"]
    assert sha(claude_host.FREE_TEXT_FORMAT) == MAIN["host_free"]
    assert sha(chat_model._turn_text(TURN)) == MAIN["turn"]
    sent = {}
    run.messages, run.cancel = [], __import__("threading").Event()
    run._ask = lambda messages, cancel, final=False: sent.setdefault("w", messages[-1]["content"]) and None
    run.correct("t", [{"text": "a point", "why": "not found"}])
    assert sha(chat_agentic.CORRECTION_CHARTS) == MAIN["correction"] and "VISUALS" not in sent["w"]
    assert sha(_pinned(_system_of_claude_first(monkeypatch))) == MAIN["claude_first"]
    host = claude_host.HostProvider(claude_host.CHAT, step="chat")
    assert not host._visuals_channel(types.SimpleNamespace(system=visual_spec.PROMPT))


# ------------------------------------------------------------------------------------------------------------ P1 one instruction

def test_p1_one_visual_instruction_on_every_route(shape, monkeypatch):
    shape(True)
    one = chat_visual_blocks.visual_instructions()
    assert visual_spec.PROMPT in one and "```chart" not in one and "```gantt" not in one
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    routes = {
        "claude_first": _system_of_claude_first(monkeypatch),
        "agentic": run.system_prompt(),
        "correction": chat_agentic.CORRECTION_SHAPE,
        "synthesis_system": run.system_prompt(),  # the synthesis is a ChatInvestigation request: the same system prompt
    }
    for name, text in routes.items():
        if name == "correction":
            assert "VISUALS" in text and "```chart" not in text, name
            continue
        assert text.count(visual_spec.PROMPT) == 1, name  # told once
        assert "TABLES, CHARTS AND DIAGRAMS" not in text and "```chart" not in text and "```diagram" not in text, name
    assert run.PROMPT_VERSION == "chat-investigation-v3"
    assert any(t["name"] == "finish" and "visuals" in t["input_schema"]["properties"] for t in run.offered_tools())
    # a rewrite to a drawn form carries the one instruction, never the old fence names
    seen = {}
    monkeypatch.setattr("app.answer.generate_from_passages",
                        lambda text, passages, **kw: seen.setdefault("text", text) and {"answer": "x"})  # fmt: skip
    previous = {"id": "m1", "text": "A [S1]", "payload": {"passages": [{"document_id": "ctr", "text": "t", "page_start": 1,
                                                                         "page_end": 1, "chunk_id": "c"}]}}  # fmt: skip
    monkeypatch.setattr(chat_answers, "_previous_passages", lambda prev: prev["payload"]["passages"])
    monkeypatch.setattr(chat_model, "claude_will_answer", lambda preference: preference == "claude")
    chat_answers.rewrite(previous, styles=["chart"], history="", preference="claude", question="as a chart")
    assert seen["text"].count(visual_spec.PROMPT) == 1 and "```chart" not in seen["text"]
    # review nit: the local engine keeps the old chart rules (its small window), as the comparison path does
    seen.clear()
    chat_answers.rewrite(previous, styles=["chart"], history="", preference="local", question="as a chart")
    assert visual_spec.PROMPT not in seen["text"] and "```chart" in seen["text"]


def test_p1_switch_on_pins(shape, monkeypatch):
    """The switch-on texts, pinned: a change to the one instruction shows here (and only here)."""
    shape(True)
    one = chat_visual_blocks.visual_instructions()
    assert sha(one) == "1364da1da9872d5d14b7c354d36df7f42fc747e6dc8ff9e7295bc8b659f6838b", sha(one)
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    assert sha(_pinned(run.system_prompt())) == "4d0271d43edd28eabaa01ab1b0eec8010599ed10cd7795acf2c65a496d125f13"
    assert sha(chat_contracts.synthesis_prompt("q", "f", chat_contracts.ONCE_TEXT)) == "a785b49d65276b3eb0db503290bfe0035028bb08d1e9bf04e2895700f283e7b8"


def test_p1_planted_the_grammar_switched_off_falls_back_to_main_s_rules(shape, monkeypatch):
    # plant: the grammar's own way back off while P9-2 is on: Claude is never told a ```visual block that would be left out
    shape(True)
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", False)
    monkeypatch.setattr(settings, "chat_calc_check_enabled", False)  # goal 6's own way back: main's rules had no calc block
    assert sha(chat_visual_blocks.visual_instructions()) == MAIN["rewrite_rules"]
    run = chat_agentic.ChatInvestigation("k", "q", readable=frozenset(), selected=None, provider=object())
    assert visual_spec.PROMPT not in run.system_prompt()
    assert not any("visuals" in t["input_schema"]["properties"] for t in run.offered_tools() if t["name"] == "finish")


# ------------------------------------------------------------------------------------------------------------ P2 finish visuals

CHART = {"v": 1, "kind": "chart", "title": "Barrier fluid grade", "sources": [2],
         "data": {"fields": [{"name": "Fluid", "type": "nominal"}, {"name": "Grade", "type": "quantitative", "basis": "stated"}],
                  "rows": [["Synthetic oil", 32]]},
         "layers": [{"mark": "bar", "encode": {"x": {"field": "Fluid"}, "y": {"field": "Grade"}}}]}  # fmt: skip


def _rounds_with(answer_text, visuals, question_rounds=None):
    rounds = question_rounds or [
        [("search_library", {"query": "hazardous service", "document_ids": ["ctr"]})],
        [("search_library", {"query": "synthetic", "document_ids": ["std"]})],
    ]
    done = ("finish", {"answer": answer_text, "points": [{"point": "fluid", "sources": [2], "answered": True}], "visuals": visuals})
    return [*rounds, [done], [done]]


def test_p2_finish_visuals_are_drawn_with_the_server_record(shape):
    shape(True)
    app = App(_rounds_with(GOOD + "\n[visual 1]\nThat is all.", [CHART]))
    result = ask(app)
    assert result is not None and "```visual" in result["answer"] and "[visual 1]" not in result["answer"]
    assert result["answer"].index("```visual") < result["answer"].index("That is all.")  # put where the answer said
    chat_visual_blocks.finalize_result(result, result["passages"])
    checks = [c for c in result["visual_checks"] if c.get("hash")]
    assert len(checks) == 1 and checks[0]["state"] == "found" and checks[0]["checked"] == [32]  # 32 is in the cited source
    assert result["verification"]["visual_blocks"]["blocks"] == 1
    assert result["verification"]["verified"] == 2  # the quotes are still checked as before
    assert len(app.seen) == 4 and "Before this ends, challenge your own answer" in app.seen[3]["transcript"]  # always challenged


def test_p2_planted_broken_visuals_are_left_out_with_their_reason(shape):
    shape(True)
    wrong = {**CHART, "data": {**CHART["data"], "rows": [["Synthetic oil", 46]]}}  # a stated number no source holds
    app = App(_rounds_with(GOOD + "\n[visual 3]", ["not an object", wrong]))
    result = ask(app)
    chat_visual_blocks.finalize_result(result, result["passages"])
    assert "[visual 3]" not in result["answer"]  # a reference to no visual is removed
    assert "could not be read, so it was left out" in result["answer"]  # never silently
    drawn = [c for c in result["visual_checks"] if c.get("hash")]
    assert len(drawn) == 1 and drawn[0]["state"] == "missing" and drawn[0]["missing"] == [46]  # labelled, to be checked


def test_p2_place_visuals_caps_and_keeps_text():
    assert chat_visual_blocks.place_visuals("Just text.", None) == "Just text."
    many = chat_visual_blocks.place_visuals("T", [CHART] * 20)
    assert many.count("```visual") == chat_visual_blocks.VISUALS_MAX


# ------------------------------------------------------------------------------------------------------------ P3 AI calls per turn

ONE_SEARCH = [[("search_library", {"query": "hazardous service", "document_ids": ["ctr"]})]]
PLAN = 'The contract asks for flush Plan 53B [S1 "The flush plan shall be Plan 53B for hazardous service"].'
#: Seven invented turns: (name, question, rounds, picked documents).
REPLAYS = [
    ("two documents, plain", None, two_document_rounds(), None),
    ("compliance question", "does the contract comply with the standard on the barrier fluid?", two_document_rounds(), None),
    ("invented quote", None, two_document_rounds(INVENTED), None),
    ("a point unanswered", None, [*two_document_rounds()[:2], [finish(GOOD, [{"point": "testing", "sources": [], "answered": False}])],
                                  [finish(GOOD)]], None),
    ("two picked, one cited", "what does each picked paper say about the flush?", [*ONE_SEARCH, [finish(PLAN)], [finish(PLAN)]],
     frozenset({"ctr", "std"})),
    ("one document, plain", "what flush plan does the contract ask for?", [*ONE_SEARCH, [finish(PLAN)], [finish(PLAN)]], None),
    ("asked for a chart", "show the barrier fluid grade as a chart", _rounds_with(GOOD, [CHART]), None),
]


def calls_per_turn(shape, on: bool) -> dict[str, int]:
    shape(on)
    out = {}
    for name, question, rounds, picked in REPLAYS:
        app = App(json.loads(json.dumps(rounds)))
        kw = {"selected": picked} if picked else {}
        ask(app, question, **kw) if question else ask(app, **kw)
        out[name] = len(app.seen)
    return out


def test_p3_ai_calls_per_turn_before_and_after(shape):
    """Review round 2 (design decision): chat ALWAYS runs the self-check, as main does; P9-2 changes no call count."""
    before, after = calls_per_turn(shape, False), calls_per_turn(shape, True)
    print("\nAI calls per turn (invented replays), before -> after:")
    for name in before:
        print(f"  {name}: {before[name]} -> {after[name]}")
    print(f"  total over {len(before)} turns: {sum(before.values())} -> {sum(after.values())}")
    assert after == before


def _challenged(app) -> bool:
    return any("Before this ends, challenge your own answer" in s["transcript"] for s in app.seen)


def test_p3_review_a_an_answer_that_states_a_verdict_is_challenged(shape):
    shape(True)
    verdict = GOOD + " The seal arrangement fully complies with the company standard and is acceptable."
    app = App(two_document_rounds(verdict))
    ask(app, "what barrier fluid and flush plan are asked for?")
    assert len(app.seen) == 4 and _challenged(app)


@pytest.mark.parametrize("question", [
    "is the barrier fluid grade within the limits of the company standard?", "is the grade unacceptable?",
    "is the seal nonconforming?", "must the fluid be rejected?", "does it fulfil clause 5.1?", "does it agree with the standard?",
    "plain question about the flush plan",
])
def test_p3_every_question_is_challenged(shape, question):
    shape(True)
    app = App(two_document_rounds())
    ask(app, question)
    assert len(app.seen) == 4 and _challenged(app), question


def test_p3_review_2_a_verdict_inside_a_visual_table_is_challenged(shape):
    # review round 2 plant: the verdict sits only in a visual's table row ("Complies")
    shape(True)
    table = {"v": 1, "kind": "table", "title": "Seal check", "columns": [{"name": "Item"}, {"name": "Status"}],
             "rows": [["Flush plan", "Complies"]], "row_sources": [[1]]}  # fmt: skip
    app = App([*ONE_SEARCH, [("finish", {"answer": PLAN, "points": [], "visuals": [table]})], [finish(PLAN)]])
    ask(app, "what flush plan does the contract ask for?")
    assert len(app.seen) == 3 and _challenged(app)


def test_p3_review_2_two_finish_calls_in_one_round_never_skip_the_challenge(shape):
    # review round 2 plant: two finish calls in ONE round, the second holding a verdict: the round is answered with the challenge
    shape(True)
    verdict = PLAN + " The flush plan is acceptable and complies with the standard."
    app = App([*ONE_SEARCH, [finish(PLAN), finish(verdict)], [finish(verdict)]])
    result = ask(app, "what flush plan does the contract ask for?")
    assert len(app.seen) == 3 and _challenged(app) and result is not None


def test_p3_every_sweep_batch_is_challenged(shape):
    shape(True)
    app = App(two_document_rounds())
    from app.chat_contracts import _SweepRun

    run = _SweepRun("k", "q", readable=ALL, selected=None, provider=app)
    run.run([], None)
    assert _challenged(app)


def test_p3_the_notice_is_main_s(shape):
    shape(True)
    result = ask(App(two_document_rounds()))
    assert "self-check" not in result["notices"][0]
    # the quote check and its one correction are unchanged: an invented quote is still removed and counted
    result = ask(App(two_document_rounds(GOOD + " " + INVENTED)))
    assert result["claims_removed"] == 1


# ------------------------------------------------------------------------------------------------------------ P4 history lines


def test_p4_history_keeps_line_breaks(shape, monkeypatch):
    shape(True)
    kept = chat_model._turn_text(TURN, 4000)
    assert kept == "Line one\n\n| a | b |\n|---|---|\n| 1 | 2 |"  # the table stays a table; three blank lines become one
    shape(False)
    assert "\n" not in chat_model._turn_text(TURN)  # the way back: one line, as before
    # the per-turn size: a long answer is kept up to 4,000 characters on Claude's budget, 1,200 on a small local one
    shape(True)
    long = {"role": "assistant", "text": "\n".join(f"| row {i} | {i} |" for i in range(400)), "ordinal": 1, "payload": {}}
    monkeypatch.setattr("app.chat.get_messages", lambda conversation_id, allowed_document_ids: [long])
    claude = chat_model.history("c", allowed_document_ids=frozenset(), token_budget=3000)
    local = chat_model.history("c", allowed_document_ids=frozenset(), token_budget=600)
    assert len(claude[0]["text"]) == 4000 + len(" ...") and "\n" in claude[0]["text"]
    assert len(local[0]["text"]) <= 1200 + len(" ...")  # planted: a small budget never loses the whole history to one long turn


# ------------------------------------------------------------------------------------------------------------ P5 synthesis


def test_p5_the_synthesis_follows_the_question(shape):
    shape(True)
    words = chat_contracts.synthesis_prompt("when is the pump package due?", "FINDING 1", chat_contracts.ONCE_TEXT)
    assert "when is the pump package due?" in words and "FINDING 1" in words
    for fixed in ("how the contract is divided", "the major obligations", "interdependencies", "a summary of each schedule"):
        assert fixed not in words, fixed  # planted: none of the old fixed sections is asked for
    assert "Answer what was asked" in words and "add no section the question did not ask for" in words


# ------------------------------------------------------------------------------------------------------------ P6 the app's reply


def test_p6_the_app_reply_carries_visuals_beside_its_text(shape):
    shape(True)
    told = types.SimpleNamespace(system="rules" + visual_spec.PROMPT)
    chat = claude_host.HostProvider(claude_host.CHAT, step="chat")
    query = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step="technical_query_draft")
    assert chat._visuals_channel(told) and not query._visuals_channel(told)
    assert not chat._visuals_channel(types.SimpleNamespace(system="an Analysis Hub summary"))  # not told the grammar: as before
    raw = json.dumps({"text": "Answer.\n[visual 1]", "visuals": [CHART]})
    text, calls = claude_host._with_visuals(raw, "Answer.\n[visual 1]", [])
    assert text.startswith("Answer.\n```visual\n") and calls == []
    call = {"name": "finish", "input": {"answer": "A"}}
    text, calls = claude_host._with_visuals(json.dumps({"text": "", "visuals": [CHART]}), "", [call])
    assert calls[0]["input"]["visuals"] == [CHART] and text == ""
    assert claude_host._with_visuals("not json", "not json", []) == ("not json", [])  # planted: a bare string is as before
    # review nit: a round that calls tools but not finish keeps its visuals with its text, never drops them
    search = {"name": "search_library", "input": {"query": "q"}}
    text, calls = claude_host._with_visuals(json.dumps({"text": "Looking.", "visuals": [CHART]}), "Looking.", [search])
    assert "```visual" in text and calls == [search]


def test_p6_a_comparison_links_its_visuals_to_the_quotes_it_kept(shape, monkeypatch):
    shape(True)
    put("pa", {1: "The rated power of the pump motor is 75 kW at site."})
    put("pb", {1: "The rated power of the pump motor is 80 kW at site."})
    rows = {"fields": [{"name": "Paper", "type": "nominal"}, {"name": "Power", "type": "quantitative", "unit": "kW", "basis": "stated"}]}
    good = {**CHART, "sources": [99], "data": {**rows, "rows": [["D1", 75], ["D2", 80]]}}
    bad = {**good, "data": {**rows, "rows": [["D1", 75], ["D2", 95]]}}  # planted: 95 is in no kept quote
    points = {"agree": [], "differ": [{"point": "The rated power differs", "sources": [
        {"doc": "D1", "page": 1, "quote": "The rated power of the pump motor is 75 kW"},
        {"doc": "D2", "page": 1, "quote": "The rated power of the pump motor is 80 kW"}]}], "visuals": [good, bad]}
    seen = {}

    def fake_ask(engine, provider, system, prompt, shaped=False):
        seen.update(system=system, shaped=shaped)
        return json.dumps(points), "claude (through MCP)", 0.0

    monkeypatch.setattr(cdc, "_engine", lambda model: (object(), "claude", None))
    monkeypatch.setattr(cdc, "_ask", fake_ask)
    result = cdc.compare("compare these", frozenset({"pa", "pb"}), allowed_document_ids=frozenset({"pa", "pb"}), model="claude")
    assert seen["shaped"] and seen["system"].count(visual_spec.PROMPT) == 1
    chat_visual_blocks.finalize_result(result, result["passages"])
    drawn = [c for c in result["visual_checks"] if c.get("hash")]
    assert [c["sources"] for c in drawn] == [[1, 2], [1, 2]]  # code's link, never the AI's [99]
    assert [c["state"] for c in drawn] == ["found", "missing"] and drawn[1]["missing"] == [95]
    # the local engine is never told the grammar
    shape(True)
    monkeypatch.setattr(cdc, "_engine", lambda model: (object(), "ollama", None))
    cdc.compare("compare these", frozenset({"pa", "pb"}), allowed_document_ids=frozenset({"pa", "pb"}), model="local")
    assert not seen["shaped"] and visual_spec.PROMPT not in seen["system"]

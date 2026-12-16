"""WHO ASKS WHOM, decided before a query's reply is drafted (`technical_query_direction`; IQ benchmark diagnosis, 16 Dec 2026).

An interface query from ANOTHER party was drafted as COMPANY ruling on its own contractor's request and the other party's proposal was
accepted. Now: the direction is decided first (code from the query's number, else the connected Claude app's own step, else the
contractor frame with the failure said); the reply frame follows; a proposal is never accepted by default in any frame; the information
the asking party must give is a numbered list. A contractor's TQ / CFC keeps its frame. Invented queries only; no model, no network.
"""

from __future__ import annotations

import time

import pytest

from app import answer as A
from app import chat_model, claude_approved, claude_host, db
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_direction as D
from app import technical_query_letter as L
from app import technical_query_reply_format as F
from app.access import AccessScope
from app.api import technical_queries as api
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    REVIEWER,
    draft_ready,
    storage,
)
from tests.test_wp007_tq_material import (  # noqa: F401 - app_lane: a fixture used by name
    _attach,
    _capture,
    app_lane,
)

IFACE = {"direction": D.INTERFACE, "type": None, "party": "another_project_contractor", "by": D.BY_AI}
CONTRACTOR = {"direction": D.CONTRACTOR, "type": "TQ", "party": "contractor", "by": D.BY_CODE}


# ------------------------------------------------------------------ 1. the direction, decided first


@pytest.mark.parametrize(("query", "direction", "kind"), [
    ({"ref_type": "TQ"}, D.CONTRACTOR, "TQ"),
    ({"ref_type": "cfc"}, D.CONTRACTOR, "CFC"),
    ({"ref_type": "IQ"}, D.INTERFACE, "IQ"),
    ({"subject": "Re: PRJ-ABC-COM-IQ-A-0007 - PIP_Invented tie-in move"}, D.INTERFACE, "IQ"),
    ({"subject": "Fwd: PRJ-ABC-COM-CFC-0042 - MEC_Invented room height"}, D.CONTRACTOR, "CFC"),
])  # fmt: skip
def test_code_reads_the_direction_from_the_querys_number(query, direction, kind):
    got = D.by_code(query)
    assert got["direction"] == direction and got["type"] == kind and got["by"] == D.BY_CODE


def test_with_no_number_code_says_nothing_and_without_the_app_the_contractor_frame_stands_unchanged():
    assert D.by_code({"subject": "Invented tie-in relocation", "extracted_question": "Please confirm."}) is None
    assert D.decide({"subject": "Invented"}, ask=None) == (D.default(), None)


def test_code_wins_and_the_app_is_never_asked_when_the_number_says_it():
    got, said = D.decide({"ref_type": "TQ"}, ask=lambda *_a: pytest.fail("the number decides"))
    assert got["direction"] == D.CONTRACTOR and said is None


def test_an_app_style_answer_is_read_by_the_review_steps_own_reader():
    text = ("I read the query. It comes from the neighbouring project.\n```json\n"
            '{"direction": "interface", "asking_party": "another_project_contractor"}\n```\nLet me know.')  # fmt: skip
    assert D.parse(text) == IFACE
    assert D.parse('{"direction": "contractor_to_company", "asking_party": "contractor"}')["direction"] == D.CONTRACTOR
    # an unknown party is "another party", never a name; an unknown direction or prose is no answer (never guessed)
    assert D.parse('{"direction": "interface", "asking_party": "Invented Co"}')["party"] == "other_party"
    assert D.parse('{"direction": "sideways", "asking_party": "contractor"}') is None
    assert D.parse("It is an interface query from another project.") is None


def test_a_failed_ai_step_keeps_the_contractor_frame_and_is_said_beside_the_draft():
    def broken(*_a):
        raise claude_host.HostRefused("claude_mcp: the connected Claude app did not answer in time")

    assert D.decide({"subject": "Invented"}, ask=broken) == (D.default(), D.FAILED_WORDS)
    assert D.decide({"subject": "Invented"}, ask=lambda *_a: "no object here") == (D.default(), D.FAILED_WORDS)


def test_only_fixed_words_are_stored_and_shown():
    raw = D.dumps({**IFACE, "party": "Invented Co", "note": "invented document text"})
    assert "Invented" not in raw and D.stored(raw)["party"] is None
    assert D.words(IFACE) == "Interface query from another project's contractor (read by the AI, to be checked)"
    assert D.words(CONTRACTOR) == "Contractor's query to COMPANY (read from its number)"
    assert D.words(D.default()) == "Contractor's query to COMPANY (not read; drafted as the contractor's)"
    assert D.words(None) is None and D.stored("not json") is None


# ------------------------------------------------------------------ 2-3. the reply frame and the default stance


def test_an_interface_query_gets_the_interface_frame_with_no_forced_cost_sentence_and_no_instruction_to_our_contractor():
    lead = " ".join(A.query_lead(IFACE).split())
    assert "INTERFACE QUERY from another project's contractor" in lead and "{party}" not in lead
    for words in ("confirmed with a condition", "not yet confirmed", "NO FORCED COST SENTENCE", "IMPACT ON OUR SIDE",
                  "Never write instructions to our own contractor", "Never invent a clause", "PROPOSALS, DEVIATIONS AND RELOCATIONS"):  # fmt: skip
        assert words in lead, words
    assert "This is at no cost or schedule impact to COMPANY." not in lead and "COST, SCHEDULE AND ENTITLEMENT" not in lead
    assert "**Company evaluation**" not in lead and "What the contractor shall do next" not in lead


def test_a_contractor_query_keeps_its_frame_with_the_default_stance_added():
    assert A.query_lead(None) is A._QUERY_REPLY_LEAD and A.query_lead(CONTRACTOR) is A._QUERY_REPLY_LEAD
    lead = " ".join(A._QUERY_REPLY_LEAD.split())
    for words in ("**Company evaluation**", "**Resolution / instruction**", "COST, SCHEDULE AND ENTITLEMENT",
                  "This is at no cost or schedule impact to COMPANY.", "PROPOSALS, DEVIATIONS AND RELOCATIONS"):  # fmt: skip
        assert words in lead, words
    # a proposal is accepted only with an allowing clause AND the information to judge it; else not accepted / not yet confirmed;
    # asking for information is allowed for a proposal, and "not accepted until ..." is a position
    for words in ("Accept or confirm it only when BOTH hold: a held source allows it (cite that clause), AND the information",
                  "A clause that only says such a change needs approval is not that approval", "\"not accepted\" (no basis in the sources)",
                  "it does not apply to a proposal, deviation or relocation the contractor makes", "IS a position"):  # fmt: skip
        assert words in lead, words
    with A.query_reply():
        assert A._fit(A._CHAT_LEAD) == A._QUERY_REPLY_LEAD
    with A.query_reply(IFACE):
        assert A._fit(A._CHAT_LEAD) == A.query_lead(IFACE)
    assert A._fit(A._CHAT_LEAD) == A._CHAT_LEAD  # outside a query reply nothing changes


def _app(fields: str) -> str:
    return f"I have drafted the reply.\n```json\n{fields}\n```\nShall I change anything?"


INTERFACE_ANSWER = _app(
    '{"evaluation": ["1. The register numbering is confirmed [S1 \\"invented numbering rule\\"].", '
    '"2. The relocation of the two invented tie-in points is not yet confirmed until the information listed is received."], '
    '"resolution": ["Final confirmation follows our review of the information below."], "next_step": null, '
    '"basis": ["Invented interface agreement, clause 4 [S1]"], "position": null, '
    '"information_required": ["1. The design stage of the new invented pipe rack.", '
    '"- The process and design conditions at the new tie-in points.", "The hydraulic check for the added invented length."]}'
)


def test_an_interface_proposal_is_written_not_yet_confirmed_with_a_numbered_information_list():
    reply = F.assemble(INTERFACE_ANSWER, IFACE)
    assert reply.startswith("**Interface reply**") and "**Next steps**" in reply and "Company evaluation" not in reply
    assert "not yet confirmed" in reply and "no cost" not in reply.lower() and "shall I" not in reply
    head = "**Information required from another project's contractor**"
    assert f"{head}\n1. The design stage of the new invented pipe rack.\n2. The process and design conditions" in reply
    assert "3. The hydraulic check for the added invented length." in reply
    # the clean letter keeps the numbered list as numbered lines (no "- 1." doubled, no process words)
    letter = L.split({"answer": reply, "model": "claude (through MCP) invented", "citations_json": "[]"})
    assert "\n1. The design stage of the new invented pipe rack." in letter["text"] and "[S1" not in letter["text"]
    # the list is requests to the asking party, never the query's own numbered items answered
    assert auto.answered_items(reply) == {1, 2}


def test_a_contractor_tq_is_written_in_its_unchanged_frame():
    fields = ('{"evaluation": ["COMPANY confirms the invented flange rating applies [S1 \\"invented rating rule\\"]."], '
              '"resolution": ["The contractor shall revise the invented datasheet."], "basis": ["Invented spec, clause 2 [S1]"], '
              '"stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}]}')  # fmt: skip
    for direction in (None, CONTRACTOR):
        reply = F.assemble(_app(fields), direction)
        assert reply == ("**Company evaluation**\nCOMPANY confirms the invented flange rating applies [S1 \"invented rating rule\"].\n\n"
                         "**Resolution / instruction**\n- The contractor shall revise the invented datasheet.\n\n"
                         "**Basis**\n- Invented spec, clause 2 [S1]")  # fmt: skip


def test_a_deviation_with_an_allowing_clause_held_can_be_accepted_with_that_clause():
    fields = ('{"evaluation": ["COMPANY accepts the invented alternative gasket, as clause 5.3 allows an equivalent material '
              '[S1 \\"an equivalent material may be used\\"]."], "resolution": ["Proceed as proposed."], '
              '"basis": ["Invented spec, clause 5.3 [S1]"], "information_required": []}')  # fmt: skip
    reply = F.assemble(_app(fields), CONTRACTOR)
    assert "COMPANY accepts" in reply and "clause 5.3" in reply and "Information required" not in reply


def test_a_deviation_with_no_basis_is_not_accepted_and_what_is_needed_is_asked_from_the_contractor():
    fields = ('{"evaluation": ["The invented reduced wall thickness is not accepted: no source held allows it."], '
              '"resolution": ["Resubmit with the original thickness or the information below."], "basis": [], '
              '"information_required": ["The corrosion allowance calculation for the invented line."]}')  # fmt: skip
    reply = F.assemble(_app(fields), CONTRACTOR)
    assert "not accepted" in reply
    assert "**Information required from the contractor**\n1. The corrosion allowance calculation for the invented line." in reply


def test_the_material_head_allows_questions_from_the_attachments_never_a_source():
    from app import technical_query_material as M

    head = " ".join(M.HEAD.split())
    assert "It is NOT a source: never cite it, never quote it" in head
    assert "information required from the asking party" in head and "never findings or verdicts" in head


def test_the_new_patterns_read_once_on_long_runs():
    for text in (" " * 50_000, "*" * 50_000, "**Information required from " + "x" * 50_000, "1." + " " * 50_000):
        t0 = time.perf_counter()
        D.before_information(text)
        F._LIST_PREFIX.sub("", text, count=1)
        assert time.perf_counter() - t0 < 0.5


# ------------------------------------------------------------------ 4. the route: decided before the draft, stored, shown


def test_the_route_asks_the_app_in_its_own_step_inside_the_replys_lane_and_stores_and_shows_the_direction(app_lane, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "technical_query_direction_ai_enabled", True)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    seen = _capture(monkeypatch)
    frames: list = []
    real_answer = __import__("app.answer", fromlist=["answer"]).answer

    def fake_answer(question, **kwargs):
        frames.append(A._QUERY_DIRECTION.get())
        return real_answer(question, **kwargs)

    monkeypatch.setattr("app.answer.answer", fake_answer)
    asked: list = []

    def fake_generate(system, prompt, **kw):
        engine = kw.get("engine")
        if getattr(engine, "_step", None) != D.STEP:
            return {"response": ""}  # another step (the source check): nothing to say
        asked.append({"engine": engine, "carried": claude_approved.carried(), "schema": kw.get("json_schema"),
                      "prompt": prompt})  # fmt: skip
        return {"response": 'Here it is.\n```json\n{"direction": "interface", "asking_party": "another_project"}\n```'}

    monkeypatch.setattr(chat_model, "generate", fake_generate)
    scope = AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER)
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"]))
    assert len(asked) == 1 and isinstance(asked[0]["engine"], claude_host.HostProvider)
    assert asked[0]["engine"].feature == claude_host.TECHNICAL_QUERY and asked[0]["schema"] is D.SCHEMA
    # only the query's own words: declared as carrying no document (no attachment, no earlier reply), nothing of the material
    assert asked[0]["carried"] == frozenset() and "Invented attachment page" not in asked[0]["prompt"]
    assert frames == [{"direction": D.INTERFACE, "type": None, "party": "another_project", "by": D.BY_AI}]
    assert seen["material"]  # the reply still reads its material as before
    got = tq.get(item["id"], "u1", True, False)
    draft = got["drafts"][-1]
    assert D.stored(draft["direction_json"])["direction"] == D.INTERFACE
    assert draft["letter"]["direction"] == "Interface query from another project (read by the AI, to be checked)"


def test_with_the_way_back_switch_off_the_app_is_not_asked_and_the_contractor_frame_stands(app_lane, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "technical_query_direction_ai_enabled", False)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _capture(monkeypatch)
    monkeypatch.setattr(chat_model, "generate", lambda system, prompt, **kw: (
        pytest.fail("never asked") if getattr(kw.get("engine"), "_step", None) == D.STEP else {"response": ""}))
    scope = AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER)
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"]))
    draft = tq.get(item["id"], "u1", True, False)["drafts"][-1]
    assert D.stored(draft["direction_json"]) == D.default()
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_drafts WHERE direction_json LIKE '%interface%'").fetchone()[0] == 0


# ------------------------------------------------------------------ #2306 review: a subject with more than one reference


def test_a_subject_naming_more_than_one_reference_is_never_decided_by_a_number_guess():
    query = {"subject": "Re: PRJ-ABC-COM-IQ-0001 reply to PRJ-ABC-COM-TQ-0002"}
    assert D.by_code(query) is None
    assert D.decide(query, ask=None) == (D.default(), None)  # the contractor frame, its cost sentence kept
    assert D.by_code({**query, "ref_type": "IQ"})["direction"] == D.INTERFACE  # a stored type still decides


# ------------------------------------------------------------------ #2306 review: an acceptance of a proposal is held in code

AP = [{"text": "Invented interface agreement clause 4. An equivalent tie-in location may be agreed by both parties in writing.",
       "document_id": "d1", "page_start": 1, "page_end": 1}]  # fmt: skip


def _checked(sentence: str) -> str:
    clean, _v, _c, _r = A.verify_claims(sentence, AP, question="IQ-90012", dropped=[], label_failed=True)
    return clean


@pytest.mark.parametrize("sentence", [
    "The relocation of the two invented tie-in points is confirmed.",
    "We confirm the proposed relocation.",
    "The relocation proposed by the other party is accepted.",
    "The proposed change to the invented header is acceptable.",
    "The receiving side has no objection to the relocation.",
    "The relocation is accepted on condition that the interface agreement is updated.",
    "We agree to the proposed rerouting of the invented line.",
    "The deviation is approved.",
    "**2. The move of the invented tie-in point is confirmed.**",
])  # fmt: skip
def test_an_uncited_acceptance_of_a_proposal_in_any_wording_is_held_with_its_label_and_its_words_kept(sentence):
    assert A.accepts_proposal(sentence)
    out = _checked(sentence)
    assert A.QUERY_POSITION_LABEL in out or A.QUERY_NO_SOURCE_LABEL in out  # held either way (a bare decision: its older label)
    words = sentence.replace("*", "").rstrip(".")
    assert words in out.replace("*", "")  # code appends its label only; it never rewrites the sentence
    assert auto.approval_reasons({"answer": out, "model": "claude (through MCP) invented"})
    letter = L.split({"answer": out, "model": "claude (through MCP) invented", "citations_json": "[]"})
    assert letter["flagged"] >= 1 and "to be checked" not in letter["text"]  # highlighted in the letter, label kept in the evidence


@pytest.mark.parametrize("sentence", [
    "The relocation of the two invented tie-in points is not confirmed.",
    "The relocation is not yet confirmed until the information listed is received.",
    "The proposed relocation cannot be accepted.",
    "The proposed change is not acceptable.",
    "The proposed change is unacceptable.",
    "The relocation will be confirmed once the information below is received.",
    "The register numbering is confirmed.",  # an administrative confirmation, no proposal or change named
])  # fmt: skip
def test_a_refusal_a_deferral_or_a_plain_confirmation_is_not_held_as_an_acceptance(sentence):
    assert not A.accepts_proposal(sentence)
    assert A.QUERY_POSITION_LABEL not in _checked(sentence)


def test_an_acceptance_that_cites_an_allowing_clause_stays_unheld():
    out = _checked('The relocation is confirmed, as clause 4 allows it [S1 "An equivalent tie-in location may be agreed"].')
    assert A.QUERY_POSITION_LABEL not in out and "[S1" in out


def test_the_acceptance_patterns_read_once_on_long_runs():
    for text in ("relocation " + " " * 50_000 + "confirmed", "not " * 12_000 + "relocation confirmed",
                 "proposal" + "x" * 50_000, ("will be " * 6_000) + "confirmed once relocation"):  # fmt: skip
        t0 = time.perf_counter()
        A.accepts_proposal(text)
        assert time.perf_counter() - t0 < 0.5


# ------------------------------------------------------------------ #2306 review B: the contractor frame's cost rule is unchanged

MAIN_COST_RULE = """- COST, SCHEDULE AND ENTITLEMENT: when the contractor raises extra cost, time,
  a concession, a deviation, a waiver or a change to scope or design, state
  COMPANY's position on it IN the reply, as a sentence of the letter (for
  example "This is at no cost or schedule impact to COMPANY.", "This is at the
  contractor's cost.", "The request for a time extension is not accepted."),
  resting it on the contract clause that decides it, with its citation. Where no
  clause decides it, give it as AI recommendation, to be checked: with the
  reason. Never leave it out and never put it anywhere but the reply.
"""


def test_the_contractor_frame_still_forces_the_no_cost_sentence_exactly_as_on_main():
    with A.query_reply(CONTRACTOR):
        prompt = A._fit(A._CHAT_LEAD)
    assert MAIN_COST_RULE in prompt
    assert "no cost or schedule sentence is then forced" not in prompt


# ------------------------------------------------------------------ #2306 review A round 2: the stance per item, held by code

LEAKS = [
    "The relocation is noted. No objection is raised.",
    "The other party may proceed with the relocation.",
    "The contractor can proceed.",
    "Proceed as proposed.",
    "COMPANY has no comments on the relocation.",
    "The new pipe rack location is acceptable.",
]


def _with_stance(sentence: str, stance: str | None, sources=()) -> str:
    import json

    obj = {"evaluation": [sentence], "resolution": [], "basis": []}
    if stance is not None:
        obj["stances"] = [{"paragraph": 1, "stance": stance, "sources": list(sources)}]
    return _app(json.dumps(obj))


@pytest.mark.parametrize("sentence", LEAKS)
def test_a_confirmed_stance_with_no_source_is_held_whatever_its_wording(sentence):
    for stance in ("confirmed", "confirmed_with_condition", None):  # None: no stance given is held as a confirmation
        reply = F.assemble(_with_stance(sentence, stance), CONTRACTOR)
        assert A.QUERY_POSITION_LABEL in reply, (stance, reply)
        for words in sentence.split(". "):
            assert words.rstrip(".") in reply  # code adds its label only
        assert auto.approval_reasons({"answer": reply, "model": "claude (through MCP) invented"})


@pytest.mark.parametrize("sentence", LEAKS)
def test_the_same_words_under_a_not_yet_confirmed_stance_are_not_held_as_an_acceptance(sentence):
    for stance in ("not_yet_confirmed", "not_accepted", "information_only"):
        assert A.QUERY_POSITION_LABEL not in F.assemble(_with_stance(sentence, stance), CONTRACTOR)


def test_a_confirmation_resting_on_a_cited_source_it_names_is_not_held_and_one_citing_another_is():
    cited = 'The relocation is confirmed, as clause 4 allows it [S1 "An equivalent tie-in location may be agreed"].'
    assert A.QUERY_POSITION_LABEL not in F.assemble(_with_stance(cited, "confirmed", [1]), CONTRACTOR)
    both = cited + " The other party may proceed."
    held = F.assemble(_with_stance(both, "confirmed", [2]), CONTRACTOR)  # the source it names is not the one cited
    # judged per sentence: the cited sentence rests on a source the stance does not name, and its sibling cites nothing: both held
    assert held.count(A.QUERY_POSITION_LABEL) == 2 and "may proceed (position with no source cited for it" in held


def test_in_the_interface_frame_every_uncited_statement_is_held_but_a_request_or_question_is_not():
    import json

    obj = {"evaluation": ["The register numbering is noted. Please provide the latest layout. Is the pump reused?"],
           "resolution": [], "basis": [], "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": []}]}  # fmt: skip
    reply = F.assemble(_app(json.dumps(obj)), IFACE)
    assert "The register numbering is noted (position with no source cited for it - to be checked)." in reply
    assert "Please provide the latest layout." in reply and "Is the pump reused?" in reply
    assert reply.count(A.QUERY_POSITION_LABEL) == 1


def test_the_stances_are_read_from_an_app_style_answer_by_the_review_steps_reader():
    from app.aim_review.host_model import parse_json

    text = ("Here is the reply.\n```json\n"
            '{"evaluation": ["1. Item one."], "resolution": [], "basis": [], '
            '"stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": [2]}, {"paragraph": "x", "stance": "confirmed"},'
            ' {"paragraph": 2, "stance": "invented"}]}\n```\nAnything else?')  # fmt: skip
    obj = parse_json(text, F.KEYS)
    assert F.stances_of(obj) == {1: {"stance": "not_yet_confirmed", "sources": {2}}}  # unknown entries are left out (held)
    assert "stances" in F.SCHEMA["required"] and F.SCHEMA["properties"]["stances"]["items"]["properties"]["stance"]["enum"] == list(F.STANCES)


@pytest.mark.parametrize("sentence", [
    "The contractor shall confirm that no change to the layout is required.",
    "Please confirm the vendor will move the nozzle to the invented location.",
    "The contractor shall confirm whether the alternative is acceptable.",
    "COMPANY accepts no responsibility for the change.",
    "COMPANY neither accepts nor approves a deviation from the invented datasheet.",
])  # fmt: skip
def test_the_word_list_does_not_hold_requests_and_refusals(sentence):
    assert not A.accepts_proposal(sentence)


def test_the_stance_patterns_read_once_on_long_runs():
    for text in (" " * 50_000, "-" * 50_000 + "?", "please" + " " * 50_000, "is " + " " * 50_000 + "x"):
        t0 = time.perf_counter()
        F._REQUEST.search(text)
        F._ITEM_PREFIX.match(text)
        F.held_paragraph(text[:5000], None, True)
        assert time.perf_counter() - t0 < 0.5


# ------------------------------------------------------------------ #2306 review A round 3


@pytest.mark.parametrize("field", ["resolution", "next_step", "position"])
@pytest.mark.parametrize("line", ["The other party may proceed with the relocation as proposed.", "Proceed as proposed."])
def test_in_the_interface_frame_every_section_is_held_not_only_the_evaluation(field, line):
    import json

    obj = {"evaluation": ["The relocation is not yet confirmed until the information listed is received."], "resolution": [],
           "basis": [], "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": []}]}  # fmt: skip
    obj[field] = {"proposal": line, "basis": "none"} if field == "position" else ([line] if field == "resolution" else line)
    reply = F.assemble(_app(json.dumps(obj)), IFACE)
    shown = [ln for ln in reply.split("\n") if line.rstrip(".") in ln]
    assert shown and all(A.QUERY_POSITION_LABEL in ln for ln in shown), reply


def test_in_the_interface_frame_a_request_in_next_steps_and_the_information_list_are_not_held():
    import json

    obj = {"evaluation": ["Please provide the latest layout."], "resolution": ["Please send the revised routing."],
           "next_step": "Kindly share the hydraulic check.", "basis": [], "information_required": ["The pump data."],
           "stances": [{"paragraph": 1, "stance": "information_only", "sources": []}]}  # fmt: skip
    assert A.QUERY_POSITION_LABEL not in F.assemble(_app(json.dumps(obj)), IFACE)


def test_conflicting_stances_for_one_paragraph_take_the_most_accepting_one_never_the_last():
    obj = {"stances": [{"paragraph": 1, "stance": "confirmed", "sources": []},
                       {"paragraph": 1, "stance": "not_accepted", "sources": [1]}]}  # fmt: skip
    assert F.stances_of(obj)[1]["stance"] == "confirmed"
    obj["stances"].reverse()
    assert F.stances_of(obj)[1]["stance"] == "confirmed"
    import json

    reply = F.assemble(_app(json.dumps({"evaluation": ["The relocation is accepted."], "resolution": [], "basis": [], **obj})),
                       CONTRACTOR)  # fmt: skip
    assert A.QUERY_POSITION_LABEL in reply


def test_inside_a_confirmed_paragraph_a_sibling_citation_never_covers_an_uncited_sentence():
    cited = 'Clause 4 allows an equivalent location [S1 "An equivalent tie-in location may be agreed"].'
    reply = F.assemble(_with_stance(cited + " The relocation is therefore confirmed.", "confirmed", [1]), CONTRACTOR)
    assert reply.count(A.QUERY_POSITION_LABEL) == 1 and "therefore confirmed (position with no source cited for it" in reply


@pytest.mark.parametrize("sentence", [
    "The other party may proceed.", "The contractor can proceed with the layout.", "Proceed as proposed.",
    "The contractor is free to proceed.", "The vendor could now proceed.",
])  # fmt: skip
def test_proceed_forms_are_an_extra_hold_whatever_the_stance(sentence):
    assert A.accepts_proposal(sentence)
    assert A.QUERY_POSITION_LABEL in _checked(sentence)


@pytest.mark.parametrize("sentence", [
    "The contractor shall proceed with the revised layout.",  # an instruction in a TQ / CFC reply, not leave to go ahead
    "The other party may not proceed until the survey is done.",
    "The relocation cannot proceed as proposed.",
])  # fmt: skip
def test_an_instruction_or_a_refusal_to_proceed_is_not_held_by_the_word_list(sentence):
    assert not A.accepts_proposal(sentence)


def test_the_proceed_pattern_reads_once_on_long_runs():
    for text in ("may " + " " * 50_000 + "proceed", "proceed" + " " * 50_000 + "as", "is free " * 6_000 + "to proceed"):
        t0 = time.perf_counter()
        A.accepts_proposal(text)
        assert time.perf_counter() - t0 < 0.5

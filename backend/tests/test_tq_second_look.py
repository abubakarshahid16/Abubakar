"""The second look at a new query reply (`technical_query_second_look`): the letter complete, short and in its own words; code decides
whether the second text is used, and nothing found is lost. Invented values."""

import json
import re

import pytest

from app import technical_query_auto as Q
from app import technical_query_reply_format as F
from app import technical_query_second_look as S
from app.config import settings

DRAFT = {
    "evaluation": ['COMPANY does not accept the shorter lid [S1 "every lid shall be at least 900 mm wide"].',
                   "The contractor also asked in passing about colours, which COMPANY has read and has nothing to say about at this time."],
    "resolution": ["Revise the lid drawing before the next issue."],
    "next_step": None,
    "basis": ['Lid book, clause 4.1 [S1 "every lid shall be at least 900 mm wide"]'],
    "position": None,
    "information_required": [],
    "notes": ['The hinge shall carry 40 kg [S2 "each hinge shall carry 40 kg"].', "Clause 9.7 of the lid book agrees."],
    "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}, {"paragraph": 2, "stance": "information_only", "sources": []}],
}
GOOD = {
    **DRAFT,
    "evaluation": ['COMPANY does not accept the shorter lid, because every lid must be at least 900 mm wide [S1 "every lid shall be at least 900 mm wide"].'],
    "resolution": ["Revise the lid drawing before the next issue.", 'Each hinge shall carry 40 kg [S2 "each hinge shall carry 40 kg"].'],
    "notes": [],
    "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}],
}
PRINTED = json.loads(json.dumps(GOOD).replace('[S1 \\"', '[S1 : \\"').replace('[S2 \\"', '[S2 : \\"'))


def _same(prompt):
    """The comparison finds everything said: each numbered sentence, with words that stand in the shorter letter."""
    letter = prompt.split("THE SHORT LETTER:\n")[1].split("\n\nNOTES OF")[0]
    count = len(re.findall(r"^\d+\. ", prompt.split("THE NUMBERED SENTENCES")[1], re.MULTILINE))
    return {"points": [{"n": n, "verdict": "same", "where": [letter.splitlines()[0].split("): ")[1]]} for n in range(1, count + 1)], "against": []}


def _looked(*answers, draft=DRAFT, found=()):
    """(the reply after the second look, what the writer was asked). `found`: the comparisons, in order; then all is the same."""
    asked, left, compared = [], list(answers), list(found)

    def ask(rules, prompt, schema=None):
        if rules == S.COMPARE:
            assert schema is S.COMPARED
            return json.dumps(compared.pop(0) if compared else _same(prompt))
        asked.append(prompt)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    return json.loads(S.better(json.dumps(draft), "May the lid be shorter?", ask)), asked


def test_a_needed_note_and_a_sentence_that_leans_on_its_quote_go_back_to_the_writer_and_the_better_text_is_used():
    second, asked = _looked(GOOD)
    assert second["evaluation"] == PRINTED["evaluation"] and second["resolution"] == PRINTED["resolution"]
    assert "May the lid be shorter?" in asked[0] and "The hinge shall carry 40 kg" in asked[0].split("NOTES to look at")[1]
    assert "not complete without the words" in asked[0]
    # what the second text left out comes back as a note, in the first reply's own words
    assert "Clause 9.7 of the lid book agrees." in second["notes"]


def test_a_reply_with_nothing_wrong_is_not_sent_back():
    assert _looked(draft={**GOOD, "notes": ["Clause 9.7 of the lid book agrees."]})[1] == []
    for example in F.EXAMPLE_REPLIES:
        assert not S.faults(example), S.faults(example)


@pytest.mark.parametrize(("change", "why"), [
    ({"stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}]}, "decisions"),
    ({"stances": []}, "no stance"),
    ({"resolution": [*GOOD["resolution"], "Use 45 kg hinges."]}, "a value"),
    ({"evaluation": ['The lid must be 900 mm wide [S7 "every lid shall be"].']}, "does not name"),
    ({"evaluation": ['The lid must be 900 mm wide [S1 "a lid of 900 mm is best"].']}, "quotation"),
    ({"resolution": [*GOOD["resolution"], "And more words follow here. " * 60]}, "longer"),
])  # fmt: skip
def test_a_second_text_that_changes_the_reply_is_refused_and_the_first_stands_whole(change, why):
    assert why in S.refused(DRAFT, {**GOOD, **change})
    second, asked = _looked(*[{**GOOD, **change}] * S.TRIES)
    assert second == DRAFT and len(asked) == S.TRIES and "was not used" in asked[1]
    assert _looked({**GOOD, **change}, GOOD)[0]["evaluation"] == PRINTED["evaluation"]


LONG = "A long story about colours that nobody asked for is told here again and again. " * 25
FIRST = {"evaluation": ["COMPANY accepts the round lid [S1].", "The lid is tested at 40 bar only during the invented check [S1].", LONG]}
SHORT = {"evaluation": ["COMPANY accepts the round lid [S1].", "The lid is tested at 40 bar [S1]."]}


def _pair():
    return ({**_reply(stances=("confirmed", "confirmed", "information_only")), **FIRST}, {**_reply(stances=("confirmed", "confirmed")), **SHORT})


def _verdicts(prompt_count, *points, against=()):
    given = {p["n"]: p for p in points}
    return {"points": [given.get(n, {"n": n, "verdict": "left_out", "needed": False}) for n in range(1, prompt_count + 1)], "against": list(against)}


def test_a_lost_condition_goes_back_to_the_writer_with_its_own_text_and_only_that_is_set_right():
    first, short = _pair()
    whole = {**short, "evaluation": [short["evaluation"][0], "The lid is tested at 40 bar, but only in the invented check [S1]."]}
    lost = _verdicts(26, {"n": 1, "verdict": "changed", "what": "only during the check"})
    second, asked = _looked(short, whole, draft=first, found=[lost, _verdicts(26, {"n": 1, "verdict": "same", "where": ["tested at 40 bar, but only in the invented check"]})])
    assert second["evaluation"] == whole["evaluation"]
    assert "YOUR LAST CORRECTION" in asked[1] and "only during the invented check [S1]. (lost or changed: only during the check)" in asked[1]
    assert S.BEFORE + first["evaluation"][1] in second["notes"]  # said in other words: the engineer reads the old ones


@pytest.mark.parametrize("answer", [
    {"n": 1, "verdict": "same", "where": ["words that stand nowhere"]},
    {"n": 1, "verdict": "same", "where": []},
    {"n": 1, "verdict": "left_out"},
    {"n": 1, "verdict": "left_out", "needed": True},
    {"n": 1, "verdict": "odd"},
    {"n": 99, "verdict": "same", "where": ["tested at 40 bar"]},
])  # fmt: skip
def test_only_a_comparison_that_answers_for_every_sentence_lets_the_text_through(answer):
    first, short = _pair()
    found = _verdicts(26)
    found["points"][0] = answer
    assert _looked(*[short] * S.TRIES, draft=first, found=[found] * S.TRIES)[0] == first


def test_a_value_called_the_same_that_the_letter_does_not_give_is_refused():
    first, second = _reply("The lid must be 900 mm wide [S1]."), _reply("The lid must be wide [S1].")
    said = {"points": [{"n": 1, "verdict": "same", "where": ["The lid must be wide"]}], "against": []}
    assert "900 mm" in S.compared("q", first, second, lambda *a: json.dumps(said))


def test_a_sentence_the_short_letter_adds_or_turns_round_is_refused_also_when_nothing_was_left_out():
    first, second = _reply("COMPANY accepts the round lid [S1]."), _reply("COMPANY accepts the round lid [S1]. The door is also accepted [S1].")
    said = {"points": [], "against": [{"sentence": "The door is also accepted.", "why": "not in the first letter"}]}
    assert "The door is also accepted. (not in the first letter)" in S.compared("q", first, second, lambda *a: json.dumps(said))
    assert S.compared("q", first, first, lambda *a: json.dumps({"points": [], "against": []})) is None


@pytest.mark.parametrize("answer", ["no object", '{"points": 1, "against": []}', '{"points": []}'])
def test_a_comparison_that_is_not_an_answer_leaves_the_first_reply(answer):
    first, short = _pair()
    assert json.loads(S.better(json.dumps(first), "q", lambda rules, prompt, schema=None: answer if rules == S.COMPARE else json.dumps(short))) == first


def test_the_comparison_reads_the_letters_as_the_contractor_does():
    leans = '[S1 "every lid is tested at 24 barg for 30 minutes"]'
    first, second = _reply(f"The lids follow the invented book {leans}."), _reply("The lids follow the book [S1].")
    seen = []
    S.compared("q", first, second, lambda rules, prompt, schema: seen.append(prompt) or json.dumps({"points": [], "against": []}))
    assert "24 barg" in seen[0].split("THE NUMBERED")[1] and "stance: confirmed" in seen[0]


def test_a_note_moved_into_the_letter_is_known_to_the_comparison_and_words_copied_with_their_heading_count():
    first, second = _reply("The lid is grey and round [S1].", notes=["The hinge shall carry 40 kg [S2]."]), _reply("The lid is round and grey [S1].")
    seen = []

    def ask(rules, prompt, schema):
        seen.append(prompt)
        return json.dumps({"points": [{"n": 1, "verdict": "same", "where": ["Evaluation, paragraph 1 (stance: confirmed): The lid is ... and grey"]}], "against": left})

    left = []
    assert S.compared("q", first, second, ask) is None and "- The hinge shall carry 40 kg [S2]." in seen[0].split("NOTES OF")[1]
    left = ["The lid is round"]
    assert "are wrong" in S.compared("q", first, second, ask)


def test_a_draft_that_gave_a_paragraph_no_stance_gets_it_in_the_second_text():
    first = _reply("COMPANY accepts the lid [S1].", stances=())
    assert S.refused(first, _reply("COMPANY accepts the lid [S1].")) is None
    assert "decisions" in S.refused(_reply("COMPANY accepts the lid [S1]."), _reply("COMPANY accepts the lid [S1].", stances=("not_accepted",)))


def test_what_a_letter_never_loses_is_asked_for_whatever_the_comparison_says():
    """Scoring of 23 Dec 2026: "no conflict" and the rule that decides were called not needed and left two letters."""
    said = ["No conflict is shown between the two books [S1].", "The lid book governs [S1].", "There is no cost impact [S1].", "Clause 9.7 is not in the lid book [S1].", "The wall is grey [S1]."]
    first, second = _reply("COMPANY accepts the lid [S1]. " + " ".join(said)), _reply("COMPANY accepts the lid [S1].")
    refusal = S.compared("Does clause 9.7 apply?", first, second, lambda rules, prompt, schema: json.dumps(_verdicts(5)))
    assert all(s in refusal for s in said[:4]) and said[4] not in refusal
    assert S.must_stay("Does clause 9.7 apply?", first, first) == [] and S.must_stay("q", first, second) == said[:4]


def test_the_words_of_a_source_are_proof_and_never_printed_once_the_letter_was_judged_without_them():
    from app import answer as A

    quote = "Every lid shall be at least 900 mm wide"
    short = {**_reply(f'The lid is narrower than 900 mm [S1 "{quote}"].'), "basis": [f'Lid book [S1 "{quote}"]', 'Door book [S2 "each hinge shall carry 40 kg"]']}
    first = {**short, "evaluation": [f'The lid is too narrow, as it is said at length here [S1 "{quote}"].'], "resolution": ['Weld it [S2 "each hinge shall carry 40 kg"].', LONG]}
    out, _asked = _looked(short, draft=first, found=[_verdicts(40, {"n": 1, "verdict": "same", "where": ["narrower than 900 mm"]})])
    assert out["evaluation"] == [f'The lid is narrower than 900 mm [S1 : "{quote}"].'] and out["basis"] == [f'Lid book [S1 : "{quote}"]', short["basis"][1]]
    page = {"text": quote + ".", "filename": "book.pdf", "document_id": "d1", "page_start": 1, "page_end": 1, "section": None}
    shown, *rest = A.verify_claims(out["evaluation"][0], [page], question="q", label_failed=True)
    assert shown == "The lid is narrower than 900 mm [S1]."  # checked in its source, its words not printed
    false = A.verify_claims('The lid is narrower than 900 mm [S1 : "every lid shall be at least 700 mm wide and grey"].', [page], question="q", label_failed=True)[0]
    assert "to be checked" in false  # and still held when they are not there
    assert "\u201c" in A.verify_claims(f'The lid is too narrow [S1 "{quote}"].', [page], question="q", label_failed=True)[0]


def test_a_sentence_left_as_it_was_that_printed_its_source_is_compared_and_noted_and_never_broken():
    """Review of 23 Dec 2026: kept word for word, it lost the condition only its source mark held, with no note."""
    leans = ['COMPANY accepts the shorter lid [S1 "only when the lid test is witnessed by COMPANY"].', 'The lid width is [S1 "900 mm in all areas"].']
    first = _reply(" ".join(leans) + " " + LONG)
    second = _reply(" ".join(leans))
    assert S.reworded(first, second)[:2] == leans
    same = {"points": [{"n": n, "verdict": "same", "where": ["COMPANY accepts the shorter lid"]} for n in (1, 2)], "against": []}
    refusal = S.compared("q", _reply(leans[1]), _reply(leans[1]), lambda *a: json.dumps(same))
    assert "900 mm" in refusal  # a value only its source mark says
    notes = S.put_back(first, second)["notes"]
    assert [S.BEFORE + s for s in leans] == notes[:2]
    assert S._not_printed(second)["evaluation"][0].endswith(leans[1])  # a sentence that needs the words keeps them


@pytest.mark.parametrize("line", ["Lid \u2013 accepted {}.", "**Lid \u2013 accepted** {}.", "Lid \u2013 accepted. {}", "Lid \u2013 accepted {}. The lid is grey {}.",
                                  "Lid \u2013 accepted {}. The lid is grey [S1: \"Only when the lid test is witnessed\"]."])  # fmt: skip
@pytest.mark.parametrize("words", ["only when the lid test is witnessed", "only when the lid  test is\u00a0witnessed"])
def test_a_heading_keeps_the_words_of_its_source_so_that_the_usual_rule_decides(line, words):
    text = line.replace("{}", f'[S1 "{words}"]')
    kept = {**_reply(text), "basis": [f'Lid book [S1 "{words}"]']}
    assert S._not_printed(kept) == kept


def test_a_clause_the_contractor_cites_that_is_not_there_stays_also_when_only_the_form_names_it():
    remark = "Clause 9.7.2 is not found in the lid book [S1]."
    first = _reply("COMPANY accepts the lid [S1]. " + remark)
    assert S.must_stay("May the lid be shorter?", first, _reply("COMPANY accepts the lid [S1].")) == [remark]
    assert S.must_stay("q", first, _reply("COMPANY accepts the lid [S1]. There is no clause 9.7.2.")) == []
    assert remark in S.faults(_reply("COMPANY accepts the lid [S1].", notes=[remark]))["notes"]


def test_the_comparison_sees_the_proof_of_the_short_letter():
    seen = []
    S.compared("q", _reply("The lid [S1]."), _reply('The lid is wide [S1 "at least 900 mm"].'), lambda rules, prompt, schema: seen.append(prompt) or json.dumps(_verdicts(1)))
    assert '[S1 "at least 900 mm"]' in seen[0].split("THE SHORT LETTER")[1]


def test_values_are_read_one_way():
    assert S.values("40 kg, 40kg, 16 inch and 4 items at 12 °C") == {"40kg", "16inch", "12°c"}


@pytest.mark.parametrize("answer", [TimeoutError("late"), "I cannot do that.", "{}"])
def test_a_second_look_that_fails_leaves_the_first_reply(answer):
    assert _looked(*[answer] * S.TRIES)[0] == DRAFT


def _reply(*sentences, notes=(), stances=("confirmed",)):
    return {"evaluation": list(sentences), "resolution": [], "basis": [], "notes": list(notes), "information_required": [], "position": None, "next_step": None,
            "stances": [{"paragraph": n, "stance": s, "sources": [1]} for n, s in enumerate(stances, start=1)]}  # fmt: skip


@pytest.mark.parametrize(("old", "new"), [
    ("The contractor must repeat the leak test and submit the report to COMPANY before the line is filled [S1].", "The contractor must repeat the leak test before the line is filled [S1]."),
    ("The bracket is for indoor supports only, if COMPANY agrees in writing [S1].", "The bracket is for indoor supports only [S1]."),
    ("The vendor and the contractor must sign the invented record [S1].", "The contractor must sign the invented record [S1]."),
    ("The seal must be delivered with the pump and stored indoors [S1].", "The seal must be delivered with the pump [S1]."),
    ("The contractor must weld the lid [S1].", "The contractor may weld the lid [S1]."),
    ("The valve must be tested at 40 bar for 30 minutes [S1].", "The valve must be tested at 40 bar [S1]."),
    ("The contractor must submit two copies of the invented report [S1].", "The contractor must submit copies of the invented report [S1]."),
    ("The contractor must get a hot work permit before welding [S1].", "The contractor must get a work permit before welding [S1]."),
    ("The contractor must supply the pump, the motor and the fan [S1].", "The contractor must supply the pump and the motor [S1]."),
    ("The contractor must do the internal and interface inspection [S1].", "The contractor must do the internal inspection [S1]."),
    ("The contractor must not weld the vessel after heat treatment unless COMPANY approves the procedure [S1].", "The contractor must not weld the vessel after heat treatment [S1]."),
])  # fmt: skip
def test_no_change_of_a_sentence_that_matters_is_ever_unseen(old, new):
    first, second = _reply(old), _reply(new)
    assert S.put_back(first, second)["notes"] == [S.BEFORE + old]


@pytest.mark.parametrize("line", ["Submit the revised list to COMPANY.", "Use 12 bolts per lid.", "The stricter requirement governs.", "The vendor supplies the anchor bolts.", "The lid is Class 60."])
def test_a_plain_sentence_of_the_letter_without_a_duty_word_is_never_lost_either(line):
    first, second = _reply("COMPANY accepts the lid [S1]."), _reply("COMPANY accepts the lid [S1].")
    first["resolution"] = ["Proceed as proposed.", line]
    second["resolution"] = ["Proceed as proposed."]
    assert S.put_back(first, second)["notes"] == [S.BEFORE + line]


@pytest.mark.parametrize(("mark", "changed"), [
    ('[S1 "every lid is tested at 24 barg for 30 minutes"]', ""),
    ('[S1 "every lid shall be 5 mm unless COMPANY agrees otherwise"]', '[S1 "every lid shall be 5 mm"]'),
    ('[S1 "every lid is tested at 24 barg for 30 minutes"]', "[S1]"),
])  # fmt: skip
def test_the_words_of_a_source_mark_the_letter_prints_never_go_unseen(mark, changed):
    old = f"The lids follow the invented book {mark}."
    first, second = _reply(old), _reply(f"The lids follow the invented book {changed}.".replace(" .", "."))
    assert S.put_back(first, second)["notes"] == [S.BEFORE + old]


def test_a_basis_line_and_an_answer_said_twice_leave_a_trace():
    first, second = _reply("The lid.", "Not needed.", "The door.", "Not needed."), _reply("The lid.", "The door.", "Not needed.")
    first["basis"] = ['Lid book, clause 4.1 [S1 "every lid"]']
    assert S.put_back(first, second)["notes"] == [S.BEFORE + "Not needed.", S.BEFORE + first["basis"][0]]


@pytest.mark.parametrize("moved", ["Lid book, clause 20.1 [S1].", "COMPANY pays no cost for the lid [S1]."])
def test_a_basis_the_reply_does_not_print_never_counts_as_said(moved):
    first, second = _reply("COMPANY accepts the lid [S1]."), _reply("COMPANY accepts the lid [S1].")
    first["position"] = {"proposal": "COMPANY pays no cost for the lid [S1].", "basis": "Lid book, clause 20.1 [S1]."}
    second["position"] = {"proposal": None, "basis": moved}
    assert S.BEFORE + moved in S.put_back(first, second)["notes"]


def test_a_neighbour_never_covers_for_what_a_sentence_lost():
    hinge, valve = "The hinge must be tested at 40 bar for 30 minutes [S1].", "The valve must be tested at 40 bar for 30 minutes [S1]."
    first, second = _reply(f"{hinge} {valve}"), _reply(f"The hinge must be tested at 40 bar [S1]. {valve}")
    assert S.put_back(first, second)["notes"] == [S.BEFORE + hinge]


@pytest.mark.parametrize("odd", [{"sources": 1}, {"sources": ["\u00b2"]}, {"paragraph": float("inf")}])
def test_an_odd_second_answer_never_loses_the_first(odd):
    assert _looked(*[{**GOOD, "stances": [{**GOOD["stances"][0], **odd}]}] * S.TRIES)[0] in (DRAFT, _looked(GOOD)[0])


def test_the_way_back(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_look_enabled", False)
    assert _looked()[1] == []


def test_a_mark_that_stands_only_in_the_notes_does_not_hold_approval():
    letter = '**Company evaluation**\nThe lid is not accepted [S1].'
    note = f"\n\n{F.NOTES_HEADING}\n- The hinge is grey (no source given for this - to be checked)."
    assert Q.approval_reasons({"answer": letter + note, "model": None}) == []
    assert Q.approval_reasons({"answer": letter + " It is grey (no source given for this - to be checked)." + note, "model": None})
    quote = f"\n\n{F.NOTES_HEADING}\n- The hinge is grey (quote not confirmed in its source - to be checked)."
    for count, held in ((1, False), (2, True)):
        marks = json.dumps([f"{Q.QUOTE_CHECK_MARK_HEAD} 5 checked, {count} not found"])
        assert bool(Q.approval_reasons({"answer": letter + quote, "model": None, "unresolved_json": marks})) is held


def test_a_note_opens_with_one_dash():
    text = F.assemble(json.dumps({**GOOD, "notes": ["- - Clause 9.7 agrees.", "1. A second one."]}))
    assert text.endswith("\n- Clause 9.7 agrees.\n- A second one.")


def _app_writes(monkeypatch, *answers):
    from app import chat_model, claude_host

    class Host(claude_host.HostProvider):
        def __init__(self):  # no queue: nothing is written
            pass

    host, asked, left = Host(), [], list(answers)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: host)

    def generate(system, prompt, **kw):
        asked.append((system, prompt, kw))
        return {"response": json.dumps(left.pop(0))}

    monkeypatch.setattr(chat_model, "generate", generate)
    return asked, host


def test_a_new_reply_to_the_contractor_gets_its_second_look_on_the_same_app_with_the_query_only(monkeypatch):
    from app import answer as A

    asked, host = _app_writes(monkeypatch, DRAFT, GOOD, {"points": [{"n": n, "verdict": "same", "where": ["Revise the lid drawing"]} for n in (1, 2)], "against": []})
    with A.query_reply(None):
        reply = A._call_model("[S1] (book, page 1)\nINVENTED SOURCE TEXT\n\nQuestion: May the lid be shorter?")["response"]
    assert "Each hinge shall carry 40 kg" in F.letter_part(reply)
    rules, prompt, kw = asked[1]
    assert rules == S.SYSTEM and kw["engine"] is host and kw["json_schema"] is F.SCHEMA
    assert asked[2][0] == S.COMPARE and asked[2][2]["json_schema"] is S.COMPARED and asked[2][2]["engine"] is host and "INVENTED SOURCE TEXT" not in asked[2][1]
    assert prompt.startswith("THE QUERY:\nMay the lid be shorter?") and "INVENTED SOURCE TEXT" not in prompt


def test_a_correction_and_a_reply_to_another_party_get_no_second_look(monkeypatch):
    from app import answer as A
    from app import technical_query_direction as D

    asked, _host = _app_writes(monkeypatch, DRAFT, DRAFT)
    with A.query_reply(None), A.without_second_look():
        A._call_model("Question: May the lid be shorter?")
    monkeypatch.setattr(D, "is_interface", lambda direction: True)
    with A.query_reply(None):
        A._call_model("Question: May the lid be shorter?")
    assert len(asked) == 2


def test_the_list_of_sources_never_prints_again_what_a_sentence_says_but_keeps_a_condition_no_sentence_has():
    from app import answer as A

    page = {"text": "Every lid shall be at least 900 mm wide. No lid shall be used unless COMPANY approves it.", "filename": "book.pdf", "document_id": "d1",
            "page_start": 1, "page_end": 1, "section": None}  # fmt: skip
    quote = '[S1 "Every lid shall be at least 900 mm wide"]'
    hidden = '[S1 "No lid shall be used unless COMPANY approves it"]'
    text = f"**Company evaluation**\nEvery lid shall be at least 900 mm wide {quote}.\n\n**Basis**\n- Lid book, clause 4.1 {quote}\n- Lid book, clause 4.2 {hidden}"
    shown = A.verify_claims(text, [page], question="q", label_failed=True)[0]
    assert "- Lid book, clause 4.1 [S1]" in shown and "“No lid shall be used unless COMPANY approves it”" in shown


@pytest.mark.parametrize("written", [
    'COMPANY accepts the round lid. [S1 "only when the lid test is witnessed"]',
    '**COMPANY accepts the round lid.** [S1 "only when the lid test is witnessed"]',
    'The drawing is fine. **COMPANY accepts the round lid.** [S1 "only when the lid test is witnessed"]',
    'COMPANY accepts the round lid. [S1 "only when the lid test is witnessed"] The door stays.',
    'COMPANY accepts the round lid. [S2 "x"] [S1 "only when the lid test is witnessed"]',
])  # fmt: skip
def test_the_comparison_reads_the_words_of_a_source_mark_that_stands_after_the_full_stop(written):
    seen = []

    def ask(rules, prompt, schema=None):
        if rules == S.COMPARE:
            seen.append(prompt)
            return json.dumps(_same(prompt))
        return json.dumps({**GOOD, "evaluation": ["COMPANY accepts the round lid [S1]."]})

    draft = {**DRAFT, "evaluation": [written, *LONG_TAIL]}
    S.better(json.dumps(draft), "q", ask)
    first, numbered = seen[0].split("THE SHORT LETTER:")[0], seen[0].split("THE NUMBERED SENTENCES")[1]
    assert "only when the lid test is witnessed" in first and "only when the lid test is witnessed" in numbered


LONG_TAIL = ["The contractor also asked in passing about colours of the lid and the door. " * 20]


@pytest.mark.parametrize("text", ['The width is approx. [S1 "900 mm"] at the hinge.', 'It is wide [S1]. The door stays.', "See clause 4.1 [S1]", "Is it wide? Yes.", '1. [S1 "x"] Lid', "[S1] asks for a lid. [S2] asks for a door."])
def test_a_source_mark_inside_its_sentence_stays_where_it_is(text):
    assert S.marks_inside({"evaluation": [text]})["evaluation"] == [text]


UNPROVEN = {"sentence": "COMPANY does not accept the shorter lid.", "why": "its words name no width", "unproven": True}


def _judged(*rounds, again=None, writer=GOOD):
    """(the reply, how often the writer was asked, the findings the reply was written again with)."""
    left, asked, findings = list(rounds), [], []

    def ask(rules, prompt, schema=None):
        if rules == S.COMPARE:
            asked.append(("compare", prompt))
            return json.dumps({**_same(prompt), "against": left.pop(0) if left else []})
        asked.append(("write", prompt))
        return json.dumps(writer)

    def redo(finding):
        findings.append(finding)
        if isinstance(again, Exception):
            raise again
        return again if isinstance(again, str) else json.dumps(again)

    return json.loads(S.better(json.dumps(DRAFT), "May the lid be shorter?", ask, redo if again is not None else None)), asked, findings


def test_a_decision_its_source_does_not_prove_is_written_again_from_the_sources_once():
    open_reply = {**DRAFT, "evaluation": ["Whether the shorter lid is accepted is not yet confirmed [S1]."], "notes": [],
                  "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": [1]}]}  # fmt: skip
    out, asked, findings = _judged([UNPROVEN], again=open_reply)
    said = "COMPANY does not accept the shorter lid. (its words name no width)"
    assert out == {**open_reply, "notes": [S.DECIDED_AGAIN + said]} and len(findings) == 1 and said in findings[0]
    assert [kind for kind, _ in asked] == ["write", "compare", "compare"]  # nothing for the writer to do, its decisions are still judged
    # the same decision again, in a reply with no other fault: found again, never silent
    short = {**GOOD, "evaluation": ["COMPANY does not accept the shorter lid [S1]."], "resolution": ["Revise the lid drawing."]}
    assert not S.faults(short)
    out, _asked, _ = _judged([UNPROVEN], *[[UNPROVEN]] * (S.TRIES + 1), again=short, writer=short)
    assert out["notes"][0].startswith(S.UNPROVEN) and out["evaluation"] == short["evaluation"]
    # a new reply no comparison ever read (each text for it refused by code, or no object): what was found stands
    for writer in ("no", {**GOOD, "stances": []}):
        calls = iter([GOOD])
        out = json.loads(S.better(json.dumps(DRAFT), "q", lambda rules, prompt, schema=None, w=writer, calls=calls: json.dumps(
            {**_same(prompt), "against": [UNPROVEN]} if rules == S.COMPARE else next(calls, w)), lambda finding: json.dumps(DRAFT)))
        assert out["notes"][0].startswith(S.UNPROVEN) and out["evaluation"] == DRAFT["evaluation"]
    # the new reply is judged too, and is never written a third time
    _out, asked, findings = _judged([UNPROVEN], [UNPROVEN], again=DRAFT)
    assert len(findings) == 1


def test_a_decision_still_not_proven_may_become_an_open_point_and_nothing_else():
    opened = {**GOOD, "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": [1]}]}
    accepted = {**GOOD, "stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}]}
    assert S.refused(DRAFT, opened) and S.refused(DRAFT, opened, may_open=True) is None and S.refused(DRAFT, accepted, may_open=True)
    out, asked, _ = _judged([UNPROVEN])
    assert "stance not_yet_confirmed" in asked[2][1] and "FOUND NOT PROVEN" in asked[3][1] and "FOUND NOT PROVEN" not in asked[1][1]
    assert out["evaluation"] == PRINTED["evaluation"] and out["notes"][0].startswith(S.UNPROVEN)  # it decides as before: said first
    both = {**DRAFT, "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}, {"paragraph": 2, "stance": "confirmed", "sources": [1]}]}
    assert S.refused(both, accepted, may_open=True)  # a decision never just goes


def test_a_decision_not_proven_holds_approval_until_it_is_corrected_or_the_note_is_taken_out():
    letter = "**Company evaluation**\nThe lid drawing is noted.\n\n**Notes for the engineer (not sent)**\n- "
    draft = {"answer": letter + S.UNPROVEN + "the lid is accepted.", "model": "claude", "unresolved_json": "[]"}
    assert Q.UNPROVEN_REASON in Q.approval_reasons(draft)
    assert Q.UNPROVEN_REASON not in Q.approval_reasons({**draft, "answer": letter + "The lid is grey."})


def test_a_reply_that_stands_with_a_decision_not_proven_says_so_first():
    for again in (None, ValueError("no answer"), "not an object"):
        out, _, _ = _judged(*[[UNPROVEN]] * S.TRIES, again=again)
        assert out["notes"][0].startswith(S.UNPROVEN) and out["notes"][1:] == DRAFT["notes"] and out["evaluation"] == DRAFT["evaluation"]


def test_that_a_paper_was_not_seen_is_no_reason_for_no_conflict():
    assert S.proves_nothing("No conflict is shown, as the lid drawings were not among the documents seen.")
    assert S.proves_nothing('There is no conflict, because the lid drawing has not been seen [S1 "lid"].')
    for right in ("There is no conflict, as clause 9.7 is not found in the lid book.", "The lid drawing was not seen. Whether there is a conflict is not yet confirmed.",
                  "There is no conflict, as both papers ask for 900 mm.",
                  "No conflict is yet confirmed, as the lid drawing was not seen.", "No conflict exists, as the lid is not held by bolts.", "No conflict, as the drawing was not provided for approval."):  # fmt: skip
        assert not S.proves_nothing(right)
    bad = {**GOOD, "evaluation": ["There is no conflict, as the lid drawings were not seen [S1]."]}
    assert "unproven" in S.faults(bad)
    own = []
    assert "decides nothing" in S.compared("q", bad, bad, lambda *a: json.dumps(_verdicts(0)), unproven=own) and own


def test_a_decision_only_code_finds_not_proven_is_written_again_at_once_and_is_never_silent():
    bad = {**DRAFT, "evaluation": ["There is no conflict, as the lid drawings were not seen [S1]."], "stances": DRAFT["stances"][:1]}
    findings = []

    def ask(rules, prompt, schema=None):
        return json.dumps(_same(prompt)) if rules == S.COMPARE else json.dumps({**GOOD, "stances": []})

    json.loads(S.better(json.dumps(bad), "q", ask, lambda finding: findings.append(finding) or json.dumps(DRAFT)))
    assert len(findings) == 1 and "the lid drawings were not seen" in findings[0]
    for again in (None, lambda finding: "no object"):  # not possible: the first reply stands, and says so first
        out = json.loads(S.better(json.dumps(bad), "q", ask, again))
        assert out["evaluation"] == bad["evaluation"] and out["notes"][0].startswith(S.UNPROVEN)
    opened = {**GOOD, "evaluation": ["Whether there is a conflict is not yet confirmed [S1]."], "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": [1]}]}
    out = json.loads(S.better(json.dumps(bad), "q", lambda rules, prompt, schema=None: json.dumps(_same(prompt) if rules == S.COMPARE else opened)))
    assert out["evaluation"] == opened["evaluation"] and not out["notes"][0].startswith(S.UNPROVEN)


def test_a_value_is_the_same_in_calendar_days_and_a_second_unit_of_the_source_is_not_asked_for():
    assert S.values("within 180 calendar days") == S.values("within 180 days") != S.values("within 180 working days") != set()
    assert S.values("a fall of 2 % (1 in 50)") == {"2%"} and "1in" in S.values("a 1 in pipe")
    first = 'The lid stands 700 kPa [S1 "the lid shall stand 700 kPa (101 psi) at all times when it is closed"].'
    assert not S._values_lost(first, {"700kpa"}) and S._values_lost(first, {"101psi"})
    leans = 'The lid follows the book [S1 "at least 900 mm (35 in) wide"].'
    assert not S._values_lost(leans, {"900mm"}) and S._values_lost(leans, set())
    both = 'The lid follows the book [S1 "350 kPa (51 psi) and 60 °C for 30 min"].'
    assert not S._values_lost(both, {"350kpa", "60°c", "30min"}) and S._values_lost(both, {"60°c", "30min"})
    limits = 'The lid follows the book [S1 "minimum 10 mm and maximum 50 mm"].'
    assert S._values_lost(limits, {"10mm"}) and not S._values_lost(limits, {"10mm", "50mm"})


def test_the_writer_is_told_at_the_first_try_what_the_letter_never_loses():
    draft = {**DRAFT, "resolution": ["The lid book governs [S1].", "Revise the drawing."]}
    asked = _looked(GOOD, GOOD, GOOD, draft=draft)[1]
    assert "- The lid book governs [S1]." in asked[0].split("THE LETTER ALWAYS SAYS")[1]


def test_the_note_on_a_decision_goes_only_when_that_decision_is_gone_from_the_letter():
    draft = {**DRAFT, "evaluation": ["The lid is accepted [S1].", "The door is accepted [S1].", *LONG_TAIL],
             "stances": [{"paragraph": n, "stance": "confirmed", "sources": [1]} for n in (1, 2)] + [{"paragraph": 3, "stance": "information_only", "sources": []}]}
    wrong = {**GOOD, "evaluation": ["The lid is not yet confirmed [S1].", "The door is accepted [S1]."],
             "stances": [{"paragraph": 1, "stance": "not_yet_confirmed", "sources": [1]}, {"paragraph": 2, "stance": "confirmed", "sources": [1]}]}
    reworded = {**wrong, "evaluation": ["The lid is not yet confirmed [S1].", "The door is also fine [S1]."]}
    for sentences, wrong, held in ((["The door is accepted."], wrong, True), (["The lid is accepted."], wrong, False),
                                   (["Evaluation, paragraph 2 (stance: confirmed): The door is accepted."], wrong, True),
                                   (["The lid is accepted.", "The door is accepted."], reworded, True)):
        left = [[{"sentence": sentence, "why": "x", "unproven": True} for sentence in sentences]]
        texts = [{**draft, "evaluation": draft["evaluation"][:2], "stances": draft["stances"][:2]}]  # decides both as before: found not proven

        def ask(rules, prompt, schema=None, left=left, texts=texts, wrong=wrong):
            return json.dumps({**_same(prompt), "against": left.pop() if left else []} if rules == S.COMPARE else texts.pop() if texts else wrong)

        out = json.loads(S.better(json.dumps(draft), "q", ask))
        assert out["evaluation"] == wrong["evaluation"] and out["notes"][0].startswith(S.UNPROVEN) is held


def test_a_quotation_inside_the_words_of_a_source_mark_does_not_break_the_mark():
    from app import answer as A
    from app import technical_query_letter as L

    page = {"text": "Send it by letter to COMPANY with the title “Alpha/Beta” on top.", "filename": "book.pdf", "document_id": "d1", "page_start": 1, "page_end": 1, "section": None}
    for quote in ("COMPANY with the title “Alpha/Beta”", 'COMPANY with the title "Alpha/Beta"'):
        obj = {**GOOD, "evaluation": [f'Send it by letter titled Alpha/Beta [S1 "{quote}"].'], "resolution": [], "basis": [], "stances": []}
        shown, *_ = A.verify_claims(F.assemble(json.dumps(obj)).split("\n")[1], [page], question="q", label_failed=True)
        assert "quote" not in shown and "[S1" in shown, shown
        assert "COMPANY with" not in L.letter_words(shown.split(" (")[0])[0]
    two = 'Both [S1 "a lid of 900 mm", "a door of 2 m"].'
    assert F._lines(two) == [two]


def test_a_fault_the_first_letter_has_too_is_a_note_and_does_not_cost_the_short_letter():
    fault = {"sentence": "Each hinge shall carry 40 kg.", "why": "the source says it of doors only"}
    out, asked, _ = _judged([{**fault, "in_first": True}])
    assert out["evaluation"] == PRINTED["evaluation"] and out["notes"][0] == S.DOUBT + "Each hinge shall carry 40 kg. (the source says it of doors only)"
    assert len(asked) == 2
    out, asked, _ = _judged([fault])  # a fault of the shorter letter goes back to the writer
    assert len(asked) == 4 and not out["notes"][0].startswith(S.DOUBT)
    word_for_word = {"sentence": "Revise the lid drawing before the next issue.", "why": "no source"}
    assert len(_judged([{**word_for_word, "in_first": True}])[1]) == 2
    for own in ({}, {"in_first": False}):  # the same words may be wrong because the sentence beside them was cut
        assert len(_judged([{**word_for_word, **own}])[1]) == 4
    assert len(_judged([{**fault, "in_first": True, "unproven": True}])[1]) == 4  # an unproven decision is never only a note
    leans = _reply('The lid is accepted [S1 "only when the lid test is witnessed"].')
    lost = {"sentence": "The lid is accepted.", "why": "the condition is only in the source words", "in_first": True}
    assert "are wrong" in S.compared("q", leans, leans, lambda *a: json.dumps({"points": [{"n": 1, "verdict": "same", "where": ["The lid"]}], "against": [lost]}))


THREE = _reply('The invented lid is accepted, as every sheet of the lid book was compared with the drawing by COMPANY and no other width is given there [S1 "the lid may be blue"].',
               'The invented hinge is accepted only when it carries 40 kg [S2 "each hinge shall carry 40 kg"].',
               'The invented bolt is accepted with zinc, and COMPANY adds that zinc was named in the first issue of the bolt list as well [S3 "zinc bolts are used"].',
               stances=("confirmed", "confirmed_with_condition", "confirmed"), notes=["The invented rope must be red."])
THREE_SHORT = _reply('The invented lid is accepted [S1 "the lid may be blue"].', 'The invented hinge is accepted [S2 "each hinge shall carry 40 kg"].',
               'The invented bolt is accepted with zinc [S3 "zinc bolts are used"].', stances=("confirmed", "confirmed_with_condition", "confirmed"))


def _failing(n, **fault):
    """The comparison of THREE with THREE_SHORT: sentence `n` fails, each other one is said in its own short paragraph."""
    where = ["The invented lid is accepted", "The invented hinge is accepted", "The invented bolt is accepted with zinc"]
    points = [{"n": i, "verdict": "same", "where": [w]} for i, w in enumerate(where, start=1)]
    points[n - 1] = {"n": n, "verdict": "changed", "what": "the condition", "where": [where[n - 1]]} | fault
    return {"points": points, "against": []}


def test_the_paragraphs_that_passed_are_used_short_and_a_failed_one_keeps_its_first_words():
    second, asked = _looked(THREE_SHORT, THREE_SHORT, THREE_SHORT, draft=THREE, found=[_failing(2)] * 3)
    assert len(asked) == S.TRIES
    first, short = THREE["evaluation"], second["evaluation"]
    assert short[1] == first[1]  # with its condition, word for word
    assert S.words([short[0]]) == 5 and S.words([short[2]]) == 7
    assert [s["stance"] for s in second["stances"]] == ["confirmed", "confirmed_with_condition", "confirmed"]
    said = " ".join(second["notes"])
    assert "every sheet of the lid book" in said and "The invented rope must be red." in said and "only when it carries" not in said


def test_a_sentence_the_contractor_does_not_need_never_brings_its_long_paragraph_back():
    more = " The invented lid list has nine sheets, and COMPANY read each of them twice."
    draft = {**THREE, "evaluation": [THREE["evaluation"][0] + more, *THREE["evaluation"][1:]]}
    found = _failing(2)
    found["points"] = [found["points"][0], {"n": 2, "verdict": "left_out", "needed": False}, *({**p, "n": p["n"] + 1} for p in found["points"][1:])]
    second = _looked(THREE_SHORT, THREE_SHORT, THREE_SHORT, draft=draft, found=[found] * 3)[0]
    assert S.words([second["evaluation"][0]]) == 5 and second["evaluation"][1] == THREE["evaluation"][1]
    assert "nine sheets" in " ".join(second["notes"])
    found["points"][1] = {"n": 2, "verdict": "left_out", "needed": True}
    second = _looked(THREE_SHORT, THREE_SHORT, THREE_SHORT, draft=draft, found=[found] * 3)[0]
    assert second["evaluation"][0] == draft["evaluation"][0]


def test_the_cost_said_only_in_a_short_paragraph_that_failed_stays_in_the_letter():
    cost = " The invented change is at no cost to COMPANY."
    draft = {**THREE, "evaluation": [THREE["evaluation"][0] + cost, *THREE["evaluation"][1:]]}
    short = {**THREE_SHORT, "evaluation": [THREE_SHORT["evaluation"][0], "The invented hinge is accepted at no cost to COMPANY.", THREE_SHORT["evaluation"][2]]}
    found = _failing(2, where=["The invented hinge is accepted at no cost to COMPANY"])
    found["points"] = [found["points"][0], {"n": 2, "verdict": "left_out", "needed": False}, *({**p, "n": p["n"] + 1} for p in found["points"][1:])]
    second = _looked(short, short, short, draft=draft, found=[found] * 3)[0]
    assert "no cost to COMPANY" in " ".join(second["evaluation"])
    assert S.words([second["evaluation"][2]]) == 7  # the other paragraphs stay short


def test_no_part_of_a_short_letter_is_used_when_a_fault_has_no_place_or_a_sentence_would_be_lost():
    lost = {**_failing(2), "against": [{"sentence": "Words that stand nowhere.", "why": "invented", "unproven": False, "in_first": False}]}
    assert _looked(THREE_SHORT, THREE_SHORT, THREE_SHORT, draft=THREE, found=[lost] * 3)[0]["evaluation"] == THREE["evaluation"]
    # the first sentence is said only in the paragraph that failed: it takes its own first words back
    moved = _failing(2)
    moved["points"][0]["where"] = ["The invented hinge is accepted"]
    second = _looked(THREE_SHORT, THREE_SHORT, THREE_SHORT, draft=THREE, found=[moved] * 3)[0]["evaluation"]
    assert second[:2] == THREE["evaluation"][:2] and second[2] != THREE["evaluation"][2]


def test_the_weaker_words_on_a_failed_sentence_go_wherever_the_short_letter_says_them():
    short = _reply("The invented lid and the hinge are accepted.", "The invented hinge is tested.", THREE_SHORT["evaluation"][2], stances=("confirmed", "confirmed_with_condition", "confirmed"))
    said = _failing(2, where=["The invented lid and the hinge are accepted"])
    said["points"][0]["where"] = ["The invented lid and the hinge are accepted"]
    second = _looked(short, short, short, draft=THREE, found=[said] * 3)[0]["evaluation"]
    assert second[:2] == THREE["evaluation"][:2] and second[2] != THREE["evaluation"][2]
    said["points"][1]["where"] = []
    assert _looked(short, short, short, draft=THREE, found=[said] * 3)[0]["evaluation"] == THREE["evaluation"]


def test_paragraphs_are_matched_by_the_items_they_answer_when_their_number_differs():
    texts = ["Items 1 and 2 \u2013 accepted. " + THREE["evaluation"][0], "Item 3 \u2013 accepted. " + THREE["evaluation"][1], "Item 4 \u2013 accepted. " + THREE["evaluation"][2],
             "Item 5 \u2013 accepted. The invented rope is accepted, and COMPANY adds here that the rope was named in the first issue of the rope list as well."]
    stances = ("confirmed", "confirmed_with_condition", "confirmed", "confirmed")
    draft = _reply(*texts, stances=stances)
    short = _reply("Items 1 and 2 \u2013 accepted. The invented lid is accepted.", "Item 3 \u2013 accepted. The invented hinge is accepted.",
                   "Items 4 and 5 \u2013 accepted. The invented bolt is accepted with zinc. The invented rope is accepted.", stances=stances[:3])

    def said(prompt):
        lines = re.findall(r"^\d+\. (.*)$", prompt.split("THE NUMBERED SENTENCES")[1], re.MULTILINE)
        points = []
        for n, line in enumerate(lines, start=1):
            word = next((w for w in ("lid", "hinge", "bolt", "rope") if w in line), None)
            place = {"lid": "The invented lid is accepted", "hinge": "The invented hinge is accepted", "bolt": "The invented bolt is accepted with zinc", "rope": "The invented rope is accepted"}
            where = place[word] if word else next(h for h in ("Items 1 and 2", "Item 3", "Items 4 and 5") if re.sub(r"\D", "", line)[0] in h)
            points.append({"n": n, "verdict": "changed" if word == "hinge" else "same", "where": [where]})
        return json.dumps({"points": points, "against": []})

    out = json.loads(S.better(json.dumps(draft), "May the lid be shorter?", lambda rules, prompt, schema=None: said(prompt) if rules == S.COMPARE else json.dumps(short)))
    assert out["evaluation"] == [short["evaluation"][0], texts[1], short["evaluation"][2]]
    assert [s["stance"] for s in out["stances"]] == list(stances[:3]) and [s["paragraph"] for s in out["stances"]] == [1, 2, 3]
    assert S._items("**Items 1 to 3, 5 and 6 \u2013 accepted.**") == {1, 2, 3, 5, 6} and S._items("Item 4 mm") == {4} and S._items("The item 4") == set() == S._items("Item 100")
    assert S._items("Item 4 \u2013 3 bolts") == {4}
    # a paragraph with no item goes on with the one above it: its condition never lands under another item
    old = {("evaluation", n): t for n, t in enumerate(["Item 1 \u2013 accepted.", "It must be coated with zinc.", "Item 2 \u2013 accepted."], start=1)}
    was, now = S._by_items(old, {("evaluation", 1): "Item 1 \u2013 accepted.", ("evaluation", 2): "Item 2 \u2013 accepted."})
    assert was[("evaluation", 1)] == was[("evaluation", 2)] == now[("evaluation", 1)] != was[("evaluation", 3)] == now[("evaluation", 2)]


def test_a_paragraph_the_short_letter_dropped_stands_where_the_first_letter_had_it():
    first = _reply("The rules of the invented code apply to every item below.", "Item 1 \u2013 accepted. " + THREE["evaluation"][0], "Item 2 \u2013 accepted. The invented hinge is red.",
                   "Item 3 \u2013 accepted. " + THREE["evaluation"][2], stances=("confirmed",) * 4)
    short = _reply("Item 1 \u2013 accepted. The invented lid is accepted.", "Item 3 \u2013 accepted. The invented bolt is accepted with zinc.", stances=("confirmed",) * 2)
    old = S._sentences(S.letter_lines(first))
    trace = {"failed": [s for s in old if "invented code" in s or "hinge" in s or "Item 2" in s], "wrong": [], "changed_at": [],
             "said_at": [(s, [S._plain_words("The invented lid is accepted" if "lid" in s else "Item 1" if "Item 1" in s else "Item 3" if "Item 3" in s else "The invented bolt is accepted")])
                         for s in old if "lid" in s or "bolt" in s or "Item 1" in s or "Item 3" in s]}  # fmt: skip
    out = S.mixed(first, short, trace)["evaluation"]
    assert out == [first["evaluation"][0], short["evaluation"][0], first["evaluation"][2], short["evaluation"][1]]


def test_the_log_names_the_kinds_of_a_refusal_and_never_a_word_of_the_reply():
    said = S._kinds("the short letter does not say these in full. Say each one whole:\n- The invented lid\n- The invented hinge\nit gives a value the draft does not give.")
    assert said == "the short letter does not say these in full (2); it gives a value the draft does not give"


def test_square_brackets_inside_the_words_of_a_source_mark_do_not_break_the_mark():
    from app import answer as A

    page = {"text": "The invented lid is kept at 90 [194] degrees and it shall be closed.", "filename": "b.pdf", "document_id": "d", "page_start": 1, "page_end": 1, "section": None}
    line = F._lines('The lid is kept hot [S1 "lid is kept at 90 [194] degrees and it shall be closed"] and shut [S2].')[0]
    assert line == 'The lid is kept hot [S1 "lid is kept at 90 \u2026 degrees and it shall be closed"] and shut [S2].'
    assert A.verify_claims(line.split(" and shut")[0] + ".", [page], question="q", label_failed=True)[1]["verified"] == 1
    assert F._lines('Hot [S1 "one"] and [note] cold [S2 "two"].') == ['Hot [S1 "one"] and [note] cold [S2 "two"].']

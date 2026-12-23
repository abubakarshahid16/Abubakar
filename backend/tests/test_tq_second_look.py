"""The second look at a new query reply (`technical_query_second_look`): the letter complete, short and in its own words; code decides
whether the second text is used, and nothing found is lost. Invented values."""

import json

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


def _looked(*answers, draft=DRAFT):
    asked, left = [], list(answers)

    def ask(rules, prompt):
        asked.append(prompt)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    return json.loads(S.better(json.dumps(draft), "May the lid be shorter?", ask)), asked


def test_a_needed_note_and_a_sentence_that_leans_on_its_quote_go_back_to_the_writer_and_the_better_text_is_used():
    second, asked = _looked(GOOD)
    assert second["evaluation"] == GOOD["evaluation"] and second["resolution"] == GOOD["resolution"]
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
    ({"evaluation": ['The lid must be 900 mm wide [S7 "every lid shall be"].']}, "does not name"),
    ({"evaluation": ['The lid must be 900 mm wide [S1 "a lid of 900 mm is best"].']}, "quotation"),
    ({"resolution": [*GOOD["resolution"], "And more words follow here. " * 60]}, "longer"),
])  # fmt: skip
def test_a_second_text_that_changes_the_reply_is_refused_and_the_first_stands_whole(change, why):
    assert why in S.refused(DRAFT, {**GOOD, **change})
    second, asked = _looked(*[{**GOOD, **change}] * S.TRIES)
    assert second == DRAFT and len(asked) == S.TRIES and "was not used" in asked[1]
    assert _looked({**GOOD, **change}, GOOD)[0]["evaluation"] == GOOD["evaluation"]


def test_one_lost_condition_is_put_back_and_the_rest_of_the_short_letter_is_kept():
    """Scoring of 23 Dec 2026: one cost sentence that lost two words cost a reply its whole shorter letter, three times."""
    first = _reply("COMPANY accepts the round lid [S1].", "The lid is tested at 40 bar only during the invented check [S1].", "A long story about colours that nobody asked for is told here again and again. " * 25, stances=("confirmed", "confirmed", "information_only"))
    short = _reply("COMPANY accepts the round lid [S1].", "The lid is tested at 40 bar [S1].", stances=("confirmed", "confirmed"))
    assert "lost their" in S.refused(first, short)
    second, asked = _looked(short, short, draft=first)
    assert second["evaluation"] == ["COMPANY accepts the round lid [S1].", first["evaluation"][1]] and len(asked) == 2


COAT = "The contractor shall coat the buried flange bolts before backfilling [S1]."
SEND = "The contractor shall submit the coating procedure for review 14 days before the work [S1]."


@pytest.mark.parametrize(("lines", "short"), [
    ([COAT, SEND], ["The contractor shall coat the buried flange bolts [S1] and submit the coating procedure for review 14 days before the work [S1]."]),
    (["The contractor shall repeat the leak test at 40 bar before start-up [S1].", "The contractor shall submit the test report to COMPANY [S1]."],
     ["The contractor shall repeat the leak test at 40 bar and submit the report [S1]."]),
    (["The contractor shall submit the pump drawing for review [S1].", "The contractor shall submit the pump drawing for review within 14 days [S1].",
      "The contractor shall supply spare bolts for each flange joint [S1]."],
     ["The contractor shall submit the pump drawing for review [S1].", "The contractor shall supply spare bolts for every joint [S1]."]),
])  # fmt: skip
def test_putting_one_sentence_back_never_takes_another_duty_out(lines, short):
    first, second = {**_reply("COMPANY accepts the lid [S1]."), "resolution": lines}, {**_reply("COMPANY accepts the lid [S1]."), "resolution": short}
    whole = S.mended(first, second)
    if whole is not None:
        said = " ".join(whole["resolution"])
        for duty in ("submit", "coat the buried flange bolts before", "14 days", "before start-up", "spare bolts", "report"):
            assert (duty in said) == (duty in " ".join(lines)), (duty, said)


@pytest.mark.parametrize(("old", "new", "stance"), [
    ("COMPANY cannot approve the alternative coating because the salt spray certificate is missing [S1].", "COMPANY approves the alternative coating [S1].", "not_accepted"),
    ("COMPANY accepts the replacement valve only if the contractor repeats the leak test at 40 bar [S1].", "COMPANY accepts the replacement valve [S1].", "confirmed"),
    ("COMPANY accepts the misaligned flange as it is only if the bolt holes can be aligned by hand without force before final assembly [S1].", "The misaligned flange is accepted as it is [S1].", "confirmed"),
    ("Hot work is permitted in the unit only after the gas test reads below 5 % and the invented permit is signed [S1].", "Hot work is allowed in the unit [S1].", "confirmed"),
    ("COMPANY accepts the revised routing without cost and schedule impact [S1].", "COMPANY accepts the revised routing [S1].", "confirmed"),
])  # fmt: skip
def test_a_decision_never_stands_beside_itself_without_its_condition(old, new, stance):
    first, second = _reply(old, "The lid is round.", stances=(stance, "information_only")), _reply(new, "The lid is round.", stances=(stance, "information_only"))
    whole = S.mended(first, second)
    assert whole is None or (old in " ".join(whole["evaluation"]) and new not in " ".join(whole["evaluation"]))


def test_no_paragraph_is_left_empty_so_each_keeps_its_stance():
    first = _reply("Here is the reply.", "The suction line wall thickness shall be 8 mm when the line is buried [S1].", "The discharge line wall thickness shall be 8 mm [S1].",
                   "COMPANY does not accept the flare line [S1].", stances=("information_only", "confirmed", "confirmed", "not_accepted"))  # fmt: skip
    second = _reply("The suction line wall must be 8 mm thick [S1].", "The discharge line wall must be 8 mm thick [S1].", "COMPANY does not accept the flare line [S1].",
                    stances=("confirmed", "confirmed", "not_accepted"))  # fmt: skip
    whole = S.mended(first, second)
    assert whole is None or all(whole["evaluation"]) and "flare" in whole["evaluation"][2]


def test_the_next_item_said_in_like_words_keeps_its_own_paragraph():
    first = _reply("**Vessels:** The invented pressure is 50 kPa at 149 °C for vessels unless the vendor states a higher one [S1].", "**Coolers:** The invented pressure is 100 kPa at 149 °C for coolers [S1].", stances=("confirmed", "confirmed"))
    second = _reply("**Vessels:** The invented pressure is 50 kPa at 149 °C [S1].", "**Coolers:** The invented pressure is 100 kPa at 149 °C [S1].", stances=("confirmed", "confirmed"))
    whole = S.mended(first, second)
    assert whole["evaluation"] == [first["evaluation"][0], second["evaluation"][1]]


def test_a_reversed_sentence_said_twice_never_leaves_two_answers():
    first = _reply("The spiral gasket is not accepted for hydrogen service [S1].", stances=("not_accepted",))
    second = {**_reply("The spiral gasket is accepted for hydrogen service [S1].", stances=("not_accepted",)), "resolution": ["The spiral gasket is accepted for hydrogen service [S1]."]}
    whole = S.mended(first, second)
    assert whole["evaluation"] == first["evaluation"] and whole["resolution"] == []


@pytest.mark.parametrize(("old", "new"), [
    ("The contractor shall replace the gasket without additional cost to COMPANY [S1].", "The contractor shall replace the gasket [S1]."),
    ("The contractor shall complete the repair without cost or schedule impact [S1].", "The contractor shall complete the repair [S1]."),
    ("Welding shall not start without COMPANY approval [S1].", "Welding may start without COMPANY approval [S1]."),
    ("COMPANY will not pay the extra cost of the coating [S1].", "COMPANY will pay the extra cost of the coating without delay to the invented work [S1]."),
])  # fmt: skip
def test_a_lost_no_cost_and_a_turned_not_are_refused(old, new):
    assert S.refused(_reply(old), _reply(new), considered=True)


def test_a_decision_that_is_gone_comes_back_in_the_paragraph_it_is_nearest_to():
    first = _reply("COMPANY accepts the gasket material [S1]. COMPANY accepts the bolt length [S1].")
    whole = S.mended(first, _reply("COMPANY accepts the gasket material [S1]."))
    assert whole["evaluation"] == first["evaluation"] and S.refused(first, whole, considered=True) is None


@pytest.mark.parametrize(("old", "new"), [("no additional cost or schedule impact", "without any additional cost or schedule impact"),
                                          ("without additional cost", "at no extra cost")])  # fmt: skip
def test_without_cost_is_no_cost(old, new):
    assert S.refused(_reply(f"The contractor revises the lid at {old} [S1]."), _reply(f"The contractor revises the lid, {new} [S1].")) is None


def test_a_value_that_leaves_the_letter_is_asked_about_once_and_never_lost():
    first = {**GOOD, "notes": DRAFT["notes"]}
    moved = {**GOOD, "resolution": DRAFT["resolution"], "notes": [GOOD["resolution"][1]]}
    assert "Each hinge shall carry 40 kg" in S.refused(first, moved)
    # told once, the writer may keep in the notes what the contractor does not need; nowhere is never enough
    assert S.refused(first, moved, considered=True) is None
    assert "40 kg" in S.put_back(first, {**moved, "notes": []})["notes"][0]
    assert S.values("40 kg, 40kg, 16 inch and 4 items at 12 °C") == {"40kg", "16inch", "12°c"}


@pytest.mark.parametrize("answer", [TimeoutError("late"), "I cannot do that.", "{}"])
def test_a_second_look_that_fails_leaves_the_first_reply(answer):
    assert _looked(*[answer] * S.TRIES)[0] == DRAFT


def _reply(*sentences, notes=(), stances=("confirmed",)):
    return {"evaluation": list(sentences), "resolution": [], "basis": [], "notes": list(notes), "information_required": [], "position": None, "next_step": None,
            "stances": [{"paragraph": n, "stance": s, "sources": [1]} for n, s in enumerate(stances, start=1)]}  # fmt: skip


@pytest.mark.parametrize(("old", "new"), [
    ("COMPANY accepts the replacement valve only if the contractor repeats the leak test [S1].", "COMPANY accepts the replacement valve [S1]."),
    ("COMPANY accepts the valve body material, provided the vendor certifies it [S1].", "COMPANY accepts the valve body material [S1]."),
    ("The invented paint applies to all steel doors except the galvanized doors [S1].", "The invented paint applies to all steel doors [S1]."),
    ("COMPANY accepts the round window if the frame is fireproof [S1].", "COMPANY accepts the round window [S1]."),
    ("Hot work near the tank may start after the gas test unless COMPANY withdraws the permit [S1].", "Hot work near the tank may start after the gas test [S1]."),
    ("Every lid must be at least 900 mm wide [S1].", "Every lid must be 900 mm wide [S1]."),
    ("Every lid must be at least 900 mm wide [S1].", "Every lid must be at most 900 mm wide [S1]."),
    ("The contractor shall not start work before COMPANY approves the plan [S1].", "The contractor shall start work before COMPANY approves the plan [S1]."),
    ("The contractor pays all cost of the invented repair [S1].", "COMPANY pays all cost of the invented repair [S1]."),
    ("COMPANY accepts the lid of 40 kg [S1].", "COMPANY accepts the lid of 45 kg [S1]."),
])  # fmt: skip
def test_a_sentence_that_lost_its_condition_limit_not_or_party_is_never_used(old, new):
    for considered in (False, True):
        assert S.refused(_reply(old), _reply(new), considered=considered), new
    assert S.refused(_reply(old), _reply(old)) is None


def test_the_same_said_in_other_or_in_two_sentences_is_used():
    old = _reply("The replacement valve is accepted by COMPANY, provided that the contractor repeats the leak test [S1].")
    assert S.refused(old, _reply("COMPANY accepts the replacement valve. This holds only when the contractor repeats the leak test [S1].")) is None
    assert S.refused(_reply("Every lid shall not be less than 900 mm wide [S1]."), _reply("Every lid must be at least 900 mm wide [S1].")) is None


def test_a_duty_and_a_decision_that_are_gone_are_asked_about_and_come_back_as_notes():
    duty = "The contractor is responsible for repair of damaged paint [S1]."
    first = _reply("COMPANY accepts the round window [S1].", duty, stances=("confirmed", "confirmed"))
    second = _reply("COMPANY accepts the round window [S1].")
    assert "left the letter" in S.refused(first, second) and S.refused(first, second, considered=True) is None
    assert S.put_back(first, second)["notes"] == [S.BEFORE + duty]
    item = _reply("COMPANY accepts the round window [S1].", "COMPANY accepts the blue ceiling lamp [S1].", stances=("confirmed", "confirmed"))
    assert "blue ceiling lamp" in S.refused(item, second, considered=True)  # a decision never leaves the letter
    note = "The tank must be isolated from the live header by the contractor."
    assert S.put_back(_reply("COMPANY accepts the round window [S1].", notes=[note]), second)["notes"] == [note]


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
    assert S.refused(first, second, considered=True) or S.put_back(first, second)["notes"] == [S.BEFORE + old]


@pytest.mark.parametrize("line", ["Submit the revised list to COMPANY.", "Use 12 bolts per lid.", "The stricter requirement governs.", "The vendor supplies the anchor bolts.", "The lid is Class 60."])
def test_a_plain_sentence_of_the_letter_without_a_duty_word_is_never_lost_either(line):
    first, second = _reply("COMPANY accepts the lid [S1]."), _reply("COMPANY accepts the lid [S1].")
    first["resolution"] = ["Proceed as proposed.", line]
    second["resolution"] = ["Proceed as proposed."]
    assert S.refused(first, second, considered=True) or S.put_back(first, second)["notes"] == [S.BEFORE + line]


@pytest.mark.parametrize(("mark", "changed"), [
    ('[S1 "every lid is tested at 24 barg for 30 minutes"]', ""),
    ('[S1 "every lid shall be 5 mm unless COMPANY agrees otherwise"]', '[S1 "every lid shall be 5 mm"]'),
    ('[S1 "every lid is tested at 24 barg for 30 minutes"]', "[S1]"),
])  # fmt: skip
def test_the_words_of_a_source_mark_the_letter_prints_never_go_unseen(mark, changed):
    old = f"The lids follow the invented book {mark}."
    first, second = _reply(old), _reply(f"The lids follow the invented book {changed}.".replace(" .", "."))
    assert S.refused(first, second, considered=True) or S.put_back(first, second)["notes"] == [S.BEFORE + old]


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


def test_a_decision_that_is_turned_round_is_refused():
    assert "not" in S.refused(_reply("COMPANY accepts the round lid [S1]."), _reply("COMPANY does not accept the round lid [S1]."), considered=True)


def test_a_neighbour_never_covers_for_what_a_sentence_lost():
    hinge, valve = "The hinge must be tested at 40 bar for 30 minutes [S1].", "The valve must be tested at 40 bar for 30 minutes [S1]."
    first, second = _reply(f"{hinge} {valve}"), _reply(f"The hinge must be tested at 40 bar [S1]. {valve}")
    assert S.refused(first, second, considered=True) or S.put_back(first, second)["notes"] == [S.BEFORE + hinge]


def test_an_item_that_is_gone_is_never_hidden_by_another_items_like_words():
    both = ("COMPANY accepts the proposed gasket material [S1].", "COMPANY accepts the proposed bolt material [S1].")
    first, second = _reply(*both, stances=("confirmed", "confirmed")), _reply(both[0])
    assert "bolt material" in S.refused(first, second, considered=True)
    one = _reply("COMPANY accepts the proposed gasket and bolt materials [S1].")
    assert S.refused(first, one) is None  # one answer for both items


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

    asked, host = _app_writes(monkeypatch, DRAFT, GOOD)
    with A.query_reply(None):
        reply = A._call_model("[S1] (book, page 1)\nINVENTED SOURCE TEXT\n\nQuestion: May the lid be shorter?")["response"]
    assert "Each hinge shall carry 40 kg" in F.letter_part(reply)
    rules, prompt, kw = asked[1]
    assert rules == S.SYSTEM and kw["engine"] is host and kw["json_schema"] is F.SCHEMA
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

"""Does the rule fit this case (`technical_query_rule_fit`)? Invented words only."""

from __future__ import annotations

import json

from app import technical_query_rule_fit as F
from app import technical_query_second_look as S

PROMPT = ("[S1] (Schedule Z, 4.3; page 2)\nThe stricter invented design paper prevails over every other paper.\n\n"
          "[S2] (Schedule Z, 11.1; page 9)\nIn case of conflict the standards rank before the design papers.\n\n"
          "[S3] (Lid book, 1; page 1)\nThe scope is lids at sea only.\n\nQuestion: ask")
ASKED = "The invented lid stands on land and the standard asks for more than the design paper."
LETTER = {"evaluation": ['The lid follows the standard, as the stricter design paper prevails [S1 "stricter invented design paper prevails"].'], "resolution": ["Fit the lid."], "notes": ["Old note."]}
RULE, CASE = "stricter invented design paper prevails over", "standard asks for more than the design paper"


def _answer(fits: str, rule: str = RULE, case: str = CASE, sentence: str = "The lid follows the standard, as the stricter design paper prevails.") -> str:
    return json.dumps({"decisions": [{"sentence": sentence, "rule_words": rule, "case_words": case, "fits": fits, "why": "It is for a stricter design paper."}]})


def _run(answers: list[str], again=lambda wrong: None, letter: dict = LETTER) -> tuple[dict, int]:
    asked: list[str] = []

    def ask(_rules, request, _schema=None):
        asked.append(request)
        return answers[len(asked) - 1]

    return json.loads(F.checked(json.dumps(letter), ASKED, PROMPT, ask, again)), len(asked)


def test_a_rule_shown_to_fit_leaves_the_letter_alone():
    assert _run([_answer("yes")]) == (LETTER, 1)


def test_a_yes_without_words_that_are_really_there_is_not_shown_and_holds_approval():
    from app.technical_query_auto import RULE_REASON, approval_reasons

    for bad in (_answer("yes", rule="the invented rule is for every case"), _answer("yes", case=""), _answer("not_shown")):
        got, _n = _run([bad])
        assert got["notes"][0].startswith(F.NOT_SHOWN) and got["notes"][-1] == "Old note." and got["evaluation"] == LETTER["evaluation"]
        assert RULE_REASON in approval_reasons({"answer": "The lid.\n\nNotes\n- " + got["notes"][0]})


def test_a_rule_for_another_case_is_decided_again_once_and_held_when_it_still_stands():
    new = {**LETTER, "evaluation": ['The lid follows the standard, as standards rank first and so prevail [S2 "the standards rank before the design papers"].']}
    told: list[list[str]] = []

    def again(wrong):
        told.append(wrong)
        return json.dumps(new)

    fit = _answer("yes", rule="the standards rank before the design papers", sentence="The lid follows the standard, as standards rank first and so prevail.")
    assert _run([_answer("no"), fit], again) == (new, 2) and len(told) == 1 and "stricter design paper" in told[0][0]
    got, n = _run([_answer("no"), _answer("no")], lambda wrong: json.dumps(LETTER))
    assert n == 2 and got["notes"][0].startswith(S.UNPROVEN)


def test_a_letter_that_rests_on_no_rule_is_not_asked_about():
    plain = {"evaluation": ["The lid is 40 mm wide [S3]."], "resolution": [], "notes": []}
    assert _run([], letter=plain) == (plain, 0)


def test_a_step_that_fails_is_said_and_the_letter_stands():
    got, _n = _run(["no object"])
    assert got["notes"][0] == F.NOT_RUN and got["evaluation"] == LETTER["evaluation"]


def test_a_sentence_that_is_not_in_the_letter_is_no_finding():
    assert _run([_answer("no", sentence="Another invented sentence altogether.")])[0] == LETTER


def test_the_same_papers_other_places_come_along():
    assert "rank before" in F.sources_for(PROMPT, {1}) and "at sea" not in F.sources_for(PROMPT, {1}) and "Question" not in F.sources_for(PROMPT, {3})


def test_the_comparison_no_longer_excuses_every_decision_by_a_rule():
    assert "most stringent requirement), is NOT" not in S.COMPARE and "for another case than this one" in S.COMPARE
